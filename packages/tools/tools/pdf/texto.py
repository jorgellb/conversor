"""pdf-a-txt (A.9): texto con pypdfium2 y OCR de OCRmyPDF solo en las páginas que no tienen texto.

Con «OCR automático» el trabajo va a la cola `ocr`; si hace falta OCR, cuenta como tarea de OCR (`ctx.charge`). Si al
dueño ya no le quedan tareas de OCR, se entrega el texto que hay y se avisa (D-61).
"""
from __future__ import annotations

from pathlib import Path

from core.errors import ErrorCode, ToolError
from core.options import parse_page_ranges
from tools.base import ToolContext, derived_name
from tools.paginas import picked
from tools.pdf.abrir import pdfium_doc
from tools.pdf.common import open_pdf, with_batch_zip
from tools.pdf.guiones import join_hyphens

MIN_CHARS = 3  # menos caracteres visibles que esto: la página se trata como escaneada
NOTES = {
    "es": {"ocr": "Páginas leídas con OCR: {pages}.", "quota": "Sin OCR en las páginas {pages}: has llegado al límite diario de tareas de OCR.",
           "empty": "Páginas sin texto: {pages}. Activa el OCR automático o pásalo antes por «OCR de PDF».", "page": "Página {n}"},
    "en": {"ocr": "Pages read with OCR: {pages}.", "quota": "No OCR on pages {pages}: you reached the daily limit of OCR tasks.",
           "empty": "Pages without text: {pages}. Turn on automatic OCR or run it through “OCR PDF” first.", "page": "Page {n}"},
}


def _pages_list(indexes: list[int]) -> str:
    return ", ".join(str(i + 1) for i in indexes)


def ocr_pages(ctx: ToolContext, src: Path, indexes: list[int], languages: list[str], password: str | None = None) -> dict[int, str]:
    """Texto de esas páginas con OCRmyPDF (rasterizador pypdfium2, sin Ghostscript) y su archivo de texto lateral."""
    from ocrmypdf import exceptions as ocr_exc

    from tools.ocr import avance

    subset = ctx.work / f"ocr-{src.stem}.pdf"
    # El subconjunto se guarda sin cifrar: OCRmyPDF no abre PDF con contraseña.
    with open_pdf(src, password, ctx.plan.pdf_pages) as pdf:
        with picked(pdf, indexes) as new:
            new.save(subset)
    sidecar = subset.with_suffix(".txt")
    try:
        # Solo interesa el texto lateral: con output_type «none» la salida tiene que ser «-» (OCRmyPDF no escribe nada).
        avance.ocr(str(subset), "-", lambda done: ctx.inside(done, 0.5 / max(1, len(ctx.inputs))), language=languages, mode="force",
                   output_type="none", sidecar=str(sidecar), rasterizer="pypdfium", jobs=max(1, ctx.threads),
                   max_image_mpixels=ctx.settings.IMAGE_MAX_PIXELS / 1_000_000)
    except ocr_exc.ExitCodeException as exc:
        raise ToolError(ErrorCode.ENGINE_FAILED, type(exc).__name__) from exc
    chunks = sidecar.read_text(encoding="utf-8", errors="replace").split("\f")
    return {idx: (chunks[k] if k < len(chunks) else "") for k, idx in enumerate(indexes)}


def run(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    labels = NOTES.get(ctx.locale, NOTES["es"])
    charged = False
    password = ctx.secrets.get("contrasena")
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        with open_pdf(inp.path, password, ctx.plan.pdf_pages):
            pass
        doc = pdfium_doc(inp.path, password)
        try:
            try:
                pages = parse_page_ranges(o.paginas, len(doc))
            except ValueError as exc:
                raise ToolError(ErrorCode.INVALID_OPTIONS, str(exc)) from exc
            texts: dict[int, str] = {}
            empty: list[int] = []
            for k, idx in enumerate(pages):
                page = doc[idx]
                try:
                    if o.modo == "fiel":
                        from tools.pdf.disposicion import layout_text, page_layout

                        text = layout_text(page_layout(page))
                    else:
                        textpage = page.get_textpage()
                        try:
                            text = textpage.get_text_range().replace("\r\n", "\n").replace("\r", "\n")
                        finally:
                            textpage.close()
                finally:
                    page.close()
                texts[idx] = text
                if len("".join(text.split())) < MIN_CHARS:
                    empty.append(idx)
                ctx.report((n + (k + 1) / len(pages) / 2) / len(ctx.inputs), None)
        finally:
            doc.close()
        texts = dict(zip(texts, join_hyphens(list(texts.values())), strict=True))
        notes = []
        if empty and o.ocr_si_no_hay_texto:
            try:
                if not charged:
                    ctx.charge("heavy")
                    charged = True
                texts.update(ocr_pages(ctx, inp.path, empty, o.idiomas, password))
                notes.append(labels["ocr"].format(pages=_pages_list(empty)))
            except ToolError as exc:
                if exc.code != ErrorCode.QUOTA_EXCEEDED:
                    raise
                notes.append(labels["quota"].format(pages=_pages_list(empty)))
        elif empty:
            notes.append(labels["empty"].format(pages=_pages_list(empty)))
        parts = []
        for idx in pages:
            body = texts[idx].rstrip()
            if o.separador == "linea":
                parts.append(f"--- {labels['page'].format(n=idx + 1)} ---\n{body}")
            else:
                parts.append(body)
        joiner = "\n\f\n" if o.separador == "salto" else "\n\n"
        name = derived_name(inp.name, "", "txt")
        dst = ctx.output(name)
        dst.write_text(joiner.join(parts) + "\n", encoding="utf-8")
        outputs.append({"path": str(dst), "name": name, "note": " ".join(notes) or None})
    return with_batch_zip(ctx, outputs, "pdf-txt.zip")
