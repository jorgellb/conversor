"""Los DOCX, XLSX y PPTX con contraseña de apertura, descifrados antes de convertirlos ([MS-OFFCRYPTO], D-482).

LibreOffice abre los tres cifrados más corrientes; con otro (AES-256 con SHA-1), toma el archivo por un texto y devuelve cien páginas
de símbolos. Además, un libro cifrado llegaba a él sin preparar. Es lo mismo que hace en el navegador «Quitar contraseña a Word, Excel
y PowerPoint» (`client-tools/src/officecrypto.ts`), pero a trozos, porque aquí un archivo puede ocupar un giga.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import struct
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import IO

import olefile
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from defusedxml import ElementTree

from core.errors import ErrorCode, ToolError, file_detail
from core.filetype import LOCKABLE, detect, office_locked
from tools.base import ToolContext

EVERYONE = "VelvetSweatshop"  # con ella cifra Office lo que solo tiene protegida la edición: se abre sin que pida nada
HASHES = {"MD5": "md5", "SHA1": "sha1", "SHA-1": "sha1", "SHA256": "sha256", "SHA384": "sha384", "SHA512": "sha512"}
MOST_SPINS = 10_000_000  # el máximo de la norma
SEGMENT = 4096
READ = 1 << 20
VERIFIER_INPUT, VERIFIER_VALUE, KEY = (bytes.fromhex(x) for x in ("fea7d2763b4b9e79", "d7aa0f6d3061344e", "146e0be7abacd0d6"))
AES_IDS = {0x660E, 0x660F, 0x6610}

Unlock = Callable[[int, bytes], bytes]  # el trozo de SEGMENT bytes número n, descifrado


class Refused(Exception):
    """No se abre con una contraseña: el detalle del error que se da."""


def _cbc(key: bytes, iv: bytes, data: bytes) -> bytes:
    work = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    return work.update(data) + work.finalize()


def _ecb(key: bytes, data: bytes) -> bytes:
    work = Cipher(algorithms.AES(key), modes.ECB()).decryptor()  # noqa: S305 (lo manda el formato de Office 2007)
    return work.update(data) + work.finalize()


def _sized(data: bytes, length: int) -> bytes:
    return data[:length].ljust(length, b"\x36")


def _spin(name: str, salt: bytes, password: str, times: int) -> bytes:
    """La contraseña pasada por el resumen muchas veces: lo que hace lento probar una tras otra."""
    h = hashlib.new(name, salt + password.encode("utf-16-le", "surrogatepass")).digest()
    for i in range(times):
        h = hashlib.new(name, struct.pack("<I", i) + h).digest()
    return h


def _agile(info: bytes, password: str) -> Unlock | None:
    """El cifrado de Office 2010 en adelante; None si la contraseña no es la suya."""
    root = ElementTree.fromstring(info[8:].rstrip(b"\0"))
    data = next((e.attrib for e in root.iter() if e.tag.endswith("}keyData")), None)
    key = next((e.attrib for e in root.iter() if e.tag.endswith("}encryptedKey") and e.get("spinCount")), None)
    if data is None or key is None:
        raise Refused("office_rights")

    def setup(attrs) -> tuple[str, int, bytes]:
        name, bits = HASHES.get(attrs.get("hashAlgorithm", "")), int(attrs.get("keyBits", "0"))
        if name is None or attrs.get("cipherAlgorithm") != "AES" or bits not in (128, 192, 256) or attrs.get("cipherChaining") != "ChainingModeCBC":
            raise Refused("office_old_cipher")
        return name, bits // 8, base64.b64decode(attrs["saltValue"])

    name, size, salt = setup(key)
    data_name, data_size, data_salt = setup(data)
    spins = int(key["spinCount"])
    if not 0 <= spins <= MOST_SPINS:
        raise ValueError("spinCount")
    start = _spin(name, salt, password, spins)

    def unwrap(block: bytes, field: str) -> bytes:
        return _cbc(_sized(hashlib.new(name, start + block).digest(), size), _sized(salt, 16), base64.b64decode(key[field]))

    wanted = hashlib.new(name, unwrap(VERIFIER_INPUT, "encryptedVerifierHashInput")[:len(salt)]).digest()
    if not hmac.compare_digest(unwrap(VERIFIER_VALUE, "encryptedVerifierHashValue")[:len(wanted)], wanted):
        return None
    secret = unwrap(KEY, "encryptedKeyValue")[:data_size]
    return lambda n, part: _cbc(secret, _sized(hashlib.new(data_name, data_salt + struct.pack("<I", n)).digest(), 16), part)


def _standard(info: bytes, password: str) -> Unlock | None:
    """El de Office 2007."""
    at = 12 + struct.unpack_from("<I", info, 8)[0]
    algorithm, bits = struct.unpack_from("<I", info, 20)[0], struct.unpack_from("<I", info, 28)[0] or 128
    if algorithm not in AES_IDS or bits not in (128, 192, 256) or at + 72 > len(info):
        raise Refused("office_old_cipher")
    final = hashlib.sha1(_spin("sha1", info[at + 4:at + 20], password, 50_000) + bytes(4)).digest().ljust(64, b"\0")
    key = b"".join(hashlib.sha1(bytes(v ^ byte for v in final)).digest() for byte in (0x36, 0x5C))[:bits // 8]
    if not hmac.compare_digest(_ecb(key, info[at + 40:at + 72])[:20], hashlib.sha1(_ecb(key, info[at + 20:at + 36])).digest()):
        return None
    return lambda _n, part: _ecb(key, part)


def _stream(ole: olefile.OleFileIO, name: str) -> Iterator[bytes]:
    """Un flujo a trozos: `openstream` lo carga entero, y aquí es el documento. Si acaba antes de lo que dice su tamaño, hasta ahí:
    hay programas que lo escriben mal, y si falta algo lo dice la longitud que va dentro."""
    entry = ole.direntries[ole._find(name)]
    if entry.size < ole.minisectorcutoff:
        yield ole.openstream(name).read()
        return
    size, left, sector = ole.sectorsize, entry.size, entry.isectStart
    seen = 0
    while left > 0 and sector < len(ole.fat):
        first, run = sector, 0
        while run * size < READ and sector == first + run and sector < len(ole.fat):  # los sectores seguidos se leen de una vez
            run, seen = run + 1, seen + 1
            if seen > len(ole.fat):
                raise ValueError("los sectores dan vueltas")
            sector = ole.fat[sector]
        ole.fp.seek((first + 1) * size)
        data = ole.fp.read(min(left, run * size))
        if not data:
            return
        left -= len(data)
        yield data


def _write(source: Iterator[bytes], unlock: Unlock, dst: IO[bytes]) -> None:
    held = bytearray(next(source, b""))
    length = struct.unpack_from("<Q", held)[0]
    del held[:8]
    done = n = 0
    for data in source:
        held += data
        whole = len(held) // SEGMENT * SEGMENT
        for at in range(0, whole, SEGMENT):
            done += dst.write(unlock(n, bytes(held[at:at + SEGMENT]))[:max(0, length - done)])
            n += 1
        del held[:whole]
    for at in range(0, len(held) // 16 * 16, SEGMENT):
        done += dst.write(unlock(n, bytes(held[at:min(at + SEGMENT, len(held) // 16 * 16)]))[:max(0, length - done)])
        n += 1
    if done < length:
        raise ValueError("faltan datos")


def opened(ctx: ToolContext, path: Path, ext: str, password: str | None) -> tuple[Path, str]:
    """El documento sin cifrar y qué es. Uno que no lo está se queda igual."""
    if ext not in LOCKABLE or not office_locked(path):
        return path, ext
    dst = ctx.work / f"abierto-{path.stem}.{ext}"
    name = next((i.name for i in ctx.inputs if i.path == path), path.name)
    try:
        with olefile.OleFileIO(str(path)) as ole:
            if not ole.exists("EncryptionInfo"):  # los permisos de una empresa (IRM) no llevan contraseña
                raise Refused("office_rights")
            info = ole.openstream("EncryptionInfo").read()
            major, minor = struct.unpack_from("<HH", info)
            if (major, minor) != (4, 4) and minor != 2:
                raise Refused("office_old_cipher")
            read = _agile if (major, minor) == (4, 4) else _standard
            unlock = (read(info, password) if password else None) or read(info, EVERYONE)
            if unlock is None and password:
                raise ToolError(ErrorCode.WRONG_PASSWORD, file_detail("office_wrong_password", name))
            if unlock is None:
                raise ToolError(ErrorCode.PASSWORD_REQUIRED, "office_password")
            with open(dst, "wb") as out:
                _write(_stream(ole, "EncryptedPackage"), unlock, out)
    except Refused as exc:
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, file_detail(str(exc), name)) from exc
    except (OSError, ValueError, KeyError, IndexError, struct.error, binascii.Error, ElementTree.ParseError) as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, file_detail("file_damaged", name)) from exc
    found = detect(dst, ext)
    if found is None or not zipfile.is_zipfile(dst):
        raise ToolError(ErrorCode.CORRUPT_FILE, file_detail("file_damaged", name))
    return dst, found.ext if found.ext in LOCKABLE else ext
