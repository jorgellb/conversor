"""El documento de referencia que pandoc copia al escribir un .docx o un .odt: papel, márgenes e idioma.

El de serie no dice el tamaño del papel en el .docx (Word y LibreOffice ponen entonces el suyo, muchas veces el carta de
Estados Unidos) y en el .odt dice carta; y declara todo el texto en inglés, así que el corrector subrayaba cada palabra de
un documento en español. Aquí se pone el papel del original, o A4 si no lo dice, y el idioma del texto.
"""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, fields
from pathlib import Path

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
FO = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
STYLE = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
MAX_XML = 40 * 1024 * 1024
TWIPS = {"in": 1440, "cm": 1440 / 2.54, "mm": 144 / 2.54, "pt": 20, "pc": 240}
TOC_TITLES = {"es": "Índice", "en": "Contents", "fr": "Table des matières", "de": "Inhaltsverzeichnis", "it": "Indice", "pt": "Índice"}
REGIONS = {"es": "es-ES", "en": "en-US", "fr": "fr-FR", "de": "de-DE", "it": "it-IT", "pt": "pt-PT"}
COMMON = {"es": "el los las una con del por se", "en": "the and of to with is for this", "fr": "le les des une est dans et pour",
          "de": "der die und das ist nicht mit ein", "it": "il che di per una della sono gli", "pt": "os uma com não um dos ao são"}


@dataclass(frozen=True)
class Page:
    """Papel y márgenes en vigésimas de punto, la unidad de Word. Por defecto, A4 con márgenes de 2,5 cm."""

    width: int = 11906
    height: int = 16838
    top: int = 1417
    right: int = 1417
    bottom: int = 1417
    left: int = 1417

    def valid(self) -> bool:
        return (1440 <= self.width <= 31680 and 1440 <= self.height <= 31680 and min(self.top, self.right, self.bottom, self.left) >= 0
                and self.width - self.left - self.right >= 1440 and self.height - self.top - self.bottom >= 1440)


def _parse(zf: zipfile.ZipFile, name: str):
    from lxml import etree

    info = zf.getinfo(name)
    if info.file_size > MAX_XML:
        return None
    return etree.fromstring(zf.read(info), etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False))


def _or_a4(values: dict[str, int | None]) -> Page:
    """Lo que el original dice de verdad, y el resto de A4. Un tamaño disparatado se deja en A4."""
    page = Page(**{k: v for k, v in values.items() if v is not None})
    return page if page.valid() else Page()


def docx_page(document) -> Page:
    """La primera sección: un anexo apaisado al final no pone apaisado todo el documento."""
    section = next(document.iter(f"{{{W}}}sectPr"), None)
    values: dict[str, int | None] = {}
    if section is not None:
        for tag, names in (("pgSz", {"width": "w", "height": "h"}), ("pgMar", {k: k for k in ("top", "right", "bottom", "left")})):
            node = section.find(f"{{{W}}}{tag}")
            for key, attr in names.items() if node is not None else ():
                raw = node.get(f"{{{W}}}{attr}") or ""
                # Un margen negativo es, en Word, el mismo margen sin que lo empuje la cabecera.
                values[key] = abs(round(float(raw))) if re.fullmatch(r"-?\d+(\.\d+)?", raw) else None
    return _or_a4(values)


