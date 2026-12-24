"""html-a-pdf, markdown-a-pdf y txt-a-pdf (7.3 y A.8) con el Chromium de `gotenberg`, que no tiene salida de red.

Los recursos remotos no se cargan: solo los que vienen dentro del ZIP (HTML) o incrustados en el documento.
"""
from __future__ import annotations

import base64
import codecs
import html
import mimetypes
import posixpath
import re
import unicodedata
import zipfile
from pathlib import Path
from urllib.parse import unquote

import charset_normalizer

from core.errors import ErrorCode, ToolError
from core.filetype import normalize_ext
from core.zipguard import check_zip, member_name
from tools.base import ToolContext, derived_name
from tools.office import gotenberg, markdown_html
from tools.office.office_a_pdf import select_pages
from tools.pdf.common import with_batch_zip

# Texto que se maqueta como mucho (TXT y Markdown); más allá, Chromium tarda demasiado y el PDF no sería manejable.
MAX_TEXT_BYTES = 10 * 1024 * 1024
TEXT_ASSETS = (".html", ".htm", ".css", ".svg")
SANS, MONO = markdown_html.SANS, markdown_html.MONO
WESTERN = ("cp1252", "iso8859_15", "latin_1")
_DOS_BOX = re.compile(rb"\xc4{4}|\xcd{4}")  # «────» y «════» de los listados de MS-DOS, que en Windows serían «ÄÄÄÄ»
# Los trazos de marcos y tablas de MS-DOS que no tocan una letra: no dicen nada del idioma y confunden a quien lo adivina.
_FRAMES = re.compile(rb"(?<![A-Za-z])[\xb0-\xb4\xb9-\xbc\xbf-\xc5\xc8-\xce\xd9-\xdf]+|[\xb0-\xb4\xb9-\xbc\xbf-\xc5\xc8-\xce\xd9-\xdf]+(?![A-Za-z])")


NOTES = {
    "es": {"single": "{n} imagen(es) no se han incluido: sube un ZIP con el documento y sus imágenes para que entren.",
           "zip": "{n} imagen(es) no se han incluido: solo se cargan las que van dentro del ZIP junto al documento, nunca de la web.",
           "html": "{n} imagen(es) no vienen en el archivo y no salen: guarda la página en el navegador en un solo archivo (.mhtml), o sube un ZIP con el .html y su carpeta.",
           "html_zip": "{n} imagen(es) no están en el ZIP y no salen: las de internet no se cargan.",
           "html_single": "{n} imagen(es) no se guardaron con la página y no salen: baja hasta el final antes de guardarla, para que carguen todas."},
    "en": {"single": "{n} image(s) were not included: upload a ZIP with the document and its images to include them.",
           "zip": "{n} image(s) were not included: only images inside the ZIP next to the document are loaded, never from the web.",
           "html": "{n} image(s) are not in the file and do not show: save the page in your browser as a single file (.mhtml), or upload a ZIP with the .html and its folder.",
           "html_zip": "{n} image(s) are not in the ZIP and do not show: those on the internet are not loaded.",
           "html_single": "{n} image(s) were not saved with the page and do not show: scroll to the end before saving it, so that they all load."},
}


def decode_text(data: bytes) -> str:
    """Texto con la codificación detectada (A.8): BOM, UTF-8 estricto y, si no, charset-normalizer."""
    for bom, codec in ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16")):
        if data.startswith(bom):
            return data.decode(codec, errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    text = data.decode("utf-8", errors="replace")
    broken = text.count("\ufffd")
    if sum(1 for c in text if c > "\x7f") > 20 * broken:
        return text  # UTF-8 con algún byte roto o cortado por el final: no se estropea todo lo demás
    bare = _FRAMES.sub(b" ", data[:200_000])
    if bare.isascii() and _DOS_BOX.search(data):
        return data.decode("cp850", errors="replace")
    from tools import textenc

    other = textenc.detect(data)
    if other is not None:
        return data.decode(other, errors="replace")
    if _DOS_BOX.search(data):
        return data.decode("cp850", errors="replace")
    from tools.utils import datos

    codec = datos.decode(bare)[1]
    if codec in ("cp850", "mac_roman"):
        return data.decode(codec, errors="replace")
    results = charset_normalizer.from_bytes(data)
    best = results.best()
    if best is None:
        return data.decode("cp1252", errors="replace")
    tied = [r for r in results if r.chaos == best.chaos and r.coherence == best.coherence]
    if len(tied) > 1 or best.coherence == 0:
        # Empate (habitual en textos cortos entre cp1250 y cp1252): se prefiere Europa occidental, que es el público
        # de la web (es y en). Un texto que solo encaja en otra codificación la conserva.
        for enc in WESTERN:
            for r in tied:
                if r.encoding == enc:
                    return str(r)
        try:
            text = data.decode("cp1252")
        except UnicodeDecodeError:
            return str(best)
        if all(c.isprintable() or c in "\r\n\t\f" for c in text):
            return text
    return str(best)


def _read_text(path: Path) -> str:
    if path.stat().st_size > MAX_TEXT_BYTES:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, "file_mb:>10")
    return decode_text(path.read_bytes())


