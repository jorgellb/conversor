"""Las imágenes de un PDF, a la resolución y la calidad que hacen falta para como se ven (comprimir-pdf, D-421).

- Cada imagen se queda con los puntos por pulgada pedidos **al tamaño al que se ve** (tools/pdf/vistas.py), no a toda la página.
- Las capturas, los gráficos y los logotipos llevan letra y bordes: se les deja más resolución y, si compensa, siguen sin pérdida.
- El blanco y negro puro va en JBIG2 o G4, sin perder un punto: se comprueba contra lo que lee PDFium.
"""
from __future__ import annotations

import io
import time
from dataclasses import dataclass
from pathlib import Path

import pikepdf
from PIL import Image, ImageChops
from pikepdf import Name, PdfImage

from tools.pdf import bitonal, muestras

PLAIN = ("/DeviceRGB", "/DeviceGray", "/ICCBased")
BILEVEL = {"/JBIG2Decode", "/CCITTFaxDecode"}
GRAPHIC_DETAIL = 1.5  # las letras de una captura necesitan más puntos que una foto
# Partes de los puntos a partir de las que una imagen lleva gráficos o texto y no es solo una foto (medidas en 69 imágenes de
# PDF públicos): iguales al de al lado; o casi iguales, por el grano de un JPEG, con algún salto brusco, que es un borde.
FLAT, NEARLY_FLAT, EDGES = 0.3, 0.5, 0.02
SLACK = 1.15  # por menos de esto no compensa emborronarla
SMALL = 1500  # bytes: por debajo no hay nada que ganar
BITONAL_SECONDS = 240  # en todo el documento
MAX_BITONAL_PIXELS = 150_000_000
MAX_JPX_PIXELS = 60_000_000  # JPEG 2000 se lee entero y despacio: un mapa de 200 millones de puntos tardaba medio minuto


@dataclass
class Target:
    """Cómo se piden las imágenes. `page_side`: píxeles del lado mayor a toda página; ninguna pasa de ahí."""

    dpi: int | None
    quality: int | None
    gray: bool = False
    jpx: bool = False
    page_side: int | None = None
    graphic_detail: float = GRAPHIC_DETAIL
    gain: float = 0.95  # la parte de lo que ocupaba por debajo de la cual compensa cambiarla
    work: Path | None = None  # carpeta para `jbig2`; sin ella el blanco y negro se queda como está
    bitonal_time: float = 0.0


def ratio(size: tuple[int, int], seen: tuple[float, float] | None, target: Target, detail: float = 1.0) -> float:
    """Por cuánto hay que multiplicar el tamaño de la imagen (1: se queda como está)."""
    wanted = target.page_side / max(size) if target.page_side else 1.0
    if seen and target.dpi:
        wanted = min(wanted, max(seen[0] / size[0], seen[1] / size[1]) * target.dpi * detail)
    return wanted if 0 < wanted < 1 / SLACK else 1.0


def scaled(img: Image.Image, by: float) -> Image.Image:
    return img if by >= 1 else img.resize((max(1, round(img.width * by)), max(1, round(img.height * by))), Image.LANCZOS)


def is_graphic(img: Image.Image) -> bool:
    """Una captura, un gráfico, un logotipo o una figura con rótulos. En una foto, casi ningún punto repite al de al lado."""
    import numpy as np

    if img.width < 2:
        return False
    rows = img.resize((img.width, min(img.height, 400)), Image.NEAREST)  # filas sueltas, sin copiar entera una imagen enorme
    dots = np.asarray(rows if rows.mode in ("L", "RGB", "CMYK") else rows.convert("RGB")).astype(np.int16)
    step = np.abs(dots[:, 1:] - dots[:, :-1])
    step = step.max(axis=2) if step.ndim == 3 else step
    return bool((step == 0).mean() >= FLAT or ((step <= 4).mean() >= NEARLY_FLAT and (step > 50).mean() >= EDGES))


