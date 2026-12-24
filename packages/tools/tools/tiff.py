"""TIFF con etiquetas mal escritas o con muestras que Pillow no conoce, puestos a punto antes de abrirlos (D-418).

Pillow y libtiff leen casi todo, pero dejaban en blanco o en negro escaneos corrientes (tiras de «0 bytes», paletas de 0 a
255) y rechazaban o estropeaban otros (12 bits, planos sueltos de 16 bits, decimales en color, BigTIFF de Motorola). Lo que
ya funciona no se toca: `mended` solo devuelve algo si hay algo que arreglar. Los datos se quedan donde están y se añaden
índices nuevos al final. El navegador hace lo mismo (`client-tools/src/tiff-arreglos.ts`).
"""
from __future__ import annotations

import io
import struct
from bisect import bisect_right
from dataclasses import dataclass

SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4, 16: 8, 17: 8, 18: 8}
MAX_PAGES = 5000
MAX_TAGS = 4096
LIMIT = 0xFFFF0000  # un TIFF corriente no pasa de 4 GB
MAX_MEASURES = 120_000_000  # decimales y enteros largos que se tienen en memoria a la vez
GROUP = 50_000_000  # bytes que se descomprimen a la vez
MAX_TILES = 50_000  # por plano; una foto de 100 megapíxeles en teselas de 256 son 1.500
LAYERS = 37724  # las capas de Photoshop, a veces cientos de megas: la imagen ya va combinada en la página
PLAIN = {1, 5, 8, 32773, 32946, 34925, 50000}  # compresiones de bytes: sin comprimir, LZW, Deflate, PackBits, LZMA y ZSTD
COLOURS = {0: 1, 1: 1, 2: 3, 5: 4, 8: 3, 9: 3}  # canales de color de cada interpretación
UNSIGNED, SIGNED, FLOAT = 1, 2, 3


@dataclass
class Tag:
    type: int
    count: int
    raw: bytes


class Page(dict):
    """Las etiquetas de una página, y si hay alguna cambiada."""

    order = "<"
    changed = False

    def numbers(self, tag: int) -> list[int]:
        item = self.get(tag)
        code = item and {1: "B", 3: "H", 4: "I", 13: "I", 16: "Q", 18: "Q"}.get(item.type)
        return list(struct.unpack(f"{self.order}{item.count}{code}", item.raw)) if code else []

    def number(self, tag: int, otherwise: int = 0) -> int:
        return (self.numbers(tag) or [otherwise])[0]

    def put(self, tag: int, *values: int, short: bool = False) -> None:
        code = "H" if short else "I"
        self[tag] = Tag(3 if short else 4, len(values), struct.pack(f"{self.order}{len(values)}{code}", *values))
        self.changed = True

    def drop(self, *tags: int) -> None:
        for tag in tags:
            self.pop(tag, None)


def _pages(data) -> tuple[list[Page], bool]:
    """Las páginas y si es un BigTIFF."""
    order = "<" if data[:2] == b"II" else ">"
    big = struct.unpack(order + "H", data[2:4])[0] == 43
    word, count_code, entry = ("Q", "Q", 20) if big else ("I", "H", 12)
    at = struct.unpack(order + word, data[8:16] if big else data[4:8])[0]
    head, inline = struct.calcsize(count_code), 8 if big else 4
    pages: list[Page] = []
    seen: set[int] = set()
    while at and at not in seen and len(pages) < MAX_PAGES:
        seen.add(at)
        n = struct.unpack(order + count_code, data[at:at + head])[0]
        if n > MAX_TAGS:
            raise ValueError("demasiadas etiquetas")
        page = Page()
        page.order = order
        for k in range(n):
            place = at + head + k * entry
            tag, kind, count = struct.unpack(order + "HH" + word, data[place:place + entry - inline])
            size = SIZES.get(kind, 0) * count
            if not size or tag == LAYERS:
                continue
            where = place + entry - inline
            if size > inline:
                where = struct.unpack(order + word, data[where:where + inline])[0]
            raw = bytes(data[where:where + size])
            if len(raw) == size:
                page[tag] = Tag(kind, count, raw)
        pages.append(page)
        end = at + head + n * entry
        at = struct.unpack(order + word, data[end:end + inline])[0]
    return pages, big


