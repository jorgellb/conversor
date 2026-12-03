"""Archivo que se añade desde un enlace (D-298): la API lo descarga y se lo pasa al navegador sin guardarlo.

Reglas (12.2): solo http y https, puertos 80 y 443, sin credenciales y con un servidor público (`check_web_url`, también
en cada redirección); la conexión sale siempre por `egressweb`, que vuelve a negar las IP privadas al conectar. No se
reenvía nada de quien lo pide (ni cookies ni cabeceras) y del servidor remoto solo se usan el tamaño, el tipo y el nombre.
"""
from __future__ import annotations

import mimetypes
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, quote, unquote, urlencode, urljoin, urlsplit, urlunsplit

import httpx

from core.options import check_web_url

MAX_REDIRECTS = 5
CHUNK = 64 * 1024
USER_AGENT = "Mozilla/5.0 (compatible; conversor-importar/1.0)"
_REDIRECTS = {301, 302, 303, 307, 308}

# Sustituible en las pruebas: `httpx.MockTransport` en vez de la red.
TRANSPORT: dict[str, httpx.AsyncBaseTransport | None] = {"fn": None}


class RemoteError(Exception):
    """El enlace no se puede descargar. `reason`: unreachable (no responde, no es público, no es un archivo) o too_large."""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(detail or reason)
        self.reason = reason


_DRIVE_FILE = re.compile(r"^/file/d/([\w-]{10,})")
_DOCS = re.compile(r"^/(document|spreadsheets|presentation)/d/([\w-]{10,})")
_DOCS_FORMAT = {"document": "docx", "spreadsheets": "xlsx", "presentation": "pptx"}


def direct_link(url: str) -> str:
    """El enlace de compartir de Dropbox, Google Drive y OneDrive lleva a una página; este es el que lleva al archivo.

    Solo sirve con archivos compartidos «para cualquiera con el enlace»: aquí no hay sesión de nadie.
    """
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    query = parse_qs(parts.query, keep_blank_values=True)

    def with_query(**changes: str) -> str:
        merged = {**{k: v[-1] for k, v in query.items()}, **changes}
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(merged), ""))

    if host in ("dropbox.com", "www.dropbox.com"):
        return with_query(dl="1")
    if host == "drive.google.com":
        match = _DRIVE_FILE.match(parts.path)
        file_id = match.group(1) if match else (query.get("id") or [""])[-1] if parts.path in ("/open", "/uc") else ""
        if file_id:
            return f"https://drive.google.com/uc?export=download&id={quote(file_id, safe='')}"
    if host == "docs.google.com":
        match = _DOCS.match(parts.path)
        if match:
            kind, doc_id = match.groups()
            return f"https://docs.google.com/{kind}/d/{doc_id}/export?format={_DOCS_FORMAT[kind]}"
    if host in ("1drv.ms", "onedrive.live.com") or host.endswith(".sharepoint.com"):
        return with_query(download="1")
    return url


_UNSAFE = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]+')
_DISPOSITION_STAR = re.compile(r"filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)")
_DISPOSITION = re.compile(r'filename\s*=\s*"?([^";]+)"?')
# Lo que `mimetypes` no sabe o resuelve con una extensión rara.
_EXTENSIONS = {
    "application/pdf": ".pdf", "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif",
    "image/heic": ".heic", "image/avif": ".avif", "image/tiff": ".tiff", "image/svg+xml": ".svg", "text/plain": ".txt",
    "text/csv": ".csv", "text/html": ".html", "application/json": ".json", "application/zip": ".zip",
    "audio/mpeg": ".mp3", "video/mp4": ".mp4", "application/epub+zip": ".epub",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
}


def _clean(name: str) -> str:
    # Solo el nombre: lo que venga con carpetas («../../etc/x») se queda en su última parte.
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = _UNSAFE.sub("_", name).strip(" .")
    return name[-150:] if len(name) > 150 else name