def _pixels(xobj: pikepdf.Stream, gray: bool) -> Image.Image | None:
    """La imagen lista para recomprimir en su mismo espacio de color (RGB, gris o CMYK), o None si es mejor no tocarla."""
    space, filters = xobj.get("/ColorSpace"), muestras.filters_of(xobj)
    if set(filters) & BILEVEL or int(xobj.get("/BitsPerComponent", 8)) != 8 or space is None or int(xobj.get("/SMaskInData", 0)):
        return None
    if "/JPXDecode" in filters and int(xobj.Width) * int(xobj.Height) > MAX_JPX_PIXELS:
        return None
    if _plain_decode(xobj):
        del xobj["/Decode"]
    if muestras.is_cmyk(space):
        return muestras.shown(xobj) if gray else muestras.inks(xobj)
    pimg = PdfImage(xobj)
    if pimg.is_separation and not gray and filters == ["/DCTDecode"]:  # una sola tinta: sus puntos van como los de un gris
        img = Image.open(io.BytesIO(xobj.read_raw_bytes()))
        return img if img.mode == "L" else None
    if "/Decode" in xobj or pimg.indexed or pimg.is_separation or pimg.is_device_n or pimg.colorspace not in PLAIN:
        return None
    img = pimg.as_pil_image()
    if img.mode in ("RGBA", "LA"):  # la transparencia sigue aparte, en su /SMask
        img = img.convert(img.mode[:-1])
    return img if img.mode in ("RGB", "L") else None


