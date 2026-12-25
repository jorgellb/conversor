"""Piezas comunes del lote D2 (A.9): Docling con backend pypdfium2, tablas, números y LibreOffice en `workerconvert`.

El conversor de Docling se guarda por proceso (cargar sus modelos tarda): un worker de Celery lo reutiliza entre
trabajos. El OCR de Docling usa Tesseract por línea de comandos, el mismo motor que ocr-pdf, solo en las zonas sin
texto. LibreOffice pasa el resultado a ODT, ODS, ODP o RTF y hace el modo «fiel» (D-67).
"""
from __future__ import annotations

import math
import re
import shutil
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from core.errors import ErrorCode, ToolError
from core.options import parse_page_ranges
from tools.base import ToolContext, run_engine
from tools.convert.estructura import improve
from tools.convert.letras import Word
from tools.paginas import picked
from tools.pdf.common import open_pdf


def subset_pdf(ctx: ToolContext, src: Path, spec: str, n: int) -> tuple[Path, list[int]]:
    """PDF con solo las páginas pedidas y la lista de sus números originales (desde 1)."""
    with open_pdf(src, None, ctx.plan.pdf_pages) as pdf:
        total = len(pdf.pages)
        if not spec or spec.strip().lower() in ("todas", "all"):
            return src, list(range(1, total + 1))
        try:
            keep = parse_page_ranges(spec, total)
        except ValueError as exc:
            raise ToolError(ErrorCode.INVALID_OPTIONS, str(exc)) from exc
        dst = ctx.work / f"rango-{n}.pdf"
        with picked(pdf, keep) as new:
            new.save(dst)
        return dst, [i + 1 for i in keep]


@lru_cache(maxsize=4)
def _converter(ocr: bool, languages: tuple[str, ...], pictures: bool, scale: float):
    from docling.backend.pypdfium2_backend import PyPdfiumDocumentBackend
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, TesseractCliOcrOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    opts = PdfPipelineOptions()
    opts.do_ocr = ocr
    if ocr:
        opts.ocr_options = TesseractCliOcrOptions(lang=list(languages))
    opts.do_table_structure = True
    opts.generate_picture_images = pictures
    opts.images_scale = scale
    opts.generate_parsed_pages = ocr  # para saber dónde está cada palabra del OCR (`ocr_words`)
    return DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts, backend=PyPdfiumDocumentBackend)})


UNSURE = 0.65  # confianza de Tesseract por debajo de la cual, en una página con su texto, lo leído no es texto


def _ocr_words(pages) -> tuple[dict[int, list[Word]], dict[int, list[Word]]]:
    """Las palabras que ha leído el OCR en cada página y su recuadro, con el origen abajo a la izquierda, y aparte las que se
    ha inventado: en un PDF con su texto, Docling también lee las imágenes, y de la sombra de un recuadro saca «ION»."""
    good, noise = {}, {}
    for page in pages:
        cells = page.parsed_page.textline_cells if page.parsed_page else []
        read = [c for c in cells if c.from_ocr]
        digital = sum(len(c.text.strip()) for c in cells if not c.from_ocr) >= sum(len(c.text.strip()) for c in read)
        for cell in read:
            box = cell.rect.to_bounding_box().to_bottom_left_origin(page_height=page.size.height)
            target = noise if digital and cell.confidence < UNSURE else good
            target.setdefault(page.page_no, []).append((cell.text, box.l, box.b, box.r, box.t))
    return good, noise


PAGES_SHARE = 0.9  # las páginas son casi todo el tiempo; lo que queda, para montar el resultado


def _page_progress(tell: Callable[[float], None] | None):
    """Los avisos de Docling, página a página (D-427): un libro tarda minutos y antes no se movía del 0 %."""
    if tell is None:
        return None
    return lambda event: tell(PAGES_SHARE * event.completed_pages / max(1, event.total_pages)) if hasattr(event, "completed_pages") else None


def convert(src: Path, ocr: bool, languages: list[str] | None = None, pictures: bool = True, scale: float = 2.0,
            tell: Callable[[float], None] | None = None):
    """DoclingDocument del PDF. Cualquier fallo del modelo se da como ENGINE_FAILED, sin detalles internos."""
    return convert_with_words(src, ocr, languages, pictures, scale, tell)[0]


