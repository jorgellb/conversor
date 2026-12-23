"""El documento de Docling en un PPTX que se parece al PDF y se puede editar (pdf-a-ppt y pdf-a-odp): una diapositiva por
página.

Docling pone los títulos, las listas, las tablas y las imágenes; las letras del PDF (letras.py), el tipo, el tamaño, la
negrita y el color; y los objetos de la página, lo que Docling no cuenta: el color de fondo, los recuadros, las líneas y
las fotos que van detrás del texto, como formas e imágenes que se pueden mover.
"""
from __future__ import annotations

import ctypes
import io
import re
import statistics
from collections import Counter
from itertools import islice
from pathlib import Path

from billiard.exceptions import SoftTimeLimitExceeded

from core.errors import ErrorCode, ToolError
from tools.base import xml_text
from tools.convert.documento_docx import Layout
from tools.convert.letras import Line, Look, PdfText, matched, runs

EMU_PER_PT = 12700
MAX_SIDE, MIN_SIDE = 4032.0, 72.0  # las medidas que admite PowerPoint: de una a 56 pulgadas
MAX_OBJECTS, MAX_SHAPES, MAX_IMAGES, MAX_POINTS = 5000, 200, 40, 400  # por diapositiva: con más, es un dibujo y no la decoración
BULLET = re.compile("^[•·▪▫■□●○◦‣⁃–—*»›✓✔➢➤\ue000-\uf8ff-]\\s*")
NUMBER = re.compile(r"^(\d{1,3})([.)])$")
GRID, NO_GRID = "{5940675A-B579-460E-94D1-54222C63F5DA}", "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"  # estilos de tabla sin adornos
LINE_HEIGHT = {"Arial": 1.15, "Calibri": 1.22, "Cambria": 1.17, "Courier New": 1.13, "Georgia": 1.14, "Times New Roman": 1.15}  # respecto al tamaño
PATH, IMAGE = 2, 3  # tipos de objeto de PDFium
Rect = tuple[float, float, float, float]  # izquierda, abajo, derecha y arriba, en puntos del PDF


def _inside(inner: Rect, outer: Rect) -> float:
    """Qué parte de un recuadro está dentro de otro."""
    width = min(inner[2], outer[2]) - max(inner[0], outer[0])
    height = min(inner[3], outer[3]) - max(inner[1], outer[1])
    area = max(inner[2] - inner[0], 0.1) * max(inner[3] - inner[1], 0.1)
    return max(0.0, width + 0.1) * max(0.0, height + 0.1) / area if width > -0.1 and height > -0.1 else 0.0


