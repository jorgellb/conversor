"""word-a-pdf, excel-a-pdf, ppt-a-pdf y el resto de Office a PDF (7.3 y A.8), con la ruta LibreOffice de Gotenberg."""
from __future__ import annotations

import logging
import zipfile
from pathlib import Path

import pikepdf

from core.errors import ErrorCode, ToolError
from core.options import RANGE_RE, parse_page_ranges
from core.zipguard import check_zip
from tools.base import ToolContext, derived_name
from tools.office import gotenberg
from tools.paginas import picked
from tools.pdf.common import with_batch_zip

log = logging.getLogger("worker")


def lo_fields(o, password: str | None) -> dict[str, str]:
    """Campos de LibreOffice; lo que no tiene la familia del documento (D-284) va con su valor por defecto."""
    def flag(name: str, default: bool = False) -> str:
        return str(getattr(o, name, default)).lower()

    fields = {
        "exportBookmarks": flag("marcadores", True),
        "exportFormFields": flag("campos_formulario", True),
        "quality": str(getattr(o, "calidad_imagenes", 90)),
        "reduceImageResolution": "true",
        "maxImageResolution": str(getattr(o, "resolucion_maxima", 300)),
        "singlePageSheets": flag("hoja_una_pagina"),
        "exportHiddenSlides": flag("diapositivas_ocultas"),
        "exportNotesPages": flag("paginas_notas"),
        "exportNotesInMargin": flag("comentarios_margen"),
    }
    if o.formato == "pdfa":
        fields["pdfa"] = "PDF/A-2b"
    elif o.formato == "pdfua":
        fields["pdfua"] = "true"
        fields["generateTaggedPdf"] = "true"
    if password:
        fields["password"] = password
    return fields


def _all(spec: str) -> bool:
    return not spec or spec.strip().lower() in ("todas", "all")


def select_pages(pdf_path: Path, spec: str, max_pages: int) -> None:
    """Rango de páginas aplicado tras convertir, para admitir «8-» y «impares» (A.0). Copia las páginas a un PDF nuevo:
    solo vale para PDF normal, porque pierde la estructura etiquetada y los metadatos XMP (PDF/A y PDF/UA usan `native_range`)."""
    with pikepdf.open(pdf_path, allow_overwriting_input=True) as pdf:
        total = len(pdf.pages)
        if total > max_pages:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"pdf_pages:{total}>{max_pages}")
        if not _all(spec):
            keep = _parse(spec, total)
            with picked(pdf, keep) as new:
                new.save(pdf_path)
            return
        pdf.save(pdf_path)


def _parse(spec: str, total: int) -> list[int]:
    try:
        return parse_page_ranges(spec, total)
    except ValueError as exc:
        raise ToolError(ErrorCode.INVALID_OPTIONS, str(exc)) from exc


def native_range(spec: str, total: int) -> str | None:
    """Rango de A.0 resuelto contra el total de páginas y escrito como `PageRange` de LibreOffice («1-3,5,8-10»), en el
    orden del documento. None si son todas."""
    keep = sorted(set(_parse(spec, total)))
    if len(keep) == total:
        return None
    runs: list[list[int]] = []
    for i in keep:
        if runs and i == runs[-1][1] + 1:
            runs[-1][1] = i
        else:
            runs.append([i, i])
    return ",".join(f"{a + 1}" if a == b else f"{a + 1}-{b + 1}" for a, b in runs)


def check_native_spec(spec: str) -> None:
    """Antes de convertir con un rango que aplicará el motor (PDF/A y PDF/UA): sintaxis de A.0 y orden creciente, porque
    LibreOffice y Chromium sacan las páginas en el orden del documento y no se pueden reordenar sin perder las
    etiquetas. Así un rango mal escrito no gasta una conversión."""
    s = (spec or "").strip().lower()
    if not s or s in ("todas", "all", "impares", "odd", "pares", "even"):
        return
    last = 0
    for part in s.split(","):
        if not part.strip():
            continue
        m = RANGE_RE.match(part)
        if not m or (m.group(1) is None and m.group(3) is None):
            raise ToolError(ErrorCode.INVALID_OPTIONS, f"range_invalid:{part.strip()[:30]}")
        start_s, dash, end_s = m.groups()
        start = int(start_s) if start_s else 1
        end = int(end_s) if end_s else (None if dash else start)
        if start < 1 or (end is not None and end < start):
            raise ToolError(ErrorCode.INVALID_OPTIONS, f"range_invalid:{part.strip()[:30]}")
        if start <= last:
            raise ToolError(ErrorCode.INVALID_OPTIONS, "range_order")
        last = end if end is not None else float("inf")


def page_count(pdf_path: Path, max_pages: int) -> int:
    try:
        with pikepdf.open(pdf_path) as pdf:
            total = len(pdf.pages)
    except pikepdf.PdfError as exc:
        raise ToolError(ErrorCode.ENGINE_FAILED, "el motor devolvió un PDF ilegible") from exc
    if total > max_pages:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"pdf_pages:{total}>{max_pages}")
    return total


def readable(ctx: ToolContext, path: Path, ext: str) -> tuple[Path, str]:
    """LibreOffice lee un CSV o un TXT como UTF-8 con comas: perdía los acentos de Windows-1252, partía por la coma decimal
    y quitaba los ceros de los códigos postales (D-277). Se le da una hoja ya leída, con cada celda como texto."""
    if ext == "csv":
        from tools.office.tabla import printable_table
        from tools.utils.datos import read_csv

        rows, _, _ = read_csv(ctx, path)
        return printable_table(rows, ctx.work / f"{path.stem}-csv.xlsx"), "xlsx"
    if ext == "txt":
        from tools.office.chromium_a_pdf import decode_text

        out = ctx.work / f"{path.stem}-utf8.txt"
        out.write_bytes(b"\xef\xbb\xbf" + decode_text(path.read_bytes()).encode("utf-8", "replace"))
        return out, "txt"
    return path, ext


