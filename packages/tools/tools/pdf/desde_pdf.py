"""pdf-a-tiff y pdf-a-svg (A.9): pypdfium2 y Pillow para renderizar, tiffcp para comprimir y pdftocairo para SVG.

CMYK con LittleCMS (Pillow ImageCms) y el perfil FOGRA39 de colord-data (CC0, D-60). pdftocairo es GPL y solo corre
como proceso externo en el servidor (11).
"""
from __future__ import annotations

import io
import math
import shutil
import struct
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops

from core.errors import ErrorCode, ToolError
from core.options import parse_page_ranges
from tools.base import ToolContext, derived_name, run_engine, zip_files
from tools.pdf import raster
from tools.pdf.blanco_y_negro import page_bits
from tools.pdf.common import open_pdf, sound_copy, with_batch_zip

BATCH, BATCH_BYTES = 16, 200_000_000  # páginas que esperan sin comprimir
PART_BYTES = 2_000_000_000
PARTS = {"es": "El TIFF va en {n} partes: un solo archivo pasaría de lo que admite el formato.",
         "en": "The TIFF is split into {n} parts: a single file would be larger than the format allows."}
# Compresión de tiffcp en blanco y negro (A.9). «G3 1D con EOL» alinea cada fin de línea a byte (fill).
TIFFCP_BW = {"g4": "g4", "g3_1d": "g3:1d", "g3_1d_eol": "g3:1d:fill", "g3_2d": "g3:2d", "lzw": "lzw", "packbits": "packbits"}


def render_scale(page, dpi: int, max_pixels: int) -> float:
    w, h = page.get_size()
    scale = dpi / 72
    pixels = (w * scale) * (h * scale)
    if pixels > max_pixels:
        scale *= (max_pixels / pixels) ** 0.5
    return scale


@lru_cache(maxsize=4)
def _cmyk_transform(profile_path: str):
    from PIL import ImageCms

    try:
        cmyk = ImageCms.getOpenProfile(profile_path)
    except (OSError, ImageCms.PyCMSError) as exc:
        raise ToolError(ErrorCode.ENGINE_FAILED, "Falta el perfil CMYK") from exc
    transform = ImageCms.buildTransform(ImageCms.createProfile("sRGB"), cmyk, "RGB", "CMYK",
                                       renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC)
    return transform, cmyk.tobytes()


def to_cmyk(img: Image.Image, profile_path: str) -> tuple[Image.Image, bytes]:
    """RGB a CMYK con LittleCMS; devuelve la imagen y el perfil ICC para incrustarlo."""
    from PIL import ImageCms

    transform, icc = _cmyk_transform(profile_path)
    return ImageCms.applyTransform(img.convert("RGB"), transform), icc


def convert_color(img: Image.Image, color: str, profile_path: str, dpi: float = 144) -> tuple[Image.Image, bytes | None]:
    if color == "gris":
        return img.convert("L"), None
    if color == "bn":
        return page_bits(img, dpi), None
    if color == "cmyk":
        return to_cmyk(img, profile_path)
    return img.convert("RGB"), None


def _open(ctx: ToolContext, path: Path) :
    with open_pdf(path, None, ctx.plan.pdf_pages):
        pass  # contraseña, daño y límite de páginas con los mismos errores que el resto
    return raster.open_doc(path)


def _pages(spec: str, total: int) -> list[int]:
    try:
        return parse_page_ranges(spec, total)
    except ValueError as exc:
        raise ToolError(ErrorCode.INVALID_OPTIONS, str(exc)) from exc


def _save_tiff(img: Image.Image, path: Path, dpi: float, icc: bytes | None) -> None:
    """TIFF sin comprimir para tiffcp. El blanco y negro va como «min-is-white», lo habitual con G3 y G4: Pillow también lo hace,
    pero dando la vuelta a los puntos uno a uno, y tardaba un segundo por página."""
    if img.mode != "1":
        img.save(path, format="TIFF", compression=None, dpi=(round(dpi, 2), round(dpi, 2)), **({"icc_profile": icc} if icc else {}))
        return
    data = ImageChops.invert(img).tobytes()
    tags = [(256, 4, img.width), (257, 4, img.height), (258, 3, 1), (259, 3, 1), (262, 3, 0), (273, 4, 170), (277, 3, 1), (278, 4, img.height),
            (279, 4, len(data)), (282, 5, 162), (283, 5, 162), (296, 3, 2)]
    head = struct.pack("<2sHIH", b"II", 42, 8, len(tags)) + b"".join(struct.pack("<HHII", tag, kind, 1, value) for tag, kind, value in tags)
    path.write_bytes(head + struct.pack("<I4xII", 0, round(dpi * 100), 100) + data)