def _document(title: str, css: str, body: str) -> bytes:
    return (
        "<!doctype html>\n<html><head><meta charset=\"utf-8\">"
        f"<title>{html.escape(title)}</title><style>{css}</style></head>"
        f"<body>{body}</body></html>"
    ).encode("utf-8")


def _convert(ctx: ToolContext, files: list[tuple[str, bytes, str]], fields: dict[str, str], name: str) -> dict:
    data = gotenberg.chromium_html_files(ctx.settings.GOTENBERG_URL, files, fields)
    display = derived_name(name, "", "pdf")
    dst = ctx.output(display)
    dst.write_bytes(data)
    select_pages(dst, "todas", ctx.plan.pdf_pages)
    return {"path": str(dst), "name": display}


# --- HTML ---------------------------------------------------------------------------------------------------------

_ATTR_RE = re.compile(r"""(?P<pre>\b(?:src|href|poster|background|data)\s*=\s*)(?P<q>["'])(?P<url>[^"'<>]*)(?P=q)""", re.I)
_CSS_URL_RE = re.compile(r"""(?P<pre>url\(\s*+)(?P<q>["']?)(?P<url>[^"'()]++)(?P=q)(?P<post>\s*\))""", re.I)
_IMPORT_RE = re.compile(r"""(?P<pre>@import\s+)(?P<q>["'])(?P<url>[^"']+)(?P=q)""", re.I)
_SRCSET_RE = re.compile(r"""(?P<pre>\s(?:image)?srcset\s*=\s*)(?P<q>["'])(?P<list>[^"'<>]*)(?P=q)""", re.I)
_CANDIDATE_RE = re.compile(r"(?:^|(?<=[\s,]))([^\s,]\S*?)(?:(\s+[\d.]+[wxh])\s*(?:,|$)|,\s|,?\s*$)")
_CHARSET_RE = re.compile(rb"""(?:<meta\b[^>]{0,400}?charset\s*=\s*["']?|@charset\s+["'])([A-Za-z0-9_:.-]{2,40})""", re.I)
_PIXEL_RE = re.compile(r"""\s(?:width|height)\s*=\s*["']?[01](?:px)?["'\s/>]""", re.I)
_SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]*:", re.I)


def _flat_name(path: str, used: set[str]) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", path.replace("/", "__")).strip("._") or "recurso"
    name, n = stem, 2
    while name.lower() in used:
        base, dot, ext = stem.rpartition(".")
        name = f"{base}-{n}.{ext}" if dot else f"{stem}-{n}"
        n += 1
    used.add(name.lower())
    return name


