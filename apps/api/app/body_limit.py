"""Tamaño máximo del cuerpo de las peticiones de la API (D-341, c).

Las subidas van por tusd, aparte; aquí solo llegan JSON pequeños (opciones de un trabajo, una firma dibujada, un
mensaje al chat, los avisos de PayPal). Sin tope, un cuerpo de cientos de MB se leía entero en memoria antes de que
Pydantic dijera nada. Con `Content-Length` se rechaza sin leerlo; un cuerpo por trozos (`Transfer-Encoding: chunked`,
sin `Content-Length`) se lee hasta el máximo y se corta al pasarlo. Responde 413 con el cuerpo de error común (D-336).
"""
from __future__ import annotations

import json
from collections.abc import Mapping

from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.deps import locale_of
from core.errors import ErrorCode, message

# Detalle del 413 («body_size:2048>1024», en KB): el texto dice cuánto admite la API.
BODY_DETAIL = "body_size"


def _kb(size: int) -> int:
    return -(-size // 1024)


class BodyLimit:
    """Middleware ASGI: `default` bytes por petición, o el de `limits[(método, ruta)]` si la ruta lo necesita mayor."""

    def __init__(self, app: ASGIApp, default: int, limits: Mapping[tuple[str, str], int] | None = None):
        self.app = app
        self.default = default
        self.limits = dict(limits or {})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = self.limits.get((scope["method"], scope["path"]), self.default)
        headers = {k.lower(): v for k, v in scope["headers"]}
        length = headers.get(b"content-length")
        if length is not None:
            # El servidor (h11) ya rechaza un Content-Length mal formado y no deja leer más de lo anunciado.
            if length.strip().isdigit() and int(length) > limit:
                await self._too_large(scope, send, int(length), limit)
                return
            await self.app(scope, receive, send)
            return
        if b"transfer-encoding" not in headers:
            # Sin Content-Length ni trozos no hay cuerpo (GET, DELETE…).
            await self.app(scope, receive, send)
            return
        # Por trozos: se lee aquí hasta el máximo (lo mismo que leería la ruta) y luego se le pasa tal cual.
        chunks: list[Message] = []
        size = 0
        while True:
            msg = await receive()
            if msg["type"] != "http.request":
                chunks.append(msg)  # el cliente se ha ido: que la ruta lo vea
                break
            size += len(msg.get("body", b""))
            if size > limit:
                await self._too_large(scope, send, size, limit)
                return
            chunks.append(msg)
            if not msg.get("more_body", False):
                break

        async def replay() -> Message:
            return chunks.pop(0) if chunks else await receive()

        await self.app(scope, replay, send)

    @staticmethod
    async def _too_large(scope: Scope, send: Send, size: int, limit: int) -> None:
        text = message(ErrorCode.FILE_TOO_LARGE, locale_of(Request(scope)), f"{BODY_DETAIL}:{_kb(size)}>{limit // 1024}")
        body = json.dumps({"error": {"code": ErrorCode.FILE_TOO_LARGE.value, "message": text}}, ensure_ascii=False).encode()
        await send({"type": "http.response.start", "status": 413, "headers": [
            (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
            (b"x-content-type-options", b"nosniff"), (b"cache-control", b"no-store"),
            # No se ha leído el cuerpo: la conexión no puede servir otra petición.
            (b"connection", b"close"),
        ]})
        await send({"type": "http.response.body", "body": body})
