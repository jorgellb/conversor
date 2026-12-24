"""djvu-a-pdf (7.3, D-417): el PDF conserva las capas del DjVu, su texto, sus marcadores y sus enlaces.

`ddjvu -format=pdf` hace una foto de cada página: un manual de 560 KB daba 42 MB y perdía el texto buscable. Aquí cada
capa va como lo que es: los trazos, en una imagen de 1 bit sin pérdida y a toda su resolución; su color, liso o en una
imagen pequeña recortada por los trazos; y el fondo, en un JPEG a la resolución que tenga dentro del DjVu. Encima
va el texto del DjVu, invisible, en su sitio.

DjVuLibre (GPL) corre siempre aparte, con límites: `ddjvu` pinta las capas y `djvused` da el texto, los enlaces, los
marcadores y los datos del documento. Nada de lo que escribe se ejecuta: se lee como listas de Lisp.
"""
from __future__ import annotations

import base64
import io
import mmap
import re
import shutil
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import pikepdf
from pikepdf import Array, Dictionary, Name

from core.errors import ErrorCode, ToolError
from tools.base import ToolContext, derived_name, pixels_detail, reading_input, run_engine
from tools.pdf.common import with_batch_zip

BATCH = 10
MAX_OUTPUT = 256 * 1024 * 1024  # el texto de un libro de 2.000 páginas ronda los 60 MB en listas
JBIG2_SECONDS = 300  # en todo el documento; pasado el tope, los trazos que queden van en CCITT G4, que es inmediato
MAX_PIXELS = 400_000_000  # una página: un plano A0 a 600 ppp, a un bit por punto
PALETTE_PIXELS = 50_000_000  # por encima, los colores lisos van en una imagen pequeña
HELD = 100 * 1024 * 1024  # imágenes en memoria; al pasar de aquí, lo hecho va a disco
MAX_BOOKMARKS = 5000
MAX_LINKS = 500  # por página
MAX_DEPTH = 12
FLAT = 3  # niveles de color: por debajo, un fondo es liso
SAME_INK = 40
MAX_STENCILS = 10  # colores que van como trazos sueltos; con más, una imagen con paleta
SPACES = (10, 25, 50, 90, 140, 200, 280, 380, 500, 700, 1000, 1500, 2200, 3200, 5000)  # anchos, en milésimas
LINKS = re.compile(r"(?:https?|ftp)://[^\s]+|mailto:[^\s]+", re.IGNORECASE)

NOTES = {
    "es": {"no_text": "{name}: no lleva capa de texto; para buscar o copiar, pásalo por OCR de PDF.",
           "broken_one": "{name}: una página estaba dañada y va en blanco (la {pages}).",
           "broken": "{name}: {n} páginas estaban dañadas y van en blanco ({pages})."},
    "en": {"no_text": "{name}: it has no text layer; to search or copy, run it through PDF OCR.",
           "broken_one": "{name}: one page was damaged and is left blank (page {pages}).",
           "broken": "{name}: {n} pages were damaged and are left blank ({pages})."},
}

# Fuente TrueType para el texto invisible (hecha con fontTools el 2026-12-24): un glifo sin área, pero tan alto como la letra,
# para que al seleccionar se marque el renglón entero, y otro sin ancho para los espacios. Va incrustada, así el PDF es
# válido en cualquier lector.
BLANK_FONT = base64.b64decode(
    "AAEAAAAKAIAAAwAgT1MvMmT/asEAAAEoAAAAYGNtYXBLNNr7AAABkAAAADxnbHlmK8FADgAAAdQAAAAuaGVhZCv+dMgAAACsAAAA"
    "NmhoZWEF3QH2AAAA5AAAACRobXR4AfQAAAAAAYgAAAAIbG9jYQAMABcAAAHMAAAACG1heHAABQAFAAABCAAAACBuYW1lAw4PmQAA"
    "AgQAAABIcG9zdAADAAAAAAJMAAAAIAABAAAAAQAAf8qELV8PPPUAAwPoAAAAAOV6GAAAAAAA5XoYAAAAAAAB9APoAAAAAwACAAAA"
    "AAAAAAEAAAPoAAAAAAH0AAAAAAH0AAEAAAAAAAAAAAAAAAAAAAABAAEAAAADAAMAAQAAAAAAAgAAAAAAAAAAAAAAAAAAAAAAAwH0"
    "AZAABQAEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABAAAgAAAAAAAAAAAAPz8/PwAAACAloQPoAAAAAAPoAAAA"
    "AAAAAAAAAAAAAAAAAAAgAAAB9AAAAAAAAAAAAAIAAAADAAAAFAADAAEAAAAUAAQAKAAAAAYABAABAAIAICWh//8AAAAgJaH////i"
    "2mAAAQAAAAAAAAAAAAAADAAXAAEAAAAAAfQD6AACAAAxAQMB9PoD6P4MAAEAAAAAAAAD6AACAAAxERED6P4MAAAAAAAAAwAqAAMA"
    "AQQJAAEAEAAAAAMAAQQJAAIADgAQAAMAAQQJAAYAEAAAAFMAaQBuAFQAcgBhAHoAbwBSAGUAZwB1AGwAYQByAAMAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAA=")


