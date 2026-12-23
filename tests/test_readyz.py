"""/readyz (9.1): fuera solo dice si está listo; el detalle, por la API interna o en desarrollo. Con caché de unos segundos."""
from __future__ import annotations

import asyncio
import logging
import time

import httpx
import pytest


@pytest.fixture()
def produccion(services, monkeypatch):
    from core.settings import get_settings

    monkeypatch.setattr(get_settings(), "APP_ENV", "production")
    return get_settings()


@pytest.fixture()
def contador(monkeypatch):
    """Cuántas veces se miran de verdad la base de datos, Valkey y Gotenberg."""
    from app.routers import health

    calls: list[float] = []
    real = health.readiness

    def spy(*args):
        calls.append(time.monotonic())
        return real(*args)

    monkeypatch.setattr(health, "readiness", spy)
    return calls


def test_public_answer_in_production_is_only_yes_or_no(api, produccion):
    resp = api.get("/readyz")
    assert resp.status_code == 200 and resp.json() == {"ok": True}


def test_public_answer_does_not_name_the_misplaced_secrets(api, internal, produccion, monkeypatch, caplog):
    monkeypatch.setattr(produccion, "SERVICE_ROLE", "api")
    monkeypatch.setenv("SIGN_PKCS11_PIN", "1234")
    with caplog.at_level(logging.WARNING, logger="api"):
        resp = api.get("/readyz")
    assert resp.status_code == 503 and resp.json() == {"ok": False}
    # Quien opera el servidor lo ve en el log del contenedor y por la vía interna; nunca el valor, solo el nombre.
    assert "SIGN_PKCS11_PIN" in caplog.text and "1234" not in caplog.text
    detail = internal.get("/readyz")
    assert detail.status_code == 503 and "SIGN_PKCS11_PIN" in detail.json()["checks"]["secrets"]["no_permitidas"]


def test_internal_answer_keeps_the_detail_in_production(internal, produccion):
    data = internal.get("/readyz").json()
    assert data["ok"] is True
    assert data["checks"]["database"] == "ok" and data["checks"]["valkey"] == "ok" and data["checks"]["secrets"] == "ok"
    assert "usage_percent" in data["checks"]["disk"] and data["checks"]["queues"]


def test_result_is_kept_for_a_few_seconds(api, contador, monkeypatch):
    from app.routers import health

    assert [api.get("/readyz").status_code for _ in range(5)] == [200] * 5
    assert len(contador) == 1
    monkeypatch.setattr(health, "READY_TTL", 0)
    api.get("/readyz")
    assert len(contador) == 2


def test_simultaneous_calls_share_one_check(services, monkeypatch):
    """Una avalancha con el resultado caducado abre una conexión, no una por petición, y no ocupa los hilos de la API."""
    from app.main import create_app
    from app.routers import health

    calls: list[int] = []

    def slow(*args):
        calls.append(1)
        time.sleep(0.2)
        return True, {}

    monkeypatch.setattr(health, "readiness", slow)

    async def flood() -> list[int]:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://prueba") as client:
            return [r.status_code for r in await asyncio.gather(*(client.get("/readyz") for _ in range(20)))]

    assert asyncio.run(flood()) == [200] * 20
    assert len(calls) == 1


def test_a_check_that_breaks_is_not_ready(api, produccion, monkeypatch):
    """Un fallo inesperado (el disco, por ejemplo) es «no listo», no un 500 que se vuelve a calcular en cada llamada."""
    from app.routers import health

    def broken(*args, **kwargs):
        raise OSError("disco")

    monkeypatch.setattr(health.disk, "status", broken)
    resp = api.get("/readyz")
    assert resp.status_code == 503 and resp.json() == {"ok": False}


def test_internal_detail_survives_a_database_that_is_down(internal, monkeypatch):
    """En apiint la versión de pg_dump también se pregunta a la base de datos: caída, el detalle tiene que seguir saliendo."""
    from app.routers import health
    from core.settings import get_settings

    def down():
        raise ConnectionError("sin base de datos")

    monkeypatch.setattr(get_settings(), "SERVICE_ROLE", "apiint")
    monkeypatch.setattr(health.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(health, "get_engine", down)
    resp = internal.get("/readyz")
    assert resp.status_code == 503 and resp.json()["checks"]["database"] == "error: ConnectionError"