def _plain_decode(xobj: pikepdf.Stream) -> bool:
    """/Decode [0 1 0 1 0 1] es lo mismo que nada, y muchos programas lo escriben."""
    decode = xobj.get("/Decode")
    return isinstance(decode, pikepdf.Array) and len(decode) in (2, 6, 8) and [float(v) for v in decode] == [0.0, 1.0] * (len(decode) // 2)


def _shrink_mask(xobj: pikepdf.Stream, seen: tuple[float, float] | None, target: Target) -> bool:
    """La transparencia de una imagen a la resolución de un gráfico, sin pérdida: casi siempre es un contorno."""
    mask = xobj.get("/SMask")
    if not isinstance(mask, pikepdf.Stream) or int(mask.get("/BitsPerComponent", 8)) != 8 or "/Decode" in mask:
        return False
    size = int(mask.Width), int(mask.Height)
    by = ratio(size, seen, target, target.graphic_detail)
    if by >= 1 or set(muestras.filters_of(mask)) - {"/FlateDecode"}:
        return False
    img = scaled(muestras.shown(mask).convert("L"), by)
    data = _flate(img)
    if len(data) >= len(mask.read_raw_bytes()):
        return False
    mask.write(data, filter=Name.FlateDecode, decode_parms=_predictor(img))
    mask.Width, mask.Height = img.size
    return True


def recompress(xobj: pikepdf.Stream, target: Target, seen: tuple[float, float] | None = None) -> bool:
    """Deja la imagen como pide `target` si así ocupa menos. `seen`: pulgadas a las que se ve; None si no se sabe."""
    if int(xobj.get("/BitsPerComponent", 1)) == 1 and "/JPXDecode" not in muestras.filters_of(xobj):
        return _recompress_bilevel(xobj, target)
    soft = xobj.get("/SMask")
    # Con un color que hace de transparente, o con el fondo ya mezclado (/Matte), un JPEG dejaría un halo.
    if xobj.get("/ImageMask", False) or isinstance(xobj.get("/Mask"), pikepdf.Array) or (isinstance(soft, pikepdf.Stream) and "/Matte" in soft):
        return False
    try:
        masked = _shrink_mask(xobj, seen, target) if target.quality else False
        original_size = len(xobj.read_raw_bytes())
        if original_size < SMALL and not target.gray:
            return masked
        img = _pixels(xobj, target.gray)
        if img is None:
            return (target.gray and _gray_other(xobj)) or masked
    except Exception:  # noqa: BLE001 - dañada, o con un códec que nadie lee: se queda como está
        return False
    filters = muestras.filters_of(xobj)
    if target.quality is None:
        return target.gray and img.mode != "L" and _gray_lossless(xobj, img, filters)
    graphic = is_graphic(img)
    by = ratio(img.size, seen, target, target.graphic_detail if graphic else 1.0)
    img = scaled(img, by)
    changed = target.gray and img.mode != "L"  # a petición: se guarda aunque ocupe más
    if changed:
        img = img.convert("L")
    data, coding, parms = _encode(img, target, graphic, lossless="/DCTDecode" not in filters and "/JPXDecode" not in filters)
    # Volver a guardar con pérdida lo que ya la tiene, a su mismo tamaño, solo si se nota en lo que ocupa.
    gain = min(target.gain, 0.85) if by >= 1 and filters == ["/JPXDecode"] else target.gain
    if not changed and len(data) >= original_size * gain:
        return masked
    for key in ("/DecodeParms", "/Interpolate"):
        if key in xobj:
            del xobj[key]
    if "/Decode" in xobj and (img.mode != "L" or changed):  # en una tinta sigue haciendo falta
        del xobj["/Decode"]
    xobj.write(data, filter=coding, decode_parms=parms)
    xobj.Width, xobj.Height = img.size
    xobj.BitsPerComponent = 8
    if changed:  # si no, se queda con su espacio: el perfil de color de la foto va en él
        xobj.ColorSpace = Name.DeviceGray
    return True


def _encode(img: Image.Image, target: Target, graphic: bool, lossless: bool) -> tuple[bytes, Name, pikepdf.Dictionary | None]:
    buf = io.BytesIO()
    if target.jpx and img.mode != "CMYK":
        img.save(buf, format="JPEG2000", quality_mode="rates", quality_layers=[max(5, int(100 / max(target.quality, 1) * 4))])
        return buf.getvalue(), Name.JPXDecode, None
    # En un gráfico, el color a media resolución del JPEG ensucia los bordes de las letras.
    how = {"quality": min(95, target.quality + 10), "subsampling": 0} if graphic else {"quality": target.quality}
    # Pillow invierte las tintas al guardar; dentro de un PDF van al derecho.
    (ImageChops.invert(img) if img.mode == "CMYK" else img).save(buf, format="JPEG", optimize=True, progressive=False, **how)
    data = buf.getvalue()
    if graphic and lossless and img.mode in ("RGB", "L"):
        exact = _flate(img)
        if len(exact) <= len(data) * 1.3:
            return exact, Name.FlateDecode, _predictor(img)
    return data, Name.DCTDecode, None


def _samples(xobj: pikepdf.Stream) -> Image.Image:
    """Los puntos guardados de una imagen de 1 bit (0 negro), sin aplicarles /Decode, paleta ni recorte. Los lee PDFium."""
    with pikepdf.new() as pdf:
        alone = pdf.copy_foreign(xobj)
        for key in ("/ImageMask", "/Decode", "/SMask", "/Mask", "/OC"):
            if key in alone:
                del alone[key]
        alone.ColorSpace, alone.BitsPerComponent = Name.DeviceGray, 1
        return muestras.from_pdfium(alone).convert("L").point(lambda v: 255 if v > 127 else 0).convert("1", dither=Image.Dither.NONE)


def _recompress_bilevel(xobj: pikepdf.Stream, target: Target) -> bool:
    """Un escaneo en blanco y negro o una máscara de recorte: los mismos puntos en JBIG2 o G4."""
    size, raw = (int(xobj.get("/Width", 0)), int(xobj.get("/Height", 0))), len(xobj.read_raw_bytes())
    if (target.work is None or raw < SMALL or not 0 < size[0] * size[1] <= MAX_BITONAL_PIXELS or "/JBIG2Decode" in muestras.filters_of(xobj)
            or target.bitonal_time > BITONAL_SECONDS):
        return False
    start = time.monotonic()
    try:
        bits = _samples(xobj)
        if bits.size != size:
            return False
        data, coding, fax = bitonal.jbig2(bits, target.work), Name.JBIG2Decode, {}
        if data is None:
            data, coding, fax = bitonal.fax(bits), Name.CCITTFaxDecode, {"K": -1, "Columns": size[0], "Rows": size[1], "BlackIs1": False}
        if len(data) >= raw * 0.95:
            return False
        with pikepdf.new() as pdf:
            trial = pikepdf.Stream(pdf, data)
            trial.stream_dict = pikepdf.Dictionary(Type=Name.XObject, Subtype=Name.Image, Width=size[0], Height=size[1], BitsPerComponent=1,
                                                   ColorSpace=Name.DeviceGray, Filter=coding, **({"DecodeParms": pikepdf.Dictionary(**fax)} if fax else {}))
            if ImageChops.logical_xor(_samples(pdf.make_indirect(trial)), bits).getbbox():
                return False
    except Exception:  # noqa: BLE001 - dañada: se queda como está
        return False
    finally:
        target.bitonal_time += time.monotonic() - start
    if "/DecodeParms" in xobj:
        del xobj["/DecodeParms"]
    xobj.write(data, filter=coding, decode_parms=pikepdf.Dictionary(**fax) if fax else None)
    return True


def _predictor(img: Image.Image) -> pikepdf.Dictionary:
    return pikepdf.Dictionary(Predictor=15, Colors=len(img.getbands()), BitsPerComponent=8, Columns=img.width)


def _flate(img: Image.Image) -> bytes:
    """Los datos comprimidos de un PNG: un PDF los lee tal cual con /Predictor 15."""
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    png, out, pos = buf.getvalue(), [], 8
    while pos < len(png):
        size = int.from_bytes(png[pos:pos + 4], "big")
        if png[pos + 4:pos + 8] == b"IDAT":
            out.append(png[pos + 8:pos + 8 + size])
        pos += 12 + size
    return b"".join(out)


def _gray_other(xobj: pikepdf.Stream) -> bool:
    """«Imágenes a gris» también para paletas, tintas planas y JPEG 2000, que se quedaban en color."""
    img = muestras.shown(xobj)
    if img.mode in ("1", "L", "I;16"):
        return False
    photo, img = "/JPXDecode" in muestras.filters_of(xobj), img.convert("L")
    _write_gray(xobj, img, 90 if photo else None)
    return True


def _write_gray(xobj: pikepdf.Stream, img: Image.Image, quality: int | None, jpeg: bytes | None = None) -> None:
    for key in ("/DecodeParms", "/Decode"):
        if key in xobj:
            del xobj[key]
    if quality and jpeg is None:
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality, optimize=True)
        jpeg = buf.getvalue()
    if jpeg:
        xobj.write(jpeg, filter=Name.DCTDecode)
    else:
        xobj.write(_flate(img), filter=Name.FlateDecode, decode_parms=_predictor(img))
    xobj.Width, xobj.Height = img.size
    xobj.BitsPerComponent = 8
    xobj.ColorSpace = Name.DeviceGray


