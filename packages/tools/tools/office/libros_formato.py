"""epub-a-mobi, epub-a-azw3, mobi-a-epub y azw3-a-epub (7.13, F6-C, D-237) con `ebook-convert` de Calibre.

La misma revisión previa y el mismo aislamiento que epub-a-pdf (libros.py: ZIP revisado, nada que apunte fuera del libro,
entorno vacío, configuración en el trabajo y memoria de datos limitada). Un libro con DRM no se puede convertir y se dice
antes de intentarlo: en EPUB, META-INF/encryption.xml con algo más que fuentes ofuscadas; en MOBI y AZW3, el campo de
cifrado de la cabecera PalmDOC del primer registro.
"""
from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path

from core.errors import ErrorCode, ToolError
from tools.base import ToolContext, derived_name, regular_output, run_engine
from tools.office.libros import TOC_TITLE, calibre_landlock, check_book, decode_text, has_drm
from tools.pdf.common import with_batch_zip

TARGET = {"epub-a-mobi": "mobi", "epub-a-azw3": "azw3", "mobi-a-epub": "epub", "azw3-a-epub": "epub"}
MAX_BOOK = 200 * 1024 * 1024


def _language(path: Path) -> str:
    """El idioma que declara un EPUB en su OPF («es»), o vacío."""
    try:
        with zipfile.ZipFile(path) as zf:
            for info in zf.infolist():
                if info.filename.lower().endswith(".opf") and info.file_size < 5 * 1024 * 1024:
                    m = re.search(r"<(?:\w+:)?language\b[^<>]*>\s*([A-Za-z]{2})", decode_text(zf.read(info)))
                    return m.group(1).lower() if m else ""
    except zipfile.BadZipFile:
        pass
    return ""


def _drop_unknown_author_sort(path: Path) -> None:
    """MOBI y AZW3 no dicen cómo se ordena el autor y Calibre escribe «Unknown»: la biblioteca del lector ponía a Cervantes
    en la U. Sin ese dato, cada lector ordena por el nombre."""
    if not zipfile.is_zipfile(path):
        return
    with zipfile.ZipFile(path) as zf:
        infos = zf.infolist()
        opf = next((i for i in infos if i.filename.lower().endswith(".opf")), None)
        if opf is None:
            return
        text = zf.read(opf).decode("utf-8")
        clean = re.sub(r"""\s(?:\w+:)?file-as=["']Unknown["']""", "", text)
        clean = re.sub(r"""<meta\b[^<>]*property=["']file-as["'][^<>]*>\s*Unknown\s*</meta>\s*""", "", clean)
        if clean == text or re.search(r"<dc:creator\b[^<>]*>\s*Unknown\s*<", text):
            return
        tmp = path.with_suffix(".tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as out:
            for info in infos:  # «mimetype», el primero y sin comprimir, como estaba
                out.writestr(info, clean.encode() if info is opf else zf.read(info), compress_type=info.compress_type)
    tmp.replace(path)


def run(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    target = TARGET[ctx.tool]
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        ext = (inp.ext or Path(inp.name).suffix.lstrip(".")).lower()
        if inp.path.stat().st_size > MAX_BOOK:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "file_mb:>200")
        if ext in ("epub", "fb2"):
            check_book(inp.path, ext)
        # MOBI y AZW3 no se pueden revisar por dentro sin descomprimirlos: los cubre Landlock (calibre_landlock, D-243).
        if has_drm(inp.path, ext):
            raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "libro_drm")
        work = ctx.work / f"libro-{n}"
        work.mkdir(parents=True, exist_ok=True)
        src = work / f"libro.{ext}"
        shutil.copyfile(inp.path, src)
        tmp = work / f"salida.{target}"
        args = ["ebook-convert", str(src), str(tmp)]
        if o.titulo.strip():
            args += ["--title", o.titulo.strip()]
        if o.autor.strip():
            args += ["--authors", o.autor.strip()]
        if target in ("mobi", "azw3"):
            # Estas dos solo las tiene la salida MOBI: con AZW3 Calibre no arranca (D-285).
            args += ["--mobi-keep-original-images", "--mobi-file-type", "both"] if target == "mobi" else []
            # El índice que añade Calibre al final del libro salía titulado en inglés.
            args += ["--toc-title", TOC_TITLE.get(_language(src) or ctx.locale, TOC_TITLE["en"])]
        else:
            # Sin portada inventada: si el libro no la trae, Calibre dibujaba una genérica con Qt (D-286).
            args += ["--preserve-cover-aspect-ratio", "--epub-version", "3" if o.epub3 else "2", "--no-default-epub-cover"]
        env = {"QT_QPA_PLATFORM": "offscreen", "CALIBRE_CONFIG_DIRECTORY": str(work / "config"), "CALIBRE_TEMP_DIR": str(work),
               "CALIBRE_CACHE_DIRECTORY": str(work / "cache"), "QTWEBENGINE_CHROMIUM_FLAGS": "--no-sandbox --disable-gpu"}
        # Memoria de datos y no virtual (D-52) y por debajo del límite del contenedor (D-191), como en epub-a-pdf.
        run_engine(args, cwd=work, timeout=900, mem_mb=1200, extra_env=env, limit_data=True, max_file_mb=1024,
                   landlock=calibre_landlock(work))
        if tmp.is_symlink() or (tmp.exists() and not tmp.is_file()):
            regular_output(tmp, work)  # D-256: nunca un enlace que saque un archivo de fuera
        if not tmp.exists() or not tmp.stat().st_size:
            raise ToolError(ErrorCode.ENGINE_FAILED, "Calibre no generó el libro")
        if target == "epub":
            _drop_unknown_author_sort(tmp)
        name = derived_name(inp.name, "", target)
        dst = ctx.output(name)
        shutil.move(tmp, dst)
        outputs.append({"path": str(dst), "name": name})
    return with_batch_zip(ctx, outputs, f"libros-{target}.zip")
