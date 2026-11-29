"""Panel de la cuenta (D-279): resumen, historial por páginas, uso por días, ajustes y borrado de archivos."""
from __future__ import annotations

import base64
import binascii
import uuid
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select, text, tuple_
from sqlalchemy.orm import Session, selectinload

from app.deps import current_owner, current_user, db, locale_of, settings_dep, valkey_dep
from core import quotas
from core.ai import budget
from core.ai.quota import used_today
from core.errors import AppError, ErrorCode
from core.jobs import Owner, expire, load_plan, public_view, utcnow
from core.models import (AiCache, DocumentText, Job, JobInput, JobOutput, Profile, Share, SignatureRequest, UsageDaily)
from core.plans import PlanLimits
from core.settings import Settings
from core.signreq import ACTIVE as SIGN_ACTIVE

router = APIRouter(prefix="/v1/me", tags=["panel"])

LIVE = ("queued", "running")
BATCH = 200
MAX_DAYS = 90  # lo que se conserva el uso diario (core.maintenance.KEEP_DAYS)


def _mine(owner: Owner):
    return (Job.owner_type == owner.type, Job.owner_id == owner.id)


# --- Uso -----------------------------------------------------------------------------------------------------------


def usage_view(session: Session, settings: Settings, owner: Owner, plan: PlanLimits) -> dict:
    """Lo gastado hoy. Las peticiones de IA se cuentan aparte de las tareas y con el día de su presupuesto: antes se
    enseñaban las tareas de IA contra el límite de peticiones (D-279)."""
    used = quotas.usage(session, owner.type, owner.id)
    midnight = quotas.reset_at()
    ai_used = used_today(session, settings, owner.type, owner.id) if plan.ai_requests_day > 0 else 0
    return {
        "light": {"used": used.get("light", 0), "limit": plan.light_tasks_day, "reset_at": midnight.isoformat()},
        "heavy": {"used": used.get("heavy", 0), "limit": plan.heavy_tasks_day, "reset_at": midnight.isoformat()},
        "ai": {"used": ai_used, "limit": plan.ai_requests_day, "reset_at": budget.reset_at(settings).isoformat()},
    }


@router.get("/usage")
def my_usage(owner: Owner = Depends(current_owner), session: Session = Depends(db, scope="function"),
             settings: Settings = Depends(settings_dep)):
    return usage_view(session, settings, owner, load_plan(session, owner.plan_id, settings))


@router.get("/usage/history")
def usage_history(days: int = Query(default=30, ge=1, le=MAX_DAYS), owner: Owner = Depends(current_user),
                  session: Session = Depends(db, scope="function")):
    """Tareas y peticiones de IA de cada día, también los días sin uso."""
    last = quotas.today()
    first = last - timedelta(days=days - 1)
    table = {first + timedelta(days=i): {"light": 0, "heavy": 0, "ai": 0} for i in range(days)}
    for row in session.scalars(select(UsageDaily).where(UsageDaily.owner_type == owner.type, UsageDaily.owner_id == owner.id,
                                                        UsageDaily.date >= first)):
        day = table.get(row.date)
        if day is not None and row.cost_class in day:
            day[row.cost_class] += row.ai_requests if row.cost_class == "ai" else row.tasks
    return {"days": [{"date": d.isoformat(), **values} for d, values in table.items()]}


# --- Resumen ---------------------------------------------------------------------------------------------------------


@router.get("/overview")
def overview(request: Request, owner: Owner = Depends(current_user), session: Session = Depends(db, scope="function"),
             settings: Settings = Depends(settings_dep)):
    """Todo lo que enseña la portada del panel en una sola petición y sin recorrer el historial."""
    now = utcnow()
    plan = load_plan(session, owner.plan_id, settings)
    profile = session.get(Profile, owner.id)
    until = profile.pass_until if profile and profile.pass_until and profile.pass_until > now else None
    available = (*_mine(owner), Job.status == "succeeded", Job.expires_at > now)
    tasks, next_expiry = session.execute(select(func.count(), func.min(Job.expires_at)).where(*available)).one()
    files, size = session.execute(select(func.count(JobOutput.id), func.coalesce(func.sum(JobOutput.size), 0))
                                  .join(Job, Job.id == JobOutput.job_id).where(*available)).one()
    running = session.scalar(select(func.count()).select_from(Job).where(*_mine(owner), Job.status.in_(LIVE))) or 0
    shares, downloads = session.execute(select(func.count(), func.coalesce(func.sum(Share.downloads), 0)).where(
        Share.owner_id == owner.id, Share.expires_at > now, Share.revoked_at.is_(None))).one()
    sign_open = session.scalar(select(func.count()).select_from(SignatureRequest).where(
        SignatureRequest.owner_id == owner.id, SignatureRequest.status.in_(SIGN_ACTIVE))) or 0
    sign_done = session.scalar(select(func.count()).select_from(SignatureRequest).where(
        SignatureRequest.owner_id == owner.id, SignatureRequest.status == "completed", SignatureRequest.purged_at.is_(None))) or 0
    recent = session.scalars(select(Job).options(selectinload(Job.inputs), selectinload(Job.outputs)).where(*available)
                             .order_by(Job.created_at.desc(), Job.id.desc()).limit(5)).all()
    return {
        "plan": owner.plan_id,
        "base_plan": profile.plan_id if profile else "free",
        "pass_until": until.isoformat() if until else None,
        "usage": usage_view(session, settings, owner, plan),
        "files": {"tasks": tasks, "count": files, "bytes": int(size), "next_expiry": next_expiry.isoformat() if next_expiry else None},
        "running": running,
        "shares": {"active": shares, "downloads": int(downloads)},
        "signatures": {"open": sign_open, "completed": sign_done},
        "retention": _retention(profile, plan),
        "recent": [public_view(j, settings, locale_of(request)) for j in recent],
    }


