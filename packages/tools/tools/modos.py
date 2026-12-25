"""Imágenes que no son RGB de 8 bits (16 bits, decimales, CMYK, Lab, con perfil de color), listas para usarse (D-375).

`convert("RGB")` de Pillow quema los 16 bits, calcula el CMYK sin gestión de color y no sabe pasar el Lab.
"""
from __future__ import annotations

import io
from functools import lru_cache
from pathlib import Path

PLAIN = ("1", "L", "LA", "P", "RGB", "RGBA")


def to_8bit(img):
    """Gris de 16 bits (I;16*, I) o de coma flotante (F) a gris de 8 bits sin quemar la imagen.

    `convert("L")` o `convert("RGB")` recortan a 255 cualquier valor mayor, así que una página de 16 bits saldría casi
    blanca. Los modos de 16 bits se dividen entre 257 (65.535 → 255); los de 32 bits y los de coma flotante se llevan
    de su mínimo a su máximo a 0-255 (o se dejan si ya están en 0-255; F en 0-1 se multiplica por 255).
    """
    mode = img.mode
    if mode.startswith("I;16"):
        return img.convert("I").point(lambda v: v / 257).convert("L")
    if mode not in ("I", "F"):
        return img
    lo, hi = img.getextrema()
    if mode == "F" and 0 <= lo and hi <= 1:
        scale, offset = 255.0, 0.0
    elif 0 <= lo and hi <= 255:
        scale, offset = 1.0, 0.0
    elif 0 <= lo and hi <= 65535 and mode == "I":
        scale, offset = 1 / 257, 0.0
    else:
        scale = 255.0 / (hi - lo) if hi > lo else 1.0
        offset = 0.5 - lo * scale  # redondeo: el modo I trunca
    return img.point(lambda v: v * scale + offset).convert("L")


def upright(img):
    """`exif_transpose`, y además con el blanco en su sitio: Pillow lee en negativo los TIFF de más de 8 bits con el cero blanco."""
    from PIL import ImageOps

    try:
        out = ImageOps.exif_transpose(img)
    except (OSError, ValueError, TypeError, SyntaxError):  # EXIF ilegible: se deja como está
        out = img.copy()
    if img.mode[0] in "IF" and (getattr(img, "tag_v2", None) or {}).get(262) == 0:
        return ImageOps.invert(to_8bit(out))
    return out


@lru_cache(maxsize=2)
def _default_cmyk(path: str) -> bytes | None:
    try:
        return Path(path).read_bytes()
    except OSError:  # solo lo llevan las imágenes de worker-pdf y worker-media
        return None


def _to_srgb(img, icc: bytes | None, lab: bool = False, in_place: bool = False):
    """Con LittleCMS, o None si el perfil no vale para esta imagen (o ya es sRGB)."""
    from PIL import ImageCms

    try:
        source = ImageCms.createProfile("LAB") if lab else ImageCms.ImageCmsProfile(io.BytesIO(icc or b""))
        if not lab and "srgb" in (source.profile.profile_description or "").lower():
            return None
        done = ImageCms.profileToProfile(img, source, ImageCms.createProfile("sRGB"), outputMode=None if in_place else "RGB",
                                         renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC, inPlace=in_place,
                                         flags=ImageCms.Flags.BLACKPOINTCOMPENSATION)
        return img if in_place else done
    except (ImageCms.PyCMSError, OSError, ValueError, TypeError):
        return None


def screen(img, cmyk_profile: str = "", in_place: bool = False):
    """La imagen como se ve en pantalla: 8 bits, en gris, paleta o sRGB, con su transparencia y sin perfil que aplicar.

    Un CMYK sin perfil usa `cmyk_profile` (FOGRA39, como los que se crean aquí; D-60). Con `in_place`, una foto RGB se
    cambia ella misma: a 100 megapíxeles, cada copia son 300 MB.
    """
    icc = img.info.get("icc_profile")
    if in_place and icc and img.mode == "RGB" and "transparency" not in img.info:
        _to_srgb(img, icc, in_place=True)
        img.info.pop("icc_profile", None)
        return img
    out = to_8bit(img)
    if out.mode == "CMYK":
        out = _to_srgb(out, icc) or _to_srgb(out, _default_cmyk(cmyk_profile)) or out.convert("RGB")
    elif out.mode == "LAB":
        out = _to_srgb(out, None, lab=True) or out.convert("L")
    elif out.mode == "La":  # gris premultiplicado: Pillow solo sabe pasarlo a gris con transparencia
        out = out.convert("LA")
    elif out.mode not in PLAIN:
        out = out.convert("RGBA" if "A" in out.getbands() or "a" in out.getbands() else "RGB")
    elif icc and out.mode != "1":
        clear = "A" in out.getbands() or "transparency" in out.info
        base = out.convert("RGBA") if clear else out
        flat = base.convert("L" if out.mode in ("L", "LA") else "RGB")
        managed = _to_srgb(flat, icc)
        if managed is not None:
            if clear:
                managed.putalpha(base.getchannel("A"))
            out = managed
    if "icc_profile" in out.info:
        out = out.copy() if out is img else out
        del out.info["icc_profile"]
    return out
