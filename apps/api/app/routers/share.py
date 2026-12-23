"""Enviar un resultado por correo (8.2.4): enlace firmado que caduca a las 24 horas, nunca el archivo adjunto."""
from __future__ import annotations

import logging
import os
import re
import shutil
import smtplib
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.deps import client_ip, current_user, db, settings_dep
from core import external, mails
from core.errors import AppError, ErrorCode
from core.jobs import Owner
from core.models import Job, JobOutput, Share
from core.quotas import count_mail_share
from core.settings import Settings
from core.storage import Store
from core.tokens import new_share_token

router = APIRouter(prefix="/v1", tags=["compartir"])
log = logging.getLogger("conversor.share")

SHARE_HOURS = 24
PRO_MAX_RECIPIENTS = 3
EMAIL_RE = re.compile(r"^[^@\s<>\"',;]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,}$")

# Sustituibles en pruebas.
VERIFY = {"fn": external.verify_turnstile}
SEND = {"fn": external.send_mail}

TEXTS = {
    "es": {
        "subject_self": "Tu archivo de {site}: {name}",
        "subject_other": "{sender} te envía un archivo: {name}",
        "intro_self": "Aquí tienes el resultado que has pedido en {site}: «{name}».",
        "intro_other": "{sender} ha usado {site} y te envía «{name}».",
        "button": "Descargar «{name}»",
        "expires": "El enlace caduca {expires}. Después el archivo se borra de {site}.",
        "reply_self": "No respondas a este correo: nadie lo lee.",
        "reply_other": "Si respondes a este correo, tu respuesta le llega a {sender}.",
        "abuse": "Si no esperabas este archivo o crees que es un abuso, avísanos en {abuse} e indica este código: {code}",
        "contact": "contacto",
    },
    "en": {
        "subject_self": "Your file from {site}: {name}",
        "subject_other": "{sender} sent you a file: {name}",
        "intro_self": "Here is the result you asked for on {site}: “{name}”.",
        "intro_other": "{sender} used {site} and sent you “{name}”.",
        "button": "Download “{name}”",
        "expires": "The link expires on {expires}. The file is then deleted from {site}.",
        "reply_self": "Do not reply to this email: nobody reads it.",
        "reply_other": "If you reply to this email, your reply goes to {sender}.",
        "abuse": "If you did not expect this file or think it is abuse, let us know at {abuse} and quote this code: {code}",
        "contact": "contact",
    },
}


def result_mail(settings: Settings, locale: str, sender: str, to_self: bool, name: str, url: str, share_id: str,
                expires_at: datetime) -> mails.Mail:
    """El correo con el enlace de descarga. Si va a otra persona, sus respuestas le llegan a quien lo envía (Reply-To)."""
    t = TEXTS[locale]
    site = settings.APP_NAME
    web = settings.PUBLIC_WEB_URL.rstrip("/")
    values = {"site": site, "name": name, "sender": sender, "code": share_id,
              "expires": mails.when(expires_at, locale), "abuse": f"{web}/{locale}/{t['contact']}?abuso={share_id}"}
    kind = "self" if to_self else "other"
    return mails.compose(
        locale, site, web, t[f"subject_{kind}"].format(**values),
        [mails.P(t[f"intro_{kind}"].format(**values)), mails.Button(t["button"].format(**values), url),
         mails.P(t["expires"].format(**values))],
        notes=[mails.Note(t[f"reply_{kind}"].format(**values)), mails.Note(t["abuse"].format(**values), (values["abuse"],))],
        reply_to=None if to_self else sender,
    )


class MailIn(BaseModel):
    to: list[str] = Field(min_length=1, max_length=PRO_MAX_RECIPIENTS)
    turnstile_token: str = Field(min_length=1, max_length=4096)
    locale: Literal["es", "en"] = "es"

    @field_validator("to")
    @classmethod
    def _emails(cls, value: list[str]) -> list[str]:
        out: list[str] = []
        for raw in value:
            email = raw.strip().lower()
            if not EMAIL_RE.match(email):
                raise ValueError("Dirección de correo no válida")
            if email not in out:
                out.append(email)
        return out


def _shareable(job: Job, position: int) -> JobOutput:
    """El resultado, si aún se puede compartir. Los archivos de un trabajo caducado siguen en el disco hasta que pasa el
    mantenimiento: sin mirar la caducidad, un enlace hecho en ese rato los alargaba días."""
    ready = job.status == "succeeded" and job.expires_at > datetime.now(timezone.utc)
    output = next((o for o in job.outputs if o.position == position), None) if ready else None
    if output is None or not Path(output.path).is_file():
        raise AppError(ErrorCode.NOT_FOUND, status=404, detail="share_gone")
    return output


