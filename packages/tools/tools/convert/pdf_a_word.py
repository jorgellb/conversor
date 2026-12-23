"""pdf-a-word (7.4 y A.9).

- Modos «editable»: Docling (backend pypdfium2) reconstruye títulos, párrafos, listas, tablas e imágenes
  con python-docx (documento_docx.py). El resultado es editable y recompone el flujo; no copia el diseño exacto.
- Modo «fiel»: importación de PDF de LibreOffice (cajas posicionadas), en `workeroffice`.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from tools.base import ToolContext, derived_name
from tools.convert.docling_util import convert_with_words, libreoffice, subset_pdf
from tools.convert.documento_docx import docx_from_document
from tools.convert.enderezar import straighten
from tools.pdf.common import with_batch_zip


def faithful_with_libreoffice(ctx: ToolContext, src: Path, out_name: str) -> Path:
    local = ctx.work / "entrada.pdf"
    shutil.copyfile(src, local)
    produced = libreoffice(ctx, local, "docx:MS Word 2007 XML", "writer_pdf_import")
    dst = ctx.output(out_name)
    shutil.move(produced, dst)
    return dst


NOTES = {
    "es": {"headers": "Los encabezados y pies de página repetidos no se copian al texto editable. Si los necesitas, usa el modo «Fiel»."},
    "en": {"headers": "Repeated page headers and footers are not copied into the editable text. If you need them, use the “Faithful” mode."},
}


def has_headers(doc) -> bool:
    """Si Docling ha visto encabezados o pies con texto: no van en el DOCX y hay que decirlo (D-279)."""
    from docling_core.types.doc import ContentLayer, DocItemLabel

    layers = {ContentLayer.BODY, ContentLayer.FURNITURE}
    return any(getattr(item, "label", None) in (DocItemLabel.PAGE_HEADER, DocItemLabel.PAGE_FOOTER) and (getattr(item, "text", "") or "").strip()
               for item, _ in doc.iterate_items(included_content_layers=layers))


def editable_with_docling(ctx: ToolContext, src: Path, out_name: str, images_for_vectors: bool, ocr: bool) -> tuple[Path, bool]:
    src = straighten(src, ctx.work) if ocr else src
    doc, words = convert_with_words(src, ocr, getattr(ctx.options, "idiomas", None), pictures=False)
    return docx_from_document(doc, ctx.output(out_name), src, 300 if images_for_vectors else 150, words), has_headers(doc)


def run(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        src, _ = subset_pdf(ctx, inp.path, o.paginas, n)
        name = derived_name(inp.name, "", "docx")
        headers = False
        if o.modo == "fiel":
            dst = faithful_with_libreoffice(ctx, src, name)
        else:
            dst, headers = editable_with_docling(ctx, src, name, o.modo == "editable_imagenes", o.ocr_si_no_hay_texto)
        note = NOTES.get(ctx.locale, NOTES["es"])["headers"] if headers else None
        outputs.append({"path": str(dst), "name": name, "note": note})
    return with_batch_zip(ctx, outputs, "documentos-word.zip")