class Slides(Layout):
    def __init__(self, doc, letters: PdfText, backgrounds: list[bytes]):
        from pptx import Presentation
        from pptx.util import Emu

        super().__init__(doc, letters, 200)
        self.sizes = {no: (p.size.width, p.size.height) for no, p in doc.pages.items()}
        if not self.sizes:
            raise ToolError(ErrorCode.CORRUPT_FILE, "PDF sin páginas")
        self.body = letters.body()
        self.backgrounds = backgrounds
        width, height = self.sizes[min(self.sizes)]
        fit = min(1.0, MAX_SIDE / max(width, height))
        self.width, self.height = max(MIN_SIDE, width * fit), max(MIN_SIDE, height * fit)
        self.out = Presentation()
        self.out.slide_width, self.out.slide_height = Emu(int(self.width * EMU_PER_PT)), Emu(int(self.height * EMU_PER_PT))
        self.slide = None
        self.page_no, self.scale, self.dx, self.dy = 0, 1.0, 0.0, 0.0
        self.titled = False

    # --- Medidas ---

    def _box(self, prov) -> Rect:
        b = prov.bbox.to_bottom_left_origin(page_height=self.sizes[prov.page_no][1])
        return b.l, b.b, b.r, b.t

    def _emu(self, box: Rect) -> tuple[int, int, int, int]:
        """Izquierda, arriba, ancho y alto en la diapositiva. Una página de otro tamaño se encaja y se centra."""
        l, b, r, t = box
        height = self.sizes[self.page_no][1]
        values = (self.dx + l * self.scale, self.dy + (height - t) * self.scale, (r - l) * self.scale, (t - b) * self.scale)
        left, top, wide, high = (int(v * EMU_PER_PT) for v in values)
        return left, top, max(1, wide), max(1, high)

    # --- Fondo, formas e imágenes de la página ---

    def open_page(self, page_no: int, items: list) -> None:
        width, height = self.sizes[page_no]
        self.page_no = page_no
        self.scale = min(self.width / width, self.height / height)
        self.dx, self.dy = (self.width - width * self.scale) / 2, (self.height - height * self.scale) / 2
        self.titled = False
        self.slide = self.out.slides.add_slide(self.out.slide_layouts[5])  # «Solo el título»
        if self.backgrounds:
            if page_no - 1 < len(self.backgrounds):
                self.slide.shapes.add_picture(io.BytesIO(self.backgrounds[page_no - 1]), *self._emu((0, 0, width, height)))
            return
        color = self._paper()
        if color is not None:
            self.slide.background.fill.solid()
            self.slide.background.fill.fore_color.rgb = _rgb(color)
        self._objects([self._box(item.prov[0]) for item in items], color)

    def _paper(self) -> int | None:
        """El color de fondo de la página, si es liso y no es blanco: el que hay en casi todo su borde."""
        image = self._page_image(self.page_no)
        w, h = image.size
        edge = [image.crop(box) for box in ((2, 2, w - 2, 4), (2, h - 4, w - 2, h - 2), (2, 2, 4, h - 2), (w - 4, 2, w - 2, h - 2))]
        colors: Counter = Counter()
        for part in edge:
            colors.update(part.get_flattened_data())
        if not colors:
            return None
        (red, green, blue), count = colors.most_common(1)[0]
        return red << 16 | green << 8 | blue if count > 0.6 * colors.total() and min(red, green, blue) < 250 else None

    def _objects(self, covered: list[Rect], paper: int | None) -> None:
        """Recuadros, líneas e imágenes que no están en ninguna tabla ni figura de Docling, en el orden de la página."""
        page = self.letters.pdf[self.page_no - 1]
        width, height = self.sizes[self.page_no]
        scanned = self.letters.scanned(self.page_no)
        shapes = images = first = 0
        objects = [x for x in islice(page.get_objects(max_depth=1), MAX_OBJECTS) if x.type in (PATH, IMAGE)]
        for i, item in enumerate(objects):  # lo que tapa un fondo de página entera no se ve; y si es el papel, ya está
            fill = self._fills(item)[0] if item.type == PATH and _inside((0, 0, width, height), item.get_bounds()) > 0.95 else None
            if fill and fill[1] == 255:
                first = i + (fill[0] == (0xFFFFFF if paper is None else paper))
        for item in objects[first:]:
            if shapes >= MAX_SHAPES or images >= MAX_IMAGES:
                continue
            l, b, r, t = item.get_bounds()
            box = (max(0.0, l), max(0.0, b), min(width, r), min(height, t))
            if box[2] - box[0] < 0.1 and box[3] - box[1] < 0.1 or max(r - l, t - b) < 3 or any(_inside(box, c) > 0.7 for c in covered):
                continue
            if item.type == IMAGE:
                if scanned and _inside((0, 0, width, height), box) > 0.4:
                    continue  # el escaneo: su texto ya va reconocido
                images += self._image(item, (l, b, r, t))
            else:
                shapes += self._shape(item, (l, b, r, t))

    def _image(self, item, box: Rect) -> bool:
        try:
            image = item.get_bitmap(render=True, scale_to_original=True).to_pil()
        except SoftTimeLimitExceeded:
            raise
        except Exception:  # noqa: BLE001 - una máscara o un formato que PDFium no pinta suelto
            image = self._crop(self.page_no, box)
        if image is None or min(image.size) < 2:
            return False
        self._picture(image, box)
        return True

    def _picture(self, image, box: Rect) -> None:
        buffer = io.BytesIO()
        if image.mode in ("RGBA", "LA") and image.getextrema()[-1][0] == 255:
            image = image.convert("RGB")
        photo = image.mode == "RGB" and image.width * image.height > 40_000 and image.getcolors(4096) is None
        image.save(buffer, format="JPEG", quality=90) if photo else image.save(buffer, format="PNG", optimize=True)
        buffer.seek(0)
        self.slide.shapes.add_picture(buffer, *self._emu(box))

    @staticmethod
    def _fills(item) -> tuple[tuple[int, int] | None, tuple[int, int] | None]:
        """Color y opacidad del relleno y de la línea de un trazado; None, el que no tenga."""
        import pypdfium2.raw as c

        mode, stroke = ctypes.c_int(), ctypes.c_int()
        if not c.FPDFPath_GetDrawMode(item.raw, ctypes.byref(mode), ctypes.byref(stroke)):
            return None, None
        return (_color(c.FPDFPageObj_GetFillColor, item.raw) if mode.value else None,
                _color(c.FPDFPageObj_GetStrokeColor, item.raw) if stroke.value else None)

    def _shape(self, item, box: Rect) -> bool:
        """Un trazado del PDF como forma libre, con su relleno y su línea."""
        import pypdfium2.raw as c
        from pptx.util import Pt

        fill, line = self._fills(item)
        path = _path(item, box, self.scale) if (fill or line) and 2 <= c.FPDFPath_CountSegments(item.raw) <= MAX_POINTS else None
        if path is None:
            return False
        shape = self.slide.shapes.add_shape(1, *self._emu(box))
        properties = shape._element.spPr
        properties.replace(properties.prstGeom, path)
        style = shape._element.find("{http://schemas.openxmlformats.org/presentationml/2006/main}style")
        if style is not None:
            shape._element.remove(style)  # sin la sombra ni los colores del tema
        if fill is None:
            shape.fill.background()
        else:
            shape.fill.solid()
            shape.fill.fore_color.rgb = _rgb(fill[0])
            _transparency(shape.fill._xPr, fill[1])
        if line is None:
            shape.line.fill.background()
        else:
            thick = ctypes.c_float()
            c.FPDFPageObj_GetStrokeWidth(item.raw, ctypes.byref(thick))
            matrix = item.get_matrix()
            shape.line.color.rgb = _rgb(line[0])
            shape.line.width = Pt(round(max(0.25, thick.value * (abs(matrix.a * matrix.d - matrix.b * matrix.c) ** 0.5) * self.scale), 2))
        return True

    # --- Texto ---

    def _frame(self, box: Rect, wrap: bool, title: bool = False):
        from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE

        placeholder = self.slide.shapes.title
        if title and not self.titled and placeholder is not None:
            self.titled, shape = True, placeholder
            shape.left, shape.top, shape.width, shape.height = self._emu(box)
            self.slide.shapes._spTree.append(shape._element)  # encima del fondo
        else:
            shape = self.slide.shapes.add_textbox(*self._emu(box))
        frame = shape.text_frame
        frame.word_wrap, frame.auto_size, frame.vertical_anchor = wrap, MSO_AUTO_SIZE.NONE, MSO_ANCHOR.TOP
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
        return frame

    def _size(self, item) -> float:
        lines = self.letters.lines(self.page_no, self._box(item.prov[0]))
        return round(max((x.size for x in lines), default=0.0))

    def _run(self, paragraph, text: str, look: Look) -> None:
        from pptx.util import Pt

        run = paragraph.add_run()
        run.text = xml_text(text)
        font = run.font
        font.name = look.family or self.body.family or "Calibri"
        font.size = Pt(max(4.0, min(400.0, round((look.size or self.body.size) * self.scale * 2) / 2)))
        font.bold, font.italic = look.bold, look.italic
        if look.raised:
            font._element.set("baseline", "30000")
        font.color.rgb = _rgb(look.color)
        if look.link:
            run.hyperlink.address = look.link

    def _write(self, paragraph, text: str, lines: list[Line], bold: bool = False) -> None:
        pieces = runs(text, lines)
        if pieces is None:  # el texto de Docling no es el del PDF (OCR o corregido): el aspecto de su primera letra
            look = lines[0].chars[0].look if lines else Look(self.body.family, self.body.size, bold)
            pieces = [(text, look)]
        for piece, look in pieces:
            self._run(paragraph, piece, look)

    def _spacing(self, paragraph, lines: list[Line]) -> None:
        """El interlineado del original, si no es el normal de la letra."""
        if len(lines) > 1:
            pitch = statistics.median((a.b + a.t) / 2 - (b.b + b.t) / 2 for a, b in zip(lines, lines[1:], strict=False))
            look = lines[0].chars[0].look
            natural = LINE_HEIGHT.get(look.family or self.body.family, 1.2) * lines[0].size
            if natural > 0 and 0.6 < pitch / natural < 3 and abs(pitch / natural - 1) > 0.02:
                paragraph.line_spacing = round(pitch / natural, 2)

    def _centered(self, lines: list[Line]) -> bool:
        width = self.sizes[self.page_no][0]
        middles = [(x.l + x.r) / 2 for x in lines]
        if len(lines) > 1:
            return max(middles) - min(middles) < 4 and max(x.l for x in lines) - min(x.l for x in lines) > 8
        return bool(lines) and abs(middles[0] - width / 2) < 0.01 * width and lines[0].l > 0.05 * width

    def text(self, item, heading: bool) -> None:
        from pptx.enum.text import PP_ALIGN

        text = item.text.strip()
        lines = self.letters.lines(self.page_no, self._box(item.prov[0]))
        self.text_box(self._box(item.prov[0]), text, lines, heading, PP_ALIGN.CENTER if self._centered(lines) else None)

    def text_box(self, box: Rect, text: str, lines: list[Line], heading: bool = False, align=None) -> None:
        if lines:
            box = (min(x.l for x in lines), min(x.b for x in lines), max(x.r for x in lines), max(x.t for x in lines))
        else:  # un texto que solo ha visto Docling: que quepa en su recuadro
            size = max(5.0, min(box[3] - box[1], 48.0, ((box[2] - box[0]) * (box[3] - box[1]) / (0.6 * max(1, len(text)))) ** 0.5))
            lines = []
            self.body, usual = Look(self.body.family, size), self.body
        # Sin saber la letra (un escaneo), el texto puede salir algo más ancho que en la página.
        slack = (0.02 if lines and lines[0].chars[0].look.family else 0.12) * (box[2] - box[0]) + 2
        wrap = len(lines) != 1 or len(text) > 1.5 * len(lines[0].text) + 5
        frame = self._frame((box[0] - (slack if align else 0), box[1], box[2] + slack, box[3]), wrap, heading)
        paragraph = frame.paragraphs[0]
        paragraph.alignment = align or 1
        self._spacing(paragraph, lines)
        self._write(paragraph, text, lines, bold=heading)
        if not lines:
            self.body = usual

    def list_box(self, items: list) -> None:
        """Los puntos seguidos de una lista, en un solo cuadro: con su viñeta, su sangría y su separación."""
        rows = []
        for item in items:
            lines = self.letters.lines(self.page_no, self._box(item.prov[0]))
            text = item.text.strip()
            marker = (item.marker or "").strip()
            own = BULLET.match(text)
            if own and len(text) > own.end():
                marker, text = own.group().strip(), text[own.end():]
            pairs = matched(text, lines)
            if not lines or pairs is None:
                self.text(item, False)
                continue
            start = pairs[0][1].l
            bullet = lines[0].l if lines[0].l < start - 1 else None
            drawn = lines[0].chars[0].text
            if bullet is not None and BULLET.match(drawn):
                marker = drawn  # Docling las da todas como «·»
            rows.append((text, lines, marker, start, bullet))
        if not rows:
            return
        edges = [start if bullet is None else bullet for _, _, _, start, bullet in rows]
        every = [line for _, lines, *_ in rows for line in lines]
        left, right = min(edges), max(x.r for x in every)
        frame = self._frame((left, min(x.b for x in every), right + 0.03 * (right - left) + 3, max(x.t for x in every)), True)
        above = None
        for k, (text, lines, marker, start, bullet) in enumerate(rows):
            from pptx.util import Pt

            paragraph = frame.paragraphs[0] if k == 0 else frame.add_paragraph()
            paragraph.alignment = 1
            size = lines[0].size
            number = NUMBER.match(marker)
            indent = start - bullet if bullet is not None else 0.0
            _bullet(paragraph, marker, number, start - left, indent, self.scale, size)
            if above is not None and above - lines[0].t > 0.5:
                paragraph.space_before = Pt(round((above - lines[0].t) * self.scale, 1))
            self._spacing(paragraph, lines)
            self._write(paragraph, text, lines)
            above = lines[-1].b

    # --- Tablas y figuras ---

    def table(self, item) -> None:
        from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
        from pptx.util import Pt

        data, box = item.data, self._box(item.prov[0])
        height = self.sizes[self.page_no][1]
        cells = []
        for cell in data.table_cells:
            own = cell.bbox.to_bottom_left_origin(page_height=height) if cell.bbox is not None else None
            own = (own.l, own.b, own.r, own.t) if own is not None else None
            cells.append((cell, own, self.letters.lines(self.page_no, own) if own else []))
        if self.backgrounds:  # la rejilla ya está en el fondo
            for cell, own, lines in cells:
                if own and cell.text.strip():
                    self.text_box(own, cell.text.strip(), lines)
            return
        if not data.num_rows or not data.num_cols:
            return
        shape = self.slide.shapes.add_table(data.num_rows, data.num_cols, *self._emu(box))
        table = shape.table
        widths = self._widths(data, self.page_no, box[0], box[2], box[2] - box[0])
        for column, width in zip(table.columns, widths, strict=True):
            column.width = int(width * self.scale * EMU_PER_PT)
        heights, middle = _row_heights(cells, data.num_rows, box)
        for row, size in zip(table.rows, heights, strict=True):
            row.height = int(size * self.scale * EMU_PER_PT)
        alignments = self._alignments(data, self.page_no)
        filled = 0
        for cell, own, lines in cells:
            r, c = cell.start_row_offset_idx, cell.start_col_offset_idx
            if r >= data.num_rows or c >= data.num_cols:
                continue
            target = table.cell(r, c)
            last_row, last_col = min(cell.end_row_offset_idx, data.num_rows) - 1, min(cell.end_col_offset_idx, data.num_cols) - 1
            if (last_row > r or last_col > c) and not target.is_spanned:
                target.merge(table.cell(last_row, last_col))
            target.margin_left = target.margin_right = Pt(4 * self.scale)
            spare = sum(heights[r: last_row + 1]) - sum(1.22 * x.size for x in lines or [Line()] if x.chars)
            target.margin_top = target.margin_bottom = Pt(max(0.0, min(3.0, spare / 2)) * self.scale)
            target.vertical_anchor = MSO_ANCHOR.MIDDLE if middle else MSO_ANCHOR.TOP
            color = self._fill(self.page_no, own) if own else None
            if color is None:
                target.fill.background()
            else:
                filled += 1
                target.fill.solid()
                target.fill.fore_color.rgb = _rgb(color)
            paragraph = target.text_frame.paragraphs[0]
            side, edge, center = alignments.get(c, ("", 0.0, 0.0))
            if own and (cell.column_header or last_col > c) and abs((own[2] if side == "right" else (own[0] + own[2]) / 2) - (edge if side == "right" else center)) > 4:
                side = ""
            if last_col > c and own and abs((own[0] + own[2]) / 2 - (box[0] + sum(widths[:c]) + sum(widths[:last_col + 1]) + box[0]) / 2) < 6:
                side = "center"
            paragraph.alignment = {"right": PP_ALIGN.RIGHT, "center": PP_ALIGN.CENTER}.get(side, PP_ALIGN.LEFT)
            if cell.text.strip():
                self._write(paragraph, cell.text.strip(), lines, bold=cell.column_header)
        style = shape._element.graphic.graphicData.tbl.tblPr
        for name in ("firstRow", "bandRow"):
            style.set(name, "0")
        found = style.find("{http://schemas.openxmlformats.org/drawingml/2006/main}tableStyleId")
        if found is not None:
            found.text = NO_GRID if filled > len(cells) / 2 else GRID

    def picture(self, item) -> None:
        box = self._box(item.prov[0])
        image = self._crop(self.page_no, box) or item.get_image(self.doc)
        if image is not None:
            self._picture(image, box)

    # --- Todo ---

    def build(self, dst: Path) -> Path:
        from docling_core.types.doc import ContentLayer, DocItemLabel, ListItem, PictureItem, TableItem, TextItem

        pages: dict[int, list] = {no: [] for no in sorted(self.sizes)}
        layers = {ContentLayer.BODY, ContentLayer.FURNITURE}  # en una diapositiva, el pie y el número van en cada una
        for item, _ in self.doc.iterate_items(included_content_layers=layers):
            for part in _parts(item):
                if part.prov[0].page_no in pages:
                    pages[part.prov[0].page_no].append(part)
        for page_no, items in pages.items():
            self.open_page(page_no, [x for x in items if isinstance(x, (PictureItem, TableItem))])
            for picture in items:  # las figuras, detrás del texto
                if isinstance(picture, PictureItem) and not self.backgrounds:
                    self.picture(picture)
            headings = [x for x in items if isinstance(x, TextItem) and x.label in (DocItemLabel.TITLE, DocItemLabel.SECTION_HEADER) and x.text.strip()]
            title = max(headings, key=self._size, default=None)  # el mayor; entre iguales, el primero
            pending: list = []
            for item in items:
                if pending and (not isinstance(item, ListItem) or item.parent != pending[-1].parent or self._box(item.prov[0])[3] > self._box(pending[-1].prov[0])[3]):
                    self.list_box(pending)
                    pending = []
                if isinstance(item, TableItem):
                    self.table(item)
                elif isinstance(item, ListItem) and item.text.strip():
                    pending.append(item)
                elif isinstance(item, TextItem) and item.text.strip():
                    self.text(item, item is title)
            if pending:
                self.list_box(pending)
            if not self.titled:
                self.slide.shapes._spTree.remove(self.slide.shapes.title._element)
        self.out.save(dst)
        return dst