def _share_copy(src: Path, dst_dir: Path, filename: str) -> Path:
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / filename
    try:
        os.link(src, dst)  # mismo volumen: sin copia
    except OSError:
        shutil.copyfile(src, dst)
    return dst


@router.post("/jobs/{job_id}/outputs/{position}/mail")
def mail_output(job_id: str, position: int, body: MailIn, request: Request, owner: Owner = Depends(current_user),
                session: Session = Depends(db, scope="function"), settings: Settings = Depends(settings_dep)):
    try:
        job = session.get(Job, uuid.UUID(job_id))
    except ValueError as exc:
        raise AppError(ErrorCode.NOT_FOUND, status=404) from exc
    if job is None or job.owner_type != owner.type or job.owner_id != owner.id:
        raise AppError(ErrorCode.NOT_FOUND, status=404)
    output = _shareable(job, position)
    if not owner.email or not owner.email_verified:
        raise AppError(ErrorCode.FORBIDDEN, status=403, detail="mail_verified")
    if not owner.is_pro and body.to != [owner.email.lower()]:
        # Plan gratuito: solo a su propia dirección verificada.
        raise AppError(ErrorCode.FORBIDDEN, status=403, detail="mail_self_only")
    if not VERIFY["fn"](settings.TURNSTILE_SECRET_KEY, body.turnstile_token, client_ip(request, settings)):
        raise AppError(ErrorCode.TURNSTILE_FAILED, status=403)
    count_mail_share(session, owner.id, settings.MAIL_SHARE_DAILY_LIMIT)

    token, token_hash = new_share_token()
    share = Share(id=uuid.uuid4(), job_output_id=output.id, owner_id=owner.id, filename=output.filename, token_hash=token_hash,
                  expires_at=datetime.now(timezone.utc) + timedelta(hours=SHARE_HOURS))
    store = Store(settings.FILESTORE_PATH)
    share_dir = store.share_dir(str(share.id))
    _share_copy(Path(output.path), share_dir, output.filename)
    session.add(share)
    session.flush()

    to_self = body.to == [owner.email.lower()]
    url = f"{settings.PUBLIC_FILES_URL.rstrip('/')}/s/{share.id}/{output.filename}?t={token}"
    mail = result_mail(settings, body.locale, owner.email, to_self, output.name, url, str(share.id), share.expires_at)
    sent, failed = _send_each(settings, body.to, mail, str(job.id))
    if not sent:
        # Nadie lo ha recibido: como si no se hubiera pedido (sin copia, sin enlace y sin gastar cupo, por el rollback).
        shutil.rmtree(share_dir, ignore_errors=True)
        raise AppError(ErrorCode.MAIL_FAILED, status=502)
    log.info("resultado enviado por correo", extra={"job_id": str(job.id), "recipients": len(sent), "failed": len(failed)})
    # Si alguno ha llegado, el enlace se queda (ya está en su bandeja) y se dice a quién no ha llegado.
    return {"sent": len(sent), "expires_at": share.expires_at.isoformat(), **({"failed": failed} if failed else {})}


def _send_each(settings: Settings, to: list[str], mail: mails.Mail, job_id: str) -> tuple[list[str], list[str]]:
    """Un correo por destinatario, con el mismo contenido: ninguno ve las direcciones de los demás (D-341).

    Un rechazo de una dirección concreta no para a las demás; un fallo del servidor de correo (caído, credenciales) sí,
    para no esperar otro plazo de conexión por cada destinatario: los que faltan cuentan como no enviados."""
    sent: list[str] = []
    failed: list[str] = []
    for i, address in enumerate(to):
        try:
            mails.send(SEND["fn"], settings.SMTP_URL, settings.MAIL_FROM, settings.APP_NAME, [address], mail)
        except Exception as exc:  # noqa: BLE001 - SMTP caído, mal configurado o que rechaza la dirección
            log.warning("envío de resultado fallido", extra={"job_id": job_id, "error": type(exc).__name__})
            if not isinstance(exc, smtplib.SMTPRecipientsRefused):
                failed.extend(to[i:])
                break
            failed.append(address)
        else:
            sent.append(address)
    return sent, failed


# --- compartir-pdf (7.7, F4-C1, D-200): enlace firmado con caducidad elegible, revocable y con contador de descargas ---

