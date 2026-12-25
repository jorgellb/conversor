"""Parte de servidor de pdf-a-jpg, pdf-a-png, pdf-a-webp y pdf-a-imagenes (A.9): pypdfium2 y Pillow."""
from __future__ import annotations

import math
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image

from core.errors import ErrorCode, ToolError
from core.options import parse_page_ranges
from tools.base import ToolContext, zip_files
from tools.pdf import raster
from tools.pdf.blanco_y_negro import page_bits

FORCED = {"pdf-a-jpg": "jpg", "pdf-a-png": "png", "pdf-a-webp": "webp"}


# Lado máximo que admite cada formato.
MAX_SIDE = {"jpg": 65_500, "webp": 16_383, "png": 1_000_000}


def _scale_for(page, dpi: int, max_pixels: int, fmt: str) -> float:
    """La de los ppp pedidos, o menos si la imagen pasaría del máximo de píxeles o del lado que admite el formato."""
    w, h = page.get_size()
    scale = dpi / 72
    pixels = (w * scale) * (h * scale)
    if pixels > max_pixels:
        scale *= (max_pixels / pixels) ** 0.5
    return min(scale, (MAX_SIDE[fmt] - 1) / max(w, h, 1))


def _sheet_size(doc, pages: list[int], dpis: list[int], fmt: str, max_pixels: int) -> tuple[tuple[int, int], int]:
    """«Una sola imagen»: su tamaño y la primera resolución de `dpis` con la que cabe. Se comprueba antes de renderizar, y no con
    todas las páginas ya en memoria (D-277)."""
    for dpi in dpis:
        width = height = 0
        for idx in pages:
            page = doc[idx]
            scale, (w, h) = _scale_for(page, dpi, max_pixels, fmt), page.get_size()
            page.close()
            width, height = max(width, math.ceil(w * scale)), height + math.ceil(h * scale)
        if width * height <= max_pixels * 2 and max(width, height) <= MAX_SIDE[fmt]:
            return (width, height), dpi
    if width * height > max_pixels * 2:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"stack_pixels:{-(-width * height // 1_000_000)}>{max_pixels * 2 // 1_000_000}")
    raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"stack_side:{max(width, height)}>{MAX_SIDE[fmt]}")


def _convert(img: Image.Image, color: str, fmt: str, profile: str, dpi: float) -> tuple[Image.Image, bytes | None]:
    if color == "gris":
        return img.convert("L"), None
    if color == "bn" and fmt == "png":
        return page_bits(img, dpi), None
    if color == "cmyk" and fmt == "jpg":
        from tools.pdf.desde_pdf import to_cmyk

        return to_cmyk(img, profile)  # A.9: CMYK de 32 bits con perfil ICC (LittleCMS)
    return img.convert("RGB"), None


def _save(img: Image.Image, path: Path, fmt: str, quality: int, dpi: float, icc: bytes | None = None) -> None:
    """Con los ppp de verdad dentro del archivo: sin ellos, una página a 300 ppp se colocaba o se imprimía cuatro veces mayor."""
    if fmt == "jpg":
        img.save(path, format="JPEG", quality=quality, optimize=True, dpi=(dpi, dpi), **({"icc_profile": icc} if icc else {}))
    elif fmt == "webp":
        img.save(path, format="WEBP", quality=quality, method=4)
    else:
        img.save(path, format="PNG", optimize=True, dpi=(dpi, dpi))


def run(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    fmt = FORCED.get(ctx.tool) or o.formato
    quality = getattr(o, "calidad", 85)  # pdf-a-png no la tiene: es sin pérdida
    if ctx.tool == "pdf-a-imagenes":
        # Como en el navegador y como dice la opción: blanco y negro sale en PNG y CMYK en JPG (D-284).
        fmt = {"bn": "png", "cmyk": "jpg"}.get(o.color, fmt)
    files: list[tuple[Path, str]] = []
    total_inputs = len(ctx.inputs)
    for n, inp in enumerate(ctx.inputs):
        try:
            doc = raster.open_doc(inp.path, ctx.secrets.get("contrasena"))
        except pdfium.PdfiumError as exc:
            wrong = ErrorCode.WRONG_PASSWORD if ctx.secrets.get("contrasena") else ErrorCode.PASSWORD_REQUIRED
            raise ToolError(wrong if "password" in str(exc).lower() else ErrorCode.CORRUPT_FILE) from exc
        try:
            if len(doc) > ctx.plan.pdf_pages:
                raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"pdf_pages:{len(doc)}>{ctx.plan.pdf_pages}")
            try:
                pages = parse_page_ranges(o.paginas, len(doc))
            except ValueError as exc:
                raise ToolError(ErrorCode.INVALID_OPTIONS, str(exc)) from exc
            stem = Path(inp.name).stem or "documento"
            dpis = [o.dpi] if o.dpi else [300, 144] if o.color == "bn" else [144]
            dpi, sheet, top = dpis[0], None, 0
            if o.salida == "una_sola":
                size, dpi = _sheet_size(doc, pages, dpis, fmt, ctx.settings.RENDER_MAX_PIXELS)
            for k, idx in enumerate(pages):
                page = doc[idx]
                scale = _scale_for(page, dpi, ctx.settings.RENDER_MAX_PIXELS, fmt)
                bitmap = page.render(scale=scale)
                img, icc = _convert(bitmap.to_pil(), o.color, fmt, ctx.settings.CMYK_ICC_PROFILE, scale * 72)
                if o.salida == "una_sola":
                    if sheet is None:
                        sheet = Image.new(img.mode, size, (0, 0, 0, 0) if img.mode == "CMYK" else "white" if img.mode == "RGB" else 255)
                    sheet.paste(img, ((sheet.width - img.width) // 2, top))
                    top += img.height
                else:
                    path = ctx.work / f"{n:03d}-{idx + 1:05d}.{fmt}"
                    _save(img, path, fmt, quality, scale * 72, icc)
                    arc = f"{stem}/{stem}-{idx + 1}.{fmt}" if o.organizacion == "carpeta_por_archivo" and total_inputs > 1 else f"{stem}-{idx + 1}.{fmt}"
                    files.append((path, arc))
                ctx.report((n + (k + 1) / len(pages)) / total_inputs, None)
            if sheet:
                path = ctx.work / f"{n:03d}-todas.{fmt}"
                _save(sheet, path, fmt, quality, scale * 72, icc)
                files.append((path, f"{stem}.{fmt}"))
        finally:
            doc.close()
    if len(files) == 1:
        path, arc = files[0]
        dst = ctx.output(Path(arc).name)
        path.replace(dst)
        return [{"path": str(dst), "name": Path(arc).name}]
    zip_name = f"{Path(ctx.inputs[0].name).stem or 'imagenes'}-{fmt}.zip" if total_inputs == 1 else f"imagenes-{fmt}.zip"
    zip_path = ctx.output(zip_name)
    zip_files(files, zip_path)
    return [{"path": str(zip_path), "name": zip_name}]