@dataclass
class Page:
    width: int
    height: int
    dpi: int
    mask: bool = False
    back: tuple[int, int] | None = None  # medidas del fondo guardado
    ink: tuple[int, int] | None = None  # medidas de los colores de los trazos (FG44)
    palette: bool = False  # un color por trazo (FGbz)
    layered: bool = True  # False: página sin INFO (IW44 suelto), se pinta entera
    shared: bool = False  # usa trazos que están en otra parte del documento
    missing: bool = False  # el archivo se corta antes
    turns: int = 0
    id: str = ""
    label: str = ""
    links: list = field(default_factory=list)
    lines: list = field(default_factory=list)

    @property
    def size(self) -> tuple[int, int]:
        """Medidas en píxeles como se ve, ya girada."""
        return (self.height, self.width) if self.turns % 2 else (self.width, self.height)

    @property
    def points(self) -> tuple[float, float]:
        w, h = (max(3.0, min(14400.0, v * 72 / self.dpi)) for v in self.size)
        return w, h


# --- Listas de Lisp de djvused -------------------------------------------------------------------------------------


_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([()])|([^\s()"]+)', re.DOTALL)
_ESCAPES = {"n": b"\n", "t": b"\t", "r": b"\r", "b": b"", "f": b"", "v": b"", "a": b""}


class Text(str):
    """Una cadena entre comillas, para no confundirla con un símbolo."""


def _unescape(raw: str) -> Text:
    if "\\" not in raw:
        return Text(raw)
    out = bytearray()
    last = 0
    for m in re.finditer(r"\\([0-7]{1,3}|.)", raw, re.DOTALL):
        out += raw[last:m.start()].encode("utf-8", "replace")
        code = m[1]
        out += bytes([int(code, 8) & 255]) if code[0] in "01234567" else _ESCAPES.get(code, code.encode("utf-8", "replace"))
        last = m.end()
    out += raw[last:].encode("utf-8", "replace")
    return Text(out.decode("utf-8", "replace"))


def parse(source: str) -> list:
    """Listas, símbolos y cadenas. Sin recursión: el anidamiento lo decide quien hizo el archivo."""
    root: list = []
    stack = [root]
    for m in _TOKEN.finditer(source):
        if m[2] == "(":
            new: list = []
            stack[-1].append(new)
            stack.append(new)
        elif m[2] == ")":
            if len(stack) > 1:
                stack.pop()
        elif m[3] is not None:
            stack[-1].append(m[3])
        else:
            stack[-1].append(_unescape(m[1]))
    return root


def _ints(values) -> list[int] | None:
    try:
        return [max(-10**7, min(10**7, int(v))) for v in values]
    except (TypeError, ValueError):
        return None


def _box(zone: list) -> tuple[int, int, int, int] | None:
    v = _ints(zone[1:5])
    return (min(v[0], v[2]), min(v[1], v[3]), max(v[0], v[2]), max(v[1], v[3])) if v and len(v) == 4 else None


# --- Lo que hay en el archivo --------------------------------------------------------------------------------------


TURNS = {1: 0, 6: 1, 2: 2, 5: 3}  # el giro en los tres bits bajos de INFO, en cuartos de vuelta a la izquierda


def structure(data) -> list[Page]:
    """Páginas y capas, leídas del contenedor IFF. `djvudump` haría lo mismo, pero con un archivo cortado no da nada, y en
    una descarga a medias se pueden salvar las páginas que han llegado."""
    top = data.find(b"FORM", 0, 8)
    if top < 0:
        return []
    kind = bytes(data[top + 8:top + 12])
    if kind != b"DJVM":
        page = _page(data, top)
        if page.shared:  # una página suelta de un DjVu en varios archivos: le faltan los trazos comunes
            raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "djvu_indirect")
        return [page]
    at = top + 12
    if bytes(data[at:at + 4]) != b"DIRM" or len(data) < at + 11:
        return []
    flags, count = data[at + 8], int.from_bytes(data[at + 9:at + 11], "big")
    if not flags & 0x80:
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "djvu_indirect")
    pages = []
    for k in range(count):
        place = at + 11 + 4 * k
        start = int.from_bytes(data[place:place + 4], "big")
        form = bytes(data[start:start + 12])
        if len(form) < 12:  # más allá del corte: lo normal es que sea una página
            pages.append(Page(1, 1, 300, missing=True))
        elif form[8:] not in (b"DJVI", b"THUM"):  # trazos comunes y miniaturas
            pages.append(_page(data, start))
    return pages


