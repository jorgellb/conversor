"""Imágenes sueltas a PDF con img2pdf, para todas las herramientas que lo hacen (D-277).

Los JPEG, PNG, TIFF y GIF entran sin recomprimir, salvo los que img2pdf no admite (TIFF de 16 bits, en Lab o girados, PNG
de 16 bits con transparencia…), que pasan antes a 8 bits con sus colores (D-375). Lo demás pasa a PNG ya girado según su EXIF
y con su transparencia. De un
JPEG o un MPO (el de los móviles con una segunda imagen) solo entran la imagen, su perfil de color y su giro: ni la ubicación
ni los datos de la cámara pasan al PDF (D-373).
"""
from __future__ import annotations

import io
from pathlib import Path

import img2pdf
from PIL import Image, ImageChops, ImageOps, ImageSequence, ImageStat, TiffImagePlugin

from core.errors import ErrorCode, ToolError
from tools.base import open_image, pixels_detail
from tools.modos import screen, to_8bit, upright
from tools.pdf.muestras import strip_jpeg

NATIVE = {"JPEG", "PNG", "TIFF", "GIF"}
MIRRORED = (2, 4, 5, 7)
NEEDED = (0x0112, 0x011A, 0x011B, 0x0128)  # lo que img2pdf mira del EXIF: el giro y los ppp, que dan el tamaño de la hoja


def _jpeg_blob(img: Image.Image, data: bytes) -> bytes:
    turn = img.getexif().get(0x0112, 1)
    if turn in MIRRORED:  # las de algunas cámaras frontales: img2pdf no sabe voltearlas y salían del revés
        buf = io.BytesIO()
        ImageOps.exif_transpose(img).save(buf, format="JPEG", quality=95, subsampling=0, icc_profile=img.info.get("icc_profile"))
        return buf.getvalue()
    bare = strip_jpeg(data)
    if bare is None:
        return data
    exif = Image.Exif()
    exif.update({tag: value for tag, value in img.getexif().items() if tag in NEEDED})
    if not exif:
        return bare
    block = exif.tobytes()
    return bare[:2] + b"\xff\xe1" + (len(block) + 2).to_bytes(2, "big") + block + bare[2:]


def _tiff_fits(page: Image.Image) -> bool:
    """¿La admite img2pdf tal cual? Con más de 8 bits, en Lab o en decimales lanza un error, y las giradas las gira dos veces:
    Pillow ya las endereza al leerlas."""
    bits, turn = page.tag_v2.get(258, (1,)), page.tag_v2.get(274, 1)
    return page.mode in ("1", "L", "LA", "P", "RGB", "RGBA", "CMYK") and max(bits) <= 8 and turn == 1


def _segments(jpeg: bytes) -> tuple[dict[int, list[bytes]], bytes] | None:
    """Los segmentos de cabecera de un JPEG, por marca, y sus datos comprimidos."""
    found: dict[int, list[bytes]] = {}
    at = 2
    while at + 4 <= len(jpeg) and jpeg[at] == 0xFF:
        kind, size = jpeg[at + 1], int.from_bytes(jpeg[at + 2:at + 4], "big") + 2
        found.setdefault(kind, []).append(jpeg[at:at + size])
        at += size
        if kind == 0xDA:
            end = jpeg.rfind(b"\xff\xd9")
            return found, jpeg[at:end if end >= at else len(jpeg)]
    return None