def convert_with_words(src: Path, ocr: bool, languages: list[str] | None = None, pictures: bool = True, scale: float = 2.0,
                       tell: Callable[[float], None] | None = None):
    """Como `convert`, con las palabras del OCR, que `docx_from_document` usa en las páginas escaneadas."""
    from docling.datamodel.base_models import ConversionStatus

    try:
        result = _converter(ocr, tuple(languages or ("spa",)), pictures, scale).convert(
            str(src), raises_on_error=False, progress_callback=_page_progress(tell))
    except Exception as exc:  # noqa: BLE001 - errores internos de Docling o de sus modelos
        raise ToolError(ErrorCode.ENGINE_FAILED, "Docling") from exc
    if result.status not in (ConversionStatus.SUCCESS, ConversionStatus.PARTIAL_SUCCESS):
        raise ToolError(ErrorCode.ENGINE_FAILED, f"Docling: {result.status.value}")
    words, noise = _ocr_words(result.pages)
    improve(result.document, src, words, noise)
    return result.document, words


@lru_cache(maxsize=2)
def _image_converter(languages: tuple[str, ...]):
    """Docling para imágenes (imagen-a-excel): OCR de toda la página con Tesseract y estructura de tablas."""
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, TesseractCliOcrOptions
    from docling.document_converter import DocumentConverter, ImageFormatOption

    opts = PdfPipelineOptions()
    opts.do_ocr = True
    opts.ocr_options = TesseractCliOcrOptions(lang=list(languages), force_full_page_ocr=True)
    opts.do_table_structure = True
    opts.generate_picture_images = False
    return DocumentConverter(format_options={InputFormat.IMAGE: ImageFormatOption(pipeline_options=opts)})


def convert_image(src: Path, languages: list[str]):
    """DoclingDocument de una imagen (PNG o JPEG ya comprobados con el límite de píxeles)."""
    from docling.datamodel.base_models import ConversionStatus

    try:
        result = _image_converter(tuple(languages)).convert(str(src), raises_on_error=False)
    except Exception as exc:  # noqa: BLE001 - errores internos de Docling o de sus modelos
        raise ToolError(ErrorCode.ENGINE_FAILED, "Docling") from exc
    if result.status not in (ConversionStatus.SUCCESS, ConversionStatus.PARTIAL_SUCCESS):
        raise ToolError(ErrorCode.ENGINE_FAILED, f"Docling: {result.status.value}")
    return result.document


def page_of(item) -> int | None:
    return item.prov[0].page_no if getattr(item, "prov", None) else None


def table_data(table, doc) -> tuple[list[str] | None, list[list[str]]]:
    """Cabecera (o None si la tabla no la tiene) y filas de una tabla de Docling, como texto."""
    df = table.export_to_dataframe(doc=doc)

    def cell(value) -> str:
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return ""
        return str(value).strip()

    header = [" ".join(cell(p) for p in col if cell(p)) if isinstance(col, tuple) else cell(col) for col in df.columns]
    rows = [[cell(v) for v in row] for row in df.itertuples(index=False, name=None)]
    if header == [str(i) for i in range(len(header))]:
        return None, rows  # Docling numera las columnas cuando la tabla no tiene cabecera
    return header, rows


def table_rows(table, doc) -> list[list[str]]:
    header, rows = table_data(table, doc)
    return [header, *rows] if header is not None else rows


def libreoffice(ctx: ToolContext, src: Path, target: str, infilter: str | None = None) -> Path:
    """Convierte con LibreOffice local (perfil dentro del trabajo, entorno vacío y sin red)."""
    profile = ctx.work / "lo-perfil"
    outdir = ctx.work / f"lo-{target}-{src.stem}"
    outdir.mkdir(parents=True, exist_ok=True)
    soffice = shutil.which("soffice") or "soffice"
    args = [soffice, f"-env:UserInstallation=file://{profile}", "--headless", "--norestore", "--nologo"]
    if infilter:
        args.append(f"--infilter={infilter}")
    run_engine([*args, "--convert-to", target, "--outdir", str(outdir), str(src)], cwd=ctx.work, timeout=900, mem_mb=3072)
    produced = outdir / f"{src.stem}.{target.split(':')[0]}"
    if not produced.exists():
        raise ToolError(ErrorCode.ENGINE_FAILED, "LibreOffice no produjo el archivo")
    return produced