def odt_page_and_language(path: Path) -> tuple[Page, str]:
    """Papel de la página «Standard» de un .odt y el idioma de su texto («es-ES» o vacío)."""
    from lxml import etree

    def s(name: str) -> str:
        return f"{{{STYLE}}}{name}"

    try:
        with zipfile.ZipFile(path) as zf:
            root = _parse(zf, "styles.xml")
    except (etree.XMLSyntaxError, zipfile.BadZipFile, KeyError, OSError):
        root = None
    if root is None:
        return Page(), ""
    masters = list(root.iter(s("master-page")))
    master = next((m for m in masters if m.get(s("name")) == "Standard"), masters[0] if masters else None)
    layout = master.get(s("page-layout-name")) if master is not None else None
    props = next((p for pl in root.iter(s("page-layout")) if pl.get(s("name")) == layout
                  for p in pl.iter(s("page-layout-properties"))), None)
    values: dict[str, int | None] = {}
    if props is not None:
        for key in (f.name for f in fields(Page)):
            attr = f"page-{key}" if key in ("width", "height") else f"margin-{key}"
            m = re.fullmatch(r"([\d.]+)(in|cm|mm|pt|pc)", props.get(f"{{{FO}}}{attr}") or props.get(f"{{{FO}}}margin") or "")
            values[key] = round(float(m.group(1)) * TWIPS[m.group(2)]) if m else None
    text = next((t for d in root.iter(s("default-style")) if d.get(s("family")) == "paragraph" for t in d.iter(s("text-properties"))), None)
    language, country = (text.get(f"{{{FO}}}{k}") if text is not None else None for k in ("language", "country"))
    if not language or language == "none":
        return _or_a4(values), ""
    return _or_a4(values), language if not country or country == "none" else f"{language}-{country}"


def guess_language(text: str, default: str) -> str:
    """El idioma de un Markdown o un HTML que no lo dice, por sus palabras más corrientes; si no está claro, el de la página."""
    # Sin etiquetas ni lo de dentro de <script> y <style>, que está lleno de «for», «this» y «is».
    pieces = re.split(r"<(/?)(?:script|style)\b", text[:400_000], flags=re.I)
    visible = " ".join([pieces[0], *(t for slash, t in zip(pieces[1::2], pieces[2::2], strict=True) if slash)])
    words = re.findall(r"[^\W\d_]+", re.sub(r"<[^<>]*>", " ", visible)[:200_000].lower())
    counts = {lang: sum(words.count(w) for w in common.split()) for lang, common in COMMON.items()}
    best, second = sorted(counts.values(), reverse=True)[:2]
    code = max(counts, key=counts.get) if best >= 5 and best > 1.5 * second else default
    return REGIONS.get(code, REGIONS["es"])


# --- El documento de referencia --------------------------------------------------------------------------------------

