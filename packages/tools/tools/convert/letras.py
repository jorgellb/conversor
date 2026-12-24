"""Las letras del PDF con su sitio y su aspecto, leídas con PDFium.

Docling dice qué es cada bloque (título, párrafo, tabla…), pero junta sus líneas en un texto y no guarda la letra, el
tamaño, la negrita, el color ni los enlaces. Con las letras de su recuadro se recupera todo eso: `runs` las empareja con
el texto del bloque y, si no coinciden (una página escaneada, un texto que Docling ha corregido), no se inventa nada.
"""
from __future__ import annotations

import ctypes
import re
import statistics
import unicodedata
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path

BOLD_NAME = re.compile(r"bold|black|heavy|semibold|demi", re.I)
ITALIC_NAME = re.compile(r"italic|oblique|cursiva", re.I)
FIXED, SERIF, ITALIC, FORCE_BOLD = 1, 1 << 1, 1 << 6, 1 << 18
# Clones métricos y fuentes base de PDF: el nombre que conoce Word (las medidas de cada letra son las mismas).
FAMILIES = {"carlito": "Calibri", "caladea": "Cambria", "liberationsans": "Arial", "liberationserif": "Times New Roman",
            "liberationmono": "Courier New", "helvetica": "Arial", "arialmt": "Arial", "times": "Times New Roman", "timesroman": "Times New Roman",
            "timesnewromanps": "Times New Roman", "timesnewromanpsmt": "Times New Roman", "courier": "Courier New", "couriernewpsmt": "Courier New",
            "nimbussans": "Arial", "nimbusroman": "Times New Roman"}
KNOWN = ("Aptos", "Arial", "Book Antiqua", "Bookman Old Style", "Calibri", "Cambria", "Candara", "Century Gothic", "Comic Sans MS", "Consolas",
         "Constantia", "Corbel", "Courier New", "Garamond", "Georgia", "Open Sans", "Roboto", "Segoe UI", "Tahoma", "Times New Roman", "Trebuchet MS",
         "Verdana")
KNOWN_KEYS = {re.sub(r"[^a-z]", "", k.lower()): k for k in KNOWN}


Word = tuple[str, float, float, float, float]  # palabra del OCR: texto, izquierda, abajo, derecha y arriba


@dataclass(frozen=True, slots=True)
class Look:
    """Aspecto de un trozo de texto."""

    family: str = ""
    size: float = 0.0
    bold: bool = False
    italic: bool = False
    color: int = 0  # 0xRRGGBB
    link: str = ""
    raised: bool = False  # superíndice: la llamada de una nota


@dataclass(slots=True)
class Char:
    text: str
    l: float
    b: float
    r: float
    t: float
    look: Look
    space: bool  # va detrás de un espacio o de un cambio de línea
    line: int = 0  # línea del OCR; 0, en el texto del PDF


@dataclass(slots=True)
class Line:
    chars: list[Char] = field(default_factory=list)

    @property
    def l(self) -> float:
        return min(c.l for c in self.chars)

    @property
    def r(self) -> float:
        return max(c.r for c in self.chars)

    @property
    def b(self) -> float:
        return min(c.b for c in self.chars)

    @property
    def t(self) -> float:
        return max(c.t for c in self.chars)

    @property
    def size(self) -> float:
        return statistics.median(c.look.size for c in self.chars)

    @property
    def text(self) -> str:
        return "".join((" " if c.space and i else "") + c.text for i, c in enumerate(self.chars))

    def first_word(self) -> float:
        """Ancho de su primera palabra."""
        end = next((i for i, c in enumerate(self.chars) if i and c.space), len(self.chars))
        return self.chars[end - 1].r - self.chars[0].l


def family_name(raw: str, flags: int) -> str:
    """Nombre de la fuente para Word a partir del nombre PostScript («ABCDEF+Carlito-Bold»)."""
    base = re.split(r"[-,]", raw.split("+")[-1])[0]
    key = re.sub(r"[^a-z]", "", BOLD_NAME.sub("", ITALIC_NAME.sub("", base)).lower())
    found = FAMILIES.get(key) or KNOWN_KEYS.get(key) or KNOWN_KEYS.get(key.removesuffix("mt"))
    if found:
        return found
    # LibreOffice no marca si una letra es de remates o de ancho fijo: lo dice su nombre (Noto Serif, DejaVu Sans Mono).
    fixed, serif = "mono" in key and "monotype" not in key, "serif" in key and "sans" not in key
    return "Courier New" if flags & FIXED or fixed else "Times New Roman" if (flags & SERIF and "sans" not in key) or serif else "Calibri"