def file_name(url: str, content_disposition: str | None, content_type: str | None) -> str:
    """Nombre con extensión para el archivo: el que dice el servidor, el del enlace o, si no hay, uno por su tipo."""
    name = ""
    if content_disposition:
        star = _DISPOSITION_STAR.search(content_disposition)
        plain = _DISPOSITION.search(content_disposition)
        if star:
            name = unquote(star.group(1))
        elif plain:
            name = plain.group(1)
            try:  # RFC 6266: sin `filename*`, muchos servidores mandan UTF-8 en bruto, que llega como Latin-1.
                name = name.encode("latin-1").decode("utf-8")
            except (UnicodeEncodeError, UnicodeDecodeError):
                pass
    if not name:
        name = unquote(urlsplit(url).path.rsplit("/", 1)[-1])
    name = _clean(name)
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    if "." not in name[1:]:
        ext = _EXTENSIONS.get(mime) or mimetypes.guess_extension(mime) or ""
        name = (name or "archivo") + ext
    return name or "archivo"


@dataclass
class RemoteFile:
    name: str
    size: int | None
    _client: httpx.AsyncClient
    _response: httpx.Response
    _max_bytes: int

    async def chunks(self):
        """Los bytes del archivo. Si pasa del máximo sin haberlo avisado en la cabecera, se corta la descarga."""
        sent = 0
        try:
            async for chunk in self._response.aiter_bytes(CHUNK):
                sent += len(chunk)
                if sent > self._max_bytes:
                    raise RemoteError("too_large")
                yield chunk
        except httpx.HTTPError as exc:
            raise RemoteError("unreachable", type(exc).__name__) from exc
        finally:
            await self.close()

    async def close(self) -> None:
        await self._response.aclose()
        await self._client.aclose()


async def open_remote(url: str, *, max_bytes: int, proxy: str | None, connect_timeout: float = 10.0, read_timeout: float = 30.0) -> RemoteFile:
    """Abre la descarga y deja el cuerpo sin leer. Lanza `RemoteError` si la dirección no vale, no responde o es demasiado grande."""
    try:
        current = direct_link(check_web_url(url))
    except ValueError as exc:
        raise RemoteError("unreachable", str(exc)) from exc
    timeout = httpx.Timeout(connect=connect_timeout, read=read_timeout, write=10.0, pool=10.0)
    # Sin compresión: el tamaño que anuncia el servidor es el del archivo y los bytes que pasan son los suyos.
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*", "Accept-Encoding": "identity"}
    transport = TRANSPORT["fn"]
    client = httpx.AsyncClient(transport=transport, timeout=timeout, headers=headers, follow_redirects=False, trust_env=False) if transport else \
        httpx.AsyncClient(proxy=proxy or None, timeout=timeout, headers=headers, follow_redirects=False, trust_env=False)
    try:
        for _ in range(MAX_REDIRECTS + 1):
            response = await client.send(client.build_request("GET", current), stream=True)
            if response.status_code not in _REDIRECTS:
                break
            location = response.headers.get("location", "")
            await response.aclose()
            # Cada salto vuelve a pasar la regla: un servidor público puede redirigir a una dirección interna.
            current = check_web_url(urljoin(current, location))
        else:
            raise RemoteError("unreachable", "demasiadas redirecciones")
        if response.status_code != 200:
            await response.aclose()
            raise RemoteError("unreachable", f"HTTP {response.status_code}")
        declared = response.headers.get("content-length", "")
        size = int(declared) if declared.isdigit() and "content-encoding" not in response.headers else None
        if size is not None and size > max_bytes:
            await response.aclose()
            raise RemoteError("too_large")
        name = file_name(current, response.headers.get("content-disposition"), response.headers.get("content-type"))
        return RemoteFile(name=name, size=size, _client=client, _response=response, _max_bytes=max_bytes)
    except RemoteError:
        await client.aclose()
        raise
    except (httpx.HTTPError, ValueError) as exc:
        await client.aclose()
        raise RemoteError("unreachable", type(exc).__name__) from exc