def _rewrite(text: str, member: str, root: str, flat: dict[str, str]) -> str:
    """Cambia las referencias relativas a archivos del ZIP por su nombre en el nivel único que usa Gotenberg."""
    base = posixpath.dirname(member)
    # Las páginas hechas en Windows citan «Foto.JPG» aunque el archivo sea «foto.jpg».
    loose = {k.lower(): v for k, v in flat.items()}

    def target(url: str) -> str | None:
        if not url or url.startswith(("#", "//")) or _SCHEME_RE.match(url):
            return None
        path, _, rest = url.partition("?")
        path, _, frag = path.partition("#")
        ref = unicodedata.normalize("NFC", unquote(html.unescape(path)).replace("\\", "/"))
        resolved = posixpath.normpath(posixpath.join(root, ref.lstrip("/")) if ref.startswith("/") else posixpath.join(base, ref))
        name = flat.get(resolved) or loose.get(resolved.lower())
        if name is None:
            return None
        return name + (f"#{frag}" if frag else "")

    def sub(m: re.Match) -> str:
        new = target(m.group("url").strip())
        if new is None:
            return m.group(0)
        return f"{m.group('pre')}{m.group('q')}{new}{m.group('q')}{m.groupdict().get('post') or ''}"

    for pattern in (_ATTR_RE, _CSS_URL_RE, _IMPORT_RE):
        text = pattern.sub(sub, text)
    return _only_local_srcset(text, target)


def _only_local_srcset(text: str, target=lambda _url: None) -> str:
    """De `srcset`, solo las imágenes que están en el ZIP. Una página guardada desde el navegador trae su foto en `src` y las
    otras medidas en la web: Chromium elegía una de esas, que no puede cargar, y la foto salía rota."""

    def sub(m: re.Match) -> str:
        kept = []
        for c in _CANDIDATE_RE.finditer(m.group("list")):
            url = c.group(1)
            new = url if url.lower().startswith("data:") else target(url)
            if new:
                kept.append(new + (c.group(2) or ""))
        return f'{m.group("pre")}{m.group("q")}{", ".join(kept)}{m.group("q")}' if kept else ""

    return _SRCSET_RE.sub(sub, text)