def _gray_lossless(xobj: pikepdf.Stream, img: Image.Image, filters: list[str]) -> bool:
    """«Imágenes a gris» con «Sin pérdida» (D-279 y D-280): solo pierde el color. De un JPEG se guarda su luminancia con sus
    mismas tablas, así que no crece; lo demás va en Flate con los predictores de PNG."""
    luma = _jpeg_luma(xobj, img.size) if filters == ["/DCTDecode"] else None
    _write_gray(xobj, img.convert("L"), 95 if "/DCTDecode" in filters else None, luma)
    return True


def _jpeg_luma(xobj: pikepdf.Stream, size: tuple[int, int]) -> bytes | None:
    """El canal de luminancia de un JPEG YCbCr, sin pasar por RGB; None si el JPEG usa otro modelo de color."""
    try:
        img = Image.open(io.BytesIO(xobj.read_raw_bytes()))
        if img.format != "JPEG" or img.size != size or img.mode != "RGB" or img.info.get("adobe_transform") == 0:
            return None
        tables = img.quantization
        img.draft("L", img.size)
        if img.mode != "L" or img.size != size:
            return None
        buf = io.BytesIO()
        img.save(buf, format="JPEG", qtables=[tables[0]], optimize=True)
        return buf.getvalue()
    except (OSError, ValueError, KeyError):
        return None