BORDERS = "".join(f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>' for side in ("top", "left", "bottom", "right", "insideH", "insideV"))
# Pandoc lo añade sin fondo si la plantilla no lo trae: el código no se distinguía del texto más que por la letra.
CODE = ('<w:style w:type="paragraph" w:customStyle="1" w:styleId="SourceCode"><w:name w:val="Source Code"/><w:basedOn w:val="Normal"/>'
        '<w:link w:val="VerbatimChar"/><w:pPr><w:shd w:val="clear" w:color="auto" w:fill="F6F8FA"/><w:wordWrap w:val="off"/>'
        '<w:spacing w:before="120" w:after="200"/></w:pPr></w:style>')
TOC_STYLES = "".join(f'<w:style w:type="paragraph" w:styleId="TOC{n}"><w:name w:val="toc {n}"/><w:basedOn w:val="Normal"/><w:pPr>'
                     f'<w:spacing w:before="0" w:after="60"/><w:ind w:left="{240 * (n - 1)}"/></w:pPr></w:style>' for n in (1, 2, 3))


def _patch_docx(document: str, styles: str, page: Page, grid: bool) -> tuple[str, str]:
    orient = ' w:orient="landscape"' if page.width > page.height else ""
    size = (f'<w:pgSz w:w="{page.width}" w:h="{page.height}"{orient}/><w:pgMar w:top="{page.top}" w:right="{page.right}" '
            f'w:bottom="{page.bottom}" w:left="{page.left}" w:header="708" w:footer="708" w:gutter="0"/>')
    styles = styles.replace("</w:styles>", CODE + TOC_STYLES + "</w:styles>")
    if grid:
        styles = re.sub(r'(<w:style w:type="table" w:default="1" w:styleId="Table">.*?<w:tblInd [^>]*/>)',
                        rf"\1<w:tblBorders>{BORDERS}</w:tblBorders>", styles, count=1, flags=re.S)
    return document.replace("</w:sectPr>", size + "</w:sectPr>"), styles


def _patch_odt(styles: str, page: Page) -> str:
    values = {"fo:page-width": page.width, "fo:page-height": page.height, "fo:margin-top": page.top, "fo:margin-bottom": page.bottom,
              "fo:margin-left": page.left, "fo:margin-right": page.right}

    def props(m: re.Match) -> str:
        tag = m.group(0)
        for attr, twips in values.items():
            tag = re.sub(rf'{attr}="[^"]*"', f'{attr}="{twips / 1440:.4f}in"', tag)
        return re.sub(r'style:print-orientation="[^"]*"', f'style:print-orientation="{"landscape" if page.width > page.height else "portrait"}"', tag)

    return re.sub(r"<style:page-layout-properties\b[^>]*>", props, styles)


def patch(default: Path, dst: Path, page: Page, grid: bool = False) -> None:
    """Escribe en `dst` la plantilla de serie de pandoc (`default`, .docx u .odt) con el papel puesto."""
    with zipfile.ZipFile(default) as zf, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as out:
        parts = {i.filename: zf.read(i) for i in zf.infolist()}
        if default.suffix == ".docx":
            document, styles = _patch_docx(parts["word/document.xml"].decode(), parts["word/styles.xml"].decode(), page, grid)
            parts |= {"word/document.xml": document.encode(), "word/styles.xml": styles.encode()}
        else:
            parts["styles.xml"] = _patch_odt(parts["styles.xml"].decode(), page).encode()
        for name, data in parts.items():  # en su orden: «mimetype» va el primero y sin comprimir en un .odt
            out.writestr(name, data, zipfile.ZIP_STORED if name == "mimetype" else None)


def fill_toc(path: Path) -> None:
    """Escribe los títulos en el índice que pandoc deja vacío: Word lo rellena al abrirlo si se le dice que sí, pero en
    LibreOffice, Google Docs o el móvil se quedaba en blanco. Sigue siendo el índice de Word: al actualizarlo pone las páginas."""
    with zipfile.ZipFile(path) as zf:
        parts = {i.filename: zf.read(i) for i in zf.infolist()}
    document = parts["word/document.xml"].decode()
    field = re.search(r'<w:p><w:r>(<w:fldChar w:fldCharType="begin"[^>]*>)(<w:instrText[^>]*>TOC .*?</w:instrText>)'
                      r'(<w:fldChar w:fldCharType="separate" ?/>)(<w:fldChar w:fldCharType="end" ?/>)</w:r></w:p>', document)
    lines = []
    for m in re.finditer(r'<w:p><w:pPr><w:pStyle w:val="Heading([123])" ?/></w:pPr>(.*?)</w:p>', document, re.S):
        text = "".join(t if t is not None else " " for t in (
            None if x.group(1) is None else x.group(1) for x in re.finditer(r"<w:t(?: [^>]*)?>([^<]*)</w:t>|<w:tab ?/>|<w:br ?/>", m.group(2))))
        name = re.search(r'<w:bookmarkStart [^>]*w:name="([^"]*)"', m.group(2))
        run = f'<w:r><w:t xml:space="preserve">{text}</w:t></w:r>'
        if text.strip():
            lines.append((m.group(1), f'<w:hyperlink w:anchor="{name.group(1)}">{run}</w:hyperlink>' if name else run))
    if not field or not lines:
        return
    begin = "".join(f"<w:r>{part}</w:r>" for part in field.groups()[:3])
    toc = "".join(f'<w:p><w:pPr><w:pStyle w:val="TOC{level}"/></w:pPr>{begin if not n else ""}{line}</w:p>' for n, (level, line) in enumerate(lines[:2000]))
    parts["word/document.xml"] = (document[:field.start()] + toc + f"<w:p><w:r>{field.group(4)}</w:r></w:p>" + document[field.end():]).encode()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as out:
        for name, data in parts.items():
            out.writestr(name, data)