def _mend_tags(page: Page, length: int) -> None:
    if 322 in page and 324 not in page and 273 in page:  # teselas apuntadas como tiras
        page[324], page[325] = page.pop(273), page.pop(279, None) or Tag(4, 0, b"")
        page.changed = True
    places, counts = (324, 325) if 324 in page else (273, 279)
    starts, sizes = page.numbers(places), page.numbers(counts)
    if starts and counts in page and (len(sizes) != len(starts) or not all(sizes)):
        # Escáneres que escriben 0: cada tira acaba donde empieza la siguiente, como supone libtiff.
        order = [*sorted(starts), length]
        sizes += [0] * (len(starts) - len(sizes))
        page.put(counts, *(size or max(0, order[bisect_right(order, at, 0, len(starts))] - at) for at, size in zip(starts, sizes)))
    colours = page.numbers(320) if page.number(262, -1) == 3 else []
    if colours and 0 < max(colours) < 256:  # paleta de 0 a 255, en vez de hasta 65.535: el documento salía en negro
        page.put(320, *(v * 257 for v in colours), short=True)
    if 262 not in page and 256 in page and (273 in page or 324 in page):
        page.put(262, 2 if page.number(277, 1) >= 3 else 1, short=True)


def _odd(page: Page) -> bool:
    """¿Lleva muestras que Pillow no abre o abre mal?"""
    from PIL import TiffImagePlugin

    colour, bits, kinds = page.number(262, -1), page.numbers(258) or [1], page.numbers(339) or [1]
    spp = page.number(277, 1)
    if colour not in COLOURS or spp < COLOURS[colour] or spp > 8 or len(set(bits)) > 1 or len(set(kinds)) > 1:
        return False
    if page.number(259, 1) not in PLAIN or not page.numbers(256) or not page.numbers(257):
        return False
    depth = bits[0]
    if not 1 <= depth <= 64:
        return False
    if depth == 12 or 42113 in page and kinds[0] == FLOAT:  # Pillow deja oscuros los de 12 bits y no mira el «sin dato» de GDAL
        return True
    if page.number(284, 1) == 2 and spp > 1 and depth > 8 and page.number(259, 1) == 1:  # los lee como si fueran de 8
        return True
    prefix = b"II" if page.order == "<" else b"MM"
    rest = (depth,) * spp, tuple(page.numbers(338))
    return not any((prefix, colour, tuple(kinds[:1]), fill, *rest) in TiffImagePlugin.OPEN_INFO for fill in {1, page.number(266, 1)})