def _joined(strips: list[bytes]) -> bytes | None:
    """Las tiras JPEG de una página en un solo JPEG, sin recomprimir: los datos se unen con marcas de reinicio, que ponen a cero
    la predicción igual que el principio de cada tira. None si no son iguales entre sí."""
    if len(strips) == 1:
        return strips[0]
    read = [_segments(strip) for strip in strips]
    if None in read or any(set(head) - {0xC0, 0xDA} - set(range(0xE0, 0xF0)) for head, _ in read):
        return None  # progresivo, con reinicios o con sus propias tablas
    frames = [head[0xC0][0] for head, _ in read if 0xC0 in head]
    scan = read[0][0][0xDA][0]
    if len(frames) != len(strips) or any(head[0xDA] != [scan] for head, _ in read):
        return None
    shape = {f[:5] + f[7:] for f in frames}
    heights = [int.from_bytes(f[5:7], "big") for f in frames]
    factors = [frames[0][11 + 3 * k] for k in range(frames[0][9])]
    across, down = (8 * max(f >> 4 for f in factors), 8 * max(f & 15 for f in factors)) if len(factors) > 1 else (8, 8)
    every = -(-int.from_bytes(frames[0][7:9], "big") // across) * (heights[0] // down)
    if len(shape) > 1 or heights[0] % down or len(set(heights[:-1])) > 1 or heights[-1] > heights[0] or not 0 < every < 65536:
        return None
    data = b"".join(body + bytes((0xFF, 0xD0 + k % 8)) for k, (_, body) in enumerate(read[:-1])) + read[-1][1]
    frame = frames[0][:5] + sum(heights).to_bytes(2, "big") + frames[0][7:]
    return b"\xff\xd8" + frame + b"\xff\xdd\0\x04" + every.to_bytes(2, "big") + scan + data + b"\xff\xd9"


def _tiff_jpeg(page: Image.Image, data: bytes) -> bytes | None:
    """El JPEG que lleva dentro una página escaneada en color, sin recomprimir, o None si no se puede."""
    tags = page.tag_v2
    where, sizes = (tags.get(273), tags.get(279)) if 273 in tags else (tags.get(324), tags.get(325))
    if tags.get(259) != 7 or tags.get(262) not in (1, 2, 6) or tags.get(274, 1) != 1 or not where or not sizes:
        return None
    strips = [data[at:at + size] for at, size in zip(where, sizes)]
    if any(strip[:2] != b"\xff\xd8" for strip in strips) or len(strips) > 1 and 273 not in tags:
        return None  # las teselas no están una debajo de otra
    body = _joined(strips)
    if body is None:
        return None
    exif = Image.Exif()
    if page.info.get("dpi"):
        exif[0x011A], exif[0x011B], exif[0x0128] = *(float(v) for v in page.info["dpi"]), 2
    parts = [(0xE1, exif.tobytes())] if exif else []
    if tags[262] == 2:  # guardado en RGB: sin esta marca, los lectores lo toman por YCbCr
        parts.append((0xEE, b"Adobe\0\x64\0\0\0\0\0"))
    icc = page.info.get("icc_profile") or b""
    chunks = [icc[i:i + 65000] for i in range(0, len(icc), 65000)]
    parts += [(0xE2, b"ICC_PROFILE\0" + bytes((k + 1, len(chunks))) + chunk) for k, chunk in enumerate(chunks)]
    head = b"".join(bytes((0xFF, kind)) + (len(part) + 2).to_bytes(2, "big") + part for kind, part in parts)
    tables = bytes(tags.get(347) or b"")[2:-2]
    jpeg = b"\xff\xd8" + head + tables + body[2:]
    try:
        with Image.open(io.BytesIO(jpeg)) as alone:
            if (alone.size, alone.mode) != (page.size, page.mode):
                return None
            # Se comprueba que se ve igual: en las tiras solo cambia el suavizado del color en las uniones.
            return jpeg if max(ImageStat.Stat(ImageChops.difference(alone, page)).mean) < 2 else None
    except (OSError, SyntaxError, ValueError):
        return None


def _tiff_blob(img: Image.Image, data: bytes, max_pixels: int) -> bytes | list[bytes]:
    fits, jpegs = True, []
    for page in ImageSequence.Iterator(img):
        if page.width * page.height > max_pixels:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, pixels_detail(page.width * page.height, max_pixels))
        fits = _tiff_fits(page) and fits
        jpegs.append(_tiff_jpeg(page, data) if None not in jpegs else None)
        page.load()
    if None not in jpegs:
        return jpegs
    if fits:
        return data
    buf = io.BytesIO()
    with TiffImagePlugin.AppendingTiffWriter(buf, True) as out:
        for page in ImageSequence.Iterator(img):
            dpi, icc = page.info.get("dpi"), page.info.get("icc_profile")
            plain = to_8bit(upright(page))
            if plain.mode not in ("1", "L", "P", "RGB", "RGBA", "CMYK"):
                plain, icc = screen(plain), None
            extra = {key: value for key, value in (("dpi", dpi), ("icc_profile", icc)) if value}
            plain.save(out, format="TIFF", compression="tiff_adobe_deflate", **extra)
            out.newFrame()
    return buf.getvalue()


