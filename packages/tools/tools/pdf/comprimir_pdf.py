"""comprimir-pdf (7.5 y A.5): recompresión de imágenes con pikepdf y Pillow, limpieza y guardado compacto.

Si no se reduce, devuelve el original, salvo que se haya quitado o cambiado algo a petición (D-280). No usa Ghostscript.
"""
from __future__ import annotations

import hashlib
import io
import shutil
from pathlib import Path

import pikepdf
from PIL import Image, ImageChops
from pikepdf import Name, PdfImage

from core.errors import ErrorCode
from tools.base import ToolContext, derived_name
from tools.pdf import muestras, raster
from tools.pdf.abrir import pdfium_doc
from tools.pdf.common import open_pdf, with_batch_zip

PRESETS = {"equilibrado": (144, 75), "fuerte": (96, 60), "sin_perdida": (None, None)}
HEAVY_VECTOR_OPS = 150_000


def _settings(o) -> tuple[int | None, int | None]:
    if o.nivel == "personalizado":
        return o.dpi, o.calidad
    return PRESETS[o.nivel]


def _max_page_inches(pdf: pikepdf.Pdf) -> float:
    best = 0.0
    for page in pdf.pages:
        box = page.mediabox
        w, h = abs(float(box[2]) - float(box[0])), abs(float(box[3]) - float(box[1]))
        best = max(best, w / 72, h / 72)
    return best or 11.7


def _iter_image_objects(pdf: pikepdf.Pdf):
    seen: set[tuple[int, int]] = set()
    for page in pdf.pages:
        stack = [page.obj.get("/Resources")]
        while stack:
            res = stack.pop()
            if not isinstance(res, pikepdf.Dictionary):
                continue
            xobjs = res.get("/XObject")
            if not isinstance(xobjs, pikepdf.Dictionary):
                continue
            for _, xobj in xobjs.items():
                if not isinstance(xobj, pikepdf.Stream):
                    continue
                key = xobj.objgen
                if key in seen:
                    continue
                seen.add(key)
                subtype = xobj.get("/Subtype")
                if subtype == Name.Image:
                    yield xobj
                elif subtype == Name.Form:
                    stack.append(xobj.get("/Resources"))


PLAIN = ("/DeviceRGB", "/DeviceGray", "/ICCBased")
NOT_PHOTO = {"/JBIG2Decode", "/CCITTFaxDecode", "/JPXDecode"}


def _pixels(xobj: pikepdf.Stream, gray: bool) -> Image.Image | None:
    """La imagen lista para recomprimir en su mismo espacio de color (RGB, gris o CMYK), o None si es mejor no tocarla."""
    filters, space = set(muestras.filters_of(xobj)), xobj.get("/ColorSpace")
    if filters & NOT_PHOTO or int(xobj.get("/BitsPerComponent", 8)) != 8:
        return None
    if muestras.is_cmyk(space):
        return muestras.shown(xobj) if gray else muestras.inks(xobj)
    pimg = PdfImage(xobj)
    if "/Decode" in xobj or pimg.indexed or pimg.is_separation or pimg.is_device_n or pimg.colorspace not in PLAIN:
        return None
    img = pimg.as_pil_image()
    if img.mode in ("RGBA", "LA"):  # la transparencia sigue aparte, en su /SMask
        img = img.convert(img.mode[:-1])
    return img if img.mode in ("RGB", "L") else None