# --- Ajustes ---------------------------------------------------------------------------------------------------------


def _retention(profile: Profile | None, plan: PlanLimits) -> dict:
    wanted = profile.retention_hours if profile else None
    return {"hours": min(wanted, plan.retention_hours) if wanted else plan.retention_hours, "wanted": wanted, "max": plan.retention_hours}


class SettingsIn(BaseModel):
    # Vacío: las horas del plan. Solo se puede pedir menos de lo que da el plan.
    retention_hours: int | None = Field(default=None, ge=1, le=24 * 30)


@router.put("/settings")
def put_settings(body: SettingsIn, owner: Owner = Depends(current_user), session: Session = Depends(db, scope="function"),
                 settings: Settings = Depends(settings_dep)):
    """Se aplica a las tareas siguientes: lo ya convertido conserva el plazo que se enseñó al terminar."""
    profile = session.get(Profile, owner.id)
    profile.retention_hours = body.retention_hours
    session.flush()
    return {"retention": _retention(profile, load_plan(session, owner.plan_id, settings))}


# --- Historial -------------------------------------------------------------------------------------------------------


def _encode(job: Job) -> str:
    return base64.urlsafe_b64encode(f"{job.created_at.isoformat()}|{job.id}".encode()).decode().rstrip("=")


def _decode(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        when, job_id = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode().split("|")
        moment = datetime.fromisoformat(when)
        if moment.tzinfo is None:
            raise ValueError("sin zona")
        return moment, uuid.UUID(job_id)
    except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
        raise AppError(ErrorCode.INVALID_OPTIONS, status=422, detail="cursor") from exc


@router.get("/jobs")
def my_jobs(request: Request, limit: int = Query(default=20, ge=1, le=50), cursor: str | None = Query(default=None, max_length=200),
            status: Literal["all", "available", "active", "failed"] = "all", tool: str | None = Query(default=None, max_length=80),
            q: str | None = Query(default=None, max_length=100), owner: Owner = Depends(current_owner),
            session: Session = Depends(db, scope="function"), settings: Settings = Depends(settings_dep)):
    """Historial por páginas (de la más reciente a la más antigua), con filtros por estado, herramienta y nombre de archivo.
    Los nombres se borran al caducar la tarea: la búsqueda solo encuentra las que aún tienen archivos."""
    query = select(Job).options(selectinload(Job.inputs), selectinload(Job.outputs)).where(*_mine(owner))
    if status == "available":
        query = query.where(Job.status == "succeeded", Job.expires_at > utcnow())
    elif status == "active":
        query = query.where(Job.status.in_(LIVE))
    elif status == "failed":
        query = query.where(Job.status == "failed")
    if tool:
        query = query.where(Job.tool == tool)
    if q and q.strip():
        needle = q.strip()
        query = query.where(or_(
            select(JobInput.id).where(JobInput.job_id == Job.id, JobInput.name.icontains(needle, autoescape=True)).exists(),
            select(JobOutput.id).where(JobOutput.job_id == Job.id, JobOutput.name.icontains(needle, autoescape=True)).exists()))
    if cursor:
        query = query.where(tuple_(Job.created_at, Job.id) < _decode(cursor))
    rows = session.scalars(query.order_by(Job.created_at.desc(), Job.id.desc()).limit(limit + 1)).all()
    more = len(rows) > limit
    rows = rows[:limit]
    return {"jobs": [public_view(j, settings, locale_of(request)) for j in rows], "next_cursor": _encode(rows[-1]) if more else None}


@router.delete("/jobs")
def clear_jobs(scope: Literal["files", "history"] = "files", owner: Owner = Depends(current_user),
               session: Session = Depends(db, scope="function"), settings: Settings = Depends(settings_dep), r=Depends(valkey_dep)):
    """`files` borra ya los archivos de las tareas terminadas (queda la fecha y la herramienta); `history` quita también esas
    filas. Lo que está en marcha no se toca. Los enlaces para compartir tienen su copia y se revocan aparte."""
    done = [*_mine(owner), Job.status.not_in(LIVE)]
    if scope == "files":
        done.append(Job.status != "expired")
    cleared = 0
    last: uuid.UUID | None = None
    while True:
        query = select(Job).options(selectinload(Job.inputs), selectinload(Job.outputs)).where(*done)
        if last is not None:
            query = query.where(Job.id > last)
        jobs = session.scalars(query.order_by(Job.id).limit(BATCH).with_for_update(skip_locked=True, of=Job)).all()
        for job in jobs:
            if job.status != "expired":
                expire(session, r, settings, job)
            if scope == "history":
                session.delete(job)
        cleared += len(jobs)
        if len(jobs) < BATCH:
            break
        last = jobs[-1].id
        session.commit()  # por tandas: los archivos ya borrados no se quedan anunciados si algo falla después
    # El texto que la IA sacó de esos documentos, si no hay ninguna tarea en marcha que lo esté usando.
    if session.scalar(select(func.count()).select_from(Job).where(*_mine(owner), Job.status.in_(LIVE))) == 0:
        for model in (DocumentText, AiCache):
            session.execute(delete(model).where(model.owner_type == owner.type, model.owner_id == owner.id))
        session.execute(text("DELETE FROM document_chunks WHERE owner_type = :t AND owner_id = :o"), {"t": owner.type, "o": owner.id})
    return {"cleared": cleared}
