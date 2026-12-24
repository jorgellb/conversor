"""Una presentación en Word (pdf-a-word, pdf-a-odt y pdf-a-rtf; D-385): cada diapositiva empieza en su página, con su fondo, y
lo que está lado a lado (dos columnas, unas fichas, un gráfico con su texto) sigue así, en tablas sin bordes.

En una diapositiva el sitio es parte de lo que se dice; escrita de arriba abajo, como un informe, se deshace en escalera y se
mezcla con la siguiente. El texto sigue siendo de Word: se corrige, crece y empuja a lo que tiene debajo."""
from __future__ import annotations

import io
from collections import Counter
from copy import copy
from dataclasses import dataclass, field
from pathlib import Path

from tools.convert.documento_docx import NUMBERED, Page, Writer, _light
from tools.convert.letras import Line, Look, PdfText, drawings

GUTTER = 9.0  # hueco entre dos columnas, para una diapositiva de 540 de alto
PAD = 5.0  # entre el borde de una celda y su texto
TIGHT = 0.85  # lo que se deja de cada hueco en una diapositiva llena: la letra de Word puede ocupar algo más
MAX_DEPTH = 3
WHITE = 0xFFFFFF


@dataclass
class Block:
    """Un elemento de Docling o una ficha: un recuadro de color con lo que tiene dentro."""

    item: object
    l: float
    b: float
    r: float
    t: float
    shade: int | None = None
    inside: list[Block] = field(default_factory=list)


def bands(blocks: list[Block]) -> list[list[Block]]:
    """Franjas de arriba abajo: entre dos cabe una línea horizontal sin cortar ningún bloque."""
    out: list[list[Block]] = []
    bottom = 0.0
    for block in sorted(blocks, key=lambda x: -x.t):
        if out and block.t > bottom + min(3.0, 0.25 * (block.t - block.b)):
            out[-1].append(block)
            bottom = min(bottom, block.b)
        else:
            out.append([block])
            bottom = block.b
    return out


def _gaps(band: list[Block], least: float) -> list[tuple[float, float]]:
    """Huecos verticales de una franja."""
    ordered = sorted(band, key=lambda x: x.l)
    out, edge = [], ordered[0].r
    for block in ordered[1:]:
        if block.l - edge >= least:
            out.append((edge, block.l))
        edge = max(edge, block.r)
    return out


def _narrowed(gaps: list[tuple[float, float]], band: list[Block], least: float) -> list[tuple[float, float]] | None:
    """Los mismos huecos después de otra franja, o None si algo de ella los tapa."""
    out = []
    for low, high in gaps:
        for block in band:
            if block.r <= low or block.l >= high:
                continue
            if block.l <= low and block.r >= high or block.l > low and block.r < high:
                return None
            low, high = (block.r, high) if block.l <= low else (low, block.l)
        if high - low < least:
            return None
        out.append((low, high))
    return out


@dataclass
class Grid:
    """Bloques que van lado a lado: las franjas que ocupan y los huecos entre sus columnas."""

    rows: list[list[Block]]
    gaps: list[tuple[float, float]]

    def columns(self, blocks: list[Block]) -> list[list[Block]]:
        out: list[list[Block]] = [[] for _ in range(len(self.gaps) + 1)]
        for block in blocks:
            out[sum((block.l + block.r) / 2 > (low + high) / 2 for low, high in self.gaps)].append(block)
        return out


def arrange(blocks: list[Block], least: float, middle: float = -1.0) -> list[Block | Grid]:
    """Lo que hay en una zona, de arriba abajo: bloques sueltos y zonas con columnas. Una ficha sola es una zona de una.
    `middle`: el centro de la zona, donde va un título centrado."""
    rows = bands(blocks)
    parts: list[list[Block] | Grid] = []
    i = 0
    while i < len(rows):
        gaps = _gaps(rows[i], least)
        if not gaps:
            parts.append(rows[i])
            i += 1
            continue
        used, i = [rows[i]], i + 1
        while i < len(rows):
            narrowed = _narrowed(gaps, rows[i], least)
            if narrowed is None or _after(rows[i], used[-1], gaps[0][0]):
                break
            gaps = narrowed
            used.append(rows[i])
            i += 1
        # Lo de encima también es de una columna si está a la derecha del primer hueco («Rapidez», junto a un título más bajo).
        above, spare, last = [], gaps, 0
        for part in reversed(parts):
            narrowed = None if isinstance(part, Grid) else _narrowed(spare, part, least)
            if narrowed is None:
                break
            above.insert(0, part)
            spare = narrowed
            if all(_continues(x, used, spare) and abs((x.l + x.r) / 2 - middle) > 5 for x in part):
                last, gaps = len(above), spare
        if last:
            used = above[-last:] + used
            del parts[-last:]
        parts.append(Grid(used, gaps))
    out: list[Block | Grid] = []
    for part in parts:
        out += [part] if isinstance(part, Grid) else [Grid([[x]], []) if x.inside else x for x in part]
    return out


