"""Panel de la cuenta (D-279): resumen, historial por páginas, uso, ajustes, borrado y cabeceras de la API."""
from __future__ import annotations

import uuid
from datetime import timedelta
from pathlib import Path

import pytest

from helpers import auth
from test_ciclo_trabajos import queued  # noqa: F401  (fixture)


@pytest.fixture()
def done(api, tus_upload, tmp_path):
    """Crea y ejecuta un girar-pdf con un nombre concreto."""
    import pikepdf

    from app.routers import jobs

    now = jobs.ENQUEUE["fn"]  # el de las pruebas, que ejecuta al momento; `queued` lo cambia después

    def make(token, name="documento.pdf"):
        folder = tmp_path / uuid.uuid4().hex
        folder.mkdir()
        doc = pikepdf.new()
        doc.add_blank_page(page_size=(200, 200))
        doc.docinfo["/Title"] = uuid.uuid4().hex
        doc.save(folder / name)
        upload, _ = tus_upload(token, "comprimir-pdf", folder / name)
        previous, jobs.ENQUEUE["fn"] = jobs.ENQUEUE["fn"], now
        job = api.post("/v1/jobs", json={"tool": "comprimir-pdf", "upload_ids": [upload]}, headers=auth(token)).json()
        jobs.ENQUEUE["fn"] = previous
        assert job["status"] == "succeeded", job
        return job

    return make