def decode_markup(data: bytes) -> str:
    """HTML o CSS con la codificación que declara, salvo que sea UTF-8 de verdad: hay páginas en UTF-8 que dicen ser latin-1
    y salían con «AÃ±o»."""
    if data.startswith((codecs.BOM_UTF8, codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return decode_text(data)
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    declared = _CHARSET_RE.search(data[:4096])
    if declared:
        name = declared.group(1).decode("ascii").lower()
        # Como los navegadores: quien dice latin-1 escribe Windows-1252.
        name = "cp1252" if name in ("iso-8859-1", "latin1", "latin-1", "us-ascii", "ascii") else name
        try:
            if codecs.lookup(name).name != "utf-8":
                return data.decode(name, errors="replace")
        except (LookupError, ValueError):
            pass
    return decode_text(data)


def zip_entries(zf: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    """Los archivos de un ZIP por su ruta, sin los ocultos ni la carpeta __MACOSX."""
    entries: dict[str, zipfile.ZipInfo] = {}
    for info in zf.infolist():
        parts = [p for p in member_name(info).split("/") if p not in ("", ".")]
        if info.is_dir() or not parts or ".." in parts or parts[0] == "__MACOSX" or any(p.startswith(".") for p in parts):
            continue
        entries["/".join(parts)] = info
    return entries


def _markup(member: str, data: bytes, root: str, flat: dict[str, str]) -> bytes:
    """HTML y CSS, en UTF-8 y con su marca, que manda sobre lo que declare la página; un SVG conserva la suya."""
    if member.lower().endswith(".svg"):
        return _rewrite(data.decode("utf-8", errors="surrogateescape"), member, root, flat).encode("utf-8", errors="surrogateescape")
    return codecs.BOM_UTF8 + _rewrite(decode_markup(data), member, root, flat).encode("utf-8", errors="replace")


def site_from_zip(path: Path) -> list[tuple[str, bytes, str]]:
    """HTML con sus recursos desde un ZIP: elige el `index.html` (o el HTML menos profundo) y aplana las carpetas."""
    check_zip(path)
    with zipfile.ZipFile(path) as zf:
        entries = zip_entries(zf)
        pages = [n for n in entries if n.lower().endswith((".html", ".htm"))]
        if not pages:
            raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "El ZIP no contiene ningún HTML")
        index = min(pages, key=lambda n: (n.count("/"), posixpath.basename(n).lower() not in ("index.html", "index.htm"), n))
        root = posixpath.dirname(index)
        used = {"index.html"}
        prefix = f"{root}/" if root else ""
        flat = {n: ("index.html" if n == index else _flat_name(n.removeprefix(prefix), used)) for n in entries}
        files: list[tuple[str, bytes, str]] = []
        for member, info in entries.items():
            data = zf.read(info)
            if member.lower().endswith(TEXT_ASSETS):
                data = _markup(member, data, root, flat)
            mime = "text/html" if flat[member] == "index.html" else mimetypes.guess_type(member)[0] or "application/octet-stream"
            files.append((flat[member], data, mime))
    files.sort(key=lambda f: f[0] != "index.html")
    return svg_inside_css(files)


def svg_inside_css(files: list[tuple[str, bytes, str]]) -> list[tuple[str, bytes, str]]:
    """Los SVG que citan los estilos, dentro de ellos. Un icono hecho con `mask-image` pide permiso de origen, que un archivo
    suelto no tiene: Chromium dejaba un cuadrado de color en su lugar (D-415)."""
    small = {name: data for name, data, _ in files if name.lower().endswith(".svg") and len(data) <= 32_768}
    if not small:
        return files

    def style(m: re.Match) -> str:
        name, _, frag = m.group("url").strip().partition("#")
        if name not in small:
            return m.group(0)
        inside = base64.b64encode(small[name]).decode()
        return f"{m.group('pre')}data:image/svg+xml;base64,{inside}{'#' + frag if frag else ''}{m.group('post')}"

    out = []
    for name, data, mime in files:
        if name.lower().endswith((".css", ".html", ".htm")):
            data = _CSS_URL_RE.sub(style, data.decode("utf-8", errors="surrogateescape")).encode("utf-8", errors="surrogateescape")
        out.append((name, data, mime))
    return out


def _missing_images(page: str, names: set[str]) -> int:
    """Las <img> de la web o de archivos que no han venido: en el PDF queda su hueco, y hay que decir por qué."""
    missing = 0
    for tag in markdown_html.IMG.finditer(page):
        found = markdown_html.SRC.search(tag.group(0))
        src = html.unescape(next((g for g in found.groups() if g is not None), "")).strip() if found else ""
        if _PIXEL_RE.search(tag.group(0)):
            continue  # el punto invisible con el que se cuentan las visitas
        missing += bool(src) and not src.lower().startswith(("data:", "about:")) and src.split("#")[0] not in names
    return missing


def run_html(ctx: ToolContext) -> list[dict]:
    from tools.office.pagina_guardada import saved_from_web, saved_page
    from tools.office.web_a_pdf import PHOTO_DPI, lighter_photos, preparation

    o = ctx.options
    fields = gotenberg.page_fields(o.papel, o.orientacion, o.margenes_mm, o.imprimir_fondos, o.una_pagina, o.medio, o.tamano_css)
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        ext = normalize_ext(inp.ext or Path(inp.name).suffix.lstrip("."))
        single = ext in ("mhtml", "webarchive")
        if single:
            files = saved_page(inp.path, ext)
        elif ext == "zip":
            files = site_from_zip(inp.path)
        else:
            page = _only_local_srcset(decode_markup(inp.path.read_bytes()))
            files = [("index.html", codecs.BOM_UTF8 + page.encode("utf-8", errors="replace"), "text/html")]
        page = files[0][1].decode("utf-8", errors="replace")
        # Una página de internet trae sus avisos y sus barras; en un documento propio, lo fijo es un membrete y se repite adrede.
        web = single or saved_from_web(page)
        out = _convert(ctx, files, {**fields, "waitForExpression": preparation(web and o.limpiar, hojas=web)}, inp.name)
        lighter_photos(Path(out["path"]), o.papel, PHOTO_DPI if web else 300)
        missing = _missing_images(page, {name for name, _, _ in files})
        if missing:
            note = "html_single" if single else "html_zip" if ext == "zip" else "html"
            out["note"] = NOTES.get(ctx.locale, NOTES["es"])[note].format(n=missing)
        outputs.append(out)
    return with_batch_zip(ctx, outputs, "html-pdf.zip")


# --- Markdown -----------------------------------------------------------------------------------------------------

MARKDOWN = (".md", ".markdown")


def render_markdown(text: str, tema: str = "claro", title: str = "documento") -> bytes:
    """Markdown con sabor GitHub (tablas, listas de tareas, tachado y código resaltado) a HTML completo."""
    return markdown_html.render(text, tema, title)[0]


def markdown_from_zip(path: Path, tema: str, title: str, locale: str) -> tuple[list[tuple[str, bytes, str]], int]:
    """El README.md o index.md (o el .md menos profundo) de un ZIP, con las imágenes del ZIP que usa."""
    check_zip(path)
    with zipfile.ZipFile(path) as zf:
        entries = zip_entries(zf)
        pages = [n for n in entries if n.lower().endswith(MARKDOWN)]
        if not pages:
            raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "zip_no_document")
        main = min(pages, key=lambda n: (n.count("/"), posixpath.basename(n).lower() not in ("readme.md", "index.md"), n))
        if entries[main].file_size > MAX_TEXT_BYTES:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "file_mb:>10")
        pictures = {n: i for n, i in entries.items() if (mimetypes.guess_type(n)[0] or "").startswith("image/")}
        by_name: dict[str, list[str]] = {}
        for name in pictures:
            by_name.setdefault(posixpath.basename(name).lower(), []).append(name)
        used = {"index.html"}
        sent: dict[str, str] = {}

        def image(src: str) -> str | None:
            if not src or _SCHEME_RE.match(src) or src.startswith(("//", "#")):
                return None
            ref = unicodedata.normalize("NFC", unquote(re.split(r"[?#]", src)[0]).replace("\\", "/"))
            key = posixpath.normpath(ref.lstrip("/") if ref.startswith("/") else posixpath.join(posixpath.dirname(main), ref))
            if key not in pictures:  # Obsidian solo escribe el nombre, sin la carpeta
                same = by_name.get(posixpath.basename(key).lower(), [])
                if len(same) != 1:
                    return None
                key = same[0]
            if key not in sent:
                sent[key] = _flat_name(key, used)
            return sent[key]

        page, missing = markdown_html.render(decode_text(zf.read(entries[main])), tema, title, locale, image)
        files = [("index.html", page, "text/html")]
        files += [(flat, zf.read(pictures[n]), mimetypes.guess_type(n)[0] or "application/octet-stream") for n, flat in sent.items()]
    return files, missing


