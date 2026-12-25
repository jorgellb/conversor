"""Un documento de Word nuevo, para las herramientas que escriben texto (D-428): A4, sin los datos de la plantilla de
python-docx, en el idioma del texto y de derecha a izquierda donde toca."""
from __future__ import annotations

import unicodedata
from datetime import UTC, datetime
from pathlib import Path

# Idioma para el corrector de Word, por el código de dos letras de Whisper o el de tres de Tesseract.
REGIONS = {
    "es": "es-ES", "en": "en-US", "ca": "ca-ES", "eu": "eu-ES", "gl": "gl-ES", "fr": "fr-FR", "de": "de-DE", "it": "it-IT", "pt": "pt-PT",
    "nl": "nl-NL", "pl": "pl-PL", "ro": "ro-RO", "ru": "ru-RU", "uk": "uk-UA", "ar": "ar-SA", "zh": "zh-CN", "ja": "ja-JP", "ko": "ko-KR",
    "hi": "hi-IN", "tr": "tr-TR",
    "spa": "es-ES", "eng": "en-GB", "cat": "ca-ES", "eus": "eu-ES", "glg": "gl-ES", "fra": "fr-FR", "deu": "de-DE", "ita": "it-IT", "por": "pt-PT",
}
EAST_ASIAN = {"zh-CN": "Microsoft YaHei", "ja-JP": "Yu Gothic", "ko-KR": "Malgun Gothic"}
COMPLEX = {"ar-SA", "hi-IN"}


def set_language(doc, language: str) -> None:
    """Idioma del texto (estilo Normal), para la corrección ortográfica de Word y la lectura en voz alta."""
    from docx.oxml.ns import qn

    code = REGIONS.get(language, language)
    rpr = doc.styles["Normal"].element.get_or_add_rPr()
    lang = rpr.find(qn("w:lang"))
    if lang is None:
        lang = rpr.makeelement(qn("w:lang"), {})
        rpr.append(lang)
    lang.set(qn("w:eastAsia" if code in EAST_ASIAN else "w:bidi" if code in COMPLEX else "w:val"), code)
    if code in EAST_ASIAN:
        rpr.get_or_add_rFonts().set(qn("w:eastAsia"), EAST_ASIAN[code])


def new(title: str, language: str):
    """Un documento en blanco con su título."""
    from docx import Document
    from docx.shared import Mm, Pt

    doc = Document()
    page = doc.sections[0]
    page.page_width, page.page_height = Mm(210), Mm(297)
    page.left_margin = page.right_margin = page.top_margin = page.bottom_margin = Mm(25)
    normal = doc.styles["Normal"].font
    normal.name, normal.size = "Calibri", Pt(11)
    set_language(doc, language)
    props = doc.core_properties
    props.title = title[:255]
    props.author = props.last_modified_by = props.comments = ""
    props.created = props.modified = datetime.now(UTC).replace(tzinfo=None)
    if title:
        doc.add_heading(title, level=1)
    return doc


def _direction(text: str) -> str:
    """«R» si la primera letra es árabe o hebrea; «L» si es de las demás; vacío si no hay letras."""
    kinds = (unicodedata.bidirectional(c) for c in text)
    return next(("R" if k in ("R", "AL") else "L" for k in kinds if k in ("L", "R", "AL")), "")


def save(doc, dst: Path) -> None:
    """Guarda el documento; los párrafos y tablas en árabe o hebreo, de derecha a izquierda."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    def text_of(element) -> str:
        return "".join(t.text or "" for t in element.iter(qn("w:t")))

    body = doc.element.body
    for p in body.iter(qn("w:p")):
        if _direction(text_of(p)) != "R":
            continue
        # El orden de los elementos de w:pPr lo fija el formato: w:bidi va antes de estos.
        ppr, mark = p.get_or_add_pPr(), OxmlElement("w:bidi")
        after = [qn(f"w:{n}") for n in ("adjustRightInd", "snapToGrid", "spacing", "ind", "contextualSpacing", "jc", "outlineLvl", "rPr", "sectPr")]
        follower = next((child for child in ppr if child.tag in after), None)
        if follower is None:
            ppr.append(mark)
        else:
            follower.addprevious(mark)
        for r in p.iter(qn("w:r")):
            if _direction(text_of(r)) != "L":
                rpr = r.get_or_add_rPr()
                lang = rpr.find(qn("w:lang"))
                rtl = OxmlElement("w:rtl")
                rpr.append(rtl) if lang is None else lang.addprevious(rtl)
    for table in doc.tables:
        if _direction(text_of(table._tbl)) == "R":
            style = table._tbl.tblPr.find(qn("w:tblStyle"))
            mark = OxmlElement("w:bidiVisual")
            table._tbl.tblPr.insert(0, mark) if style is None else style.addnext(mark)
    doc.save(str(dst))