def _shrink_mask(xobj: pikepdf.Stream, max_side: int | None) -> bool:
    """La transparencia de una imagen a la misma resolución máxima, sin pérdida."""
    mask = xobj.get("/SMask")
    if not max_side or not isinstance(mask, pikepdf.Stream) or int(mask.get("/BitsPerComponent", 8)) != 8 or "/Decode" in mask:
        return False
    size = int(mask.Width), int(mask.Height)
    if max(size) <= max_side or set(muestras.filters_of(mask)) - {"/FlateDecode"}:
        return False
    ratio = max_side / max(size)
    img = muestras.shown(mask).convert("L").resize((max(1, int(size[0] * ratio)), max(1, int(size[1] * ratio))), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    data = _png_idat(buf.getvalue())
    if len(data) >= len(mask.read_raw_bytes()):
        return False
    mask.write(data, filter=Name.FlateDecode, decode_parms=_predictor(img.width))
    mask.Width, mask.Height = img.size
    return True


def _recompress_image(xobj: pikepdf.Stream, max_side: int | None, quality: int | None, gray: bool, jpx: bool, gain: float = 0.95) -> bool:
    """`gain`: la parte de lo que ocupaba por debajo de la cual compensa cambiarla."""
    soft = xobj.get("/SMask")
    # Con un color que hace de transparente, o con el fondo ya mezclado (/Matte), un JPEG dejaría un halo.
    if xobj.get("/ImageMask", False) or isinstance(xobj.get("/Mask"), pikepdf.Array) or (isinstance(soft, pikepdf.Stream) and "/Matte" in soft):
        return False
    try:
        masked = _shrink_mask(xobj, max_side) if quality else False
        img = _pixels(xobj, gray)
        if img is None:
            return (gray and _gray_other(xobj)) or masked
    except Exception:  # noqa: BLE001 - dañada, o con un códec que nadie lee: se queda como está
        return False
    if quality is None:
        return gray and img.mode != "L" and _gray_lossless(xobj, img, muestras.filters_of(xobj))
    original_size = len(xobj.read_raw_bytes())
    changed = False  # a petición: se guarda aunque ocupe más
    if max_side and max(img.size) > max_side:
        ratio = max_side / max(img.size)
        img = img.resize((max(1, int(img.width * ratio)), max(1, int(img.height * ratio))), Image.LANCZOS)
    if gray and img.mode != "L":
        img = img.convert("L")
        changed = True
    buf = io.BytesIO()
    if jpx and img.mode != "CMYK":
        img.save(buf, format="JPEG2000", quality_mode="rates", quality_layers=[max(5, int(100 / max(quality, 1) * 4))])
        filt = Name.JPXDecode
    else:
        # Pillow invierte las tintas al guardar; dentro de un PDF van al derecho.
        (ImageChops.invert(img) if img.mode == "CMYK" else img).save(buf, format="JPEG", quality=quality, optimize=True, progressive=False)
        filt = Name.DCTDecode
    data = buf.getvalue()
    if not changed and len(data) >= original_size * gain:
        return masked
    xobj.write(data, filter=filt)
    xobj.Width, xobj.Height = img.width, img.height
    xobj.BitsPerComponent = 8
    if changed:  # si no, se queda con su espacio: el perfil de color de la foto va en él
        xobj.ColorSpace = Name.DeviceGray
    for key in ("/DecodeParms", "/Interpolate", "/Decode"):
        if key in xobj:
            del xobj[key]
    return True


def _predictor(width: int) -> pikepdf.Dictionary:
    return pikepdf.Dictionary(Predictor=15, Colors=1, BitsPerComponent=8, Columns=width)


def _gray_other(xobj: pikepdf.Stream) -> bool:
    """«Imágenes a gris» también para paletas, tintas planas y JPEG 2000, que se quedaban en color."""
    img = muestras.shown(xobj)
    if img.mode in ("1", "L", "I;16"):
        return False
    photo = "/JPXDecode" in muestras.filters_of(xobj)
    buf = io.BytesIO()
    img.convert("L").save(buf, **({"format": "JPEG", "quality": 90} if photo else {"format": "PNG"}), optimize=True)
    for key in ("/DecodeParms", "/Decode"):
        if key in xobj:
            del xobj[key]
    if photo:
        xobj.write(buf.getvalue(), filter=Name.DCTDecode)
    else:
        xobj.write(_png_idat(buf.getvalue()), filter=Name.FlateDecode, decode_parms=_predictor(img.width))
    xobj.Width, xobj.Height = img.size
    xobj.BitsPerComponent = 8
    xobj.ColorSpace = Name.DeviceGray
    return True


def _gray_lossless(xobj: pikepdf.Stream, img: Image.Image, filters) -> bool:
    """«Imágenes a gris» con «Sin pérdida» (D-279 y D-280): solo pierde el color. De un JPEG se guarda su luminancia con sus
    mismas tablas, así que no crece; lo demás va en Flate con los predictores de PNG."""
    data = _jpeg_luma(xobj, img.size) if list(filters) == ["/DCTDecode"] else None
    if "/DecodeParms" in xobj:
        del xobj["/DecodeParms"]
    if data:
        xobj.write(data, filter=Name.DCTDecode)
    elif "/DCTDecode" in filters:
        buf = io.BytesIO()
        img.convert("L").save(buf, format="JPEG", quality=95, optimize=True)
        xobj.write(buf.getvalue(), filter=Name.DCTDecode)
    else:
        buf = io.BytesIO()
        img.convert("L").save(buf, format="PNG", optimize=True)
        xobj.write(_png_idat(buf.getvalue()), filter=Name.FlateDecode, decode_parms=_predictor(img.width))
    xobj.BitsPerComponent = 8
    xobj.ColorSpace = Name.DeviceGray
    if "/Decode" in xobj:
        del xobj["/Decode"]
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


def _png_idat(png: bytes) -> bytes:
    """Los datos comprimidos de un PNG: un PDF los lee tal cual con /Predictor 15."""
    out, pos = [], 8
    while pos < len(png):
        size = int.from_bytes(png[pos:pos + 4], "big")
        if png[pos + 4:pos + 8] == b"IDAT":
            out.append(png[pos + 8:pos + 8 + size])
        pos += 12 + size
    return b"".join(out)


def _dedupe_streams(pdf: pikepdf.Pdf) -> int:
    """Une imágenes idénticas en un solo objeto y actualiza las referencias."""
    by_hash: dict[str, pikepdf.Stream] = {}
    replaced = 0
    for page in pdf.pages:
        res = page.obj.get("/Resources")
        xobjs = res.get("/XObject") if isinstance(res, pikepdf.Dictionary) else None
        if not isinstance(xobjs, pikepdf.Dictionary):
            continue
        for name, xobj in list(xobjs.items()):
            if not isinstance(xobj, pikepdf.Stream) or xobj.get("/Subtype") != Name.Image:
                continue
            digest = hashlib.sha256(xobj.read_raw_bytes() + repr(sorted((k, str(v)) for k, v in xobj.items() if k != "/Length")).encode()).hexdigest()
            first = by_hash.setdefault(digest, xobj)
            if first.objgen != xobj.objgen:
                xobjs[name] = first
                replaced += 1
    return replaced


def _dedupe_fonts(pdf: pikepdf.Pdf) -> int:
    by_hash: dict[str, pikepdf.Stream] = {}
    replaced = 0
    for obj in pdf.objects:
        if not isinstance(obj, pikepdf.Dictionary) or obj.get("/Type") != Name.FontDescriptor:
            continue
        for key in ("/FontFile", "/FontFile2", "/FontFile3"):
            stream = obj.get(key)
            if isinstance(stream, pikepdf.Stream):
                digest = key + hashlib.sha256(stream.read_raw_bytes()).hexdigest()
                first = by_hash.setdefault(digest, stream)
                if first.objgen != stream.objgen:
                    obj[key] = first
                    replaced += 1
    return replaced


MAX_PAGE_PIXELS = 60_000_000


def _rasterize_heavy_vector_pages(src: Path, pdf: pikepdf.Pdf, dpi: int, quality: int, password: str | None = None) -> int:
    """Rasteriza solo páginas sin texto con un número enorme de operadores de dibujo."""
    doc = pdfium_doc(src, password)
    done = 0
    try:
        for i, page in enumerate(pdf.pages):
            try:
                ops = len(pikepdf.parse_content_stream(page))
            except pikepdf.PdfError:
                continue
            if ops < HEAVY_VECTOR_OPS:
                continue
            ppage = doc[i]
            if ppage.get_textpage().count_chars() > 0:
                continue
            # Imagen de la página tal como se ve, colocada sobre la CropBox deshaciendo /Rotate (tools/pdf/raster.py).
            w, h = ppage.get_size()
            scale = min(dpi / 72, (MAX_PAGE_PIXELS / max(1.0, w * h)) ** 0.5)
            img = ppage.render(scale=scale, draw_annots=False).to_pil().convert("RGB")
            raster.replace_with_image(pdf, page, img, quality)
            done += 1
    finally:
        doc.close()
    return done


def compress_one(src: Path, dst: Path, o, password: str | None, max_pages: int) -> dict:
    dpi, quality = _settings(o)
    stats = {"images": 0, "dedup": 0, "fonts": 0, "raster_pages": 0, "requested": 0}
    with open_pdf(src, password, max_pages) as pdf:
        if o.eliminar_miniaturas:
            for page in pdf.pages:
                if "/Thumb" in page.obj:
                    del page.obj["/Thumb"]
        if o.aplanar_formularios:
            if "/AcroForm" in pdf.Root:
                pdf.generate_appearance_streams()  # sin apariencia propia el campo no se aplana y quedaba suelto
            if "/AcroForm" in pdf.Root or any("/Annots" in page.obj for page in pdf.pages):
                stats["requested"] += 1
            pdf.flatten_annotations(mode="all")
            if "/AcroForm" in pdf.Root:
                del pdf.Root["/AcroForm"]
        if o.quitar_anotaciones:
            for page in pdf.pages:
                annots = page.obj.get("/Annots")
                if isinstance(annots, pikepdf.Array):
                    keep = [a for a in annots if isinstance(a, pikepdf.Dictionary) and a.get("/Subtype") == Name.Widget]
                    stats["requested"] += len(annots) - len(keep)
                    page.obj.Annots = pikepdf.Array(keep)
        if o.quitar_adjuntos:
            names = pdf.Root.get("/Names")
            if isinstance(names, pikepdf.Dictionary) and "/EmbeddedFiles" in names:
                del names["/EmbeddedFiles"]
                stats["requested"] += 1
            for page in pdf.pages:
                annots = page.obj.get("/Annots")
                if isinstance(annots, pikepdf.Array):
                    keep = [a for a in annots if not (isinstance(a, pikepdf.Dictionary) and a.get("/Subtype") == Name.FileAttachment)]
                    stats["requested"] += len(annots) - len(keep)
                    page.obj.Annots = pikepdf.Array(keep)
        if o.quitar_marcadores and "/Outlines" in pdf.Root:
            del pdf.Root["/Outlines"]
            stats["requested"] += 1
        if o.quitar_metadatos:
            if "/Metadata" in pdf.Root:
                del pdf.Root["/Metadata"]
                stats["requested"] += 1
            if "/Info" in pdf.trailer:
                stats["requested"] += len(pdf.trailer["/Info"])
                del pdf.trailer["/Info"]
        if o.quitar_output_intents and "/OutputIntents" in pdf.Root:
            del pdf.Root["/OutputIntents"]
            stats["requested"] += 1
            stats["pdfa"] = 1
        if o.quitar_estructura:
            for key in ("/StructTreeRoot", "/MarkInfo"):
                if key in pdf.Root:
                    del pdf.Root[key]
                    stats["requested"] += 1
                    stats["tags"] = 1
            for page in pdf.pages:
                if "/StructParents" in page.obj:
                    del page.obj["/StructParents"]
        if dpi and o.rasterizar_vectoriales:
            stats["raster_pages"] = _rasterize_heavy_vector_pages(src, pdf, dpi, quality or 75, password)
        if quality or o.imagenes_gris:
            max_side = int(_max_page_inches(pdf) * dpi) if dpi else None
            for xobj in list(_iter_image_objects(pdf)):
                if _recompress_image(xobj, max_side, quality, o.imagenes_gris, o.compresion_moderna):
                    stats["images"] += 1
                    stats["requested"] += o.imagenes_gris
        if o.deduplicar:
            stats["dedup"] = _dedupe_streams(pdf)
        if o.reducir_fuentes:
            stats["fonts"] = _dedupe_fonts(pdf)
        pdf.remove_unreferenced_resources()
        pdf.save(dst, compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate,
                 recompress_flate=o.flate_maximo, preserve_pdfa=not o.quitar_output_intents)
    return stats


def _size(n: int, locale: str) -> str:
    """Tamaño legible con la coma o el punto decimal del idioma."""
    value, unit = (n / 1024 / 1024, "MB") if n >= 1024 * 1024 else (n / 1024, "KB") if n >= 1024 else (float(n), "B")
    text = f"{value:.1f}" if unit != "B" else f"{n}"
    return f"{text.replace('.', ',') if locale != 'en' else text} {unit}"


# Aviso del resultado en el idioma de la página (D-42, D-54 y D-151).
NOTES = {
    "es": {"smaller": "De {before} a {after} ({saved} % menos).",
           "larger": "Se ha aplicado lo que pediste, aunque el archivo no ocupa menos: de {before} a {after}.",
           "pdfa": "Sin los output intents ya no es PDF/A.", "tags": "Sin las etiquetas deja de ser accesible."},
    "en": {"smaller": "From {before} to {after} ({saved}% smaller).",
           "larger": "What you asked for has been applied, although the file is not smaller: from {before} to {after}.",
           "pdfa": "Without the output intents it is no longer PDF/A.", "tags": "Without the tags it is no longer accessible."},
}


def run(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    password = ctx.secrets.get("contrasena")
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / max(1, len(ctx.inputs)), None)
        dst = ctx.output(derived_name(inp.name, "-comprimido", "pdf"))
        stats = compress_one(inp.path, dst, o, password, ctx.plan.pdf_pages)
        before, after = inp.size, dst.stat().st_size
        if after >= before and not stats["requested"]:
            shutil.copyfile(inp.path, dst)
            note = ErrorCode.NOT_SMALLER
        else:
            texts = NOTES.get(ctx.locale, NOTES["es"])
            parts = [texts["smaller" if after < before else "larger"].format(
                before=_size(before, ctx.locale), after=_size(after, ctx.locale), saved=min(99, round(100 * (before - after) / before)) if before else 0)]
            note = " ".join(parts + [texts[key] for key in ("pdfa", "tags") if stats.get(key)])
        outputs.append({"path": str(dst), "name": derived_name(inp.name, "-comprimido", "pdf"), "note": note})
    return with_batch_zip(ctx, outputs, "comprimidos.zip")