def drawings(page, form=None, matrix=None, depth: int = 0) -> Iterator[tuple]:
    """Lo que hay en la página, de abajo arriba, cada cosa con la matriz que la lleva a su sitio. Al reprocesar un PDF, la
    página entera puede quedar dentro de un formulario: en los que tienen texto se mira dentro."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as c

    matrix = matrix or pdfium.PdfMatrix()
    for item in page.get_objects(max_depth=1, form=form):
        if item.type == c.FPDF_PAGEOBJ_FORM and depth < 4 and any(True for _ in page.get_objects(filter=[c.FPDF_PAGEOBJ_TEXT], form=item, max_depth=4)):
            yield from drawings(page, item, item.get_matrix().multiply(matrix), depth + 1)
        else:
            yield item, matrix


def _links(page) -> list[tuple[float, float, float, float, str]]:
    import pypdfium2.raw as c

    found = []
    position, link = ctypes.c_int(0), c.FPDF_LINK()
    while len(found) < 500 and c.FPDFLink_Enumerate(page.raw, ctypes.byref(position), ctypes.byref(link)):
        action = c.FPDFLink_GetAction(link)
        if not action or c.FPDFAction_GetType(action) != c.PDFACTION_URI:
            continue
        size = c.FPDFAction_GetURIPath(page.pdf.raw, action, None, 0)
        buffer = ctypes.create_string_buffer(size)
        c.FPDFAction_GetURIPath(page.pdf.raw, action, buffer, size)
        uri = buffer.value.decode("utf-8", "replace").strip()
        rect = c.FS_RECTF()
        if re.match(r"(?:https?://|mailto:|tel:)\S+$", uri, re.I) and c.FPDFLink_GetAnnotRect(link, ctypes.byref(rect)):
            found.append((min(rect.left, rect.right), min(rect.top, rect.bottom), max(rect.left, rect.right), max(rect.top, rect.bottom), uri))
    return found


def _read_page(page) -> list[Char]:
    import pypdfium2.raw as c

    tp = page.get_textpage()
    raw, rect, flags = tp.raw, c.FS_RECTF(), ctypes.c_int()
    red, green, blue, alpha = (ctypes.c_uint() for _ in range(4))
    buffer = ctypes.create_string_buffer(256)
    links = _links(page)
    fonts: dict[tuple[bytes, int], tuple[str, bool, bool]] = {}
    chars, space = [], True
    try:
        for i in range(c.FPDFText_CountChars(raw)):
            code = c.FPDFText_GetUnicode(raw, i)
            text = chr(code) if 0x20 < code <= 0x10FFFF and not 0xD800 <= code < 0xE000 and code != 0xFFFE else ""
            if not text or text.isspace():
                space = space or code != 0xFFFE  # U+FFFE: el guion de una palabra partida al final de la línea
                continue
            if not c.FPDFText_GetLooseCharBox(raw, i, ctypes.byref(rect)) or rect.right <= rect.left:
                continue
            c.FPDFText_GetFontInfo(raw, i, buffer, 256, ctypes.byref(flags))
            key = (buffer.value, flags.value)
            if key not in fonts:
                name = key[0].decode("utf-8", "replace")
                fonts[key] = (family_name(name, key[1]), bool(BOLD_NAME.search(name) or key[1] & FORCE_BOLD), bool(ITALIC_NAME.search(name) or key[1] & ITALIC))
            family, bold, italic = fonts[key]
            low, high = min(rect.top, rect.bottom), max(rect.top, rect.bottom)
            size = c.FPDFText_GetFontSize(raw, i)
            if size < 4 or size > 2 * (high - low):  # la escala va en la matriz del texto
                size = (high - low) / 1.2
            c.FPDFText_GetFillColor(raw, i, *(ctypes.byref(v) for v in (red, green, blue, alpha)))
            x, y = (rect.left + rect.right) / 2, (low + high) / 2
            link = next((uri for l, b, r, t, uri in links if l <= x <= r and b <= y <= t), "")
            look = Look(family, round(size * 2) / 2, bold, italic, red.value << 16 | green.value << 8 | blue.value, link)
            chars.append(Char(text, rect.left, low, rect.right, high, look, space))
            space = False
    finally:
        tp.close()
    return chars


def _lines(chars: list[Char]) -> list[Line]:
    """Las líneas, de arriba abajo, aunque el PDF escriba sus trozos en otro orden."""
    lines: list[Line] = []
    scanned: dict[int, Line] = {}
    for char in chars:
        if char.line:
            if char.line not in scanned:
                lines.append(scanned.setdefault(char.line, Line()))
            scanned[char.line].chars.append(char)
            continue
        middle = (char.b + char.t) / 2
        line = lines[-1] if lines else None
        if line is None or not line.b <= middle <= line.t or char.l < line.chars[-1].l - 1:
            line = next((x for x in lines[-6:] if x.b <= middle <= x.t and min(x.t, char.t) - max(x.b, char.b) > 0.5 * (char.t - char.b)), None)
            if line is None:
                lines.append(line := Line())
        line.chars.append(char)
    for line in lines:
        ordered = sorted(line.chars, key=lambda c: c.l)
        if ordered != line.chars:
            line.chars = [c if i == 0 or c.space or c.l - ordered[i - 1].r < 0.15 * c.look.size else replace(c, space=True) for i, c in enumerate(ordered)]
        size, middle = line.size, statistics.median((c.b + c.t) / 2 for c in line.chars)
        line.chars = [replace(c, look=replace(c.look, size=size, raised=True)) if c.look.size < 0.8 * size and (c.b + c.t) / 2 > middle + 0.1 * size
                      else c for c in line.chars]
    return sorted(lines, key=lambda x: -(x.b + x.t) / 2)


def ocr_chars(words: list[Word]) -> list[Char]:
    """Las palabras de un OCR (texto, izquierda, abajo, derecha, arriba), en su orden, como letras del PDF. Tesseract ya las
    da línea a línea: juntarlas por su altura fallaría en un escaneo torcido. El tamaño es el normal de la página, salvo en
    una línea claramente mayor; ni la letra ni la negrita se saben."""
    lines: list[list[Word]] = []
    sizes: list[list[float]] = []
    for text, l, b, r, t in words:
        text = "".join(text.split())
        if not text or r <= l or t <= b:
            continue
        low = bool(re.search(r"[gjpqy,;()Q]", text))
        high = bool(re.search(r"[^acegmnopqrsuvwxyz.,;:\-–—]", text))
        size = (t - b) / (0.52 + 0.2 * high + 0.21 * low)
        last = lines[-1][-1] if lines else None
        if last is None or l < last[1] or abs((b + t) / 2 - (last[2] + last[4]) / 2) > 0.7 * max(t - b, last[4] - last[2]):
            lines.append([])
            sizes.append([])
        lines[-1].append((text, l, b + (0.21 * size if low else 0.0), r, t))  # apoyada en la línea de base
        if len(text) > 1:
            sizes[-1].append(size)
    usual = statistics.median([x for own in sizes for x in own] or [11.0])
    out = []
    for n, (line, own) in enumerate(zip(lines, sizes, strict=True), 1):
        size = statistics.median(own) if own else usual
        size = round((size if size > 1.35 * usual else usual) * 2) / 2
        for text, l, base, r, _ in line:
            step = (r - l) / len(text)
            out += [Char(c, l + i * step, base - 0.22 * size, l + (i + 1) * step, base + 0.76 * size, Look("", size), i == 0, n)
                    for i, c in enumerate(text)]
    return out


def _key(text: str) -> list[tuple[str, int]]:
    """Letras y cifras del texto, sin adornos, y de qué posición sale cada una: lo que se compara."""
    out = []
    for i, c in enumerate(text):
        out += [(x, i) for x in unicodedata.normalize("NFKC", c) if x.isalnum()]
    return out


class PdfText:
    """Las letras de un PDF; cada página se lee la primera vez que se pide. `words`: las palabras del OCR de cada página
    escaneada."""

    def __init__(self, src: Path, words: dict[int, list[Word]] | None = None):
        import pypdfium2 as pdfium

        self.pdf = pdfium.PdfDocument(str(src))
        self.words = words or {}
        self.pages: dict[int, list[Char]] = {}
        self.heights: dict[int, tuple[list[float], list[int]]] = {}  # las letras de cada página, por su altura

    def __enter__(self) -> PdfText:
        return self

    def __exit__(self, *_) -> None:
        self.pdf.close()

    def chars(self, page_no: int) -> list[Char]:
        if page_no not in self.pages:
            chars = _read_page(self.pdf[page_no - 1]) if 0 < page_no <= len(self.pdf) else []
            self.pages[page_no] = chars + ocr_chars(self.words.get(page_no, []))
        return self.pages[page_no]

    def images(self, page_no: int) -> list[tuple[float, float, float, float]]:
        """Recuadro de cada imagen de la página."""
        import pypdfium2.raw as c

        return [x.get_bounds() for x in self.pdf[page_no - 1].get_objects(filter=[c.FPDF_PAGEOBJ_IMAGE], max_depth=2)]

    def scanned(self, page_no: int) -> bool:
        """Si el texto de la página es del OCR y no del PDF."""
        read = sum(1 for c in self.chars(page_no) if c.line)
        return read > len(self.chars(page_no)) - read

    def lines(self, page_no: int, box: tuple[float, float, float, float]) -> list[Line]:
        """Líneas de un recuadro (izquierda, abajo, derecha, arriba; origen abajo a la izquierda)."""
        l, b, r, t = box
        chars = self.chars(page_no)
        if page_no not in self.heights:
            order = sorted(range(len(chars)), key=lambda i: chars[i].b + chars[i].t)
            self.heights[page_no] = [(chars[i].b + chars[i].t) / 2 for i in order], order
        heights, order = self.heights[page_no]
        near = sorted(order[bisect_left(heights, b - 2): bisect_right(heights, t + 2)])
        return _lines([chars[i] for i in near if l - 2 <= (chars[i].l + chars[i].r) / 2 <= r + 2])

    def item_lines(self, item, doc) -> list[Line]:
        """Líneas de un bloque de Docling, de todos sus recuadros."""
        out = []
        for prov in item.prov:
            box = prov.bbox.to_bottom_left_origin(page_height=doc.pages[prov.page_no].size.height)
            out += self.lines(prov.page_no, (box.l, box.b, box.r, box.t))
        return out

    def common(self) -> tuple[str, float]:
        """Letra y tamaño más usados del documento; sin texto, nada."""
        count: Counter[tuple[str, float]] = Counter()
        for page_no in range(1, min(len(self.pdf), 40) + 1):
            count.update((c.look.family, c.look.size) for c in self.chars(page_no))
        return count.most_common(1)[0][0] if count else ("", 0.0)

    def body(self) -> Look:
        """La letra del texto corriente."""
        family, size = self.common()
        return Look(family or "Calibri", max(7.0, min(16.0, size or 11.0)))


def matched(text: str, lines: list[Line]) -> list[tuple[int, Char]] | None:
    """Cada letra o cifra del texto con la del PDF, o None si no dicen lo mismo. Al PDF le puede sobrar el principio: la
    viñeta o el número de una lista, que Docling guarda aparte."""
    wanted = _key(text)
    got = [(x, c) for line in lines for c in line.chars for x, _ in _key(c.text)]
    if not wanted or len(got) < len(wanted):
        return None
    got = got[len(got) - len(wanted):]
    if [x for x, _ in wanted] != [x for x, _ in got]:
        return None
    return [(i, c) for (_, i), (_, c) in zip(wanted, got, strict=True)]


def runs(text: str, lines: list[Line]) -> list[tuple[str, Look]] | None:
    """El texto en trozos con el mismo aspecto. Los signos y los espacios llevan el de la letra anterior."""
    pairs = matched(text, lines)
    if pairs is None:
        return None
    out: list[tuple[str, Look]] = []
    looks = dict(pairs)
    current = pairs[0][1].look
    for i, c in enumerate(text):
        if i in looks:
            current = looks[i].look
        if out and out[-1][1] == current:
            out[-1] = (out[-1][0] + c, current)
        else:
            out.append((c, current))
    return out