def _page(data, start: int) -> Page:
    end = min(len(data), start + 8 + int.from_bytes(data[start + 4:start + 8], "big"))
    page = Page(1, 1, 100, layered=False)
    at = start + 12
    while at + 8 <= end:
        name, size = bytes(data[at:at + 4]), int.from_bytes(data[at + 4:at + 8], "big")
        body = bytes(data[at + 8:at + 8 + min(size, 12)])
        if name == b"INFO" and len(body) >= 4:
            dpi = int.from_bytes(body[6:8], "little") if len(body) >= 8 else 300
            page.width, page.height = (max(1, int.from_bytes(body[i:i + 2], "big")) for i in (0, 2))
            page.dpi, page.layered = dpi if 25 <= dpi <= 6000 else 300, True
            page.turns = TURNS.get(body[9] & 7, 0) if len(body) >= 10 else 0
        elif name in (b"Sjbz", b"Smmr"):
            page.mask = True
        elif name == b"FGbz":
            page.palette = True
        elif name == b"INCL":
            page.shared = True
        elif name[:2] in (b"BG", b"FG", b"PM", b"BM"):
            # El primer trozo de un IW44 (número de serie 0) lleva sus medidas; de un JPEG, las de la página.
            iw44 = name[2:] == b"44" and len(body) >= 8 and body[0] == 0
            dims = (max(1, int.from_bytes(body[4:6], "big")), max(1, int.from_bytes(body[6:8], "big"))) if iw44 else None
            if not page.layered and dims:
                page.width, page.height = dims
            elif name[:2] == b"BG":
                page.back = page.back or dims or (page.width, page.height)
            elif name[:2] == b"FG":
                page.ink = page.ink or dims or (page.width // 12, page.height // 12)
        at += 8 + size + size % 2
    return page


def _reduction(page: Page, size: tuple[int, int]) -> int:
    """Cuántas veces es más pequeña una capa que la página, como la calcula DjVuLibre (1 a 12)."""
    for red in range(1, 12):
        if (page.width + red - 1) // red <= size[0] and (page.height + red - 1) // red <= size[1]:
            return red
    return 12


class Document:
    def __init__(self, ctx: ToolContext, path: Path, work: Path):
        self.ctx, self.path, self.work = ctx, path, work
        work.mkdir(parents=True, exist_ok=True)
        with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            self.pages = structure(data)
        if not self.pages:
            raise ToolError(ErrorCode.CORRUPT_FILE, "engine_input")
        self.titles: dict[str, int] = {}
        self.coding = 0.0  # segundos gastados en JBIG2
        self._directory()

    def _run(self, *args: str, timeout: int = 600) -> str:
        with reading_input(1, 10):
            done = run_engine(list(args), cwd=self.work, timeout=timeout, mem_mb=2048, max_stdout=MAX_OUTPUT)
        return done.stdout.decode("utf-8", "replace")

    def _sed(self, script: str) -> str:
        """djvused; lo que no sepa leer (texto o anotaciones dañados) no impide convertir la imagen."""
        try:
            return self._run("djvused", "-u", str(self.path), "-e", script)
        except ToolError as exc:
            if exc.code in (ErrorCode.CORRUPT_FILE, ErrorCode.ENGINE_FAILED):
                return ""
            raise

    def _directory(self) -> None:
        for line in self._sed("ls").splitlines():
            m = re.match(r"\s*(\d+) P\s+\d+\s+(.*)$", line)
            if not m or not 0 < int(m[1]) <= len(self.pages):
                continue
            page = self.pages[int(m[1]) - 1]
            name, *rest = re.split(r" (?=[FT]=)", m[2])
            page.id = page.id or name
            self.titles.setdefault(name, int(m[1]) - 1)
            for extra in rest:
                self.titles.setdefault(extra[2:], int(m[1]) - 1)
                if extra.startswith("T="):
                    page.label = extra[2:].strip()
        for n, page in enumerate(self.pages):
            if page.id:
                self.titles.setdefault(page.id, n)

    def target(self, ref: str, here: int = 0) -> int | None:
        """Página de una referencia interna: «#p0012.djvu», «#12», «#+1» o el título de la página."""
        name = ref[1:]
        if name in self.titles:
            return self.titles[name]
        m = re.fullmatch(r"([+-]?)(\d{1,6})", name)
        if not m:
            return None
        n = int(m[2])
        n = here + n if m[1] == "+" else here - n if m[1] else n - 1
        return n if 0 <= n < len(self.pages) else None

    # --- Texto y enlaces ---

    def read_text(self, numbers: list[int]) -> None:
        """Los enlaces y el texto de unas páginas."""
        script = "; ".join(f"select {n + 1}; size; print-ant; print-txt" for n in numbers)
        found = re.split(r"^width=\d+ height=\d+(?: rotation=\d)?\s*$", self._sed(script), flags=re.MULTILINE)[1:]
        if len(found) != len(numbers) and len(numbers) > 1:  # una página dañada corta el guion: de una en una
            for n in numbers:
                self.read_text([n])
            return
        for n, body in zip(numbers, found):
            page = self.pages[n]
            for item in parse(body):
                if isinstance(item, list) and item and item[0] == "maparea":
                    page.links.append(item)
                elif isinstance(item, list) and len(item) > 5 and item[0] == "page":
                    page.lines = text_lines(item)

    def outline(self) -> list:
        tree = parse(self._sed("print-outline"))
        return tree[0][1:] if tree and isinstance(tree[0], list) and tree[0][:1] == ["bookmarks"] else []

    def metadata(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for line in self._sed("print-meta").splitlines():
            m = re.match(r'([A-Za-z]+)\s+"((?:[^"\\]|\\.)*)"\s*$', line)
            key = m and {"title": "/Title", "author": "/Author", "subject": "/Subject", "keywords": "/Keywords"}.get(m[1].lower())
            if key and (value := " ".join(_unescape(m[2]).split())):
                out.setdefault(key, value[:1000])
        return out

    # --- Capas ---

    def layer(self, fmt: str, mode: str | None, reduction: int, numbers: list[int]) -> dict[int, Path]:
        """Pinta una capa de varias páginas. Si alguna está dañada, las demás salen igual."""
        if not numbers:
            return {}
        stem = f"{mode or 'color'}-{reduction}"
        args = ["ddjvu", f"-format={fmt}", f"-subsample={reduction}", "-eachpage"]
        if mode:
            args.append(f"-mode={mode}")
        try:
            self._run(*args, "-page=" + ",".join(str(n + 1) for n in numbers), str(self.path), str(self.work / f"{stem}-%d.{fmt}"))
        except ToolError as exc:
            if exc.code != ErrorCode.CORRUPT_FILE:
                raise
            if len(numbers) > 1:
                return {k: v for n in numbers for k, v in self.layer(fmt, mode, reduction, [n]).items()}
        return {n: p for n in numbers if (p := self.work / f"{stem}-{n + 1}.{fmt}").exists() and p.stat().st_size > 0}


@dataclass
class Word:
    x0: int
    y0: int
    x1: int
    y1: int
    text: str


def text_lines(page: list) -> list[list[Word]]:
    """Renglones con sus palabras y el recuadro de cada una (píxeles, desde abajo a la izquierda)."""
    lines: list[list[Word]] = []

    def letters(zone: list) -> str:
        return "".join(str(z) if isinstance(z, Text) else str(z[5]) if isinstance(z, list) and len(z) > 5 and isinstance(z[5], Text)
                       else "" for z in zone[5:])

    def add(words: list[Word]) -> None:
        """Hay programas que parten un renglón en varios («R», «elease»): si siguen a la misma altura, van juntos."""
        last = lines[-1][-1] if lines else None
        first = words[0]
        if last and (last.y0, last.y1) == (first.y0, first.y1) and -2 <= first.x0 - last.x1 <= 2 * (last.y1 - last.y0):
            if first.x0 - last.x1 <= 2:
                last.text += first.text
                last.x1 = max(last.x1, first.x1)
                words = words[1:]
            lines[-1].extend(words)
        else:
            lines.append(words)

    def walk(zone: list, depth: int) -> None:
        box = _box(zone)
        if box is None or depth > MAX_DEPTH:
            return
        words: list[Word] = []
        for child in zone[5:]:
            if isinstance(child, Text):  # el texto va suelto en el renglón, el párrafo o la página
                rows = [" ".join(r.split()) for r in child.splitlines() if r.strip()]
                step = (box[3] - box[1]) / max(1, len(rows))
                for k, row in enumerate(rows):
                    lines.append([Word(box[0], round(box[3] - (k + 1) * step), box[2], round(box[3] - k * step), row)])
            elif isinstance(child, list) and len(child) > 5 and child[0] == "word":
                inner = _box(child)
                text = " ".join(letters(child).split())
                if inner and text:
                    if words and inner == (words[-1].x0, words[-1].y0, words[-1].x1, words[-1].y1):  # dos palabras en un recuadro
                        words[-1].text += f" {text}"
                    else:
                        words.append(Word(*inner, text))
            elif isinstance(child, list) and len(child) > 5:
                walk(child, depth + 1)
        if words:
            add(words)

    walk(page, 0)
    return lines


# --- El PDF --------------------------------------------------------------------------------------------------------


class InvisibleText:
    """Una fuente para todo el documento: cada letra distinta es un código, y /ToUnicode dice cuál es."""

    def __init__(self, pdf: pikepdf.Pdf):
        self.pdf = pdf
        self.codes: dict[str, int] = {}
        self.font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type0, BaseFont=Name("/SinTrazo"), Encoding=Name("/Identity-H")))

    def row(self, words: list[Word], scale: float) -> bytes:
        """Las palabras de un renglón, cada una estirada hasta llenar su recuadro, y los espacios, el hueco que las separa: si
        un espacio pisa la palabra siguiente, los lectores se comen letras al copiar.

        Comparten altura para que salgan seguidas; en un renglón torcido, cada palabra tiene la suya."""
        a, b, c, d = 1, 0, 0, 1
        long = [w for w in words if len(w.text) > 2]
        if long and all(w.y1 - w.y0 > 2 * (w.x1 - w.x0) for w in long):  # de abajo arriba, como los rótulos de una tabla, o al revés
            down = words[-1].y1 < words[0].y0
            a, b, c, d = (0, -1, 1, 0) if down else (0, 1, -1, 0)
            words = [Word(-w.y1, w.x0, -w.y0, w.x1, w.text) if down else Word(w.y0, -w.x1, w.y1, -w.x0, w.text) for w in words]
        low, high = min(w.y0 for w in words), max(w.y1 for w in words)
        heights = sorted(w.y1 - w.y0 for w in words)
        level = high - low <= 1.8 * max(1, heights[len(heights) // 2])
        out = []
        for k, word in enumerate(words):
            after = words[k + 1].x0 if k + 1 < len(words) else word.x1
            y0, y1 = (low, high) if level else (word.y0, word.y1)
            size = max(1.0, min((y1 - y0) * scale, 1000.0))
            text = "".join(ch for ch in word.text if ch == " " or ch.isprintable())[:2000]
            room = min(word.x1, after) if after > word.x0 else word.x1  # recuadros que se pisan: la palabra cede el sitio
            stretch = max(0.1, min(10000.0, 100 * (room - word.x0) * scale / (0.5 * size * max(1, len(text)))))
            # El espacio va en el mismo texto que la palabra (PDFium se salta los de una letra sueltos), con el ancho del hueco.
            gap = 100_000 * (after - room) * scale / (size * stretch)
            space = max((n for n, width in enumerate(SPACES) if width <= gap), default=0) + 1
            codes = "".join(f"{self.codes.setdefault(ch, len(SPACES) + 1 + len(self.codes)) & 0xFFFF:04X}" for ch in text)
            x, y = (a * word.x0 + c * y0) * scale, (b * word.x0 + d * y0) * scale
            out.append(f"/T {size:.2f} Tf {stretch:.2f} Tz {a} {b} {c} {d} {x:.2f} {y:.2f} Tm <{codes}{space:04X}> Tj")
        return ("\n".join(out) + "\n").encode()

    def close(self) -> None:
        pdf = self.pdf
        rows = [f"<{code:04X}> <0020>" for code in range(1, len(SPACES) + 1)] + [f"<{code:04X}> <{char.encode('utf-16-be', 'replace').hex().upper()}>" for char, code in self.codes.items() if code < 0x10000]
        blocks = "\n".join(f"{len(part)} beginbfchar\n" + "\n".join(part) + "\nendbfchar"
                           for part in (rows[i:i + 100] for i in range(0, len(rows), 100)))
        cmap = ("/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) "
                "/Supplement 0 >> def\n/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n1 begincodespacerange\n<0000> <FFFF>\n"
                f"endcodespacerange\n{blocks}\nendcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n")
        descriptor = Dictionary(Type=Name.FontDescriptor, FontName=Name("/SinTrazo"), Flags=4, FontBBox=Array([0, 0, 500, 1000]), ItalicAngle=0,
                                Ascent=1000, Descent=0, CapHeight=1000, StemV=80, FontFile2=pdf.make_stream(BLANK_FONT))
        descriptor.FontFile2.Length1 = len(BLANK_FONT)
        cid = Dictionary(Type=Name.Font, Subtype=Name.CIDFontType2, BaseFont=Name("/SinTrazo"), DW=500, W=Array([1, Array(list(SPACES))]), FontDescriptor=pdf.make_indirect(descriptor),
                         CIDSystemInfo=Dictionary(Registry=pikepdf.String("Adobe"), Ordering=pikepdf.String("Identity"), Supplement=0),
                         CIDToGIDMap=pdf.make_stream(b"\0\0" + b"\0\2" * len(SPACES) + b"\0\1" * len(self.codes)))
        self.font.DescendantFonts = Array([pdf.make_indirect(cid)])
        self.font.ToUnicode = pdf.make_stream(cmap.encode("ascii"))


def _seen(page: Page, box) -> tuple[int, int, int, int]:
    """Un recuadro, que DjVu da en la página sin girar, en la página como se ve: es como se lee, así que el texto va derecho."""
    x0, y0, x1, y1 = box
    w, h = page.width, page.height
    return ((x0, y0, x1, y1), (h - y1, x0, h - y0, x1), (w - x1, h - y1, w - x0, h - y0), (y0, w - x1, y1, w - x0))[page.turns]


@dataclass
class Layer:
    """Una capa de la página: una imagen, o unos trazos con su color."""

    image: pikepdf.Stream
    color: tuple[int, ...] | None = None


def _stencil(doc: Document, pdf: pikepdf.Pdf, bits, small: bool = False) -> pikepdf.Stream | None:
    """Los trazos (negro sobre blanco), sin pérdida: JBIG2 genérico, un 40 % más pequeño, o CCITT G4 si no está `jbig2`.

    Nunca el modo de símbolos de `jbig2`: junta letras parecidas y puede cambiar un 6 por un 8. `None` si no hay trazos."""
    if bits.getextrema() == (255, 255):
        return None
    coded = None if small else _jbig2(doc, bits)
    if coded:
        data, kind, extra = coded, Name.JBIG2Decode, {}
    else:
        data, kind = _fax(bits), Name.CCITTFaxDecode
        extra = {"DecodeParms": Dictionary(K=-1, Columns=bits.width, Rows=bits.height, BlackIs1=False)}
    stream = pikepdf.Stream(pdf, data)
    stream.stream_dict = Dictionary(Type=Name.XObject, Subtype=Name.Image, Width=bits.width, Height=bits.height, ImageMask=True, BitsPerComponent=1,
                                    Filter=kind, **extra)
    return pdf.make_indirect(stream)


def _jbig2(doc: Document, bits) -> bytes | None:
    if doc.coding > JBIG2_SECONDS or not shutil.which("jbig2"):
        return None
    source = doc.work / "trazos.pbm"
    bits.save(source)
    start = time.monotonic()
    try:
        return run_engine(["jbig2", "-p", str(source)], cwd=doc.work, timeout=120, mem_mb=1024, max_stdout=MAX_OUTPUT).stdout or None
    except ToolError as exc:
        if exc.code != ErrorCode.ENGINE_FAILED:
            raise
        return None
    finally:
        doc.coding += time.monotonic() - start


def _fax(bits) -> bytes:
    from PIL import Image, ImageChops

    buf = io.BytesIO()
    # Pillow guarda el blanco como 1 (BlackIsZero); al G4 le conviene que el papel sea el «blanco» del fax.
    ImageChops.invert(bits).save(buf, "TIFF", compression="group4", tiffinfo={278: bits.height})
    with Image.open(io.BytesIO(buf.getvalue())) as tiff:
        start, length = tiff.tag_v2[273][0], tiff.tag_v2[279][0]
    return buf.getvalue()[start:start + length]


def _palette(doc: Document, pdf: pikepdf.Pdf, path: Path, bits) -> list[Layer]:
    """Trazos de varios colores lisos, a toda la resolución: con una imagen pequeña de colores, un dibujo saldría a cuadros.

    Con pocos colores, unos trazos por color. Cada uno lleva debajo los que se pintan después, para que entre dos colores
    que se tocan no asome el papel. Con muchos, una imagen con paleta recortada por los trazos."""
    import numpy as np
    from PIL import Image

    ink = np.asarray(bits.convert("L")) == 0
    packed = np.zeros(ink.shape, dtype=np.uint32)
    with Image.open(path) as im:
        if (im.height, im.width) != ink.shape:
            return []
        for band in im.convert("RGB").split():
            packed <<= 8
            packed |= np.asarray(band)
    colors, counts = np.unique(packed[ink], return_counts=True)
    order = colors[np.argsort(-counts)]
    tuples = [(int(c) >> 16, int(c) >> 8 & 255, int(c) & 255) for c in order]
    if len(order) <= MAX_STENCILS:
        out: list[Layer] = []
        total = left = int(counts.sum())
        for code, color, count in zip(order, tuples, sorted(counts, reverse=True)):
            # Todas a página entera: recortadas, los lectores las ajustan a píxeles y no casan entre sí. En G4 las que apenas
            # tienen trazos, que pesan lo mismo y cuesta mucho menos hacerlas.
            out.append(Layer(_stencil(doc, pdf, Image.fromarray(~ink), small=left < total / 4), color))
            ink &= packed != code
            left -= int(count)
        return out
    if len(order) > 256:
        return []
    place = np.argsort(order)
    index = np.where(ink, place[np.searchsorted(order[place], packed).clip(0, len(order) - 1)], 0).astype("uint8")
    stream = pikepdf.Stream(pdf, zlib.compress(index.tobytes(), 9))
    stream.stream_dict = Dictionary(
        Type=Name.XObject, Subtype=Name.Image, Width=bits.width, Height=bits.height, BitsPerComponent=8, Filter=Name.FlateDecode,
        ColorSpace=Array([Name.Indexed, Name.DeviceRGB, len(order) - 1, pikepdf.String(b"".join(bytes(t) for t in tuples))]), Mask=_stencil(doc, pdf, bits))
    return [Layer(pdf.make_indirect(stream))]


def _picture(pdf: pikepdf.Pdf, im, quality: int) -> pikepdf.Stream:
    """Imagen en color, o en gris si no tiene color, en JPEG."""
    if im.mode != "L":
        im = im.convert("RGB")
        if all(c.getextrema()[1] == 0 for c in _differences(im)):
            im = im.getchannel("R")
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality, optimize=True, **({"subsampling": 0} if quality >= 80 and im.mode == "RGB" else {}))
    stream = pikepdf.Stream(pdf, buf.getvalue())
    stream.stream_dict = Dictionary(Type=Name.XObject, Subtype=Name.Image, Width=im.width, Height=im.height, BitsPerComponent=8,
                                    ColorSpace=Name.DeviceGray if im.mode == "L" else Name.DeviceRGB, Filter=Name.DCTDecode)
    return pdf.make_indirect(stream)


def _differences(im) -> tuple:
    from PIL import ImageChops

    r, g, b = im.split()
    return ImageChops.difference(r, g), ImageChops.difference(g, b)


def _solid(im) -> tuple[int, ...] | None:
    """El color de una imagen lisa."""
    ranges = im.convert("RGB").getextrema()
    return tuple((a + b) // 2 for a, b in ranges) if all(b - a <= FLAT for a, b in ranges) else None


def _ink(path: Path, cover: Path):
    """El color de los trazos: uno solo, o una imagen con el de cada zona.

    `ddjvu` los pinta sobre blanco y con los bordes suavizados: con la parte cubierta de cada punto se recupera el color, y
    donde no hay trazos se pone el del más cercano, para que al ampliar la imagen no entre blanco por los bordes."""
    import numpy as np
    from PIL import Image

    with Image.open(path) as im:
        color = np.asarray(im.convert("RGB"), dtype=np.float32)
    with Image.open(cover) as im:
        part = (255 - np.asarray(im.convert("L"), dtype=np.float32)) / 255
    if part.shape != color.shape[:2]:
        return (0, 0, 0)
    best = float(part.max())
    if best <= 0:
        return (0, 0, 0)
    sure = part >= min(0.35, best)
    ink = np.clip(255 - (255 - color) / np.maximum(part, 0.01)[..., None], 0, 255)
    middle = np.median(ink[sure], axis=0)
    if int((np.abs(ink[sure] - middle).max(axis=1) > SAME_INK).sum()) < 3:
        return tuple(int(round(v)) for v in middle)
    from scipy.ndimage import distance_transform_edt

    rows, cols = distance_transform_edt(~sure, return_distances=False, return_indices=True)
    return Image.fromarray(ink[rows, cols].round().astype("uint8"), "RGB")


def _fill(color: tuple[int, ...]) -> str:
    if len(set(color)) == 1:
        return f"{color[0] / 255:.3f} g"
    return " ".join(f"{c / 255:.3f}" for c in color) + " rg"


def _link(doc: Document, n: int, area: list, scale: float, kids: list):
    """Un enlace del DjVu, a otra página o a internet. Lo demás (rutas del equipo, guiones) no se copia."""
    url = area[1] if len(area) > 1 else ""
    if isinstance(url, list):
        url = url[1] if len(url) > 1 and url[0] == "url" else ""
    shape = next((s for s in area[2:] if isinstance(s, list) and s and s[0] in ("rect", "oval", "text", "poly", "line")), None)
    if not isinstance(url, Text) or not url or shape is None:
        return None
    values = _ints(shape[1:])
    if not values or len(values) < 4:
        return None
    if shape[0] in ("poly", "line"):
        xs, ys = values[::2], values[1::2]
        box = (min(xs), min(ys), max(xs), max(ys))
    else:
        box = (values[0], values[1], values[0] + values[2], values[1] + values[3])
    rect = [round(v * scale, 2) for v in _seen(doc.pages[n], box)]
    note = Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=Array(rect), Border=Array([0, 0, 0]), F=4)
    if url.startswith("#"):
        goal = doc.target(url, n)
        if goal is None:
            return None
        note.Dest = Array([kids[goal].obj, Name.XYZ, None, doc.pages[goal].points[1], None])
        return note
    url = f"http://{url}" if url.lower().startswith("www.") else str(url)
    if len(url) > 2000 or not LINKS.fullmatch(url):
        return None
    from urllib.parse import quote

    note.A = Dictionary(Type=Name.Action, S=Name.URI, URI=pikepdf.String(quote(url, safe="%/:=&?~#+!$,;'@()*[]")))
    return note


def _outline(doc: Document, pdf: pikepdf.Pdf) -> None:
    entries = doc.outline()
    if not entries:
        return
    left = MAX_BOOKMARKS

    def build(items: list, depth: int) -> list:
        nonlocal left
        out = []
        for item in items:
            if left <= 0 or not isinstance(item, list) or not item or not isinstance(item[0], Text):
                continue
            left -= 1
            goal = doc.target(item[1]) if len(item) > 1 and isinstance(item[1], Text) and item[1].startswith("#") else None
            title = " ".join(item[0].split())[:300] or "…"
            entry = pikepdf.OutlineItem(title) if goal is None else pikepdf.OutlineItem(
                title, Array([pdf.pages[goal].obj, Name.XYZ, None, doc.pages[goal].points[1], None]))
            inner = build(item[2:], depth + 1) if depth < MAX_DEPTH else []
            entry.children.extend(inner)
            entry.is_closed = depth > 0
            out.append(entry)
        return out

    with pdf.open_outline() as outline:
        outline.root.extend(build(entries, 0))


def _labels(doc: Document, pdf: pikepdf.Pdf) -> None:
    """La numeración del libro (i, ii, 1, 2…), si el DjVu la trae en los títulos de sus páginas."""
    titles = [p.label if len(p.label) <= 10 else "" for p in doc.pages]
    if not any(t and t != str(n + 1) for n, t in enumerate(titles)):
        return
    nums = Array()
    for n, title in enumerate(titles):
        nums.append(n)
        nums.append(Dictionary(P=pikepdf.String(title)) if title else Dictionary(S=Name.D, St=n + 1))
    pdf.Root.PageLabels = pdf.make_indirect(Dictionary(Nums=nums))


def _weight(image: pikepdf.Stream) -> int:
    mask = image.get("/Mask")
    return memoryview(image.get_raw_stream_buffer()).nbytes + (_weight(mask) if isinstance(mask, pikepdf.Stream) else 0)


def _to_disk(pdf: pikepdf.Pdf, writer: InvisibleText, path: Path) -> pikepdf.Pdf:
    """Guarda lo hecho y sigue sobre el archivo, que se lee según haga falta: un libro de fotos no cabe en memoria."""
    pdf.Root.Fuente = writer.font
    pdf.save(path)
    pdf.close()
    pdf = pikepdf.open(path)
    writer.pdf, writer.font = pdf, pdf.Root.Fuente
    del pdf.Root.Fuente
    return pdf


def convert(ctx: ToolContext, path: Path, dst: Path, work: Path, report=lambda part: None) -> tuple[bool, list[int]]:
    """Escribe el PDF. Devuelve si había texto y qué páginas estaban dañadas."""
    from PIL import Image

    doc = Document(ctx, path, work)
    total = len(doc.pages)
    if total > ctx.plan.pdf_pages:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"pdf_pages:{total}>{ctx.plan.pdf_pages}")
    for p in doc.pages:
        back = p.back if p.layered else (p.width, p.height)
        for pixels, most in ((p.width * p.height, MAX_PIXELS), (back[0] * back[1] if back else 0, ctx.settings.IMAGE_MAX_PIXELS)):
            if pixels > most:
                raise ToolError(ErrorCode.LIMIT_EXCEEDED, pixels_detail(pixels, most))
    quality, black = ctx.options.calidad, ctx.options.modo == "black"
    pdf = pikepdf.new()
    writer = InvisibleText(pdf)
    broken: list[int] = []
    has_text = False
    held = parts = 0
    for n, p in enumerate(doc.pages):  # las que no han llegado miden como la anterior
        if p.missing and n:
            p.width, p.height, p.dpi = doc.pages[n - 1].size + (doc.pages[n - 1].dpi,)
    for start in range(0, total, BATCH):
        report(start / total)
        numbers = [n for n in range(start, min(total, start + BATCH)) if not doc.pages[n].missing]
        if numbers:
            doc.read_text(numbers)
        pages = {n: doc.pages[n] for n in range(start, min(total, start + BATCH))}
        whole = [] if black else [n for n in numbers if not pages[n].layered or not (pages[n].mask or pages[n].back)]
        masks = doc.layer("pbm", "black", 1, numbers) if black else doc.layer("pbm", "mask", 1, [n for n in numbers if pages[n].mask and n not in whole])
        backs: dict[int, Path] = doc.layer("ppm", None, 1, whole)
        inks: dict[int, tuple] = {}
        if not black:
            groups: dict[tuple[str, int], list[int]] = {}
            for n in numbers:
                p = pages[n]
                if n in whole:
                    continue
                if p.back:
                    groups.setdefault(("back", _reduction(p, p.back)), []).append(n)
                if p.mask and (p.ink or p.palette):
                    groups.setdefault(("ink", max(4, _reduction(p, p.ink)) if p.ink else 6), []).append(n)
            for (kind, red), some in groups.items():
                if kind == "back":
                    backs |= doc.layer("ppm", "background", red, some)
                else:
                    colors, covers = doc.layer("ppm", "foreground", red, some), doc.layer("pgm", "mask", red, some)
                    inks |= {n: (colors[n], covers[n]) for n in some if n in colors and n in covers}
        for n, p in pages.items():
            width, height = p.points
            sheet = pdf.add_blank_page(page_size=(width, height))
            layers: list[Layer] = []
            content = []
            # Cada capa que la página dice tener tiene que haber salido: si no, está dañada.
            if n not in masks and n not in backs or p.mask and not black and n not in masks and n not in whole:
                broken.append(n + 1)
            if n in backs:
                with Image.open(backs[n]) as im:
                    im.load()
                    if (flat := _solid(im)) is None:
                        layers.append(Layer(_picture(pdf, im, quality)))
                    elif min(flat) < 254:
                        content.append(f"q {_fill(flat)} 0 0 {width:.3f} {height:.3f} re f Q")
            if n in masks:
                with Image.open(masks[n]) as im:
                    bits = im.convert("1")
                ink = _ink(*inks[n]) if n in inks else (0, 0, 0)
                colors: list[Layer] = []
                if not isinstance(ink, tuple) and p.palette and bits.width * bits.height <= PALETTE_PIXELS and (full := doc.layer("ppm", "foreground", 1, [n])):
                    colors = _palette(doc, pdf, full[n], bits)
                    full[n].unlink()
                if not colors and (stencil := _stencil(doc, pdf, bits)) is not None:
                    if isinstance(ink, tuple):
                        colors = [Layer(stencil, ink)]
                    else:
                        picture = _picture(pdf, ink, max(75, quality))
                        picture.Mask = stencil
                        colors = [Layer(picture)]
                layers += colors
            objects = Dictionary()
            for k, layer in enumerate(layers):
                objects[f"/L{k}"] = layer.image
                held += _weight(layer.image)
                ink_color = _fill(layer.color) + " " if layer.color else ""
                content.append(f"q {ink_color}{width:.3f} 0 0 {height:.3f} 0 0 cm /L{k} Do Q")
            sheet.obj.Resources = Dictionary(XObject=objects)
            data = "\n".join(content).encode() + b"\n"
            scale = 72 / p.dpi
            words = b"".join(writer.row([Word(*_seen(p, (w.x0, w.y0, w.x1, w.y1)), w.text) for w in line], scale) for line in p.lines)
            if words:
                has_text = True
                sheet.obj.Resources.Font = Dictionary(T=writer.font)
                data += b"q BT 3 Tr\n" + words + b"ET Q\n"
            sheet.obj.Contents = pdf.make_stream(data)
            p.lines = []
        for file in work.iterdir():
            if file.suffix in (".pbm", ".pgm", ".ppm"):
                file.unlink()
        if held > HELD:
            parts += 1
            pdf = _to_disk(pdf, writer, work / f"parte-{parts}.pdf")
            (work / f"parte-{parts - 1}.pdf").unlink(missing_ok=True)
            held = 0
    if len(broken) == total:
        raise ToolError(ErrorCode.CORRUPT_FILE, "engine_input")
    kids = list(pdf.pages)
    for n, p in enumerate(doc.pages):
        notes = [note for area in p.links[:MAX_LINKS] if (note := _link(doc, n, area, 72 / p.dpi, kids)) is not None]
        if notes:
            kids[n].obj.Annots = pdf.make_indirect(Array([pdf.make_indirect(note) for note in notes]))
    if has_text:
        writer.close()
    _outline(doc, pdf)
    _labels(doc, pdf)
    for key, value in doc.metadata().items():
        pdf.docinfo[key] = value
    pdf.save(dst, object_stream_mode=pikepdf.ObjectStreamMode.generate, compress_streams=True)
    pdf.close()
    (work / f"parte-{parts}.pdf").unlink(missing_ok=True)
    return has_text, broken


def run(ctx: ToolContext) -> list[dict]:
    t = NOTES.get(ctx.locale, NOTES["es"])
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        name = derived_name(inp.name, "", "pdf")
        dst = ctx.output(name)
        has_text, broken = convert(ctx, inp.path, dst, ctx.work / f"djvu-{n}", lambda part, n=n: ctx.report((n + part) / len(ctx.inputs), None))
        notes = [] if has_text else [t["no_text"].format(name=inp.name)]
        if broken:
            pages = ", ".join(map(str, broken[:10])) + ("…" if len(broken) > 10 else "")
            notes.append(t["broken_one" if len(broken) == 1 else "broken"].format(name=inp.name, n=len(broken), pages=pages))
        outputs.append({"path": str(dst), "name": name, **({"note": " ".join(notes)} if notes else {})})
    return with_batch_zip(ctx, outputs, "djvu-pdf.zip")
