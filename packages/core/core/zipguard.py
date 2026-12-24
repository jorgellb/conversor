"""Comprobación de contenedores ZIP (OOXML, ODF, EPUB y ZIP) antes de pasarlos a un motor (12.3).

Corta las bombas de descompresión y las rutas `../` sin descomprimir nada.
"""
from __future__ import annotations

import unicodedata
import zipfile
from pathlib import Path, PurePosixPath

from core.errors import ErrorCode, ToolError

MAX_MEMBERS = 10_000
MAX_RATIO = 100
MAX_UNCOMPRESSED = 2 * 1024 ** 3


def check_zip(path: Path, max_uncompressed: int = MAX_UNCOMPRESSED, max_ratio: int = MAX_RATIO,
              max_members: int = MAX_MEMBERS) -> int:
    """Devuelve el tamaño descomprimido total o lanza `ToolError`."""
    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
    except (zipfile.BadZipFile, OSError) as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "ZIP no válido") from exc
    if len(infos) > max_members:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"zip_entries:{len(infos)}>{max_members}")
    total = 0
    packed = 0
    for info in infos:
        name = PurePosixPath(info.filename.replace("\\", "/"))
        if name.is_absolute() or ".." in name.parts:
            raise ToolError(ErrorCode.CORRUPT_FILE, "Ruta no permitida dentro del ZIP")
        total += info.file_size
        packed += info.compress_size
        if info.compress_size and info.file_size / info.compress_size > max_ratio and info.file_size > 10 * 1024 * 1024:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "zip_too_big")
    if total > max_uncompressed:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, "zip_too_big")
    if packed and total / packed > max_ratio and total > 50 * 1024 * 1024:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, "zip_too_big")
    return total


def member_name(info: zipfile.ZipInfo) -> str:
    """El nombre de una entrada tal como lo ve la persona, con «/» y las tildes en un solo carácter (NFC).

    Python lee como CP437 los nombres que no llevan la marca de UTF-8: los ZIP del Mac van en UTF-8 sin decirlo (y con las
    tildes sueltas) y los de Windows antiguos, en CP850. «Página_archivos/foto.jpg» no aparecía por su nombre."""
    name = info.filename
    if not name.isascii() and not info.flag_bits & 0x800:
        try:
            raw = name.encode("cp437")
        except UnicodeEncodeError:
            raw = b""
        for codec in ("utf-8", "cp850") if raw else ():
            try:
                name = raw.decode(codec)
                break
            except UnicodeDecodeError:
                continue
    return unicodedata.normalize("NFC", name.replace("\\", "/"))