def _bytes(data, page: Page, places: list[int], sizes: list[int], line: int, rows: int, total: int) -> bytes:
    """Las tiras (o teselas) descomprimidas, una debajo de otra. Para las comprimidas se le dice a libtiff que son una imagen
    en gris de 8 bits tan ancha como la línea, por grupos: Pillow no abre las de más de 178 millones de puntos."""
    from PIL import Image

    strips = [data[at:at + size] for at, size in zip(places, sizes)]
    if page.number(259, 1) == 1:
        flip = bytes(int(f"{v:08b}"[::-1], 2) for v in range(256)) if page.number(266, 1) == 2 else None
        joined = b"".join(strip.ljust(line * rows, b"\0")[:line * rows] for strip in strips)[:line * total]
        return joined.translate(flip) if flip else joined
    out = []
    together = max(1, GROUP // (line * rows))
    for k in range(0, len(strips), together):
        some = strips[k:k + together]
        fake, starts, at = Page(), [], 8
        fake.order = page.order
        for strip in some:
            starts.append(at)
            at += len(strip)
        tall = min(rows * len(some), total - k * rows)
        for tag, values in {256: [line], 257: [tall], 258: [8], 259: [page.number(259)], 262: [1], 266: [page.number(266, 1)], 273: starts,
                            277: [1], 278: [rows], 279: [len(strip) for strip in some]}.items():
            fake.put(tag, *values)
        with Image.open(io.BytesIO(_written([b"\0" * 8, *some], [fake]))) as img:
            out.append(img.tobytes())
    return b"".join(out)


def _unpredict(rows, bits: int, spp: int, predictor: int, order: str):
    """Deshace el predictor: `rows` son bytes, (líneas, bytes por línea)."""
    import numpy as np

    if predictor == 2:
        if bits not in (8, 16, 32, 64):
            raise ValueError("predictor")
        values = rows.reshape(len(rows), -1).view(f"{order}u{bits // 8}")
        values = values.reshape(len(rows), -1, spp)
        return np.cumsum(values, axis=1, dtype=f"u{bits // 8}").astype(f"{order}u{bits // 8}").reshape(len(rows), -1).view(np.uint8)
    size = bits // 8
    added = np.cumsum(rows.reshape(len(rows), -1, spp), axis=1, dtype=np.uint8).reshape(len(rows), size, -1)
    planes = added.transpose(0, 2, 1)  # los bytes de cada número, primero el de más peso
    return np.ascontiguousarray(planes[..., ::-1] if order == "<" else planes).reshape(len(rows), -1)


def _values(rows, bits: int, kind: int, order: str, count: int):
    """Los números de unas líneas, `count` por línea."""
    import numpy as np

    rows = np.ascontiguousarray(rows)
    if kind == FLOAT and bits in (16, 32, 64):
        return rows.view(f"{order}f{bits // 8}")[:, :count].astype(np.float64 if bits == 64 else np.float32)
    if bits in (8, 16, 32):
        return rows.view(f"{order}{'i' if kind == SIGNED else 'u'}{bits // 8}")[:, :count]
    if bits == 24:
        three = rows.reshape(len(rows), -1, 3).astype(np.uint32)
        whole = (three[..., 0] | three[..., 1] << 8 | three[..., 2] << 16) if order == "<" else (three[..., 2] | three[..., 1] << 8 | three[..., 0] << 16)
        if kind != FLOAT:
            return whole[:, :count]
        exponent, rest = (whole >> 16 & 127).astype(int), (whole & 0xFFFF) / 65536
        return (np.where(whole >> 23, -1.0, 1.0) * np.where(exponent, np.ldexp(1 + rest, exponent - 63), np.ldexp(rest, -62))).astype(np.float32)[:, :count]
    if bits > 16 or kind not in (UNSIGNED, 4):
        raise ValueError("muestras")
    start = np.arange(count) * bits
    padded = np.pad(rows, ((0, 0), (0, 3))).astype(np.uint32)
    at = start >> 3
    window = padded[:, at] << 16 | padded[:, at + 1] << 8 | padded[:, at + 2]
    return window >> (24 - bits - (start & 7)).astype(np.uint32) & (2**bits - 1)


def _measured(values, bits: int, kind: int, colours: int, missing: float | None):
    """Decimales y enteros de medir a 8 bits: de 0 a 1 o de 0 a 255 van tal cual, y los demás, de su mínimo a su máximo;
    donde no hay dato, blanco."""
    import numpy as np

    steps = range(0, len(values), 256)  # por partes, que en doble precisión no quepan dos copias enteras

    def valid(part):
        good = np.isfinite(part)
        return good if missing is None else good & ~np.isclose(part, missing, rtol=1e-6, atol=0)

    low, high = np.inf, -np.inf
    for k in steps:
        part = values[k:k + 256, :, :colours].astype(np.float64)
        if (part := part[valid(part)]).size:
            low, high = min(low, float(part.min())), max(high, float(part.max()))
    scale = 255 / (high - low) if high > low else 1.0
    if low >= 0 and high <= 1 and kind == FLOAT:
        low, scale = 0.0, 255.0
    elif low >= 0 and high <= 255:
        low, scale = 0.0, 1.0
    elif low >= 0 and high <= 65535 and kind != FLOAT and bits > 16:
        low, scale = 0.0, 1 / 257
    full = 1 if kind == FLOAT else 2 ** (bits - 1 if kind == SIGNED else bits) - 1
    out = np.empty(values.shape, dtype=np.uint8)
    for k in steps:
        part = values[k:k + 256].astype(np.float64)
        good = valid(part)
        part = np.where(good, part, 0)
        part[..., :colours] = np.where(good[..., :colours], (part[..., :colours] - low) * scale, 255)
        part[..., colours:] *= 255 / full
        out[k:k + 256] = np.rint(np.clip(part, 0, 255)).astype(np.uint8)
    return out


def _plain_samples(data, page: Page, max_pixels: int):
    """La página en 8 bits, intercalada: (alto, ancho, canales)."""
    import numpy as np

    width, height, spp = page.number(256), page.number(257), page.number(277, 1)
    bits, kind, planar = page.number(258, 1), page.number(339, 1), page.number(284, 1) == 2 and spp > 1
    predictor, order = page.number(317, 1), page.order
    if bits == 8 and kind == SIGNED:  # como libtiff y Pillow, que no miran el signo de los de 8 bits
        kind = UNSIGNED
    if not 0 < width * height <= max_pixels:
        raise ValueError("medidas")
    colour = page.number(262)
    lab, plain = colour in (8, 9) and bits == 16, kind in (UNSIGNED, 4) and bits <= 16
    if not plain and not lab and width * height * spp > MAX_MEASURES:
        raise ValueError("medidas")
    each = 1 if planar else spp
    tiled = 324 in page
    places, sizes = page.numbers(324 if tiled else 273), page.numbers(325 if tiled else 279)
    if not sizes and page.number(259, 1) == 1:
        sizes = [len(data)] * len(places)
    if not places or len(places) != len(sizes):
        raise ValueError("tiras")
    wide, rows = (page.number(322), page.number(323)) if tiled else (width, min(page.number(278, height) or height, height))
    if wide < 1 or rows < 1:
        raise ValueError("teselas")
    line = -(-wide * each * bits // 8)
    across, down = -(-width // wide), -(-height // rows)
    group = across * down
    planes = []
    for p in range(spp if planar else 1):
        some, much = places[p * group:(p + 1) * group], sizes[p * group:(p + 1) * group]
        if len(some) != group or wide * rows * group > 4 * max_pixels or tiled and group > MAX_TILES:
            raise ValueError("tiras")
        total = rows * group if tiled else height
        raw = np.frombuffer(_bytes(data, page, some, much, line, rows, total).ljust(line * total, b"\0"), dtype=np.uint8).reshape(total, line)
        kept = np.uint8 if plain or lab else np.float64 if bits == 64 else np.float32 if kind == FLOAT else np.int64 if bits == 32 else np.int32
        out = np.empty((height, width, each), dtype=kept)
        for first in range(0, total, 256 if not tiled else rows):
            part = raw[first:first + (256 if not tiled else rows)]
            if predictor in (2, 3):
                part = _unpredict(part, bits, each, predictor, order)
            values = _values(part, bits, kind, order, wide * each).reshape(len(part), wide, each)
            if lab:  # el byte alto, con su signo si lo lleva
                values = values.astype(np.int32) >> 8 & 255
            elif plain:
                values = np.rint(values * (255 / (2**bits - 1)))
            k = first // rows if tiled else 0
            top, left = (k // across * rows, k % across * wide) if tiled else (first, 0)
            here = out[top:top + len(part), left:left + wide]
            here[...] = values[:here.shape[0], :here.shape[1]]
        planes.append(out)
    values = np.concatenate(planes, axis=2) if planar else planes[0]
    if plain or lab:
        return values
    text = page.get(42113)  # el valor que GDAL usa para «sin dato»
    try:
        missing = float(text.raw.split(b"\0")[0]) if text else None
    except ValueError:
        missing = None
    return _measured(values, bits, kind, COLOURS[colour], missing)


def _written(parts: list, pages: list[Page]) -> bytes:
    """Los datos, cada uno en su sitio, y unos índices nuevos al final, como TIFF corriente. Los ocho primeros bytes son la cabecera."""
    order = pages[0].order
    first = end = sum(map(len, parts)) + sum(map(len, parts)) % 2
    blocks = [b"\0" * (sum(map(len, parts)) % 2)]
    for k, page in enumerate(pages):
        entries, extra, at = [], [], end + 2 + 12 * len(page) + 4
        for tag in sorted(page):
            item = page[tag]
            kind, raw = item.type, item.raw
            if kind in (16, 17, 18):
                kind, raw = 4, struct.pack(f"{order}{item.count}I", *struct.unpack(f"{order}{item.count}Q", raw))
            if len(raw) > 4:
                entries.append(struct.pack(order + "HHII", tag, kind, item.count, at))
                raw += b"\0" * (len(raw) % 2)
                extra.append(raw)
                at += len(raw)
            else:
                entries.append(struct.pack(order + "HHI", tag, kind, item.count) + raw.ljust(4, b"\0"))
        following = at if k + 1 < len(pages) else 0
        blocks += [struct.pack(order + "H", len(entries)), *entries, struct.pack(order + "I", following), *extra]
        end = at
    if end > LIMIT:
        raise ValueError("más de 4 GB")
    header = (b"II" if order == "<" else b"MM") + struct.pack(order + "HI", 42, first)
    with memoryview(parts[0]) as start, start[8:] as rest:  # una sola copia, que hay TIFF de cientos de megas
        return b"".join([header, rest, *parts[1:], *blocks])


def mended(data, max_pixels: int) -> bytes | None:
    """El TIFF arreglado, o None si no hacía falta o no se puede: entonces decide Pillow, como siempre."""
    if bytes(data[:4]) not in (b"II*\0", b"MM\0*", b"II+\0", b"MM\0+"):
        return None
    from PIL import Image

    try:
        pages, big = _pages(data)
        if not pages:
            return None
        added, end = [], len(data) + len(data) % 2
        for page in pages:
            _mend_tags(page, len(data))
            # Todas las páginas juntas no pasan de lo que ocupa una de las más grandes: cien índices pueden señalar los mismos datos.
            room = max_pixels - (end - len(data)) // 4
            if not _odd(page) or page.number(256) * page.number(257) > room:
                continue
            try:
                samples = _replace(page, _plain_samples(data, page, room))
            except (ValueError, struct.error, OSError, MemoryError, Image.DecompressionBombError):
                continue
            page.put(273, end)
            added.append(samples + b"\0" * (len(samples) % 2))
            end += len(added[-1])
        if not any(page.changed for page in pages) and not (big and pages[0].order == ">"):  # Pillow no abre los BigTIFF de Motorola
            return None
        return _written([data, b"\0" * (len(data) % 2), *added], pages)
    except (ValueError, struct.error, IndexError, OverflowError):
        return None


def _replace(page: Page, samples) -> bytes:
    """Deja las etiquetas como las de una página de 8 bits sin comprimir, y da sus datos: el color y, si la hay, la transparencia."""
    import numpy as np

    height, width, spp = samples.shape
    colour = page.number(262)
    colours = COLOURS[colour]
    extra = page.numbers(338)
    alpha = next((k for k, v in enumerate(extra) if v in (1, 2)), None)
    kept = list(range(colours)) + ([colours + alpha] if alpha is not None and colours + alpha < spp and colour in (0, 1, 2) else [])
    if len(kept) < spp:
        samples = samples[..., kept]
    if colour == 0:
        samples = samples.copy()
        samples[..., :colours] = 255 - samples[..., :colours]
        page.put(262, 1, short=True)
    plain = np.ascontiguousarray(samples).tobytes()
    page.drop(259, 266, 317, 322, 323, 324, 325, 339, 338, 320, 42113)
    page.put(258, *[8] * len(kept), short=True)
    page.put(259, 1, short=True)
    page.put(277, len(kept), short=True)
    page.put(278, height)
    page.put(279, len(plain))
    page.put(284, 1, short=True)
    if len(kept) > colours:
        page.put(338, extra[alpha], short=True)
    return plain