def _parts(item) -> list:
    """Un párrafo que sigue en otra columna o en otra página, en sus trozos: cada uno va en su sitio."""
    prov = getattr(item, "prov", None) or []
    text = getattr(item, "text", "")
    spans = [p.charspan for p in prov]
    if len(prov) < 2 or not text or spans[0][0] != 0 or spans[-1][1] != len(text) or any(a[1] > b[0] for a, b in zip(spans, spans[1:], strict=False)):
        return [item] if prov else []
    return [item.model_copy(update={"text": text[start:end].strip(), "prov": [p]}) for p, (start, end) in zip(prov, spans, strict=True)]


def _rgb(color: int):
    from pptx.dml.color import RGBColor

    return RGBColor(color >> 16, color >> 8 & 255, color & 255)


def _color(read, raw) -> tuple[int, int] | None:
    """Color (0xRRGGBB) y opacidad (0-255) de un objeto; None si no se ve."""
    parts = [ctypes.c_uint() for _ in range(4)]
    if not read(raw, *(ctypes.byref(p) for p in parts)) or parts[3].value < 5:
        return None
    red, green, blue, alpha = (p.value for p in parts)
    return red << 16 | green << 8 | blue, alpha


def _transparency(properties, alpha: int) -> None:
    from pptx.oxml.ns import qn

    if alpha < 250:
        for color in properties.iter(qn("a:srgbClr")):
            color.append(color.makeelement(qn("a:alpha"), {"val": str(round(alpha / 255 * 100_000))}))
            return


