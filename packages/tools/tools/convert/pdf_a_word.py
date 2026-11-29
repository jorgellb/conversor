"""pdf-a-word (7.4 y A.9).

- Modos «editable»: Docling (backend pypdfium2) reconstruye títulos, párrafos, listas, tablas e imágenes
  con python-docx. El resultado es editable y recompone el flujo; no copia el diseño exacto.
- Modo «fiel»: importación de PDF de LibreOffice (cajas posicionadas), en `workeroffice`.
"""
from __future__ import annotations

import io
import shutil
from pathlib import Path

from tools.base import ToolContext, derived_name, xml_text
from tools.convert.docling_util import convert, libreoffice, subset_pdf, table_rows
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


def docx_from_document(doc, dst: Path) -> Path:
    """Títulos, párrafos, listas, tablas e imágenes de Docling en un DOCX que recompone el flujo."""
    from docling_core.types.doc import DocItemLabel, PictureItem, TableItem, TextItem
    from docx import Document
    from docx.shared import Inches

    out = Document()
    for item, level in doc.iterate_items():
        if isinstance(item, TableItem):
            rows = table_rows(item, doc)
            if not rows:
                continue
            table = out.add_table(rows=len(rows), cols=max(1, max(len(r) for r in rows)))
            table.style = "Table Grid"
            for r_i, row in enumerate(rows):
                for c, value in enumerate(row):
                    table.cell(r_i, c).text = xml_text(value)
        elif isinstance(item, PictureItem):
            image = item.get_image(doc)
            if image is not None:
                buf = io.BytesIO()
                image.save(buf, format="PNG")
                buf.seek(0)
                out.add_picture(buf, width=Inches(min(6.0, image.width / 96)))
        elif isinstance(item, TextItem):
            text = xml_text(item.text).strip()
            if not text:
                continue
            if item.label == DocItemLabel.TITLE:
                out.add_heading(text, level=0)
            elif item.label == DocItemLabel.SECTION_HEADER:
                out.add_heading(text, level=min(max(level, 1), 6))
            elif item.label == DocItemLabel.LIST_ITEM:
                if getattr(item, "enumerated", False):
                    # El número del original («3.», «b)»): la numeración de Word empezaría otra vez o seguiría de otra lista.
                    marker = xml_text(getattr(item, "marker", "") or "").strip()
                    out.add_paragraph(f"{marker} {text}" if marker else text, style="List Paragraph" if marker else "List Number")
                else:
                    out.add_paragraph(text, style="List Bullet")
            elif item.label in (DocItemLabel.PAGE_HEADER, DocItemLabel.PAGE_FOOTER):
                continue
            else:
                out.add_paragraph(text)
    out.save(dst)
    return dst


def editable_with_docling(ctx: ToolContext, src: Path, out_name: str, images_for_vectors: bool, ocr: bool) -> tuple[Path, bool]:
    doc = convert(src, ocr, getattr(ctx.options, "idiomas", None), pictures=True, scale=2.0 if images_for_vectors else 1.0)
    return docx_from_document(doc, ctx.output(out_name)), has_headers(doc)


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
