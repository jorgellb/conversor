"""doc-a-docx, xls-a-xlsx y ppt-a-pptx (D-474): los documentos de Office 97-2003 (y el RTF) en el formato de ahora.

Los convierte el LibreOffice local de `workeroffice`, el mismo de ods-a-xlsx (D-213). Las macros no pasan: un DOCX, XLSX o
PPTX no puede llevarlas, y el resultado lo dice.
"""
from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path

import olefile

from core.errors import ErrorCode, ToolError
from core.zipguard import check_zip
from tools.base import InputFile, ToolContext, derived_name
from tools.entradas import ZIP_CONTAINERS
from tools.office.hojas import libreoffice
from tools.pdf.common import with_batch_zip

TARGETS = {"doc-a-docx": ("docx", "docx:MS Word 2007 XML"), "xls-a-xlsx": ("xlsx", "xlsx:Calc MS Excel 2007 XML"),
           "ppt-a-pptx": ("pptx", "pptx:Impress MS PowerPoint 2007 XML")}
MACROS = {"es": "Tenía macros. Un archivo .{ext} no puede llevarlas, así que se han quitado: guarda también el original.",
          "en": "It had macros. A .{ext} file cannot hold them, so they were removed: keep the original too."}
# VBAInfoAtom de PowerPoint ([MS-PPT] 2.4.11): las macros van dentro del flujo principal y este registro dice si las hay.
PPT_MACROS = re.compile(rb"\x02\x00\x00\x04\x0c\x00\x00\x00.{4}\x01\x00\x00\x00", re.S)
PPT_ENCRYPTED = 0xF3D1C4DF  # CurrentUserAtom.headerToken de una presentación cifrada ([MS-PPT] 2.3.2)
FILEPASS = 0x002F  # registro de Excel que abre un libro cifrado ([MS-XLS] 2.4.117)


def _stream(ole: olefile.OleFileIO, *names: str) -> bytes:
    for name in names:
        if ole.exists(name) and ole.get_type(name) == olefile.STGTY_STREAM:
            return ole.openstream(name).read()
    return b""


def _filepass(book: bytes) -> bool:
    """Si entre los primeros registros del libro está el de la contraseña: va justo detrás del de apertura."""
    at = 0
    for _ in range(8):
        if len(book) < at + 4:
            return False
        kind, size = int.from_bytes(book[at:at + 2], "little"), int.from_bytes(book[at + 2:at + 4], "little")
        if kind == FILEPASS:
            return True
        at += 4 + size
    return False


def look(path: Path) -> tuple[bool, bool]:
    """Si el documento está cifrado y si lleva macros. Con un archivo que no se entiende, ni una cosa ni la otra."""
    try:
        with olefile.OleFileIO(str(path)) as ole:
            word = _stream(ole, "WordDocument")
            user = _stream(ole, "Current User")
            locked = (ole.exists("EncryptedPackage") or ole.exists("EncryptedSummary")
                      or bool(len(word) > 12 and word[0x0B] & 1)  # FibBase.fEncrypted ([MS-DOC] 2.5.2)
                      or int.from_bytes(user[12:16], "little") == PPT_ENCRYPTED or _filepass(_stream(ole, "Workbook", "Book")))
            macros = (ole.exists("Macros/VBA") or ole.exists("_VBA_PROJECT_CUR/VBA")
                      or bool(PPT_MACROS.search(_stream(ole, "PowerPoint Document"))))
            return locked, macros
    except Exception:  # noqa: BLE001 - olefile lanza de todo con un archivo roto; LibreOffice dirá si se puede abrir
        return False, False


def without_macros(path: Path) -> None:
    """LibreOffice copia el proyecto de VBA al DOCX, que no puede llevarlo: Office no se fía de un archivo así."""
    with zipfile.ZipFile(path) as zf:
        parts = {n for n in zf.namelist() if re.search(r"/(vbaProject\.bin|vbaData\.xml|_rels/vbaProject\.bin\.rels)$", n)}
        if not parts:
            return
        clean = path.with_suffix(".sin-macros")
        with zipfile.ZipFile(clean, "w", compression=zipfile.ZIP_DEFLATED) as out:
            for info in zf.infolist():
                if info.filename in parts:
                    continue
                if info.filename != "[Content_Types].xml" and not info.filename.endswith(".rels"):
                    with zf.open(info) as source, out.open(info.filename, "w", force_zip64=info.file_size > 1 << 30) as target:
                        shutil.copyfileobj(source, target, 1 << 20)
                    continue
                data = zf.read(info)
                if info.filename == "[Content_Types].xml":
                    data = re.sub(rb'<Override\b[^>]*PartName="[^"]*/vba(?:Project\.bin|Data\.xml)"[^>]*/>', b"", data)
                    data = re.sub(rb'<Default\b[^>]*ContentType="application/vnd\.ms-office\.vbaProject"[^>]*/>', b"", data)
                else:
                    data = re.sub(rb'<Relationship\b[^>]*Type="[^"]*/(?:vbaProject|wordVbaData)"[^>]*/>', b"", data)
                out.writestr(info.filename, data)
    clean.replace(path)


def convert(ctx: ToolContext, inp: InputFile, n: int, target: str) -> tuple[Path, bool]:
    """El documento en su formato nuevo, y si tenía macros."""
    in_ext = (inp.ext or Path(inp.name).suffix.lstrip(".")).lower()
    if in_ext in ZIP_CONTAINERS:
        check_zip(inp.path)
    src = ctx.work / f"documento-{n}.{in_ext}"
    shutil.copyfile(inp.path, src)
    locked, macros = look(src)
    try:
        produced = libreoffice(ctx, src, target)
    except ToolError as exc:
        # Se prueba antes de rendirse: los libros «protegidos» con la contraseña de serie de Excel sí se abren.
        if locked and exc.code in (ErrorCode.CORRUPT_FILE, ErrorCode.ENGINE_FAILED):
            raise ToolError(ErrorCode.PASSWORD_REQUIRED, "office_password_save") from exc
        raise
    without_macros(produced)
    return produced, macros


def to_docx(ctx: ToolContext, inp: InputFile, n: int) -> Path:
    return convert(ctx, inp, n, TARGETS["doc-a-docx"][1])[0]


def run(ctx: ToolContext) -> list[dict]:
    ext, target = TARGETS[ctx.tool]
    outputs = []
    ctx.work.mkdir(parents=True, exist_ok=True)
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        produced, macros = convert(ctx, inp, n, target)
        name = derived_name(inp.name, "", ext)
        dst = ctx.output(name)
        shutil.move(produced, dst)
        note = MACROS.get(ctx.locale, MACROS["es"]).format(ext=ext) if macros else None
        outputs.append({"path": str(dst), "name": name, "note": note})
    return with_batch_zip(ctx, outputs, f"{ctx.tool}.zip")
