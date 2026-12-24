"""Páginas guardadas desde el navegador en un solo archivo (html-a-pdf, D-415): MHTML de Chrome, Edge e Internet Explorer y
`.webarchive` de Safari. Dan la página y sus recursos en un solo nivel, que es lo que recibe Gotenberg.

Dentro, la página sigue citando sus fotos y sus estilos por su dirección de internet: se cambia cada una por la que vino.
"""
from __future__ import annotations

import email
import html
import mimetypes
import plistlib
import re
from dataclasses import dataclass, field
from email import policy
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlsplit
from xml.parsers.expat import ExpatError

from core.errors import ErrorCode, ToolError
from tools.office import markdown_html
from tools.office.chromium_a_pdf import (
    _ATTR_RE,
    _CANDIDATE_RE,
    _CSS_URL_RE,
    _IMPORT_RE,
    _SCHEME_RE,
    _SRCSET_RE,
    _only_local_srcset,
    decode_markup,
    svg_inside_css,
)

MAX_PARTS = 5000
PAGES = ("text/html", "application/xhtml+xml")
# Gotenberg abre los recursos como archivos: el tipo lo da la extensión, y una hoja de estilos sin «.css» no se aplica.
EXTENSIONS = {"text/css": ".css", "image/svg+xml": ".svg", "image/webp": ".webp", "image/avif": ".avif", "image/jxl": ".jxl",
              "image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif", "image/x-icon": ".ico", "font/woff2": ".woff2",
              "font/woff": ".woff", "font/ttf": ".ttf", "font/otf": ".otf", "text/html": ".html", "application/xhtml+xml": ".html"}
_PICTURE = re.compile(r"<picture\b.*?</picture\s*>", re.I | re.S)
FRAMES = ("iframe", "frame", "object", "embed")
# Lo que dejan escrito en la primera parte de la página Chrome, Edge, Internet Explorer y la extensión SingleFile.
_SAVED = re.compile(r"<!--\s*(?:saved from url=|page saved with singlefile)", re.I)


@dataclass
class Part:
    kind: str
    url: str
    data: bytes
    cid: str = ""
    charset: str = ""
    name: str = field(default="")


def saved_from_web(page: str) -> bool:
    return bool(_SAVED.search(page[:8192]))


def _mhtml_parts(data: bytes) -> list[Part]:
    message = email.message_from_bytes(data, policy=policy.compat32)
    parts = []
    for part in message.walk():
        if part.is_multipart():
            continue
        location = re.sub(r"\s+", "", str(part.get("Content-Location") or ""))
        parts.append(Part(part.get_content_type(), location, part.get_payload(decode=True) or b"",
                          str(part.get("Content-ID") or "").strip().strip("<>"), str(part.get_param("charset") or "")))
        if len(parts) > MAX_PARTS:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "Demasiados recursos en la página guardada")
    # La página es la que dice `start`; si no, la primera.
    start = str(message.get_param("start") or "").strip("<>")
    return sorted(parts, key=lambda p: not (start and p.cid == start))


def _guessed(url: str, data: bytes) -> str:
    for start, kind in ((b"\x89PNG", "image/png"), (b"GIF8", "image/gif"), (b"\xff\xd8\xff", "image/jpeg"), (b"<svg", "image/svg+xml")):
        if data.startswith(start):
            return kind
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    return mimetypes.guess_type(urlsplit(url).path)[0] or "application/octet-stream"


def _webarchive_parts(data: bytes) -> list[Part]:
    try:
        archive = plistlib.loads(data)
    except (plistlib.InvalidFileException, ExpatError, ValueError, OverflowError, RecursionError, IndexError, TypeError) as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "webarchive dañado") from exc
    parts: list[Part] = []
    pending = [archive]
    while pending:
        node = pending.pop(0)
        if not isinstance(node, dict):
            continue
        for res in [node.get("WebMainResource"), *(node.get("WebSubresources") or [])]:
            if isinstance(res, dict) and isinstance(res.get("WebResourceData"), bytes):
                kind = str(res.get("WebResourceMIMEType") or "").lower()  # Safari no siempre lo pone
                url = str(res.get("WebResourceURL") or "")
                if not kind:
                    kind = "text/html" if res is node.get("WebMainResource") else _guessed(url, res["WebResourceData"])
                parts.append(Part(kind, url, res["WebResourceData"], charset=str(res.get("WebResourceTextEncodingName") or "")))
        pending += node.get("WebSubframeArchives") or []
        if len(parts) + len(pending) > MAX_PARTS:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "Demasiados recursos en la página guardada")
    return parts