def _path(item, box: Rect, scale: float):
    """La geometría de una forma libre con los segmentos de un trazado del PDF."""
    import pypdfium2.raw as c
    from pptx.oxml import parse_xml
    from pptx.oxml.ns import nsdecls

    matrix, (l, b, r, t) = item.get_matrix(), box
    x, y = ctypes.c_float(), ctypes.c_float()
    width, height = max(1, int((r - l) * scale * EMU_PER_PT)), max(1, int((t - b) * scale * EMU_PER_PT))
    out, curve = [], []
    for i in range(c.FPDFPath_CountSegments(item.raw)):
        segment = c.FPDFPath_GetPathSegment(item.raw, i)
        c.FPDFPathSegment_GetPoint(segment, ctypes.byref(x), ctypes.byref(y))
        px, py = matrix.on_point(x.value, y.value)
        point = f'<a:pt x="{int((px - l) * scale * EMU_PER_PT)}" y="{int((t - py) * scale * EMU_PER_PT)}"/>'
        kind = c.FPDFPathSegment_GetType(segment)
        if kind == c.FPDF_SEGMENT_MOVETO:
            out.append(f"<a:moveTo>{point}</a:moveTo>")
        elif not out:
            return None
        elif kind == c.FPDF_SEGMENT_LINETO:
            out.append(f"<a:lnTo>{point}</a:lnTo>")
        else:
            curve.append(point)
            if len(curve) == 3:
                out.append(f"<a:cubicBezTo>{''.join(curve)}</a:cubicBezTo>")
                curve = []
        if c.FPDFPathSegment_GetClose(segment):
            out.append("<a:close/>")
    return parse_xml(f'<a:custGeom {nsdecls("a")}><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="0" t="0" r="r" b="b"/><a:pathLst>'
                     f'<a:path w="{width}" h="{height}">{"".join(out)}</a:path></a:pathLst></a:custGeom>')