SHARE_HOURS_CHOICES = (1, 24, 72, 168)
FREE_MAX_HOURS = 24  # 9: retención de 24 h con cuenta; «compartir hasta 7 días», en Pro (SHARE_MAX_DAYS)


class ShareIn(BaseModel):
    job_id: uuid.UUID
    position: int = Field(ge=0, le=1000)
    hours: int = Field(ge=1, le=24 * 30)
    turnstile_token: str = Field(min_length=1, max_length=4096)


def _share_view(share: Share, settings: Settings, token: str | None = None) -> dict:
    view = {"id": str(share.id), "filename": share.filename, "expires_at": share.expires_at.isoformat(), "downloads": share.downloads,
            "revoked": share.revoked_at is not None}
    if token:
        view["url"] = f"{settings.PUBLIC_FILES_URL.rstrip('/')}/s/{share.id}/{share.filename}?t={token}"
    return view


@router.post("/shares")
def create_share(body: ShareIn, request: Request, owner: Owner = Depends(current_user), session: Session = Depends(db, scope="function"),
                 settings: Settings = Depends(settings_dep)):
    """Enlace para descargar un resultado durante 1 hora, 1, 3 o 7 días (Pro hasta SHARE_MAX_DAYS; gratis, 24 h).
    Solo con cuenta: el enlace dura más que la retención de un anónimo. El token solo se ve una vez (se guarda su hash)."""
    if owner.type != "user":
        raise AppError(ErrorCode.UNAUTHORIZED, status=401, detail="share_account")
    limit = settings.SHARE_MAX_DAYS * 24 if owner.is_pro else FREE_MAX_HOURS
    if body.hours not in SHARE_HOURS_CHOICES or body.hours > limit:
        raise AppError(ErrorCode.INVALID_OPTIONS, status=422, detail=f"share_hours:{body.hours}>{limit}")
    job = session.get(Job, body.job_id)
    if job is None or job.owner_type != owner.type or job.owner_id != owner.id:
        raise AppError(ErrorCode.NOT_FOUND, status=404)
    output = _shareable(job, body.position)
    if not VERIFY["fn"](settings.TURNSTILE_SECRET_KEY, body.turnstile_token, client_ip(request, settings)):
        raise AppError(ErrorCode.TURNSTILE_FAILED, status=403)
    count_mail_share(session, owner.id, settings.MAIL_SHARE_DAILY_LIMIT)  # el mismo cupo diario que enviar por correo
    token, token_hash = new_share_token()
    share = Share(id=uuid.uuid4(), job_output_id=output.id, owner_id=owner.id, filename=output.filename, token_hash=token_hash,
                  expires_at=datetime.now(timezone.utc) + timedelta(hours=body.hours))
    store = Store(settings.FILESTORE_PATH)
    _share_copy(Path(output.path), store.share_dir(str(share.id)), output.filename)
    session.add(share)
    session.flush()
    log.info("enlace para compartir", extra={"job_id": str(job.id), "hours": body.hours})
    return _share_view(share, settings, token)


@router.get("/shares")
def list_shares(owner: Owner = Depends(current_user), session: Session = Depends(db, scope="function"), settings: Settings = Depends(settings_dep)):
    """Los enlaces del usuario que no han caducado (los caducados los borra el mantenimiento), sin el token."""
    if owner.type != "user":
        raise AppError(ErrorCode.UNAUTHORIZED, status=401, detail="share_account")
    from sqlalchemy import select

    now = datetime.now(timezone.utc)
    rows = session.scalars(select(Share).where(Share.owner_id == owner.id, Share.expires_at > now).order_by(Share.expires_at.desc()).limit(100))
    return {"shares": [_share_view(s, settings) for s in rows]}


@router.delete("/shares/{share_id}")
def revoke_share(share_id: uuid.UUID, owner: Owner = Depends(current_user), session: Session = Depends(db, scope="function"),
                 settings: Settings = Depends(settings_dep)):
    """Revoca el enlace al momento (files/authorize lo comprueba en la base de datos) y borra su copia."""
    share = session.get(Share, share_id)
    if share is None or owner.type != "user" or share.owner_id != owner.id:
        raise AppError(ErrorCode.NOT_FOUND, status=404)
    if share.revoked_at is None:
        share.revoked_at = datetime.now(timezone.utc)
        shutil.rmtree(Store(settings.FILESTORE_PATH).share_dir(str(share.id)), ignore_errors=True)
    return _share_view(share, settings)