def run_markdown(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    # Marcadores en el PDF: el panel de la izquierda del visor, con los títulos del documento.
    fields = gotenberg.page_fields(o.papel, "vertical", 20, True, False, "print") | {"generateDocumentOutline": "true"}
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        zipped = (inp.ext or Path(inp.name).suffix.lstrip(".")).lower() == "zip"
        if zipped:
            files, missing = markdown_from_zip(inp.path, o.tema, Path(inp.name).stem, ctx.locale)
        else:
            page, missing = markdown_html.render(_read_text(inp.path), o.tema, Path(inp.name).stem, ctx.locale)
            files = [("index.html", page, "text/html")]
        out = _convert(ctx, files, fields, inp.name)
        if missing:
            out["note"] = NOTES.get(ctx.locale, NOTES["es"])["zip" if zipped else "single"].format(n=missing)
        outputs.append(out)
    return with_batch_zip(ctx, outputs, "markdown-pdf.zip")


# --- TXT ----------------------------------------------------------------------------------------------------------


def render_text(text: str, fuente: str = "monoespaciada", title: str = "texto") -> bytes:
    family = MONO if fuente == "monoespaciada" else SANS
    size = "9.5pt" if fuente == "monoespaciada" else "11pt"
    css = (f"body{{margin:0}}pre{{margin:0;font-family:{family};font-size:{size};line-height:1.35;"
           "white-space:pre-wrap;overflow-wrap:anywhere;tab-size:8}")
    return _document(title, css, f"<pre>{html.escape(text.replace(chr(12), ''))}</pre>")


def run_txt(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    fields = gotenberg.page_fields(o.papel, "vertical", o.margenes_mm, True, False, "print")
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        page = render_text(_read_text(inp.path), o.fuente, Path(inp.name).stem)
        outputs.append(_convert(ctx, [("index.html", page, "text/html")], fields, inp.name))
    return with_batch_zip(ctx, outputs, "textos-pdf.zip")
