"""Las imágenes de dentro de un PDF con los colores que enseña un lector (D-371).

pikepdf las decodifica bien salvo cuatro casos, comprobados uno a uno contra lo que dibuja PDFium: JPEG en CMYK (Pillow lo da
por invertido, como los de Photoshop, y el de un PDF de imprenta no lo está), JPEG con /Decode, paletas en CMYK o con /Decode
y tintas planas. En esos, y en lo que pikepdf no sabe leer (JBIG2), la da PDFium, a su tamaño y sin su máscara.
"""
from __future__ import annotations

import io
import re

import pikepdf
from PIL import Image, ImageChops
from pikepdf import Name

CMYK = ("/DeviceCMYK", "/CalCMYK")
INKS = ("/Separation", "/DeviceN")
INVERTED = [1.0, 0.0] * 4  # el /Decode de los JPEG de Photoshop


def filters_of(xobj: pikepdf.Stream) -> list[str]:
    value = xobj.get("/Filter")
    return [str(v) for v in value] if isinstance(value, pikepdf.Array) else [str(value)] if value is not None else []


def is_cmyk(space) -> bool:
    if isinstance(space, pikepdf.Array) and len(space):
        if space[0] == Name.ICCBased and len(space) > 1 and isinstance(space[1], pikepdf.Stream):
            return int(space[1].get("/N", 0)) == 4
        return str(space[0]) in CMYK
    return isinstance(space, Name) and str(space) in CMYK


def _needs_pdfium(xobj: pikepdf.Stream) -> bool:
    space = xobj.get("/ColorSpace")
    indexed = isinstance(space, pikepdf.Array) and len(space) > 1 and space[0] in (Name.Indexed, Name.I)
    if indexed:
        space = space[1]
    if is_cmyk(space) or (isinstance(space, pikepdf.Array) and len(space) and str(space[0]) in INKS):
        return True
    return "/Decode" in xobj and (indexed or "/DCTDecode" in filters_of(xobj))


def from_pdfium(xobj: pikepdf.Stream) -> Image.Image:
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    buf = io.BytesIO()
    with pikepdf.new() as pdf:
        pdf.add_blank_page(page_size=(100, 100))
        alone = pdf.copy_foreign(xobj)
        for key in ("/SMask", "/Mask", "/OC"):
            if key in alone:
                del alone[key]
        pdf.pages[0].obj.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=alone))
        pdf.pages[0].obj.Contents = pdf.make_stream(b"q 100 0 0 100 0 0 cm /Im0 Do Q")
        pdf.save(buf)
    doc = pdfium.PdfDocument(buf.getvalue())
    try:
        for obj in doc[0].get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE]):
            return obj.get_bitmap().to_pil().copy()  # la copia sobrevive al documento
    finally:
        doc.close()
    raise ValueError("PDFium no encuentra la imagen")


def shown(xobj: pikepdf.Stream) -> Image.Image:
    """La imagen como la enseña un lector: gris, paleta o RGB, nunca CMYK. Lanza una excepción si nadie la sabe leer."""
    if not _needs_pdfium(xobj):
        try:
            img = pikepdf.PdfImage(xobj).as_pil_image()
            if img.mode != "CMYK":
                return img
        except Exception:  # noqa: BLE001 - JBIG2, JPX raros y otros que PDFium sí lee
            pass
    return from_pdfium(xobj)


def inks(xobj: pikepdf.Stream) -> Image.Image:
    """Una imagen CMYK de 8 bits con sus tintas de verdad (0 es papel), sin pasar por RGB."""
    if filters_of(xobj) == ["/JPXDecode"]:
        img = Image.open(io.BytesIO(xobj.read_raw_bytes()))  # pikepdf lo da en RGB
    else:
        img = pikepdf.PdfImage(xobj).as_pil_image()
    if img.mode != "CMYK":
        raise ValueError("no es CMYK")
    if "/DCTDecode" not in filters_of(xobj):
        return img
    decode = xobj.get("/Decode")
    if decode is None:
        return ImageChops.invert(img)  # Pillow la ha leído como invertida y no lo está
    if [float(v) for v in decode] == INVERTED:
        return img
    raise ValueError("/Decode poco común")


def with_alpha(xobj: pikepdf.Stream, img: Image.Image) -> Image.Image:
    """La imagen con la transparencia que le da el PDF (/SMask o /Mask), si tiene."""
    if "A" in img.getbands() or "transparency" in img.info:
        return img
    soft, hard = xobj.get("/SMask"), xobj.get("/Mask")
    if isinstance(soft, pikepdf.Stream):
        alpha = shown(soft).convert("L")
    elif isinstance(hard, pikepdf.Stream):
        alpha = ImageChops.invert(shown(hard).convert("L"))  # en una máscara de recorte, lo marcado con 1 no se pinta
    else:
        return img
    out = img.convert("RGB")
    out.putalpha(alpha if alpha.size == out.size else alpha.resize(out.size, Image.LANCZOS))
    return out