def _continues(block: Block, rows: list[list[Block]], gaps: list[tuple[float, float]]) -> bool:
    """Si un bloque está en una columna que no es la primera y empieza en su mismo borde."""
    column = [x.l for k, own in enumerate(Grid(rows, gaps).columns([*(y for row in rows for y in row), block])) if k and block in own for x in own if x is not block]
    return bool(column) and abs(min(column) - block.l) < 3


def _after(row: list[Block], before: list[Block], edge: float) -> bool:
    """Si una franja ya no sigue a las columnas de encima: está toda en la primera y separada de ella."""
    top = max(x.t for x in row)
    return max(x.r for x in row) <= edge and min(x.b for x in before) - top > 1.5 * (top - min(x.b for x in row))


def _flat(blocks: list[Block]) -> list[Block]:
    return [y for x in blocks for y in (_flat(x.inside) if x.inside else [x])]


def _centered(blocks: list[Block]) -> bool:
    """Si los textos de una columna comparten el centro y no el borde izquierdo; el de una ficha, si es el de la ficha."""
    middles, lefts = [], []
    for block in blocks:
        for one in _flat([block]):
            middles.append((one.l + one.r) / 2)
            lefts.append(one.l)
        if block.inside:
            middles.append((block.l + block.r) / 2)
            lefts.append(block.l)
    return len(middles) > 1 and max(middles) - min(middles) < 5 and max(lefts) - min(lefts) > 8


def _near(a: tuple[int, int, int], b: tuple[int, int, int], most: int = 18) -> bool:
    return sum(abs(x - y) for x, y in zip(a, b, strict=True)) < most


def _rgb(color: int) -> tuple[int, int, int]:
    return color >> 16, color >> 8 & 255, color & 255


