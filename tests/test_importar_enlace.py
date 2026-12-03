"""Añadir un archivo desde un enlace (D-298): reglas de la descarga y punto de la API."""
from __future__ import annotations

import asyncio

import httpx
import pytest

from core import remote
from helpers import auth


class _Body(httpx.AsyncByteStream):
    def __init__(self, chunks: list[bytes]):
        self._chunks = chunks

    async def __aiter__(self):
        for chunk in self._chunks:
            yield chunk


def _response(status: int = 200, headers: dict | None = None, chunks: list[bytes] | None = None) -> httpx.Response:
    return httpx.Response(status, headers=headers or {}, stream=_Body(chunks or []))


@pytest.fixture()
def remote_server():
    """Sustituye la red: `routes` dice qué responde cada dirección y `seen` guarda las peticiones que llegan."""
    routes: dict = {}
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        found = routes.get(str(request.url), _response(404))
        # Una respuesta solo se lee una vez: la que se pide varias veces va como función.
        return found() if callable(found) else found

    remote.TRANSPORT["fn"] = httpx.MockTransport(handler)
    yield routes, seen
    remote.TRANSPORT["fn"] = None


def _download(url: str, max_bytes: int = 1000) -> tuple[remote.RemoteFile, bytes]:
    async def run():
        opened = await remote.open_remote(url, max_bytes=max_bytes, proxy=None)
        return opened, b"".join([chunk async for chunk in opened.chunks()])

    return asyncio.run(run())


@pytest.mark.parametrize(("shared", "direct"), [
    ("https://www.dropbox.com/scl/fi/abc123/informe.pdf?rlkey=k1&dl=0", "https://www.dropbox.com/scl/fi/abc123/informe.pdf?rlkey=k1&dl=1"),
    ("https://www.dropbox.com/s/abc123/informe.pdf", "https://www.dropbox.com/s/abc123/informe.pdf?dl=1"),
    ("https://drive.google.com/file/d/1AbCdEfGhIjKlMnOp/view?usp=sharing", "https://drive.google.com/uc?export=download&id=1AbCdEfGhIjKlMnOp"),
    ("https://drive.google.com/open?id=1AbCdEfGhIjKlMnOp", "https://drive.google.com/uc?export=download&id=1AbCdEfGhIjKlMnOp"),
    ("https://docs.google.com/document/d/1AbCdEfGhIjKlMnOp/edit#heading=h.1", "https://docs.google.com/document/d/1AbCdEfGhIjKlMnOp/export?format=docx"),
    ("https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOp/edit?gid=0", "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOp/export?format=xlsx"),
    ("https://docs.google.com/presentation/d/1AbCdEfGhIjKlMnOp/edit", "https://docs.google.com/presentation/d/1AbCdEfGhIjKlMnOp/export?format=pptx"),
    ("https://1drv.ms/b/c/0123456789abcdef/EaBcDeF?e=XyZ", "https://1drv.ms/b/c/0123456789abcdef/EaBcDeF?e=XyZ&download=1"),
    ("https://contoso-my.sharepoint.com/:b:/g/personal/ana/EaBcDeF?e=XyZ", "https://contoso-my.sharepoint.com/:b:/g/personal/ana/EaBcDeF?e=XyZ&download=1"),
    ("https://ejemplo.org/descargas/informe.pdf?v=2", "https://ejemplo.org/descargas/informe.pdf?v=2"),
    # Una carpeta de Drive no es un archivo: se deja como está y la herramienta dirá que no es su formato.
    ("https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOp", "https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOp"),
])
def test_direct_link(shared, direct):
    assert remote.direct_link(shared) == direct


@pytest.mark.parametrize(("url", "disposition", "content_type", "name"), [
    ("https://ejemplo.org/a/informe%20final.pdf", None, "application/pdf", "informe final.pdf"),
    ("https://ejemplo.org/descarga?id=7", "attachment; filename*=UTF-8''A%C3%B1o%202026.docx", None, "Año 2026.docx"),
    ("https://ejemplo.org/descarga?id=7", 'attachment; filename="A\u00c3\u00b1o.xlsx"', None, "Año.xlsx"),
    ("https://ejemplo.org/descarga", None, "application/pdf; charset=binary", "descarga.pdf"),
    ("https://ejemplo.org/", None, "image/jpeg", "archivo.jpg"),
    ("https://ejemplo.org/x", 'attachment; filename="../../etc/pas:swd.txt"', None, "pas_swd.txt"),
    ("https://ejemplo.org/x", 'attachment; filename="C:\\Users\\ana\\nota.txt"', None, "nota.txt"),
    ("https://ejemplo.org/uc", None, "text/html; charset=utf-8", "uc.html"),
])
def test_file_name(url, disposition, content_type, name):
    assert remote.file_name(url, disposition, content_type) == name


def test_download_passes_the_bytes_and_nothing_from_the_caller(remote_server):
    routes, seen = remote_server
    routes["https://ejemplo.org/informe.pdf"] = _response(headers={"Content-Type": "application/pdf", "Content-Length": "9"}, chunks=[b"%PDF", b"-1.7\n"])
    opened, data = _download("https://ejemplo.org/informe.pdf")
    assert (opened.name, opened.size, data) == ("informe.pdf", 9, b"%PDF-1.7\n")
    sent = seen[0].headers
    assert sent["accept-encoding"] == "identity" and "conversor-importar" in sent["user-agent"]
    assert "cookie" not in sent and "authorization" not in sent and "referer" not in sent