def on_white(img: Image.Image) -> Image.Image:
    """Para JPEG: lo transparente, blanco como el papel (salía negro)."""
    if "A" in img.getbands() or "transparency" in img.info:
        img = img.convert("RGBA")
        paper = Image.new("RGB", img.size, "white")
        paper.paste(img, mask=img.getchannel("A"))
        return paper
    return img.convert("L" if img.mode in ("1", "L", "I;16") else "RGB")


def print_jpeg(xobj: pikepdf.Stream) -> bytes:
    """Un JPEG en CMYK como archivo suelto. Fuera del PDF los programas lo dan por invertido: si ya lo está (/Decode al revés,
    como los de Photoshop), sale byte a byte; si no, se vería en negativo y se guarda invertido, sin salir de CMYK."""
    data = xobj.read_raw_bytes()
    decode = xobj.get("/Decode")
    if decode is not None and [float(v) for v in decode] == INVERTED:
        return data
    img = Image.open(io.BytesIO(data))
    if img.mode != "CMYK" or decode is not None:
        buf = io.BytesIO()
        shown(xobj).convert("RGB").save(buf, format="JPEG", quality=95)
        return buf.getvalue()
    space, extra = xobj.get("/ColorSpace"), {}
    if isinstance(space, pikepdf.Array) and space[0] == Name.ICCBased:
        extra["icc_profile"] = space[1].read_bytes()
    buf = io.BytesIO()
    inks(xobj).save(buf, format="JPEG", quality=95, subsampling=0, **extra)
    return buf.getvalue()


_MARKER = re.compile(rb"\xff([^\x00\xff\xd0-\xd7])")


def _image_end(data: bytes, at: int) -> int:
    """Dónde acaba la imagen principal (tras su EOI). Detrás van el vídeo de las fotos en movimiento o la segunda imagen de un MPO."""
    while found := _MARKER.search(data, at):
        if found[1] == b"\xd9":
            return found.end()
        at = found.end() + int.from_bytes(data[found.end():found.end() + 2], "big")  # otro barrido o sus tablas
    return len(data)


def strip_jp2(data: bytes) -> bytes | None:
    """El JPEG 2000 sin sus cajas de datos (XMP, EXIF, GPS), con la imagen intacta. None si no llevaba."""
    out, at, cut = [], 0, False
    while at + 8 <= len(data):
        size, kind = int.from_bytes(data[at:at + 4], "big"), data[at + 4:at + 8]
        if size == 1:
            size = int.from_bytes(data[at + 8:at + 16], "big")
        end = at + size if size else len(data)
        if end > len(data) or end < at + 8 or kind == b"ftbl":  # con `ftbl` la imagen está por posiciones: no se mueve nada
            return None
        if kind in (b"xml ", b"uuid", b"uinf", b"jp2i", b"asoc"):
            cut = True
        else:
            out.append(data[at:end])
        at = end
    return b"".join(out) if cut else None


def clean_photo(pdf: pikepdf.Pdf, xobj: pikepdf.Stream) -> bool:
    """Quita de una foto JPEG o JPEG 2000 lo que guardó la cámara o el programa, sin recomprimirla. Dice si llevaba algo."""
    filters = filters_of(xobj)
    if not filters or filters[-1] not in ("/DCTDecode", "/JPXDecode") or str(xobj.get("/Type")) == "/Metadata":
        return False
    data, parms = xobj.read_raw_bytes(), xobj.get("/DecodeParms")
    if len(filters) > 1:  # la foto, comprimida otra vez encima (Flate, ASCII85)
        parms = list(parms) if isinstance(parms, pikepdf.Array) and len(parms) == len(filters) else [None] * len(filters)
        outer = pikepdf.Stream(pdf, data)
        outer.Filter, outer.DecodeParms = pikepdf.Array([Name(f) for f in filters[:-1]]), pikepdf.Array(parms[:-1])
        try:
            data, parms = outer.read_bytes(), parms[-1]
        except pikepdf.PdfError:  # dañada: se queda como está
            return False
    clean = strip_jpeg(data) if filters[-1] == "/DCTDecode" else strip_jp2(data)
    if clean:
        xobj.write(clean, filter=Name(filters[-1]), decode_parms=parms)
    return bool(clean)


def strip_jpeg(data: bytes) -> bytes | None:
    """El JPEG sin EXIF, XMP, IPTC, comentarios (cámara, fecha, GPS) ni nada tras la imagen, que queda intacta. None si no llevaba."""
    if data[:2] != b"\xff\xd8":
        return None
    out, at = [b"\xff\xd8"], 2
    while at + 4 <= len(data) and data[at] == 0xFF:
        marker = data[at + 1]
        if marker == 0xFF:  # relleno
            at += 1
            continue
        if marker == 0xDA:  # empieza la imagen
            break
        end = at + 2 + int.from_bytes(data[at + 2:at + 4], "big")
        if end > len(data):
            return None
        # Se quedan JFIF (APP0), el perfil de color (APP2 ICC) y la marca de Adobe (APP14), que cambian cómo se ve.
        keep = not (0xE1 <= marker <= 0xEF or marker == 0xFE) or marker == 0xEE or data[at + 4:at + 15] == b"ICC_PROFILE"
        if keep:
            out.append(data[at:end])
        at = end
    clean = b"".join(out) + data[at:_image_end(data, at)]
    return clean if len(clean) < len(data) else None