def _lzw(img: Image.Image) -> str:
    """LZW guardando cada punto o su diferencia con el de al lado: en una foto ocupa un tercio menos y en un texto, más. Se
    decide con unas franjas de la página."""
    if img.mode == "1":
        return "lzw"
    height = max(1, img.height // 24)
    strips = Image.new(img.mode, (img.width, height * 4))
    for k in range(4):
        top = (2 * k + 1) * img.height // 8
        strips.paste(img.crop((0, top, img.width, min(img.height, top + height))), (0, k * height))

    def size(predictor: int) -> int:
        buf = io.BytesIO()
        strips.save(buf, format="TIFF", compression="tiff_lzw", tiffinfo={317: predictor})
        return len(buf.getvalue())

    return "lzw:2" if size(2) < size(1) else "lzw"


class _Tiff:
    """Un TIFF de varias páginas que se escribe por tandas (D-438): con todas las páginas sin comprimir a la vez, 2000 a 300 ppp
    eran 50 GB de disco. Pasado `PART_BYTES` sigue en otro archivo, porque un TIFF no puede tener más de 4 GB."""

    def __init__(self, work: Path):
        self.work, self.parts = work, [work / "parte-1.tif"]
        self.waiting: list[Path] = []
        self.compression = ""

    def add(self, raw: Path, compression: str) -> None:
        if self.waiting and (compression != self.compression or len(self.waiting) >= BATCH or
                             sum(p.stat().st_size for p in self.waiting) > BATCH_BYTES):
            self.flush()
        self.compression = compression
        self.waiting.append(raw)

    def flush(self) -> None:
        if not self.waiting:
            return
        if self.parts[-1].exists() and self.parts[-1].stat().st_size > PART_BYTES:
            self.parts.append(self.work / f"parte-{len(self.parts) + 1}.tif")
        _tiffcp(self.waiting, self.parts[-1], self.compression, self.work)
        for raw in self.waiting:
            raw.unlink()
        self.waiting = []


def _tiffcp(sources: list[Path], dst: Path, compression: str, cwd: Path) -> None:
    """Las páginas de `sources` detrás de las que ya tenga `dst`."""
    exe = shutil.which("tiffcp") or "tiffcp"
    run_engine([exe, *(["-a"] if dst.exists() else []), "-c", compression, *[str(s) for s in sources], str(dst)], cwd=cwd, timeout=600, mem_mb=1024)
    if not dst.exists():
        raise ToolError(ErrorCode.ENGINE_FAILED, "tiffcp no generó el TIFF")


def _sheet(doc, pages: list[int], dpis: list[int], color: str, page_max: int) -> tuple[Image.Image, int]:
    """La hoja de «una sola imagen», vacía, y la primera resolución de `dpis` con la que cabe. Se mira antes de dibujar nada: con
    todas las páginas en memoria no se llegaba."""
    max_pixels = page_max * 2
    for dpi in dpis:
        width = height = 0
        for idx in pages:
            page = doc[idx]
            scale, (w, h) = render_scale(page, dpi, page_max), page.get_size()
            page.close()
            width, height = max(width, math.ceil(w * scale)), height + math.ceil(h * scale)
        if width * height <= max_pixels:
            break
    else:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"stack_pixels:{-(-width * height // 1_000_000)}>{max_pixels // 1_000_000}")
    mode = {"gris": "L", "bn": "1", "cmyk": "CMYK"}.get(color, "RGB")
    return Image.new(mode, (width, height), (0, 0, 0, 0) if mode == "CMYK" else "white" if mode == "RGB" else 255), dpi