def test_history_pages_filters_and_ownership(api, done, queued, user_token):  # noqa: F811
    token, other = user_token(user_id="panel-historial"), user_token(user_id="panel-otro")
    names = [f"informe 100% {i}.pdf" for i in range(5)]
    ids = [done(token, n)["id"] for n in names]
    done(other, "ajeno.pdf")
    get = lambda **p: api.get("/v1/me/jobs", params=p, headers=auth(token))  # noqa: E731
    seen, cursor = [], None
    for _ in range(5):
        page = get(limit=2, **({"cursor": cursor} if cursor else {})).json()
        seen += [j["id"] for j in page["jobs"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert seen == ids[::-1]  # todas, una vez, de la más reciente a la más antigua
    assert [j["id"] for j in get(q="100% 3").json()["jobs"]] == [ids[3]]
    assert get(q="_").json()["jobs"] == []  # los comodines de LIKE son texto
    assert get(tool="unir-pdf").json()["jobs"] == []
    assert len(get(status="available").json()["jobs"]) == 5
    live, _ = queued(token)
    assert [j["id"] for j in get(status="active").json()["jobs"]] == [live]
    assert get(status="raro").status_code == 422
    for bad in ("%%%", "YQ", "x" * 60):
        assert get(cursor=bad).status_code == 422


def test_overview_and_usage(api, done, user_token, services):
    from sqlalchemy import create_engine, text

    token = user_token(user_id="panel-resumen")
    before = api.get("/v1/me/overview", headers=auth(token)).json()
    assert before["files"] == {"tasks": 0, "count": 0, "bytes": 0, "next_expiry": None} and before["recent"] == []
    job = done(token)
    with create_engine(services["db_url"]).begin() as conn:
        # Tres tareas de IA que han gastado siete peticiones: el límite es de peticiones.
        conn.execute(text("INSERT INTO usage_daily (owner_type, owner_id, date, cost_class, tasks, ai_requests, mail_shares) "
                          "VALUES ('user', 'panel-resumen', :d, 'ai', 3, 7, 0)"), {"d": _ai_day()})
    view = api.get("/v1/me/overview", headers=auth(token)).json()
    assert view["files"]["tasks"] == 1 and view["files"]["count"] == 1 and view["files"]["bytes"] > 0
    assert view["files"]["next_expiry"] == job["expires_at"]
    assert view["recent"][0]["id"] == job["id"] and view["recent"][0]["outputs"][0]["url"]
    assert view["usage"]["light"]["used"] == 1 and view["usage"]["light"]["reset_at"]
    if view["usage"]["ai"]["limit"]:
        assert view["usage"]["ai"]["used"] == 7
    days = api.get("/v1/me/usage/history", params={"days": 7}, headers=auth(token)).json()["days"]
    assert len(days) == 7 and days[-1]["light"] == 1 and sum(d["ai"] for d in days) == 7
    assert api.get("/v1/me/usage/history", params={"days": 400}, headers=auth(token)).status_code == 422


def _ai_day():
    from core.ai.quota import ai_day
    from core.settings import get_settings

    return ai_day(get_settings())


def test_shorter_retention_applies_to_new_tasks(api, done, user_token):
    from datetime import datetime

    token = user_token(user_id="panel-plazo")
    plan = api.get("/v1/me/overview", headers=auth(token)).json()["retention"]
    assert plan["wanted"] is None and plan["hours"] == plan["max"]
    saved = api.put("/v1/me/settings", json={"retention_hours": 1}, headers=auth(token)).json()["retention"]
    assert saved == {"hours": 1, "wanted": 1, "max": plan["max"]}
    job = done(token)
    left = datetime.fromisoformat(job["expires_at"]) - datetime.fromisoformat(job["created_at"])
    assert timedelta(minutes=59) < left < timedelta(minutes=61)
    # Nunca más que el plan, aunque el plan baje después (fin del pase).
    api.put("/v1/me/settings", json={"retention_hours": 700}, headers=auth(token))
    job = done(token)
    left = datetime.fromisoformat(job["expires_at"]) - datetime.fromisoformat(job["created_at"])
    assert left <= timedelta(hours=plan["max"], minutes=1)
    assert api.put("/v1/me/settings", json={"retention_hours": 0}, headers=auth(token)).status_code == 422
    assert api.put("/v1/me/settings", json={"retention_hours": None}, headers=auth(token)).json()["retention"]["wanted"] is None


def test_clear_files_then_history(api, done, queued, user_token, services):  # noqa: F811
    token, other = user_token(user_id="panel-borrar"), user_token(user_id="panel-vecino")
    job, mine = done(token), done(other)
    live, _ = queued(token)
    folder = Path(services["files"]) / "jobs" / job["id"]
    assert folder.exists()
    assert api.delete("/v1/me/jobs", params={"scope": "files"}, headers=auth(token)).json() == {"cleared": 1}
    assert not folder.exists()
    rows = {j["id"]: j for j in api.get("/v1/me/jobs", headers=auth(token)).json()["jobs"]}
    assert rows[job["id"]]["status"] == "expired" and rows[job["id"]]["inputs"][0]["name"] == "" and rows[job["id"]]["outputs"] == []
    assert rows[live]["status"] == "queued"
    assert api.delete("/v1/me/jobs", params={"scope": "history"}, headers=auth(token)).json() == {"cleared": 1}
    assert [j["id"] for j in api.get("/v1/me/jobs", headers=auth(token)).json()["jobs"]] == [live]
    assert api.get(f"/v1/jobs/{mine['id']}", headers=auth(other)).json()["status"] == "succeeded"
    assert api.delete("/v1/me/jobs", params={"scope": "todo"}, headers=auth(token)).status_code == 422


def test_clear_is_only_for_accounts(api, anon_token):
    token = anon_token()
    assert api.delete("/v1/me/jobs", headers=auth(token)).status_code == 401
    assert api.get("/v1/me/overview", headers=auth(token)).status_code == 401
    assert api.get("/v1/me/jobs", headers=auth(token)).status_code == 200


def test_errors_carry_cors_and_are_not_cached(api, user_token, monkeypatch):
    from app import main
    from app.routers import panel
    from core.settings import get_settings

    origin = {"Origin": get_settings().PUBLIC_WEB_URL.rstrip("/")}
    token = user_token(user_id="panel-cors")
    ok = api.get("/v1/me", headers={**auth(token), **origin})
    assert ok.headers["cache-control"] == "no-store" and ok.headers["x-content-type-options"] == "nosniff" and ok.headers["x-request-id"]

    def boom(*a, **k):
        raise RuntimeError("fallo de prueba")

    monkeypatch.setattr(panel, "usage_view", boom)
    failed = api.get("/v1/me/usage", headers={**auth(token), **origin})
    assert failed.status_code == 500 and failed.json()["error"]["code"] == "INTERNAL"
    assert failed.headers["access-control-allow-origin"] == origin["Origin"] and "prueba" not in failed.text

    monkeypatch.setattr(main, "_over_limit", lambda settings, request: 17)
    limited = api.get("/v1/me", headers={**auth(token), **origin})
    assert limited.status_code == 429 and limited.headers["retry-after"] == "17"
    assert limited.headers["access-control-allow-origin"] == origin["Origin"]


def test_events_end_when_the_job_disappears(api, queued, user_token):  # noqa: F811
    from core.db import session_scope
    from core.models import Job

    token = user_token(user_id="panel-eventos")
    job, _ = queued(token)
    with api.stream("GET", f"/v1/jobs/{job}/events", headers=auth(token)) as resp:
        lines = resp.iter_lines()
        assert next(lines) == "event: job"
        with session_scope() as s:
            s.delete(s.get(Job, job))
        assert len(list(lines)) < 10  # termina solo


def test_late_ai_requests_go_back_to_their_own_day(services, monkeypatch):
    """Una tarea que cruza la medianoche y pide más: lo que no usa vuelve al día en que lo reservó (D-279)."""
    from datetime import date

    from core.ai import quota
    from core.ai.client import JobBudget
    from core.db import session_scope
    from core.jobs import load_plan
    from core.settings import get_settings
    from core.valkey import get_valkey

    settings, owner = get_settings(), f"late-{uuid.uuid4().hex[:8]}"
    first, second = date(2026, 3, 1), date(2026, 3, 2)
    with session_scope() as s:
        plan = load_plan(s, "pro", settings)
    monkeypatch.setattr(quota, "ai_day", lambda _s: first)
    with session_scope() as s:
        quota.reserve(s, settings, "user", owner, plan, 2)
    b = JobBudget(settings=settings, r=get_valkey(), owner_type="user", owner_id=owner, plan=plan, reserved=2, day=first)
    b.take()
    monkeypatch.setattr(quota, "ai_day", lambda _s: second)
    b.ensure(5) if hasattr(b, "ensure") else b._extend(3)
    b.settle()
    from sqlalchemy import text

    with session_scope() as s:
        rows = dict(s.execute(text("SELECT date, ai_requests FROM usage_daily WHERE owner_id=:o"), {"o": owner}).all())
    assert rows == {first: 1, second: 0}


def test_expired_auth_sessions_are_dropped(services):
    from sqlalchemy import text

    from core.db import session_scope
    from core.maintenance import _drop_expired_auth, cleanup_expired

    assert _drop_expired_auth() == 0  # sin las tablas de Better Auth no falla
    with session_scope() as s:
        s.execute(text('CREATE TABLE public.session (id text, "expiresAt" timestamptz)'))
        s.execute(text("INSERT INTO public.session VALUES ('vieja', now() - interval '1 day'), ('viva', now() + interval '1 day')"))
    try:
        assert cleanup_expired()["auth"] == 1
        with session_scope() as s:
            assert s.execute(text("SELECT id FROM public.session")).scalars().all() == ["viva"]
    finally:
        with session_scope() as s:
            s.execute(text("DROP TABLE public.session"))


def test_failed_request_returns_the_daily_slot(api, user_token, tus_upload, tmp_path, flow, monkeypatch):  # noqa: F811
    from app.routers import signreq as router
    from core.valkey import get_valkey
    from test_solicitar_firmas_api import _create, _prepare

    r = get_valkey()
    token = user_token(user_id="firma-cupo", email="cupo@ejemplo.test")
    job = _prepare(api, token, tus_upload, tmp_path, ["Luis"])
    day = f"signreq:day:firma-cupo:{router._day()}"
    real = router.signreq.send

    def broken(*a, **kw):
        raise OSError("SMTP caído")

    # Los correos que tienen que salir pasan por `signreq.send` (D-335).
    monkeypatch.setattr(router.signreq, "send", broken)
    assert _create(api, token, job, [("Luis", "cupo-luis@ejemplo.test")]).status_code == 502
    assert int(r.get(day) or 0) == 0
    # El correo pudo salir: el cupo del destinatario no se devuelve.
    assert int(r.get(router._recipient_key("cupo-luis@ejemplo.test")) or 0) == 1
    monkeypatch.setattr(router.signreq, "send", real)
    assert _create(api, token, job, [("Luis", "cupo-luis@ejemplo.test")]).status_code == 201
    assert int(r.get(day)) == 1


def test_request_without_seals_expires_after_the_grace(services, monkeypatch, tmp_path):
    from core import signreq
    from core.models import Job, SignatureRequest

    now = signreq.utcnow()
    job = Job(error_code="QUOTA_EXCEEDED")
    req = SignatureRequest(expires_at=now - timedelta(hours=23))
    assert not signreq._waited_enough(req, job, now)
    req.expires_at = now - timedelta(hours=25)
    assert signreq._waited_enough(req, job, now)
    assert not signreq._waited_enough(req, Job(error_code="TIMEOUT"), now)


from test_solicitar_firmas_api import arch, flow  # noqa: E402,F401  (fixtures)


def test_admin_by_email_needs_a_verified_email(api, user_token):
    """ADMIN_EMAILS da la administración por el correo del JWT: sin `email_verified` no basta con escribirlo (un alta o
    un cambio de correo sin confirmar no puede hacer a nadie administrador)."""
    from core.settings import get_settings

    email = get_settings().admin_emails[0]
    unverified = api.get("/v1/admin/overview", headers=auth(user_token(email=email, email_verified=False)))
    assert unverified.status_code == 403, unverified.text
    missing = api.get("/v1/admin/overview", headers=auth(user_token(email=email, email_verified=None)))
    assert missing.status_code == 403, missing.text
    assert api.get("/v1/me", headers=auth(user_token(email=email, email_verified=False))).json()["is_admin"] is False
    assert api.get("/v1/admin/overview", headers=auth(user_token(email=email))).status_code == 200


def test_access_log_hides_search_terms():
    """El registro de accesos de uvicorn lleva la ruta con la consulta: la búsqueda del historial (nombres de archivo) y
    la de pedidos del panel (correos) no pueden quedar en él (12.4: logs sin nombres de archivo ni datos personales)."""
    import logging

    from core.logs import RedactSignTokens

    def line(path: str) -> str:
        record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                                   ("1.2.3.4", "GET", path, "1.1", 200), None)
        RedactSignTokens().filter(record)
        return record.getMessage()

    history = line("/v1/me/jobs?status=all&q=contrato-de-ana-garcia.pdf&limit=20")
    assert "contrato" not in history and "q=***" in history and "status=all" in history and "limit=20" in history
    orders = line("/v1/admin/billing/orders?q=ana.garcia%40ejemplo.test&status=paid")
    assert "ana" not in orders and "q=***" in orders and "status=paid" in orders
    assert line("/v1/me/jobs?tool=unir-pdf").endswith('"GET /v1/me/jobs?tool=unir-pdf HTTP/1.1" 200')