def _bullet(paragraph, marker: str, number, left: float, indent: float, scale: float, size: float) -> None:
    """La viñeta o el número de un punto, como viñeta de PowerPoint y no como texto."""
    from pptx.oxml.ns import qn

    properties = paragraph._p.get_or_add_pPr()
    indent = indent or 1.2 * size
    properties.set("marL", str(int(max(left, indent) * scale * EMU_PER_PT)))
    properties.set("indent", str(-int(indent * scale * EMU_PER_PT)))
    if number:
        kind = "arabicPeriod" if number[2] == "." else "arabicParenR"
        properties.append(properties.makeelement(qn("a:buAutoNum"), {"type": kind, "startAt": number[1]}))
        return
    plain = marker if len(marker) == 1 and not marker.isalnum() and not "\ue000" <= marker <= "\uf8ff" else "•"
    properties.append(properties.makeelement(qn("a:buFont"), {"typeface": "Arial"}))
    properties.append(properties.makeelement(qn("a:buChar"), {"char": marker if 1 < len(marker) <= 4 else plain}))


def _row_heights(cells: list, count: int, box: Rect) -> tuple[list[float], bool]:
    """Alto de cada fila, por dónde está su texto, y si va centrado en ella."""
    tops: dict[int, float] = {}
    bottoms: dict[int, float] = {}
    for cell, own, _ in cells:
        if own and cell.text.strip() and cell.end_row_offset_idx - cell.start_row_offset_idx == 1:
            r = cell.start_row_offset_idx
            tops[r], bottoms[r] = max(tops.get(r, -1e9), own[3]), min(bottoms.get(r, 1e9), own[1])
    total = box[3] - box[1]
    if sorted(tops) != list(range(count)):
        return [total / count] * count, True
    above, below = max(0.0, box[3] - tops[0]), max(0.0, bottoms[count - 1] - box[1])
    share = above / (above + below) if above + below > 1 else 0.5
    edges = [box[3], *(tops[r] + share * max(0.0, bottoms[r - 1] - tops[r]) for r in range(1, count)), box[1]]
    heights = [max(1.0, a - b) for a, b in zip(edges, edges[1:], strict=False)]
    return [h * total / sum(heights) for h in heights], share > 0.35


def pptx_from_document(doc, src: Path, dst: Path, backgrounds: list[bytes] | None = None, words: dict | None = None) -> Path:
    """`backgrounds`: cada página sin su texto, para ponerla de fondo en vez de rehacer sus formas."""
    with PdfText(src, words) as letters:
        return Slides(doc, letters, backgrounds or []).build(dst)
