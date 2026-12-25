"""Parte de servidor de imagenes-a-pdf, jpg-a-pdf y png-a-pdf (A.1): img2pdf, sin recomprimir JPEG.

Se usa con TIFF multipágina y lotes grandes; el resto se hace en el navegador.
"""
from __future__ import annotations

import io
from pathlib import Path

import img2pdf
import pikepdf
from PIL import Image

from core.options import MM_TO_PT, PAPER_MM
from tools.base import ToolContext, derived_name, zip_files
from tools.pdf.imagen import image_blob, images_pdf


DEFAULT_DPI = 150
ACTUAL_SIZE_DPI = 96


def _page_size(o) -> tuple[float, float] | None:
    if o.tamano_pagina == "segun_imagen":
        return None
    if o.tamano_pagina == "personalizado":
        factor = MM_TO_PT if o.unidad == "mm" else 72.0
        w, h = o.ancho * factor, o.alto * factor
    else:
        w_mm, h_mm = PAPER_MM[o.tamano_pagina]
        w, h = w_mm * MM_TO_PT, h_mm * MM_TO_PT
    if o.orientacion == "horizontal" and w < h:
        w, h = h, w
    if o.orientacion == "vertical" and w > h:
        w, h = h, w
    return (w, h)


def _border(o) -> tuple[float, float]:
    mm = o.margen_personalizado if o.margen == "personalizado" else float(o.margen)
    factor = MM_TO_PT if o.unidad == "mm" else 72.0
    value = mm * (MM_TO_PT if o.margen != "personalizado" else factor)
    return (value, value)


def own_dpi(dpi: tuple[float, float]) -> tuple[float, float] | None:
    """Los ppp de la imagen, si sirven para saber cuánto mide: 72 y 96 los pone cualquier programa cuando no lo sabe (D-434)."""
    low, high = min(dpi), max(dpi)
    return dpi if low >= 50 and 100 <= high <= 4800 and high <= 3 * low else None


def _layout(o):
    pagesize = _page_size(o)
    if pagesize is None:
        across, down = _border(o)

        def whole(width: int, height: int, dpi):
            x, y = (o.dpi, o.dpi) if o.dpi else own_dpi(dpi) or (DEFAULT_DPI, DEFAULT_DPI)
            size = img2pdf.px_to_pt(width, x), img2pdf.px_to_pt(height, y)
            return size[0] + 2 * across, size[1] + 2 * down, *size

        return whole
    fit = {"encajar": img2pdf.FitMode.into, "rellenar": img2pdf.FitMode.fill, "tamano_real": img2pdf.FitMode.shrink}[o.ajuste]
    layout = img2pdf.get_layout_fun(pagesize=pagesize, imgsize=None, border=_border(o), fit=fit, auto_orient=o.orientacion == "auto")

    def placed(width: int, height: int, dpi):
        # En puntos y no en píxeles: un fax tiene el doble de puntos a lo ancho y salía apaisado.
        x, y = own_dpi(dpi) or (ACTUAL_SIZE_DPI, ACTUAL_SIZE_DPI)
        return layout(img2pdf.px_to_pt(width, x), img2pdf.px_to_pt(height, y), (72, 72))

    return placed


def _add_bookmarks(pdf_path: Path, names: list[str], pages_per_image: list[int]) -> None:
    with pikepdf.open(pdf_path, allow_overwriting_input=True) as pdf:
        with pdf.open_outline() as outline:
            page = 0
            for name, count in zip(names, pages_per_image):
                outline.root.append(pikepdf.OutlineItem(Path(name).stem, page))
                page += count
        pdf.save(pdf_path)


def run(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    layout = _layout(o)
    blobs = [image_blob(i.path, ctx.settings.IMAGE_MAX_PIXELS) for i in ctx.inputs]
    if o.unir:
        name = derived_name(ctx.inputs[0].name if len(ctx.inputs) == 1 else "imagenes", "", "pdf")
        dst = ctx.output(name)
        dst.write_bytes(images_pdf(blobs, layout))
        if o.marcadores:
            counts = [_frames(b) for b in blobs]
            _add_bookmarks(dst, [i.name for i in ctx.inputs], counts)
        return [{"path": str(dst), "name": name}]
    outputs = []
    for inp, blob in zip(ctx.inputs, blobs):
        name = derived_name(inp.name, "", "pdf")
        dst = ctx.output(name)
        dst.write_bytes(images_pdf(blob, layout))
        outputs.append({"path": str(dst), "name": name})
    if len(outputs) > 1:
        zip_path = ctx.output("imagenes-pdf.zip")
        zip_files([(Path(x["path"]), x["name"]) for x in outputs], zip_path)
        outputs.append({"path": str(zip_path), "name": "imagenes-pdf.zip", "note": "zip"})
    return outputs


def _frames(blob: bytes | list[bytes]) -> int:
    if isinstance(blob, list):
        return len(blob)
    with Image.open(io.BytesIO(blob)) as img:  # ya comprobada en image_blob
        return getattr(img, "n_frames", 1) if img.format == "TIFF" else 1