def _text(part: Part) -> str:
    if part.charset:
        try:
            return part.data.decode(part.charset)
        except (LookupError, UnicodeDecodeError):
            pass
    return decode_markup(part.data)


def _one_photo(picture: str, came: set[str]) -> str:
    """De cada <picture> el navegador guarda solo la foto que enseñaba, y en el papel, más estrecho, Chromium elegiría otra."""
    img = next((m for m in markdown_html.IMG.finditer(picture)), None)
    local = [url for m in _SRCSET_RE.finditer(picture) for url, _ in _CANDIDATE_RE.findall(m.group("list")) if url in came]
    if img is None or not local:
        return picture
    tag = _SRCSET_RE.sub("", img.group(0))
    src = markdown_html.SRC.search(tag)
    if src and next((g for g in src.groups() if g is not None), "") in came:
        return tag
    tag = markdown_html.SRC.sub("", tag, count=1) if src else tag
    return re.sub(r"^<img\b", lambda _: f'<img src="{local[0]}"', tag, count=1, flags=re.I)


def _relink(text: str, part: Part, names: dict[str, Part]) -> str:
    """Las direcciones de lo que ha venido, por su nombre; los enlaces de texto, enteros, para que funcionen en el PDF."""

    def found(url: str) -> Part | None:
        url = html.unescape(url).strip().strip("\"'").strip()
        if not url or url.lower().startswith(("data:", "javascript:", "#")):
            return None
        return names.get(url if url.lower().startswith("cid:") else urldefrag(urljoin(part.url, url))[0])

    def fragment(url: str) -> str:
        return f"#{frag}" if (frag := urldefrag(html.unescape(url))[1]) else ""

    def attribute(m: re.Match) -> str:
        url = m.group("url").strip()
        tag = re.match(r"<([a-z:]+)", text[max(text.rfind("<", 0, m.start()), 0):][:20], re.I)
        tag_name = tag.group(1).lower() if tag else ""
        new = ""
        if tag_name in ("a", "area"):
            if url and not url.startswith("#") and not _SCHEME_RE.match(url):
                new = html.escape(urljoin(part.url, html.unescape(url)))
            target, frag = urldefrag(urljoin(part.url, html.unescape(url)))
            if frag and target == urldefrag(part.url)[0]:
                new = f"#{html.escape(frag)}"
        else:
            other = found(url)
            if other and (other.kind not in PAGES or tag_name in FRAMES):
                new = other.name + fragment(url)
        return f"{m.group('pre')}{m.group('q')}{new}{m.group('q')}" if new else m.group(0)

    def style(m: re.Match) -> str:
        other = found(m.group("url"))
        return f"{m.group('pre')}{m.group('q')}{other.name}{fragment(m.group('url'))}{m.group('q')}{m.groupdict().get('post') or ''}" if other else m.group(0)

    if part.kind != "text/css":
        text = _only_local_srcset(_ATTR_RE.sub(attribute, text), lambda url: other.name if (other := found(url)) else None)
        came = {p.name for p in names.values()}
        text = _PICTURE.sub(lambda m: _one_photo(m.group(0), came), text)
    return _IMPORT_RE.sub(style, _CSS_URL_RE.sub(style, text))


def saved_page(path: Path, ext: str) -> list[tuple[str, bytes, str]]:
    """La página (`index.html`) y todo lo que trae."""
    data = path.read_bytes()
    parts = _webarchive_parts(data) if ext == "webarchive" else _mhtml_parts(data)
    main = next((p for p in parts if p.kind in PAGES and p.data.strip()), None)
    if main is None:
        raise ToolError(ErrorCode.CORRUPT_FILE, "La página guardada no trae ningún HTML")
    names: dict[str, Part] = {}
    for n, part in enumerate(parts):
        ending = EXTENSIONS.get(part.kind) or mimetypes.guess_extension(part.kind) or ".bin"
        part.name = "index.html" if part is main else f"r{n}{ending}"
        if part.cid:
            names.setdefault(f"cid:{part.cid}", part)
        if part.url:
            names.setdefault(urldefrag(part.url)[0], part)
    files = []
    for part in parts:
        data = part.data
        if part.kind in (*PAGES, "text/css", "image/svg+xml"):
            text = _text(part)
            linked = _relink(text, part, names)
            if part.kind != "image/svg+xml":  # la marca manda sobre lo que declare la página
                data = b"\xef\xbb\xbf" + linked.encode("utf-8", errors="replace")
            elif linked != text:
                data = linked.encode("utf-8", errors="replace")
        files.append((part.name, data, "text/html" if part.kind in PAGES else part.kind))
    files.sort(key=lambda f: f[0] != "index.html")
    return svg_inside_css(files)
