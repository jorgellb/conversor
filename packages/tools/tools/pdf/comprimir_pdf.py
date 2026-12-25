"""comprimir-pdf (7.5 y A.5): recompresión de imágenes con pikepdf y Pillow, limpieza y guardado compacto.

Si no se reduce, devuelve el original, salvo que se haya quitado o cambiado algo a petición (D-280). No usa Ghostscript.
"""
from __future__ import annotations

import hashlib
import shutil
import tempfile
from pathlib import Path

import pikepdf
from pikepdf import Name

from core.errors import ErrorCode
from tools.base import ToolContext, derived_name
from tools.pdf import aligerar, raster, vistas
from tools.pdf.abrir import pdfium_doc
from tools.pdf.common import open_pdf, with_batch_zip

PRESETS = {"equilibrado": (144, 75), "fuerte": (96, 60), "sin_perdida": (None, None)}
HEAVY_VECTOR_OPS = 150_000


def _settings(o) -> tuple[int | None, int | None]:
    if o.nivel == "personalizado":
        return o.dpi, o.calidad
    return PRESETS[o.nivel]


def _digest(stream: pikepdf.Stream) -> str:
    keys = sorted((key, stream.get(key).unparse() if isinstance(stream.get(key), pikepdf.Object) else repr(stream.get(key)))
                  for key in stream.keys() if key != "/Length")
    return hashlib.sha256(repr(keys).encode() + stream.read_raw_bytes()).hexdigest()


def _font_files(pdf: pikepdf.Pdf) -> set[tuple[int, int]]:
    return {font.objgen for obj in pdf.objects if isinstance(obj, pikepdf.Dictionary) and obj.get("/Type") == Name.FontDescriptor
            for key in ("/FontFile", "/FontFile2", "/FontFile3") if isinstance(font := obj.get(key), pikepdf.Stream)}


def _dedupe(pdf: pikepdf.Pdf, fonts: bool = True, others: bool = True) -> int:
    """Une los objetos repetidos (imágenes, fuentes, perfiles de color, tablas) en uno solo y cambia las referencias.

    Se da otra vuelta mientras aparezcan más: dos fotos iguales con dos perfiles iguales solo lo son cuando ya comparten el
    perfil. No se tocan los formularios, que otro programa puede cambiar uno a uno (el dibujo de una casilla), ni los adjuntos."""
    total = 0
    font_files = _font_files(pdf) if fonts != others else set()
    for _ in range(4):
        first: dict[str, tuple[int, int]] = {}
        same: dict[tuple[int, int], pikepdf.Object] = {}
        pages = {page.obj.get("/Contents").objgen for page in pdf.pages if isinstance(page.obj.get("/Contents"), pikepdf.Stream)}
        for obj in pdf.objects:
            if not isinstance(obj, pikepdf.Stream) or obj.objgen in pages or str(obj.get("/Type", "")) in ("/XRef", "/ObjStm", "/EmbeddedFile", "/Metadata") \
                    or obj.get("/Subtype") == Name.Form or (fonts != others and (obj.objgen in font_files) != fonts):
                continue
            kept = first.setdefault(_digest(obj), obj.objgen)
            if kept != obj.objgen:
                same[obj.objgen] = pdf.get_object(kept)
        if not same:
            break
        total += len(same)
        for obj in pdf.objects:
            _point_to(obj, same)
    return total


def _point_to(obj, same: dict[tuple[int, int], pikepdf.Object], depth: int = 0) -> None:
    if depth > 50 or not isinstance(obj, (pikepdf.Dictionary, pikepdf.Stream, pikepdf.Array)):
        return
    for key in list(obj.keys()) if not isinstance(obj, pikepdf.Array) else range(len(obj)):
        value = obj[key]
        if not isinstance(value, pikepdf.Object):
            continue
        if value.is_indirect:
            if value.objgen in same:
                obj[key] = same[value.objgen]
        else:
            _point_to(value, same, depth + 1)


def _drop_private_data(pdf: pikepdf.Pdf) -> int:
    """Lo que Illustrator, InDesign y otros guardan para volver a abrir el dibujo con todas sus capas: no se ve y puede pesar más que él.

    Se deja lo que Acrobat usa para reconocer sus encabezados y marcas de agua, que ocupa muy poco."""
    done = 0
    for obj in pdf.objects:
        if not isinstance(obj, (pikepdf.Dictionary, pikepdf.Stream)) or not isinstance(info := obj.get("/PieceInfo"), pikepdf.Dictionary):
            continue
        for key in [key for key in info.keys() if key != "/ADBE_CompoundType"]:
            del info[key]
            done += 1
        if not len(info):
            del obj["/PieceInfo"]
    return done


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


def _lighten_images(pdf: pikepdf.Pdf, work: Path, dpi: int | None, quality: int | None, o, stats: dict, tell) -> None:
    images = vistas.images(pdf)
    if not images:
        return
    side = max((max(vistas.page_inches(page)) for page in pdf.pages), default=0) or 11.7
    # Con «Personalizado», la resolución escrita es la máxima, también para los gráficos.
    detail = 1.0 if o.nivel == "personalizado" else aligerar.GRAPHIC_DETAIL
    with tempfile.TemporaryDirectory(dir=work, prefix="comprimir-") as folder:
        target = aligerar.Target(dpi, quality, o.imagenes_gris, o.compresion_moderna, int(side * dpi) if dpi else None, detail, work=Path(folder))
        seen = vistas.shown_inches(pdf) if dpi else {}
        for k, xobj in enumerate(images):
            tell(0.9 * k / len(images))
            if aligerar.recompress(xobj, target, seen.get(xobj.objgen)):
                stats["images"] += 1
                stats["requested"] += o.imagenes_gris


def compress_one(src: Path, dst: Path, o, password: str | None, max_pages: int, tell=lambda done: None) -> dict:
    dpi, quality = _settings(o)
    stats = {"images": 0, "dedup": 0, "raster_pages": 0, "requested": 0}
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
        if quality:
            stats["private"] = _drop_private_data(pdf)
        _lighten_images(pdf, dst.parent, dpi, quality, o, stats, tell)
        if o.deduplicar or o.reducir_fuentes:
            stats["dedup"] = _dedupe(pdf, o.reducir_fuentes, o.deduplicar)
        pdf.remove_unreferenced_resources()
        try:
            pikepdf.settings.set_flate_compression_level(9 if o.flate_maximo else -1)
            pdf.save(dst, compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate,
                     recompress_flate=o.flate_maximo, preserve_pdfa=not o.quitar_output_intents)
        finally:
            pikepdf.settings.set_flate_compression_level(-1)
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
        stats = compress_one(inp.path, dst, o, password, ctx.plan.pdf_pages, ctx.inside)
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