def _png_fits(data: bytes) -> bool:
    """img2pdf no admite los de 16 bits con transparencia ni los de gris de 16 bits entrelazados."""
    bits, colour, interlaced = data[24], data[25], data[28]
    return bits <= 8 or not (colour in (4, 6) or interlaced or b"tRNS" in data[:4096])


def _lossy(path: Path) -> bool:
    """¿Una foto que ya perdió calidad al guardarse? WEBP con pérdida o AVIF."""
    with path.open("rb") as f:
        head = f.read(4096)
    return head[8:12] == b"WEBP" and b"VP8 " in head or head[4:12] in (b"ftypavif", b"ftypavis")


def photo_jpeg(img: Image.Image) -> bytes:
    """Una foto en JPG de una calidad en la que no se nota: en PNG ocupaba en el PDF entre cuatro y diez veces más (D-434)."""
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=95, icc_profile=img.info.get("icc_profile"))
    return buf.getvalue()


def image_blob(path: Path, max_pixels: int) -> bytes | list[bytes]:
    """Los bytes que se dan a img2pdf (una lista si son las páginas sueltas de un TIFF). Un archivo cortado o ilegible es CORRUPT_FILE, no un fallo interno."""
    with open_image(path, max_pixels) as img:
        try:
            if img.format in ("JPEG", "MPO"):
                return _jpeg_blob(img, path.read_bytes())
            if img.format == "TIFF":
                return _tiff_blob(img, img.fp.getvalue() if isinstance(img.fp, io.BytesIO) else path.read_bytes(), max_pixels)
            img.load()
            if img.format in NATIVE:
                data = path.read_bytes()
                if img.format != "PNG" or _png_fits(data):
                    return data
            img = to_8bit(ImageOps.exif_transpose(img))
            alpha = img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info
            if not alpha and _lossy(path):
                return photo_jpeg(img)
            buf = io.BytesIO()
            img.convert("RGBA" if alpha else "RGB").save(buf, format="PNG")
            return buf.getvalue()
        except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
            raise ToolError(ErrorCode.CORRUPT_FILE, "Imagen no válida") from exc


def images_pdf(blobs: list[bytes | list[bytes]] | bytes, layout=None) -> bytes:
    """`img2pdf.convert` con los errores del usuario traducidos. Una orientación EXIF no válida (0) se ignora."""
    if isinstance(blobs, list):
        blobs = [page for blob in blobs for page in (blob if isinstance(blob, list) else [blob])]
    extra = {"layout_fun": layout} if layout is not None else {}
    try:
        return img2pdf.convert(blobs, rotation=img2pdf.Rotation.ifvalid, **extra)
    except img2pdf.NegativeDimensionError as exc:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "image_margin") from exc
    except (img2pdf.ImageOpenError, OSError, SyntaxError) as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "Imagen no válida") from exc
    except ValueError as exc:
        if "page size" in str(exc).lower():
            raise ToolError(ErrorCode.INVALID_OPTIONS, "image_page_size") from exc
        raise ToolError(ErrorCode.ENGINE_FAILED, type(exc).__name__) from exc
    except (img2pdf.PdfTooLargeError, img2pdf.JpegColorspaceError, img2pdf.UnsupportedColorspaceError) as exc:
        raise ToolError(ErrorCode.ENGINE_FAILED, type(exc).__name__) from exc


def a4_layout():
    return img2pdf.get_layout_fun(pagesize=(img2pdf.mm_to_pt(210), img2pdf.mm_to_pt(297)), fit=img2pdf.FitMode.into, auto_orient=True)
