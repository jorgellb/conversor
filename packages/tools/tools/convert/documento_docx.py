"""El documento de Docling en un DOCX que se parece al PDF y se puede editar (pdf-a-word, pdf-a-odt y pdf-a-rtf).

Docling pone la estructura (títulos, párrafos, listas, tablas e imágenes, en orden) y las letras del PDF (letras.py) el
aspecto: papel y márgenes, tipo y tamaño de letra, negrita, cursiva, color, enlaces, alineación y espacio entre párrafos.
El texto fluye: no es una copia de la posición de cada línea, que es lo que hace el modo «fiel».
"""
from __future__ import annotations

import io
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from billiard.exceptions import SoftTimeLimitExceeded

from tools.base import xml_text
from tools.convert.letras import Line, Look, PdfText, matched, runs

log = logging.getLogger("worker")

LEADERS = ".·…_"  # los puntos que llevan de un título del índice a su página
PAGE_NUMBER = re.compile(r"(?<![^\W_])(?:\d{1,4}|[ivxlc]{1,6})$", re.I)
NUMBERED = re.compile(r"^(\d{1,2}(?:\.\d{1,2})*)\.?\s")
AMOUNT = re.compile(r"^[-–−+(]*\s*(?:[€$£]\s*)?\d[\d.,\s]*(?:€|%|\$|£|EUR|USD)?\)?$")
A4 = (595.3, 841.9)
MAX_SIDE = 1250.0  # algo más que un A3: un PDF hecho con una foto puede medir varios metros
BLOCK_GAP = 6.0


@dataclass
class Page:
    """Papel y zona de texto de una página, en puntos del DOCX."""

    width: float
    height: float
    scale: float
    left: float = 0.0
    right: float = 0.0
    top: float = 0.0
    bottom: float = 0.0
    lowest: float = 0.0  # hasta dónde baja lo que hay en ella
    items: list = field(default_factory=list)  # (izquierda, derecha, número de líneas) de cada bloque de texto

    @property
    def text_width(self) -> float:
        return self.right - self.left


def index_entry(text: str, table: bool = False) -> tuple[str, str] | None:
    """Título y página de una fila de índice («1.1. Métodos ........ 7»); en una tabla (`table`), también sin puntos. Se mira
    desde el final, una sola vez: con una expresión regular, una línea de miles de puntos no acabaría nunca."""
    page = PAGE_NUMBER.search(text, max(0, len(text) - 8))
    if page is None:
        return None
    before = text[: page.start()].rstrip()
    title = before.rstrip(LEADERS)
    dots = len(before) - len(title)
    title = title.rstrip()
    if title and (dots >= 4 or table and page[0].isdigit() and (dots or len(before) < page.start()) and not title[-1].isdigit()):
        return title, page[0]
    return None


def _light(color: int) -> float:
    return (0.299 * (color >> 16) + 0.587 * (color >> 8 & 255) + 0.114 * (color & 255)) / 255