def run_tiff(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    # A 144 ppp y sin grises, las «e» se cierran y parecen «c».
    dpis = [o.dpi] if o.dpi else [300, 144] if o.color == "bn" else [144]
    limit = ctx.settings.RENDER_MAX_PIXELS
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        doc = _open(ctx, inp.path)
        work = ctx.work / f"tiff-{n}"
        work.mkdir(parents=True, exist_ok=True)
        stem = Path(inp.name).stem or "documento"
        book, singles = _Tiff(work), []
        try:
            pages = _pages(o.paginas, len(doc))
            one, top, dpi = o.salida == "una_sola", 0, dpis[0]
            if one:
                sheet, dpi = _sheet(doc, pages, dpis, o.color, limit)
            for k, idx in enumerate(pages):
                page = doc[idx]
                scale = render_scale(page, dpi, limit)
                img, icc = convert_color(page.render(scale=scale).to_pil(), o.color, ctx.settings.CMYK_ICC_PROFILE, scale * 72)
                page.close()
                if one:
                    sheet.paste(img, ((sheet.width - img.width) // 2, top))
                    top += img.height
                else:
                    raw = work / f"p{idx + 1:05d}-{k}.tif"
                    _save_tiff(img, raw, scale * 72, icc)
                    compression = TIFFCP_BW[o.compresion_bn] if o.color == "bn" else _lzw(img)
                    if o.multipagina or len(pages) == 1:
                        book.add(raw, compression)
                    else:
                        out = work / f"suelta-{k}.tif"
                        _tiffcp([raw], out, compression, work)
                        raw.unlink()
                        singles.append((out, f"{stem}-{idx + 1}.tif"))
                ctx.report((n + (k + 1) / len(pages)) / len(ctx.inputs), None)
        finally:
            doc.close()
        if one:
            raw = work / "todas.tif"
            _save_tiff(sheet, raw, scale * 72, icc)
            book.add(raw, TIFFCP_BW[o.compresion_bn] if o.color == "bn" else _lzw(sheet))
        if singles:
            name = f"{stem}-tiff.zip"
            dst = ctx.output(name)
            zip_files(singles, dst)
            outputs.append({"path": str(dst), "name": name})
            continue
        book.flush()
        for k, part in enumerate(book.parts, 1):
            name = derived_name(inp.name, f"-{k}" if len(book.parts) > 1 else "", "tif")
            dst = ctx.output(name)
            shutil.move(part, dst)
            outputs.append({"path": str(dst), "name": name, **({"note": PARTS.get(ctx.locale, PARTS["es"]).format(n=len(book.parts))} if len(book.parts) > 1 else {})})
    return with_batch_zip(ctx, outputs, "pdf-tiff.zip")


def run_svg(ctx: ToolContext) -> list[dict]:
    """Una página por SVG con pdftocairo; el texto sale como trazados, igual que se ve."""
    o = ctx.options
    exe = shutil.which("pdftocairo") or "pdftocairo"
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        doc = _open(ctx, inp.path)
        try:
            pages = _pages(o.paginas, len(doc))
        finally:
            doc.close()
        work = ctx.work / f"svg-{n}"
        work.mkdir(parents=True, exist_ok=True)
        local = work / "entrada.pdf"
        # pdftocairo no rehace un PDF cortado como qpdf: se le da la copia reparada (D-351).
        if sound_copy(inp.path, local) != local:
            shutil.copyfile(inp.path, local)
        stem = Path(inp.name).stem or "documento"
        files = []
        for k, idx in enumerate(pages):
            # En disco, un nombre fijo: el de la persona puede pasar de los 255 bytes con el sufijo (D-351).
            out = work / f"pagina-{idx + 1}.svg"
            run_engine([exe, "-svg", "-f", str(idx + 1), "-l", str(idx + 1), str(local), str(out)], cwd=work, timeout=300, mem_mb=1536)
            if not out.exists():
                raise ToolError(ErrorCode.ENGINE_FAILED, "pdftocairo no generó el SVG")
            files.append((out, f"{stem}-{idx + 1}.svg"))
            ctx.report((n + (k + 1) / len(pages)) / len(ctx.inputs), None)
        if len(files) == 1:
            dst = ctx.output(files[0][1])
            shutil.move(files[0][0], dst)
            outputs.append({"path": str(dst), "name": files[0][1]})
        else:
            name = f"{stem}-svg.zip"
            dst = ctx.output(name)
            zip_files(files, dst)
            outputs.append({"path": str(dst), "name": name})
    return with_batch_zip(ctx, outputs, "pdf-svg.zip")
