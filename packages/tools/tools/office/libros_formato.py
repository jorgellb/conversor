"""epub-a-mobi, epub-a-azw3, mobi-a-epub y azw3-a-epub (7.13, F6-C, D-237) con `ebook-convert` de Calibre.

La misma revisión previa y el mismo aislamiento que epub-a-pdf (libros.py: ZIP revisado, nada que apunte fuera del libro,
entorno vacío, configuración en el trabajo y memoria de datos limitada). Un libro con DRM no se puede convertir y se dice
antes de intentarlo: en EPUB, META-INF/encryption.xml con algo más que fuentes ofuscadas; en MOBI y AZW3, el campo de
cifrado de la cabecera PalmDOC del primer registro.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from core.errors import ErrorCode, ToolError
from tools.base import ToolContext, derived_name, regular_output, run_engine
from tools.office.libros import calibre_landlock, check_book, has_drm
from tools.pdf.common import with_batch_zip

TARGET = {"epub-a-mobi": "mobi", "epub-a-azw3": "azw3", "mobi-a-epub": "epub", "azw3-a-epub": "epub"}
MAX_BOOK = 200 * 1024 * 1024


def run(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    target = TARGET[ctx.tool]
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        ext = (inp.ext or Path(inp.name).suffix.lstrip(".")).lower()
        if inp.path.stat().st_size > MAX_BOOK:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "Libro de más de 200 MB")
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
        else:
            # Sin portada inventada: si el libro no la trae, Calibre dibujaba una genérica con Qt (D-286).
            args += ["--epub-version", "3" if o.epub3 else "2", "--no-default-epub-cover"]
        env = {"QT_QPA_PLATFORM": "offscreen", "CALIBRE_CONFIG_DIRECTORY": str(work / "config"), "CALIBRE_TEMP_DIR": str(work),
               "CALIBRE_CACHE_DIRECTORY": str(work / "cache"), "QTWEBENGINE_CHROMIUM_FLAGS": "--no-sandbox --disable-gpu"}
        # Memoria de datos y no virtual (D-52) y por debajo del límite del contenedor (D-191), como en epub-a-pdf.
        run_engine(args, cwd=work, timeout=900, mem_mb=1200, extra_env=env, limit_data=True, max_file_mb=1024,
                   landlock=calibre_landlock(work))
        if tmp.is_symlink() or (tmp.exists() and not tmp.is_file()):
            regular_output(tmp, work)  # D-256: nunca un enlace que saque un archivo de fuera
        if not tmp.exists() or not tmp.stat().st_size:
            raise ToolError(ErrorCode.ENGINE_FAILED, "Calibre no generó el libro")
        name = derived_name(inp.name, "", target)
        dst = ctx.output(name)
        shutil.move(tmp, dst)
        outputs.append({"path": str(dst), "name": name})
    return with_batch_zip(ctx, outputs, f"libros-{target}.zip")