class Layout:
    """Lo que se ve en la página y no está en el texto: colores, imágenes y columnas de una tabla."""

    def __init__(self, doc, letters: PdfText | None, dpi: int):
        self.doc, self.letters, self.dpi = doc, letters, dpi
        self.image: tuple[int, object] | None = None

    def _page_image(self, page_no: int):
        """La página a 72 ppp, para mirar sus colores."""
        if self.image is None or self.image[0] != page_no:
            self.image = (page_no, self.letters.pdf[page_no - 1].render(scale=1).to_pil().convert("RGB"))
        return self.image[1]

    def _paper(self, page_no: int) -> int | None:
        """El color de fondo de la página, si es liso y no es blanco: el que hay en casi todo su borde."""
        image = self._page_image(page_no)
        w, h = image.size
        edge = [image.crop(box) for box in ((2, 2, w - 2, 4), (2, h - 4, w - 2, h - 2), (2, 2, 4, h - 2), (w - 4, 2, w - 2, h - 2))]
        colors: Counter = Counter()
        for part in edge:
            colors.update(part.get_flattened_data())
        if not colors:
            return None
        (red, green, blue), count = colors.most_common(1)[0]
        return red << 16 | green << 8 | blue if count > 0.6 * colors.total() and min(red, green, blue) < 250 else None

    def _crop(self, page_no: int, box: tuple[float, float, float, float]):
        """Un trozo de la página, a la resolución pedida; `box` en puntos del PDF."""
        page = self.letters.pdf[page_no - 1]
        width, height = page.get_size()
        l, b, r, t = box
        l, b, r, t = max(0.0, l), max(0.0, b), min(width, r), min(height, t)
        if r - l < 1 or t - b < 1:
            return None
        scale = min(self.dpi / 72, 5000 / max(r - l, t - b))
        return page.render(scale=scale, crop=(l, b, width - r, height - t)).to_pil().convert("RGB")

    def _fill(self, page_no: int, box: tuple[float, float, float, float]) -> int | None:
        """Color de fondo de una celda, si no es blanco."""
        image = self._page_image(page_no)
        l, b, r, t = box
        x0, y0, x1, y1 = max(0, int(l) - 2), max(0, int(image.height - t) - 2), min(image.width, int(r) + 3), min(image.height, int(image.height - b) + 3)
        if x1 <= x0 or y1 <= y0:
            return None
        colours = Counter(image.crop((x0, y0, x1, y1)).get_flattened_data())
        (red, green, blue), count = colours.most_common(1)[0]
        color = red << 16 | green << 8 | blue
        return color if count > 0.3 * colours.total() and _light(color) < 0.97 else None

    def _widths(self, data, page_no: int, left: float, right: float, total: float, scale: float = 1.0) -> list[float]:
        """Ancho de cada columna, por dónde está su texto en el PDF, hasta sumar `total`."""
        height = self.doc.pages[page_no].size.height
        starts, ends = {}, {}
        for cell in data.table_cells:
            if cell.bbox is not None and cell.end_col_offset_idx - cell.start_col_offset_idx == 1 and cell.text.strip():
                box, c = cell.bbox.to_bottom_left_origin(page_height=height), cell.start_col_offset_idx
                starts[c] = min(starts.get(c, 1e9), box.l * scale)
                ends[c] = max(ends.get(c, 0.0), box.r * scale)
        if len(starts) < data.num_cols:
            return [total / data.num_cols] * data.num_cols
        aligned = self._alignments(data, page_no)
        pad = min(12.0, max(2.0, starts[0] - left))
        edges = [left]
        for c in range(1, data.num_cols):
            edge = (ends[c - 1] + starts[c]) / 2
            if c not in aligned and starts[c] - pad >= ends[c - 1]:  # su texto empieza junto al borde
                edge = starts[c] - pad
            elif aligned.get(c - 1, ("",))[0] == "right" and ends[c - 1] + pad <= starts[c]:
                edge = ends[c - 1] + pad
            edges.append(edge)
        edges.append(right)
        widths = [max(14.0, b - a) for a, b in zip(edges, edges[1:], strict=False)]
        return [w * total / sum(widths) for w in widths]

    def _alignments(self, data, page_no: int) -> dict[int, tuple[str, float, float]]:
        """Alineación de cada columna y sus bordes, por lo que comparten sus celdas."""
        height = self.doc.pages[page_no].size.height
        columns: dict[int, list] = {}
        amounts: dict[int, bool] = {}
        for cell in data.table_cells:
            if cell.bbox is not None and cell.text.strip() and not cell.column_header and cell.end_col_offset_idx - cell.start_col_offset_idx == 1:
                columns.setdefault(cell.start_col_offset_idx, []).append(cell.bbox.to_bottom_left_origin(page_height=height))
                amounts[cell.start_col_offset_idx] = amounts.get(cell.start_col_offset_idx, True) and bool(AMOUNT.match(cell.text.strip()))
        out = {}
        for c, boxes in columns.items():
            spread = {"left": max(x.l for x in boxes) - min(x.l for x in boxes), "right": max(x.r for x in boxes) - min(x.r for x in boxes),
                      "center": max(x.l + x.r for x in boxes) / 2 - min(x.l + x.r for x in boxes) / 2}
            best = min(spread, key=spread.get)
            if len(boxes) > 1 and spread["left"] > (spread[best] + 0.3 if amounts[c] else 2 * spread[best] + 3) and spread[best] < 6:
                out[c] = (best, max(x.r for x in boxes), (boxes[0].l + boxes[0].r) / 2)
        return out