class SlideWriter(Writer):
    def __init__(self, doc, letters: PdfText, dpi: int, painted: bool = True):
        from docx.oxml.ns import qn

        super().__init__(doc, letters, dpi)
        self.painted = painted
        self.scenery = None  # el decorado de la diapositiva (color, foto, banda del título), sin nada más, a 72 ppp
        self.shades: dict[int, int] = {}  # color detrás de cada texto, si no es el del decorado
        self.in_cell: int | None = None  # el de la celda en que se escribe
        self.centered = False
        self.keep = 1.0  # qué parte de cada hueco se deja
        self.spare = None  # párrafo vacío que Word obliga a tener y se puede usar
        for name in ("List Bullet", "List Number", "List Paragraph"):  # el estilo quita el espacio entre dos puntos de una lista
            properties = self.out.styles[name].element.pPr
            for mark in properties.findall(qn("w:contextualSpacing")) if properties is not None else ():
                properties.remove(mark)

    def _geometry(self) -> dict[int, Page]:
        for page in super()._geometry().values():  # abajo, menos margen: es sitio para lo que crezca
            page.bottom = min(page.bottom, 0.04 * min(page.width, page.height))
        return self.pages

    # --- Lo que cambia al escribir ---

    def _new_paragraph(self, style: str | None = None):
        if self.spare is not None:
            paragraph, self.spare = self.spare, None
            if style:
                paragraph.style = style
            return paragraph
        return super()._new_paragraph(style)

    def _gap(self, distance: float) -> float:
        return max(0.0, self.keep * distance)

    def _backdrop(self, paragraph, item) -> bool:
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        color = self.shades.get(id(item))
        if color is not None:
            if color != self.in_cell:
                shade = OxmlElement("w:shd")
                for name, value in (("val", "clear"), ("color", "auto"), ("fill", f"{color:06X}")):
                    shade.set(qn(f"w:{name}"), value)
                _put_shade(paragraph._p.get_or_add_pPr(), shade)
            return _light(color) < 0.6
        if self.scenery is None or not self.painted or not item.prov:
            return False
        area = self._area(self.scenery, item.prov[0].page_no, item.prov[0])
        return area is not None and _light_of(area) < 0.6

    def _place(self, paragraph, page: Page, spans: list[tuple[float, float]], count: int) -> None:
        from docx.enum.text import WD_ALIGN_PARAGRAPH

        if self.centered:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        else:
            super()._place(paragraph, page, spans, count)

    def _run(self, paragraph, text: str, look: Look | None, base: Look, dark: bool = False) -> None:
        from docx.shared import RGBColor

        super()._run(paragraph, text, look, base, dark)
        if dark and (look is None or not look.family):  # leído de una imagen: no se sabe su color, pero negro no es
            paragraph.runs[-1].font.color.rgb = RGBColor(255, 255, 255)

    def write(self, paragraph, text: str, lines: list[Line], base: Look, dark: bool = False) -> None:
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        super().write(paragraph, text, lines, base, dark)
        own = paragraph.runs[0]._r.rPr if paragraph.style.name.startswith("List") and paragraph.runs else None
        if own is not None:  # la viñeta, del color y el tamaño de su texto
            mark = OxmlElement("w:rPr")
            for name in ("w:color", "w:sz"):
                if own.find(qn(name)) is not None:
                    mark.append(copy(own.find(qn(name))))
            if len(mark):
                paragraph._p.get_or_add_pPr().insert_element_before(mark, "w:sectPr", "w:pPrChange")

    def item(self, item) -> None:
        from docling_core.types.doc import DocItemLabel

        text = getattr(item, "text", "").strip()
        if item.label == DocItemLabel.LIST_ITEM and not getattr(item, "enumerated", False) and not (item.marker or "").strip() and NUMBERED.match(text):
            self.open_table = None
            self.text(item, text, None, self.body)  # «01 Por qué ahora»: el número ya es su viñeta
        else:
            super().item(item)

    def picture(self, item) -> None:
        from docx.shared import Pt

        before = self.last
        super().picture(item)
        if item.prov and before is not None and self.last is not before:
            top = self._box(item.prov[0])[3]
            self.last[5].paragraph_format.space_before = Pt(round(self._gap(before[2] - top), 1))
            self.last[5].paragraph_format.space_after = Pt(0)

    def table(self, item) -> None:
        from docx.oxml.ns import qn

        prov = item.prov[0] if item.prov else None
        if prov is not None and self.last is not None and self.last[5] is None:
            self._spacer(self._gap(self.last[2] - self._box(prov)[3]))
        self.open_table = None
        super().table(item)
        if self.open_table is None:
            return
        table = self.open_table[1]
        extra = table._tbl.getnext()
        if self.into is not self.out and extra is not self.open_table[3]._p:  # python-docx deja otro detrás de una tabla en una celda
            extra.getparent().remove(extra)
        cells = table._tbl.findall(f".//{qn('w:tc')}")
        if prov is not None:
            self._indent(table, max(0.0, self._box(prov)[0] - self.pages[prov.page_no].left))
        if 2 * sum(c.find(f"{qn('w:tcPr')}/{qn('w:shd')}") is not None for c in cells) >= len(cells):
            self._borders(table, WHITE)  # filas de colores: las rayas negras no son del original

    # --- Lo que hay detrás ---

    def _backstage(self, page_no: int):
        """La página sin sus textos ni sus figuras: solo lo que la llena o va pegado a su borde. None si no hay nada."""
        import pypdfium2 as pdfium
        import pypdfium2.raw as c

        source = self.letters.pdf[page_no - 1]
        width, height = source.get_size()
        texts = list(source.get_objects(filter=[c.FPDF_PAGEOBJ_TEXT], max_depth=4))
        hidden = sum(c.FPDFTextObj_GetTextRenderMode(x.raw) == c.FPDF_TEXTRENDERMODE_INVISIBLE for x in texts)
        moved = source.get_rotation() or max(abs(a - b) for a, b in zip(source.get_bbox(), (0, 0, width, height), strict=True)) > 1
        if self.letters.scanned(page_no) or 2 * hidden > len(texts) or moved:  # la imagen de un escaneo lleva el texto dentro
            paper = self._paper(page_no)
            return None if paper is None else self._flat_page(page_no, paper)
        scale = self.pages[page_no].scale
        low = [x for x in (self._box(x.prov[0])[3] / scale for x in self.by_page.get(page_no, [])) if x < 0.3 * height]

        def scenery(box: tuple[float, float, float, float], photo: bool) -> bool:
            l, b, r, t = box
            wide, tall = l <= 0.01 * width and r >= 0.99 * width, b <= 0.01 * height and t >= 0.99 * height
            if (min(r, width) - max(l, 0)) * (min(t, height) - max(b, 0)) > 0.7 * width * height:
                return True
            return not photo and (tall or wide and (t >= 0.99 * height or b <= 0.01 * height and not any(x < t for x in low)))  # una foto a media página es una figura

        with pdfium.PdfDocument.new() as single:  # una copia: la página se sigue leyendo después
            single.import_pages(self.letters.pdf, [page_no - 1])
            page = single[0]
            kept = 0
            for thing, matrix in list(drawings(page)):
                photo = thing.type == c.FPDF_PAGEOBJ_IMAGE or thing.type == c.FPDF_PAGEOBJ_FORM and any(
                    x.type == c.FPDF_PAGEOBJ_IMAGE for x in page.get_objects(max_depth=1, form=thing))
                if thing.type != c.FPDF_PAGEOBJ_TEXT and scenery(matrix.on_rect(*thing.get_bounds()), photo):
                    kept += 1
                else:
                    c.FPDFPageObj_SetIsActive(thing, False)
            if not kept:
                return None
            image = page.render(scale=1, draw_annots=False).to_pil().convert("RGB")
            if min(least for least, _ in image.getextrema()) >= 250:
                return None
            self.stage = image if image.getcolors(1) is not None else page.render(scale=min(self.dpi, 144) / 72, draw_annots=False).to_pil().convert("RGB")
            return image

    def _flat_page(self, page_no: int, color: int):
        from PIL import Image

        self.stage = Image.new("RGB", self._page_image(page_no).size, _rgb(color))
        return self.stage

    def _hang(self, paragraph, page: Page) -> None:
        """El decorado, en una imagen que llena la página por detrás del texto."""
        from docx.oxml import OxmlElement, parse_xml
        from docx.oxml.ns import nsdecls, qn
        from docx.shared import Pt

        image, buffer = self.stage, io.BytesIO()
        if image.getcolors(1) is not None:
            image = image.resize((8, 8))
        if image.getcolors(4096) is not None:
            image.save(buffer, format="PNG", optimize=True)
        else:
            image.save(buffer, format="JPEG", quality=88)
        buffer.seek(0)
        inline = paragraph.add_run().add_picture(buffer, width=Pt(page.width), height=Pt(page.height))._inline
        anchor = parse_xml(f'<wp:anchor {nsdecls("wp")} distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="0" behindDoc="1" locked="0" '
                           'layoutInCell="1" allowOverlap="1"><wp:simplePos x="0" y="0"/><wp:positionH relativeFrom="page"><wp:posOffset>0</wp:posOffset>'
                           '</wp:positionH><wp:positionV relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionV></wp:anchor>')
        for child in list(inline):
            anchor.append(child)
            if child.tag == qn("wp:extent"):
                anchor.append(OxmlElement("wp:wrapNone"))
        inline.getparent().replace(inline, anchor)

    def _area(self, image, page_no: int, prov):
        """El trozo de una imagen de la página a 72 ppp que ocupa un texto, con un poco de borde."""
        box = prov.bbox.to_bottom_left_origin(page_height=self.doc.pages[page_no].size.height)
        x0, y0 = max(0, int(box.l) - 2), max(0, int(image.height - box.t) - 2)
        x1, y1 = min(image.width, int(box.r) + 3), min(image.height, int(image.height - box.b) + 3)
        return image.crop((x0, y0, x1, y1)) if x1 > x0 and y1 > y0 else None

    def _shade(self, page_no: int, item) -> int | None:
        """El color liso que hay detrás de un texto, si no es el del decorado ni el de sus propias letras."""
        area = self._area(self._page_image(page_no), page_no, item.prov[0])
        if area is None:
            return None
        colours = Counter(area.get_flattened_data())
        rgb, count = colours.most_common(1)[0]
        if count < 0.3 * colours.total():
            return None
        behind = self._area(self.scenery, page_no, item.prov[0]) if self.scenery is not None else None
        usual = Counter(behind.get_flattened_data()).most_common(1)[0][0] if behind is not None else (255, 255, 255)
        letters = [x.look.color for line in self.lines(item) for x in line.chars]
        if _near(rgb, usual) or letters and _near(rgb, _rgb(Counter(letters).most_common(1)[0][0])):
            return None
        return rgb[0] << 16 | rgb[1] << 8 | rgb[2]

    def _card(self, page_no: int, item, color: int) -> tuple[float, float, float, float]:
        """El recuadro de color que tiene detrás un texto: se sigue el color hasta un lado y se recorre por dentro del borde."""
        image, rgb = self._page_image(page_no), _rgb(color)
        box = item.prov[0].bbox.to_bottom_left_origin(page_height=self.doc.pages[page_no].size.height)

        def reach(x: int, y: int, dx: int, dy: int) -> int:
            while 0 <= x + dx < image.width and 0 <= y + dy < image.height and _near(image.getpixel((x + dx, y + dy)), rgb, 40):
                x, y = x + dx, y + dy
            return x if dx else y

        start = min(image.width - 1, max(0, int(box.l) - 2))
        middle = min(image.height - 1, max(0, int(image.height - (box.b + box.t) / 2)))
        left = reach(start, middle, -1, 0)
        up = reach(left + 2, middle, 0, -1)
        right = max(int(box.r), reach(start, min(up + 2, middle), 1, 0))
        left = min(left, reach(start, min(up + 2, middle), -1, 0))
        down = reach(left + 2, middle, 0, 1)
        scale = self.pages[page_no].scale
        return left * scale, (image.height - down - 1) * scale, (right + 1) * scale, (image.height - up) * scale

    def _blocks(self, page_no: int, items: list) -> list[Block]:
        """Lo que hay en la página, con lo que va en una ficha metido en ella."""
        from docling_core.types.doc import PictureItem, TextItem

        page, plain, cards = self.pages[page_no], [], []
        for item in items:
            block = Block(item, *self._box(item.prov[0]))
            if isinstance(item, PictureItem) and self.scenery is not None and (block.r - block.l) * (block.t - block.b) > 0.8 * page.width * page.height:
                continue  # es el decorado
            plain.append(block)
            color = self._shade(page_no, item) if isinstance(item, TextItem) and item.text.strip() else None
            if color is None:
                continue
            self.shades[id(item)] = color
            l, b, r, t = self._card(page_no, item, color)
            l, b, r, t = min(l, block.l), min(b, block.b), max(r, block.r), max(t, block.t)
            if (r - l) * (t - b) > 0.6 * page.width * page.height:  # no es una ficha: es el fondo
                del self.shades[id(item)]
                if self.scenery is None:
                    self.scenery = self._flat_page(page_no, color)
                    return self._blocks(page_no, items)
                continue
            if not any(x.shade == color and max(abs(x.l - l), abs(x.b - b), abs(x.r - r), abs(x.t - t)) < 4 for x in cards):
                cards.append(Block(None, l, b, r, t, color))
        cards.sort(key=lambda x: (x.r - x.l) * (x.t - x.b))

        def holder(block: Block, among: list[Block]) -> list[Block]:
            x, y = (block.l + block.r) / 2, (block.b + block.t) / 2
            return next((c.inside for c in among if c.l <= x <= c.r and c.b <= y <= c.t), out)

        out: list[Block] = []
        for block in plain:
            holder(block, cards).append(block)
        for i, card in enumerate(cards):
            if card.inside:
                holder(card, cards[i + 1:]).append(card)
        return out

    # --- Diapositivas ---

    def _spacer(self, height: float, paragraph=None):
        """Un párrafo sin texto con ese alto: separa una tabla de lo que tiene encima."""
        from docx.enum.text import WD_LINE_SPACING
        from docx.shared import Pt

        paragraph = paragraph if paragraph is not None else self.paragraph()
        paragraph.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        paragraph.paragraph_format.line_spacing = Pt(round(max(1.0, height), 1))
        return paragraph

    def _use_spare(self) -> None:
        if self.spare is not None:
            self._spacer(1, self.spare)
            self.spare = None

    def _write(self, page_no: int, blocks: list[Block], depth: int = 0) -> None:
        page = self.pages[page_no]
        least = GUTTER * page.height / 540
        for part in arrange(blocks, least, (page.left + page.right) / 2) if depth < MAX_DEPTH else sorted(_flat(blocks), key=lambda x: -x.t):
            if isinstance(part, Grid):
                self._grid(page_no, part, depth)
            else:
                self.item(part.item)

    def _edges(self, grid: Grid, page: Page, centered: list[bool]) -> list[tuple[float, float]]:
        """De dónde a dónde va cada columna: una ficha, justo su recuadro; un texto, todo el sitio que tiene."""
        columns = grid.columns([x for row in grid.rows for x in row])
        limits = [page.left - PAD, *((low + high) / 2 for low, high in grid.gaps), page.right + PAD]
        out = []
        for k, column in enumerate(columns):
            low, high, cards = limits[k], limits[k + 1], [x for x in column if x.inside]
            if cards:
                low, high = min(x.l for x in cards), max(x.r for x in cards)
            elif centered[k]:
                middle = sum((x.l + x.r) / 2 for x in column) / len(column)
                half = min(middle - low, high - middle)
                low, high = middle - half, middle + half
            elif k:
                low = max(low, grid.gaps[k - 1][1] - PAD)
            low = max(low, out[-1][1]) if out else low
            if out and not cards and not centered[k - 1] and not any(x.inside for x in columns[k - 1]):
                out[-1] = out[-1][0], low  # entre dos textos no hace falta una columna vacía
            out.append((low, high))
        return out

    def _grid(self, page_no: int, grid: Grid, depth: int) -> None:
        from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Pt

        page = self.pages[page_no]
        everything = [x for row in grid.rows for x in row]
        columns = grid.columns(everything)
        centered = [_centered(column) for column in columns]
        edges = self._edges(grid, page, centered)
        spans: list[tuple[float, float, int | None]] = []  # las columnas de Word: las de verdad y los huecos entre fichas
        for k, (low, high) in enumerate(edges):
            if spans and low - spans[-1][1] >= 1:
                spans.append((spans[-1][1], low, None))
            spans.append((low, high, k))
        # Las fichas van en su propia fila y, si la primera columna es de números o de rótulos cortos, cada franja en la suya.
        short = max(x.r for x in columns[0]) - min(x.l for x in columns[0]) < 0.12 * page.text_width and all(all(grid.columns(row)) for row in grid.rows)
        rows: list[tuple[list[Block], bool]] = []
        for row in grid.rows:
            carded = any(x.inside for x in row)
            if rows and not short and not carded and not rows[-1][1]:
                rows[-1][0].extend(row)
            else:
                rows.append((list(row), carded))
        top, bottom = max(x.t for x in everything), min(x.b for x in everything)
        self._spacer(self._gap((self.last[2] if self.last else top) - top))
        outer, was_centered, in_cell = self.into, self.centered, self.in_cell
        table = outer.add_table(rows=len(rows), cols=len(spans))
        self.into = outer
        table.autofit = False
        self._cell_margins(table, PAD)
        self._indent(table, spans[0][0] - page.left)
        for column, (low, high, _) in zip(table.columns, spans, strict=True):
            column.width = Pt(high - low)
        ceiling = top
        for line, (blocks, carded) in zip(table.rows, rows, strict=True):
            line._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            high, low = max(x.t for x in blocks), min(x.b for x in blocks)
            if carded:
                if ceiling - high > 2 and line is not table.rows[0]:
                    ceiling = high
                line.height_rule, line.height = WD_ROW_HEIGHT_RULE.AT_LEAST, Pt(min(high - low, 0.75 * page.height))
            split = grid.columns(blocks)
            for cell, (left, right, k) in zip(line.cells, spans, strict=True):
                cell.width = Pt(right - left)
                self.spare = cell.paragraphs[0]
                inside = split[k] if k is not None else []
                card = inside[0] if len(inside) == 1 and inside[0].inside and inside[0].t - inside[0].b > 0.8 * (high - low) else None
                if inside:
                    if card is not None:
                        shade = OxmlElement("w:shd")
                        for name, value in (("val", "clear"), ("color", "auto"), ("fill", f"{card.shade:06X}")):
                            shade.set(qn(f"w:{name}"), value)
                        cell._tc.get_or_add_tcPr().append(shade)
                    start = ceiling
                    if card is not None:
                        up, down = max(x.t for x in card.inside), min(x.b for x in card.inside)
                        if abs((up + down) - (card.t + card.b)) < 12:  # centrado en su ficha: que siga así aunque ocupe otras líneas
                            cell.vertical_alignment, start = WD_CELL_VERTICAL_ALIGNMENT.CENTER, up
                    region = copy(page)
                    region.left, region.right = left + PAD, right - PAD
                    region.items = [x for x in page.items if left <= (x[0] + x[1]) / 2 <= right]
                    self.pages[page_no], self.into = region, cell
                    self.in_cell, self.centered = card.shade if card is not None else in_cell, centered[k]
                    self.last = (page_no, region.left, start, start, False, None)
                    self._write(page_no, card.inside if card is not None else inside, depth + 1)
                self._use_spare()
            ceiling = low
        self.pages[page_no], self.into = page, outer
        self.in_cell, self.centered = in_cell, was_centered
        self.last = (page_no, page.right, bottom, 0.0, False, None)
        self.spare = outer.paragraphs[-1] if outer is not self.out else None  # el que python-docx deja tras una tabla en una celda

    def _indent(self, table, distance: float) -> None:
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        properties = table._tbl.tblPr
        for old in properties.findall(qn("w:tblInd")):
            properties.remove(old)
        indent = OxmlElement("w:tblInd")
        indent.set(qn("w:w"), str(round(distance * 20)))
        indent.set(qn("w:type"), "dxa")
        _before(properties, indent, "tblBorders", "shd", "tblLayout", "tblCellMar", "tblLook")

    def _borders(self, table, color: int) -> None:
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        borders = OxmlElement("w:tblBorders")
        for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
            line = OxmlElement(f"w:{side}")
            for name, value in (("val", "single"), ("sz", "4"), ("space", "0"), ("color", f"{color:06X}")):
                line.set(qn(f"w:{name}"), value)
            borders.append(line)
        _before(table._tbl.tblPr, borders, "shd", "tblLayout", "tblCellMar", "tblLook")

    def build(self, dst: Path) -> Path:
        from docling_core.types.doc import DocItemLabel

        self.by_page: dict[int, list] = {no: [] for no in sorted(self.pages)}
        loose = []
        for item, _ in self.doc.iterate_items():
            if getattr(item, "label", None) in (DocItemLabel.PAGE_HEADER, DocItemLabel.PAGE_FOOTER) or not hasattr(item, "prov"):
                continue
            if item.prov and item.prov[0].page_no in self.by_page:
                self.by_page[item.prov[0].page_no].append(item)
            elif not item.prov:
                loose.append(item)
        for n, (page_no, items) in enumerate(self.by_page.items()):
            page, size = self.pages[page_no], self.section_size
            self.open_page(page_no)
            self.break_next = n > 0 and self.section_size == size
            self.scenery = self._backstage(page_no)
            blocks = self._blocks(page_no, items)
            self.keep = 1.0 if page.lowest - page.bottom > 0.1 * page.height else TIGHT
            start = page.height - page.top
            hang = self.scenery is not None and self.painted
            if hang or not blocks:
                paragraph = self._spacer(1)
                if hang:
                    self._hang(paragraph, page)
            self.last = (page_no, page.left, start, start, False, None)
            self._write(page_no, blocks)
        for item in loose:
            self.item(item)
        if self.out.element.body[-2].tag.endswith("}tbl"):  # Word pide un párrafo detrás de la última tabla
            self._spacer(1)
        self.out.save(dst)
        return dst


def _light_of(image) -> float:
    from PIL import ImageStat

    red, green, blue = ImageStat.Stat(image).mean
    return (0.299 * red + 0.587 * green + 0.114 * blue) / 255


def _before(parent, child, *names: str) -> None:
    """Pone un elemento donde lo pide el esquema: antes del primero de esos que haya."""
    from docx.oxml.ns import qn

    for name in names:
        found = parent.find(qn(f"w:{name}"))
        if found is not None:
            found.addprevious(child)
            return
    parent.append(child)


def _put_shade(properties, shade) -> None:
    """El color de un párrafo, en el sitio que le da el esquema: detrás de los bordes y antes de los tabuladores."""
    from docx.oxml.ns import qn

    before = [qn(f"w:{x}") for x in ("pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr", "widowControl", "numPr", "suppressLineNumbers", "pBdr")]
    properties.insert(sum(1 for child in properties if child.tag in before), shade)
