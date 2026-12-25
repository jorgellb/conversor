"""Imágenes en blanco y negro puro para un PDF, siempre sin pérdida: JBIG2 genérico o CCITT G4.

Nunca el modo de símbolos de `jbig2`: junta letras parecidas y puede cambiar un 6 por un 8.
"""
from __future__ import annotations

import io
import shutil
from pathlib import Path

from PIL import Image, ImageChops

from core.errors import ErrorCode, ToolError
from tools.base import SAFE_PATH, EngineMemory, run_engine

MAX_OUTPUT = 256 * 1024 * 1024


def jbig2(bits: Image.Image, work: Path) -> bytes | None:
    """`bits` (modo «1») en JBIG2, un 40 % más pequeño que el G4; None si la imagen del worker no lleva `jbig2` o no puede con ella."""
    if not shutil.which("jbig2", path=SAFE_PATH):
        return None
    source = work / "trazos.pbm"
    bits.save(source)
    try:
        return run_engine(["jbig2", "-p", str(source)], cwd=work, timeout=120, mem_mb=1024, max_stdout=MAX_OUTPUT).stdout or None
    except ToolError as exc:
        if exc.code != ErrorCode.ENGINE_FAILED and not isinstance(exc, EngineMemory):
            raise
        return None
    finally:
        source.unlink(missing_ok=True)


def fax(bits: Image.Image) -> bytes:
    buf = io.BytesIO()
    # Pillow guarda el blanco como 1 (BlackIsZero); al G4 le conviene que el papel sea el «blanco» del fax.
    ImageChops.invert(bits).save(buf, "TIFF", compression="group4", tiffinfo={278: bits.height})
    with Image.open(io.BytesIO(buf.getvalue())) as tiff:
        start, length = tiff.tag_v2[273][0], tiff.tag_v2[279][0]
    return buf.getvalue()[start:start + length]