class Writer(Layout):
    def __init__(self, doc, letters: PdfText | None, dpi: int):
        from docx import Document

        super().__init__(doc, letters, dpi)
        self.out = Document()
        self.into = self.out  # dónde se escribe: el documento o una celda
        self.body = letters.body() if letters else Look("Calibri", 11.0)
        self.pages = self._geometry()
        self.section_size: tuple[int, int] | None = None
        self.last: tuple[int, float, float, float, bool, object] | None = None  # página, derecha, abajo, centro, una línea y párrafo
        self.current: int | None = None
        self.break_next = False  # el original acaba la página antes de llenarla
        self.open_table: tuple | None = None  # tabla que puede seguir en la página siguiente
        self._styles()

    # --- Página y estilos ---

    def _box(self, prov) -> tuple[float, float, float, float]:
        page = self.pages[prov.page_no]
        box = prov.bbox.to_bottom_left_origin(page_height=self.doc.pages[prov.page_no].size.height)
        return tuple(v * page.scale for v in (box.l, box.b, box.r, box.t))

    def lines(self, item) -> list[Line]:
        return self.letters.item_lines(item, self.doc) if self.letters else []

    def _geometry(self) -> dict[int, Page]:
        from docling_core.types.doc import TextItem

        self.pages = {}
        for no, page in self.doc.pages.items():
            width, height = page.size.width or A4[0], page.size.height or A4[1]
            scale = A4[1] / max(width, height) if max(width, height) > MAX_SIDE else 1.0
            self.pages[no] = Page(width * scale, height * scale, scale)
        by_size: dict[tuple[int, int], list[tuple[float, float, float, float]]] = {}
        for item, _ in self.doc.iterate_items():
            for prov in getattr(item, "prov", None) or []:
                if prov.page_no not in self.pages:
                    continue
                page, box = self.pages[prov.page_no], self._box(prov)
                if (box[2] - box[0]) * (box[3] - box[1]) > 0.8 * page.width * page.height:
                    continue
                by_size.setdefault((round(page.width), round(page.height)), []).append(box)
                page.lowest = min(page.lowest or page.height, box[1])
                if isinstance(item, TextItem):
                    page.items.append((box[0], box[2], max(1, round((box[3] - box[1]) / (1.25 * self.body.size)))))
        for page in self.pages.values():
            boxes = by_size.get((round(page.width), round(page.height)), [])
            side = min(page.width, page.height)
            low, high = 0.05 * side, 0.18 * side
            page.left = min(high, max(low, min((b[0] for b in boxes), default=0.12 * side)))
            page.right = page.width - min(high, max(low, page.width - max((b[2] for b in boxes), default=0.88 * page.width)))
            page.top = min(high, max(low, page.height - max((b[3] for b in boxes), default=page.height)))
            page.bottom = min(0.12 * side, max(low, min((b[1] for b in boxes), default=0)))
        return self.pages

    def _styles(self) -> None:
        from docx.oxml.ns import qn
        from docx.shared import Pt

        styles = self.out.styles
        for name in ("Normal", "Title", *(f"Heading {n}" for n in range(1, 7))):
            style = styles[name]
            style.font.name = self.body.family
            fonts = style.element.rPr.rFonts
            for attribute in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):  # mandarían sobre el nombre
                fonts.attrib.pop(qn(f"w:{attribute}"), None)
            fonts.set(qn("w:cs"), self.body.family)
            border = style.element.pPr.find(qn("w:pBdr")) if style.element.pPr is not None else None
            if border is not None:
                style.element.pPr.remove(border)
        styles["Normal"].font.size = Pt(self.body.size)
        styles["Normal"].paragraph_format.space_after = Pt(0)
        styles["Normal"].paragraph_format.line_spacing = 1.0

    def open_page(self, page_no: int) -> None:
        """Una sección nueva cuando cambia el papel o su orientación."""
        from docx.enum.section import WD_ORIENT, WD_SECTION
        from docx.oxml.ns import qn
        from docx.shared import Pt

        page = self.pages[page_no]
        size = (round(page.width), round(page.height))
        previous = self.pages.get(self.current) if self.current != page_no else None
        self.current = page_no
        if self.section_size == size or self.section_size and abs(size[0] - self.section_size[0]) + abs(size[1] - self.section_size[1]) < 6:
            if previous is not None and previous.lowest - previous.bottom > 0.25 * (previous.height - previous.top - previous.bottom):
                self.break_next = True
            return
        section = self.out.sections[0] if self.section_size is None else self.out.add_section(WD_SECTION.NEW_PAGE)
        if self.section_size is not None:  # python-docx deja un párrafo vacío, que tras una página llena daría otra en blanco
            holder = self.out.element.body.findall(qn("w:p"))[-1]
            before = holder.getprevious()
            if before is not None and before.tag == qn("w:p") and before.find(f".//{qn('w:sectPr')}") is None:
                before.get_or_add_pPr().append(holder.pPr.find(qn("w:sectPr")))
                holder.getparent().remove(holder)
        self.section_size = size
        section.page_width, section.page_height = Pt(page.width), Pt(page.height)
        section.orientation = WD_ORIENT.LANDSCAPE if page.width > page.height else WD_ORIENT.PORTRAIT
        section.left_margin, section.right_margin = Pt(page.left), Pt(page.width - page.right)
        section.top_margin, section.bottom_margin = Pt(page.top), Pt(page.bottom)

    # --- Texto ---

    def _new_paragraph(self, style: str | None = None):
        return self.into.add_paragraph(style=style)

    def _gap(self, distance: float) -> float:
        """Espacio que se deja entre dos bloques que en el PDF están a esa distancia."""
        return max(0.0, min(30.0, distance))

    def _backdrop(self, paragraph, item) -> bool:
        """Pone al párrafo el color que tiene detrás; verdadero si es oscuro y el texto puede ir en claro."""
        return False

    def paragraph(self, style: str | None = None):
        paragraph = self._new_paragraph(style)
        if self.break_next:
            paragraph.paragraph_format.page_break_before, self.break_next = True, False
        return paragraph

    def _run(self, paragraph, text: str, look: Look | None, base: Look, dark: bool = False) -> None:
        from docx.opc.constants import RELATIONSHIP_TYPE
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Pt, RGBColor

        run = paragraph.add_run(xml_text(text))
        if look is None:
            return
        font = run.font
        if not look.family:  # de un OCR solo se sabe el tamaño
            if look.size > 1.2 * self.body.size:
                font.size = Pt(min(96.0, look.size))
            return
        if look.family != base.family:
            font.name = look.family
        if look.size and abs(look.size - base.size) >= 0.5:
            font.size = Pt(max(5.0, min(96.0, look.size)))
        if look.bold != base.bold:
            font.bold = look.bold
        if look.italic:
            font.italic = True
        if look.raised:
            font.superscript = True
        # Un texto claro sobre un fondo de color que no se copia no se vería.
        if look.color != base.color and (dark or _light(look.color) < 0.8):
            font.color.rgb = RGBColor(look.color >> 16, look.color >> 8 & 255, look.color & 255)
        if look.link:
            link = OxmlElement("w:hyperlink")
            link.set(qn("r:id"), paragraph.part.relate_to(look.link, RELATIONSHIP_TYPE.HYPERLINK, is_external=True))
            paragraph._p.append(link)
            link.append(run._r)

    def write(self, paragraph, text: str, lines: list[Line], base: Look, dark: bool = False) -> None:
        """El texto con su aspecto; un hueco grande dentro de una línea («Fdo.: …      Fdo.: …») es un tabulador."""
        pairs = matched(text, lines) or []
        stops = []
        letters = list(text)
        for (i, a), (j, b) in zip(pairs, pairs[1:], strict=False):
            if j > i + 1 and b.l - a.r > 3 * a.look.size and a.b < (b.b + b.t) / 2 < a.t:
                space = next((k for k in range(i + 1, j) if text[k].isspace()), None)
                if space is not None:
                    letters[space] = "\t"
                    stops.append(b.l)
        pieces = runs(text, lines) or [(text, None)]
        at = 0
        for k, (piece, look) in enumerate(pieces):
            own = "".join(letters[at: at + len(piece)])
            at += len(piece)
            if k + 1 < len(pieces) and look is not None and pieces[k + 1][1].raised:
                own = own.rstrip()  # la llamada de una nota va pegada a su palabra
            self._run(paragraph, own, look, base, dark)
        if stops:
            page = self.pages[self.last[0]] if self.last else None
            for stop in stops:
                if page and stop * page.scale > page.left:
                    self._tab(paragraph, stop * page.scale - page.left)

    def _tab(self, paragraph, position: float, right: bool = False, dots: bool = False) -> None:
        from docx.enum.text import WD_TAB_ALIGNMENT, WD_TAB_LEADER
        from docx.shared import Pt

        paragraph.paragraph_format.tab_stops.add_tab_stop(Pt(round(position, 1)), WD_TAB_ALIGNMENT.RIGHT if right else WD_TAB_ALIGNMENT.LEFT,
                                                          WD_TAB_LEADER.DOTS if dots else WD_TAB_LEADER.SPACES)

    def _place(self, paragraph, page: Page, spans: list[tuple[float, float]], count: int) -> None:
        """Alineación y sangría, por dónde caen las líneas dentro de la zona de texto."""
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Pt

        if not spans:
            return
        left, right = min(a for a, _ in spans), max(b for _, b in spans)
        middle = (page.left + page.right) / 2
        siblings = [n for a, _, n in page.items if abs(a - left) < 3]
        ragged = right - left < 0.9 * page.text_width if len(spans) == 1 else max(a for a, _ in spans) - left > 6
        if ragged and left > page.left + 12 and all(abs((a + b) / 2 - middle) < 4 for a, b in spans):
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif left > page.left + 0.3 * page.text_width and all(abs(b - page.right) < 4 for _, b in spans) and len(siblings) <= 1:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        elif len(spans) >= 3 and all(right - b < 2.5 for _, b in spans[:-1]):
            paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        elif count == 1 and left > page.left + 20 and max(siblings, default=1) == 1:
            # Un bloque corto a la derecha (el destinatario de una carta); no una columna, que aquí se lee seguida.
            paragraph.paragraph_format.left_indent = Pt(round(left - page.left, 1))

    def text(self, item, text: str, style: str | None, base: Look, heading: bool = False) -> None:
        from docx.shared import Pt

        prov = item.prov[0] if item.prov else None
        lines = self.lines(item)
        index = index_entry(text) if not heading else None
        if prov is None:
            self.write(self.paragraph(style), text, lines, base)
            self.last = None
            return
        page_no, page = prov.page_no, self.pages[prov.page_no]
        left, bottom, right, top = self._box(prov)
        spans = [(x.l * page.scale, x.r * page.scale) for x in lines] or [(left, right)]
        single = len(lines) <= 1 and top - bottom < 2 * self.body.size
        middle = (top + bottom) / 2
        row = self.last is not None and self.last[4] and single and not heading and style is None and self.last[0] == page_no \
            and abs(middle - self.last[3]) < 0.5 * self.body.size and left > self.last[1] + 1
        if row:  # etiqueta y valor en la misma línea
            paragraph = self.last[5]
            if left - self.last[1] < 1.5 * self.body.size:
                paragraph.add_run(" ")
                self.write(paragraph, text, lines, base)
                self.last = (page_no, right, self.last[2], self.last[3], True, paragraph)
                return
            aligned = sum(abs(b - right) < 1.5 for _, b, _ in page.items) > 1 >= sum(abs(a - left) < 1.5 for a, _, _ in page.items)
            self._tab(paragraph, (right if aligned else left) - page.left, right=aligned)
            paragraph.add_run("\t")
            self.write(paragraph, text, lines, base)
            self.last = (page_no, right, self.last[2], self.last[3], True, paragraph)
            return
        paragraph = self.paragraph(style)
        gap = BLOCK_GAP
        if self.last is not None and self.last[0] == page_no and self.last[2] >= top - 2:
            gap = self._gap(self.last[2] - top - 0.25 * self.body.size)
        elif heading:
            gap = 12.0
        paragraph.paragraph_format.space_before, paragraph.paragraph_format.space_after = Pt(round(gap, 1)), Pt(0)
        self.last = (page_no, right, bottom, middle, single, paragraph)
        if index:
            self.index_row(paragraph, *index, page)
            return
        self.write(paragraph, text, lines, base, self._backdrop(paragraph, item))
        if style is None or heading:
            self._place(paragraph, page, spans, max(1, len(lines)))

    def index_row(self, paragraph, text: str, number: str, page: Page) -> None:
        from docx.shared import Pt

        numbered = NUMBERED.match(text)
        depth = numbered.group(1).count(".") if numbered else 0
        paragraph.paragraph_format.left_indent = Pt(12 * depth)
        self._tab(paragraph, page.text_width, right=True, dots=True)
        paragraph.add_run(f"{xml_text(text)}\t{number}")

    # --- Imágenes y tablas ---

    def picture(self, item) -> None:
        from docx.shared import Pt

        prov = item.prov[0] if item.prov else None
        image = None
        if prov is not None and self.letters:
            box = prov.bbox.to_bottom_left_origin(page_height=self.doc.pages[prov.page_no].size.height)
            image = self._crop(prov.page_no, (box.l, box.b, box.r, box.t))
        image = image or item.get_image(self.doc)
        if image is None:
            return
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        buffer.seek(0)
        if prov is None:
            self.out.add_picture(buffer, width=Pt(min(430, image.width * 0.75)))
            return
        page = self.pages[prov.page_no]
        left, bottom, right, top = self._box(prov)
        tallest = page.height - page.top - page.bottom - 20
        width = min(right - left, page.text_width, (right - left) * tallest / max(1.0, top - bottom))
        paragraph = self.paragraph()
        paragraph.add_run().add_picture(buffer, width=Pt(width))
        paragraph.paragraph_format.space_before = paragraph.paragraph_format.space_after = Pt(BLOCK_GAP)
        self._place(paragraph, page, [(left, right)], 1)
        self.last = (prov.page_no, right, bottom, bottom, False, paragraph)

    def _pitch(self, data, page_no: int) -> float:
        """Alto de una fila de una línea: lo que hay entre las dos más juntas."""
        rows: dict[int, list[float]] = {}
        for cell in data.table_cells:
            if cell.bbox is not None and cell.text.strip() and cell.end_row_offset_idx - cell.start_row_offset_idx == 1:
                rows.setdefault(cell.start_row_offset_idx, []).append((cell.bbox.t + cell.bbox.b) / 2 * self.pages[page_no].scale)
        middles = [sum(v) / len(v) for _, v in sorted(rows.items())]
        return min(40.0, max(10.0, min((abs(a - b) for a, b in zip(middles, middles[1:], strict=False)), default=0.0)))

    def table(self, item) -> None:
        from docling_core.types.doc import DocItemLabel
        from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Pt

        data = item.data
        prov = item.prov[0] if item.prov else None
        if not data.num_rows or not data.num_cols:
            return
        if item.label == DocItemLabel.DOCUMENT_INDEX and prov is not None:
            self.index_table(item, self.pages[prov.page_no])
            return
        heads = {cell.start_row_offset_idx for cell in data.table_cells if cell.column_header}
        header = [" ".join(c.text.split()) for c in data.table_cells if c.column_header]
        table, skip = self._continued(prov, data, header, heads) if prov else (None, 0)
        first = 0
        if table is None:
            if self.break_next:
                self.paragraph()
            table = self.into.add_table(rows=data.num_rows, cols=data.num_cols)
            table.style = "Table Grid"
            self._cell_margins(table)
        else:
            first = len(table.rows) - skip
            for _ in range(data.num_rows - skip):
                table.add_row()
        body, page = self.body, self.pages[prov.page_no] if prov else None
        alignments = self._alignments(data, prov.page_no) if prov else {}
        if prov is not None:
            left, bottom, right, top = self._box(prov)
            if self.last is not None and self.last[0] == prov.page_no and self.last[2] > top and self.last[5] is not None:
                self.last[5].paragraph_format.space_after = Pt(round(self._gap(self.last[2] - top), 1))
            rows = list(table.rows)[first + skip:]
            for row in rows:
                row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
                row.height_rule, row.height = WD_ROW_HEIGHT_RULE.AT_LEAST, Pt(self._pitch(data, prov.page_no))
            table.autofit = False
            widths = self._widths(data, prov.page_no, left, right, min(right - left, page.text_width), page.scale)
            for column, width in zip(table.columns, widths, strict=True):
                if not first:
                    column.width = Pt(width)
            for row in rows:
                for cell, width in zip(row.cells, widths, strict=True):
                    cell.width = Pt(width)
        grid = [row.cells for row in table.rows]
        for source in data.table_cells:
            r, c, r_end, c_end = source.start_row_offset_idx, source.start_col_offset_idx, source.end_row_offset_idx, source.end_col_offset_idx
            if r >= data.num_rows or c >= data.num_cols or r < skip:
                continue
            cell = grid[first + r][c]
            if r_end - r > 1 or c_end - c > 1:
                cell = cell.merge(grid[first + min(r_end, data.num_rows) - 1][min(c_end, data.num_cols) - 1])
            text = source.text.strip()
            lines, fill = [], None
            if self.letters and prov is not None and source.bbox is not None:
                box = source.bbox.to_bottom_left_origin(page_height=self.doc.pages[prov.page_no].size.height)
                lines = self.letters.lines(prov.page_no, (box.l, box.b, box.r, box.t))
                fill = self._fill(prov.page_no, (box.l, box.b, box.r, box.t))
            if fill is not None:
                shade = OxmlElement("w:shd")
                for name, value in (("val", "clear"), ("color", "auto"), ("fill", f"{fill:06X}")):
                    shade.set(qn(f"w:{name}"), value)
                cell._tc.get_or_add_tcPr().append(shade)
            paragraph = cell.paragraphs[0]
            if text:
                self.last = None
                self.write(paragraph, text, lines, body, dark=fill is not None and _light(fill) < 0.6)
            if source.column_header and not lines:
                for run in paragraph.runs:
                    run.font.bold = True
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            side, edge, middle = alignments.get(c, ("", 0.0, 0.0))
            if source.column_header and side and source.bbox is not None:  # la cabecera, solo si también está así
                box = source.bbox
                side = side if abs((box.r if side == "right" else (box.l + box.r) / 2) - (edge if side == "right" else middle)) < 4 else ""
            if side == "right" or not prov and AMOUNT.match(text):
                paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            elif side == "center":
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for r in range(data.num_rows if not first else 0):
            if r not in heads:
                break
            mark = OxmlElement("w:tblHeader")
            mark.set(qn("w:val"), "true")
            table.rows[r]._tr.get_or_add_trPr().append(mark)
        if first:
            self._join_split_row(table, first + skip)
            paragraph = self.open_table[3]
        else:  # Word necesita un párrafo entre dos tablas, o las une.
            paragraph = self._new_paragraph()
            paragraph.paragraph_format.line_spacing = Pt(2)
        self.open_table = (prov.page_no if prov else 0, table, header, paragraph)
        self.last = (prov.page_no, right, self._box(prov)[1] - 6, 0.0, False, paragraph) if prov is not None else None

    def _continued(self, prov, data, header: list[str], heads: set[int]) -> tuple:
        """La tabla de la página anterior, si esta es su continuación (la misma cabecera, o las mismas columnas y ninguna), y
        cuántas filas de cabecera se repiten."""
        if self.open_table is None:
            return None, 0
        page_no, table, before, _ = self.open_table
        top = self.pages[prov.page_no].height - self._box(prov)[3]
        same = before == header if header else len(table.columns) == data.num_cols
        if page_no != prov.page_no - 1 or len(table.columns) != data.num_cols or not same or top > 0.25 * self.pages[prov.page_no].height:
            return None, 0
        return table, max(heads) + 1 if heads else 0

    @staticmethod
    def _join_split_row(table, at: int) -> None:
        """Una fila partida entre dos páginas («Madrigal de las» y «Altas Torres»): lo de abajo vuelve a su celda."""
        rows = table.rows
        above, below = rows[at - 1].cells, rows[at].cells
        written = [i for i, cell in enumerate(below) if cell.text.strip()]
        if len(written) == 1 and len(above) > 2 and all(cell.text.strip() for cell in above):
            source, target = below[written[0]].paragraphs[0], above[written[0]].paragraphs[0]
            target.add_run(" ")
            for run in source.runs:
                target._p.append(run._r)
            rows[at]._tr.getparent().remove(rows[at]._tr)

    def _cell_margins(self, table, points: float = 4.0) -> None:
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        margins = OxmlElement("w:tblCellMar")
        for side in ("left", "right"):
            margin = OxmlElement(f"w:{side}")
            margin.set(qn("w:w"), str(round(points * 20)))
            margin.set(qn("w:type"), "dxa")
            margins.append(margin)
        look = table._tbl.tblPr.find(qn("w:tblLook"))
        look.addprevious(margins) if look is not None else table._tbl.tblPr.append(margins)

    def index_table(self, item, page: Page) -> None:
        """Un índice que Docling ve como tabla: cada fila es un título y su página."""
        rows: dict[int, dict[int, str]] = {}
        for cell in item.data.table_cells:
            if cell.text.strip():
                rows.setdefault(cell.start_row_offset_idx, {})[cell.start_col_offset_idx] = cell.text.strip()
        for r in sorted(rows):
            text = " ".join(rows[r][c] for c in sorted(rows[r]))
            found = index_entry(text, table=True)
            paragraph = self.paragraph()
            if found:
                self.index_row(paragraph, *found, page)
            else:
                paragraph.add_run(xml_text(text))
        self.last = None

    # --- Documento ---

    def item(self, item) -> None:
        from docling_core.types.doc import DocItemLabel, PictureItem, TableItem, TextItem

        if isinstance(item, TableItem):
            self.table(item)
        elif isinstance(item, PictureItem):
            self.open_table = None
            self.picture(item)
        elif isinstance(item, TextItem):
            text = xml_text(item.text).strip()
            if not text or item.label in (DocItemLabel.PAGE_HEADER, DocItemLabel.PAGE_FOOTER):
                return
            self.open_table = None
            if item.label in (DocItemLabel.TITLE, DocItemLabel.SECTION_HEADER):
                numbered = NUMBERED.match(text)
                level = 0 if item.label == DocItemLabel.TITLE else min(6, numbered.group(1).count(".") + 1) if numbered else 1
                base = Look(self.body.family, 0.0, True, False, -1)
                self.text(item, text, "Title" if level == 0 else f"Heading {level}", base, heading=True)
            elif item.label == DocItemLabel.LIST_ITEM:
                marker = xml_text(getattr(item, "marker", "") or "").strip()
                if not getattr(item, "enumerated", False):
                    self.text(item, text, "List Bullet", self.body)
                else:
                    # El número del original («3.», «b)»): la numeración de Word empezaría otra vez o seguiría de otra lista.
                    self.text(item, f"{marker} {text}" if marker else text, "List Paragraph" if marker else "List Number", self.body)
            else:
                self.text(item, text, None, self.body)

    def build(self, dst: Path) -> Path:
        for item, _ in self.doc.iterate_items():
            prov = getattr(item, "prov", None)
            if prov and prov[0].page_no in self.pages:
                self.open_page(prov[0].page_no)
            self.item(item)
        self.out.save(dst)
        return dst


def docx_from_document(doc, dst: Path, src: Path | None = None, dpi: int = 150, words: dict | None = None, scenery: bool = True) -> Path:
    """`src`: el PDF del que sale el documento; sin él, solo la estructura. `words`: las palabras del OCR. `scenery`: si las
    diapositivas llevan su fondo pintado."""
    if src is None:
        return Writer(doc, None, dpi).build(dst)
    from tools.convert.documento_diapositivas import SlideWriter
    from tools.convert.estructura import is_deck

    with PdfText(src, words) as letters:
        if is_deck(doc, letters):
            try:
                return SlideWriter(doc, letters, dpi, scenery).build(dst)
            except SoftTimeLimitExceeded:
                raise
            except Exception:  # noqa: BLE001 - mejor escrita como un informe que sin escribir
                log.warning("presentación escrita como un documento corriente", exc_info=True)
        return Writer(doc, letters, dpi).build(dst)