def prepared(ctx: ToolContext, path: Path, ext: str, fit_width: bool = True, paged: bool = True) -> tuple[Path, str]:
    """El documento con los números en el idioma de la página, con papel y, si es un libro, con todas las columnas en el
    ancho y los títulos en cada página (tools/office/preparar.py), o la publicación de Publisher con cada texto en su sitio
    (tools/office/publisher.py). Un XLS pasa antes a XLSX, y un PUB a dibujo, con el LibreOffice del worker; si no se puede
    (con contraseña, dañado), sigue como estaba y lo que tenga que decir lo dice Gotenberg."""
    from tools.office.preparar import prepare_charts, prepare_rtf, prepare_xlsx

    if ext == "xls" and not zipfile.is_zipfile(path) and (fit_width or ctx.locale == "es"):
        from tools.office.hojas import libreoffice

        try:
            path, ext = libreoffice(ctx, path, "xlsx:Calc MS Excel 2007 XML"), "xlsx"
        except (ToolError, OSError) as exc:
            log.warning("XLS sin pasar a XLSX: %s", exc)
    if ext in ("xls", "xlsx") and zipfile.is_zipfile(path):
        return prepare_xlsx(path, ctx.work / f"preparado-{path.stem}.xlsx", ctx.locale, fit_width and paged, paged), "xlsx"
    if ext == "pub":
        from tools.office.hojas import libreoffice
        from tools.office.publisher import prepare_publisher

        try:
            return prepare_publisher(libreoffice(ctx, path, "fodg"), ctx.work / f"preparado-{path.stem}.fodg"), "fodg"
        except (ToolError, OSError, SyntaxError, RecursionError) as exc:  # lo que tenga que decir lo dice Gotenberg con el original
            log.warning("PUB sin preparar: %s", exc)
            return path, ext
    if ext == "ods" and zipfile.is_zipfile(path):
        from tools.office.preparar_ods import prepare_ods

        return prepare_ods(path, ctx.work / f"preparado-{path.stem}.ods", ctx.locale, fit_width and paged, paged), "ods"
    if ext == "rtf":
        return prepare_rtf(path, ctx.work / f"preparado-{path.stem}.rtf", ctx.locale), "rtf"
    if ext in ("docx", "pptx") and zipfile.is_zipfile(path):
        return prepare_charts(path, ctx.work / f"preparado-{path.stem}.{ext}", ctx.locale), ext
    return path, ext


def libreoffice_pdf(ctx: ToolContext, path: Path, ext: str, fields: dict[str, str], spec: str, dst: Path,
                    keep_structure: bool, fit_width: bool = True) -> Path:
    """Convierte con Gotenberg y aplica el rango. Con `keep_structure` (PDF/A y PDF/UA), el rango lo aplica LibreOffice
    en una segunda conversión (`nativePageRanges`), para no perder las etiquetas ni los metadatos de la norma."""
    from tools.office.cifrado import opened  # olefile solo está en la imagen de office, y de este módulo se sirven otras

    if keep_structure:
        check_native_spec(spec)
    original = path
    path, ext = opened(ctx, path, ext, fields.get("password"))
    if path != original:
        fields = {k: v for k, v in fields.items() if k != "password"}
    if zipfile.is_zipfile(path):
        check_zip(path)
    path, ext = readable(ctx, path, ext)
    path, ext = prepared(ctx, path, ext, fit_width, paged=fields.get("singlePageSheets") != "true")
    upload_name = f"documento.{ext}"
    dst.write_bytes(gotenberg.libreoffice(ctx.settings.GOTENBERG_URL, path, upload_name, fields))
    if not keep_structure:
        select_pages(dst, spec, ctx.plan.pdf_pages)
        return dst
    total = page_count(dst, ctx.plan.pdf_pages)
    if not _all(spec):
        ranges = native_range(spec, total)
        if ranges:
            dst.write_bytes(gotenberg.libreoffice(ctx.settings.GOTENBERG_URL, path, upload_name, {**fields, "nativePageRanges": ranges}))
    return dst


def convert_office(ctx: ToolContext, path: Path, name: str, ext: str) -> Path:
    o = ctx.options
    if o.formato != "pdf" and not _all(o.paginas) and (getattr(o, "paginas_notas", False) or getattr(o, "diapositivas_ocultas", False)):
        # LibreOffice aplica `PageRange` a las diapositivas y no a las páginas del PDF (las notas y las ocultas cambian
        # la cuenta), y con PDF/A o PDF/UA el rango no se puede aplicar después sin perder la norma.
        raise ToolError(ErrorCode.INVALID_OPTIONS, "range_slides")
    dst = ctx.output(derived_name(name, "", "pdf"))
    return libreoffice_pdf(ctx, path, ext, lo_fields(o, ctx.secrets.get("contrasena")), o.paginas, dst,
                           keep_structure=o.formato != "pdf", fit_width=getattr(o, "ajustar_ancho", True))


def run(ctx: ToolContext) -> list[dict]:
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        dst = convert_office(ctx, inp.path, inp.name, inp.ext or Path(inp.name).suffix.lstrip("."))
        outputs.append({"path": str(dst), "name": derived_name(inp.name, "", "pdf")})
    return with_batch_zip(ctx, outputs, "documentos-pdf.zip")
