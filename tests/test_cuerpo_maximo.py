"""Tamaño máximo del cuerpo de las peticiones de la API (D-341, c): 413 con el error común, también por trozos."""
from __future__ import annotations

import asyncio
import json

import pytest

from app.body_limit import BodyLimit

KB = 1024


def _run(app, headers: list[tuple[bytes, bytes]], chunks, path: str = "/v1/x", method: str = "POST"):
    """Llama a `app` como lo haría el servidor; devuelve (estado, cuerpo JSON, trozos que se llegaron a leer)."""
    scope = {"type": "http", "method": method, "path": path, "headers": headers, "query_string": b""}
    pending = list(chunks)
    read = 0
    sent: list[dict] = []

    async def receive():
        nonlocal read
        if not pending:
            return {"type": "http.disconnect"}
        read += 1
        body = pending.pop(0)
        return {"type": "http.request", "body": body, "more_body": bool(pending)}

    async def send(msg):
        sent.append(msg)

    asyncio.run(app(scope, receive, send))
    status = sent[0]["status"]
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, json.loads(body) if body else None, read


async def _echo(scope, receive, send):
    """La ruta: lee todo el cuerpo y dice cuánto ocupaba."""
    size = 0
    while True:
        msg = await receive()
        size += len(msg.get("body", b""))
        if not msg.get("more_body"):
            break
    out = json.dumps({"size": size}).encode()
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]})
    await send({"type": "http.response.body", "body": out})


def test_content_length_over_the_limit_is_rejected_without_reading():
    app = BodyLimit(_echo, default=100 * KB)
    status, body, read = _run(app, [(b"content-length", str(100 * KB + 1).encode())], [b"x" * (100 * KB + 1)])
    assert status == 413 and read == 0
    assert body == {"error": {"code": "FILE_TOO_LARGE", "message": "Los datos enviados ocupan 101 KB y el máximo es 100 KB."}}
    status, body, _ = _run(app, [(b"content-length", str(100 * KB).encode())], [b"x" * (100 * KB)])
    assert status == 200 and body == {"size": 100 * KB}


def test_chunked_body_is_cut_once_it_passes_the_limit():
    app = BodyLimit(_echo, default=100 * KB)
    # 40 trozos de 30 KB (1,2 MB): se deja de leer en el cuarto, al pasar de 100 KB.
    status, body, read = _run(app, [(b"transfer-encoding", b"chunked"), (b"accept-language", b"en-GB")], [b"x" * 30 * KB] * 40)
    assert status == 413 and read == 4
    assert body["error"]["code"] == "FILE_TOO_LARGE" and body["error"]["message"] == "The data sent takes up 120 KB and the maximum is 100 KB."
    # Por debajo del máximo, la ruta recibe el cuerpo entero, en los mismos trozos.
    status, body, read = _run(app, [(b"transfer-encoding", b"chunked")], [b"x" * 30 * KB] * 3)
    assert status == 200 and body == {"size": 90 * KB} and read == 3


def test_routes_with_their_own_limit():
    app = BodyLimit(_echo, default=100 * KB, limits={("POST", "/v1/jobs"): 300 * KB})
    big = [(b"content-length", str(200 * KB).encode())]
    assert _run(app, big, [b"x" * 200 * KB], path="/v1/jobs")[0] == 200
    assert _run(app, big, [b"x" * 200 * KB], path="/v1/jobs", method="PUT")[0] == 413
    assert _run(app, big, [b"x" * 200 * KB], path="/v1/session/anon")[0] == 413


# --- Con la API entera ---------------------------------------------------------------------------------------------


@pytest.mark.integration
def test_api_rejects_big_bodies_with_cors_and_common_error(api):
    from core.settings import get_settings

    settings = get_settings()
    limit = settings.API_MAX_BODY_BYTES
    origin = settings.PUBLIC_WEB_URL.rstrip("/")
    payload = json.dumps({"turnstile_token": "x" * limit})
    resp = api.post("/v1/session/anon", content=payload, headers={"content-type": "application/json", "Origin": origin})
    assert resp.status_code == 413
    assert resp.json()["error"]["code"] == "FILE_TOO_LARGE" and "el máximo es 1024 KB" in resp.json()["error"]["message"]
    # Lo lee la web: sin CORS, el navegador lo vería como «sin conexión».
    assert resp.headers["access-control-allow-origin"] == origin

    # Por trozos, sin Content-Length.
    def pieces():
        for _ in range(limit // (64 * KB) + 2):
            yield b"x" * 64 * KB

    resp = api.post("/v1/session/anon", content=pieces(), headers={"content-type": "application/json"})
    assert resp.status_code == 413 and resp.json()["error"]["code"] == "FILE_TOO_LARGE"


@pytest.mark.integration
def test_legitimate_large_bodies_still_pass(api, user_token):
    """Las opciones de un trabajo llegan hasta MAX_OPTIONS_BYTES y una firma dibujada hasta MAX_IMAGE_BYTES (en base64)."""
    from app.routers import jobs, signreq

    from helpers import auth

    token = user_token()
    options = {"texto": "x" * (jobs.MAX_OPTIONS_BYTES - 100)}
    resp = api.post("/v1/jobs", json={"tool": "no-existe", "upload_ids": ["a" * 36] * 200, "options": options},
                    headers=auth(token))
    assert resp.status_code != 413, resp.text
    image = "data:image/png;base64," + "A" * (signreq.MAX_IMAGE_BYTES * 4 // 3)
    resp = api.post("/v1/sign/no-existe", json={"code": "123456", "image": image, "consent": True})
    assert resp.status_code != 413, resp.text