def test_share_link_is_followed_to_the_file(remote_server):
    routes, seen = remote_server
    routes["https://www.dropbox.com/s/abc/foto.png?dl=1"] = _response(302, {"Location": "https://dl.ejemplo-contenido.com/foto.png"})
    routes["https://dl.ejemplo-contenido.com/foto.png"] = _response(headers={"Content-Type": "image/png"}, chunks=[b"\x89PNG"])
    opened, data = _download("https://www.dropbox.com/s/abc/foto.png?dl=0")
    assert (opened.name, opened.size, data) == ("foto.png", None, b"\x89PNG")
    assert [str(r.url) for r in seen] == ["https://www.dropbox.com/s/abc/foto.png?dl=1", "https://dl.ejemplo-contenido.com/foto.png"]


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/secreto", "http://169.254.169.254/latest/meta-data", "https://[::1]/x", "http://10.0.0.5/x",
    "http://postgres/x", "https://api.internal/x", "ftp://ejemplo.org/a.pdf", "file:///etc/passwd", "https://usuario:clave@ejemplo.org/a.pdf",
    "https://ejemplo.org:8443/a.pdf", "",
])
def test_private_and_odd_addresses_never_leave(remote_server, url):
    _, seen = remote_server
    with pytest.raises(remote.RemoteError) as err:
        _download(url)
    assert err.value.reason == "unreachable" and seen == []


def test_redirect_to_a_private_address_is_refused(remote_server):
    routes, seen = remote_server
    routes["https://ejemplo.org/a.pdf"] = _response(302, {"Location": "http://169.254.169.254/latest/meta-data"})
    with pytest.raises(remote.RemoteError) as err:
        _download("https://ejemplo.org/a.pdf")
    assert err.value.reason == "unreachable" and len(seen) == 1


def test_redirect_loop_and_errors(remote_server):
    routes, seen = remote_server
    routes["https://ejemplo.org/bucle"] = _response(302, {"Location": "/bucle"})
    with pytest.raises(remote.RemoteError) as err:
        _download("https://ejemplo.org/bucle")
    assert err.value.reason == "unreachable" and len(seen) == remote.MAX_REDIRECTS + 1
    with pytest.raises(remote.RemoteError) as err:
        _download("https://ejemplo.org/no-existe")
    assert err.value.reason == "unreachable"


def test_size_limit_declared_and_undeclared(remote_server):
    routes, _ = remote_server
    routes["https://ejemplo.org/grande.zip"] = _response(headers={"Content-Length": "5000"}, chunks=[b"x"])
    with pytest.raises(remote.RemoteError) as err:
        _download("https://ejemplo.org/grande.zip", max_bytes=1000)
    assert err.value.reason == "too_large"
    # Sin tamaño anunciado se corta al pasar del máximo: quien lo pide ve una descarga rota, no un archivo a medias.
    routes["https://ejemplo.org/sin-fin.bin"] = _response(chunks=[b"x" * 600, b"x" * 600])
    with pytest.raises(remote.RemoteError) as err:
        _download("https://ejemplo.org/sin-fin.bin", max_bytes=1000)
    assert err.value.reason == "too_large"


@pytest.mark.integration
def test_api_import_url(api, anon_token, remote_server, monkeypatch):
    from core.settings import get_settings

    routes, _ = remote_server
    routes["https://ejemplo.org/A%C3%B1o.pdf"] = lambda: _response(headers={"Content-Type": "application/pdf", "Content-Length": "9"}, chunks=[b"%PDF-1.7\n"])
    routes["https://ejemplo.org/enorme.pdf"] = _response(headers={"Content-Length": str(10**12)}, chunks=[b"x"])
    assert api.post("/v1/import/url", json={"url": "https://ejemplo.org/A%C3%B1o.pdf"}).status_code == 401
    token = anon_token()
    ok = api.post("/v1/import/url", json={"url": "https://ejemplo.org/A%C3%B1o.pdf"}, headers={**auth(token), "Origin": get_settings().PUBLIC_WEB_URL.rstrip("/")})
    assert ok.status_code == 200, ok.text
    assert ok.content == b"%PDF-1.7\n"
    # Una descarga de bytes sin tipo: nunca una página servida desde la API.
    assert ok.headers["content-type"] == "application/octet-stream"
    assert ok.headers["content-disposition"] == "attachment; filename*=UTF-8''A%C3%B1o.pdf"
    assert ok.headers["x-file-name"] == "A%C3%B1o.pdf"
    assert ok.headers["x-content-type-options"] == "nosniff" and ok.headers["cache-control"] == "no-store"
    assert "X-File-Name" in ok.headers["access-control-expose-headers"]
    big = api.post("/v1/import/url", json={"url": "https://ejemplo.org/enorme.pdf"}, headers=auth(token))
    assert (big.status_code, big.json()["error"]["code"]) == (413, "FILE_TOO_LARGE")
    private = api.post("/v1/import/url", json={"url": "http://169.254.169.254/latest"}, headers=auth(token))
    assert (private.status_code, private.json()["error"]["code"]) == (422, "URL_UNREACHABLE")
    missing = api.post("/v1/import/url", json={"url": "https://ejemplo.org/no-existe.pdf"}, headers=auth(token))
    assert (missing.status_code, missing.json()["error"]["code"]) == (422, "URL_UNREACHABLE")
    # Tantas por hora y sesión: no es una pasarela para descargar lo que sea.
    other = anon_token()
    monkeypatch.setattr(get_settings(), "IMPORT_URL_PER_HOUR", 2)
    codes = [api.post("/v1/import/url", json={"url": "https://ejemplo.org/A%C3%B1o.pdf"}, headers=auth(other)).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    monkeypatch.setattr(get_settings(), "IMPORT_URL_ENABLED", False)
    assert api.post("/v1/import/url", json={"url": "https://ejemplo.org/A%C3%B1o.pdf"}, headers=auth(token)).status_code == 404
