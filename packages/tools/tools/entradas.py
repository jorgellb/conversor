"""Comprobación común de las entradas antes de la herramienta (D-351): archivos vacíos, cortados o sin páginas.

La subida ya mira el tipo real por la cabecera (`core.filetype`), pero un archivo cortado conserva la cabecera buena y
llegaba al motor: LibreOffice leía un .doc cortado como texto y sacaba cientos de páginas de basura, y un PDF sin páginas
salía «convertido» sin nada dentro. Aquí se corta antes, con el nombre del archivo en el detalle.
"""
from __future__ import annotations

import zipfile
from pathlib import Path

from core.errors import ErrorCode, ToolError, file_detail
from core.filetype import LOCKABLE, OLE2, OLE2_FAMILY, family_of, office_locked

# Contenedores ZIP por su extensión: si el índice del final no está, el archivo está cortado.
ZIP_CONTAINERS = {"docx", "xlsx", "pptx", "odt", "ods", "odp", "odg", "epub", "vsdx", "3mf", "cbz", "kmz", "usdz", "mxl"}
FREE = 0xFFFFFFFF


def ole2_truncated(path: Path) -> bool:
    """Si a un documento OLE2 (DOC, XLS, PPT, MSG…) le faltan sectores que su propia tabla FAT da por usados.

    El archivo es una cabecera de 512 bytes y sectores numerados; la FAT dice cuáles están ocupados. Se leen las hojas de
    la FAT que caben en la cabecera (DIFAT, hasta 109) y se busca el sector ocupado más alto: si el archivo no llega a él,
    se ha cortado. Sin descomprimir ni leer nada más que la FAT."""
    size = path.stat().st_size
    with open(path, "rb") as f:
        head = f.read(512)
        if len(head) < 512 or not head.startswith(OLE2):
            return True
        shift = int.from_bytes(head[0x1E:0x20], "little")
        if shift not in (9, 12):
            return True
        sector = 1 << shift
        fat_sectors = [int.from_bytes(head[0x4C + 4 * i:0x50 + 4 * i], "little") for i in range(109)]
        fat_sectors = [s for s in fat_sectors if s < 0xFFFFFFFA]
        if not fat_sectors:
            return True
        highest = max(fat_sectors)
        per = sector // 4
        for n, fs in enumerate(fat_sectors):
            offset = (fs + 1) * sector
            if offset + sector > size:
                return True
            f.seek(offset)
            raw = f.read(sector)
            for i in range(per - 1, -1, -1):
                if int.from_bytes(raw[4 * i:4 * i + 4], "little") != FREE:
                    highest = max(highest, n * per + i)
                    break
        # El sector n empieza en (n + 1) × tamaño; el último puede venir incompleto si es de la cola del flujo.
        return (highest + 1) * sector + 1 > size


# Lo que trabaja con el archivo y no con sus páginas: ahí un formulario XFA dinámico sale tan entero como entró.
KEEPS_XFA = {
    "proteger-pdf", "desbloquear-pdf", "reparar-pdf", "metadatos-pdf", "eliminar-metadatos-pdf", "compartir-pdf", "firmar-pdf",
    "verificar-firmas-pdf", "verificar-firma", "validar-pdfa", "preferencias-visor-pdf", "optimizar-pdf-web",
}


def _dynamic_xfa(pdf) -> bool:
    """Formulario XFA dinámico (D-410): sus páginas las compone Adobe Reader al abrirlo; dentro del PDF solo hay una que
    dice «Please wait…», y es la que se convertía. La misma regla está en `client-tools/src/common.ts`."""
    if len(pdf.pages) != 1 or pdf.Root.get("/NeedsRendering") is not True:
        return False
    return len(pdf.pages[0].get("/Annots", [])) <= 1


def pdf_pages(path: Path) -> tuple[int | None, bool]:
    """Páginas del PDF, o None si no se puede saber sin contraseña o sin repararlo (lo decide la herramienta), y si es un
    formulario XFA dinámico."""
    import pikepdf

    try:
        with pikepdf.open(path) as pdf:
            return len(pdf.pages), _dynamic_xfa(pdf)
    except (pikepdf.PasswordError, pikepdf.PdfError, RuntimeError, ValueError, TypeError, AttributeError):
        return None, False


def check_input(path: Path, name: str, ext: str, repair: bool = False, keeps_xfa: bool = False, password: bool = False) -> None:
    """Lanza `ToolError` con el nombre del archivo si está vacío, cortado, sin páginas o con las de un XFA dinámico. Con
    `repair`, un PDF sin páginas sigue adelante: recuperarlas es el trabajo de reparar-pdf. Con `password`, también un documento
    de Office cifrado: la herramienta sabe abrirlo o decir que falta la contraseña."""
    ext = (ext or Path(name).suffix.lstrip(".")).lower()
    if path.stat().st_size == 0:
        raise ToolError(ErrorCode.CORRUPT_FILE, file_detail("file_empty", name))
    if ext in ZIP_CONTAINERS or (family_of(ext) == "zip" and ext != "zip"):
        if ext in LOCKABLE and office_locked(path) and not ole2_truncated(path):  # con contraseña de apertura (D-480)
            if not password:
                raise ToolError(ErrorCode.PASSWORD_REQUIRED, file_detail("file_locked", name))
        elif not zipfile.is_zipfile(path):
            raise ToolError(ErrorCode.CORRUPT_FILE, file_detail("file_damaged", name))
    elif ext in OLE2_FAMILY or ext == "ole2":
        if ole2_truncated(path):
            raise ToolError(ErrorCode.CORRUPT_FILE, file_detail("file_damaged", name))
    elif ext == "pdf":
        pages, dynamic = pdf_pages(path)
        if pages == 0 and not repair:
            raise ToolError(ErrorCode.CORRUPT_FILE, file_detail("pdf_no_pages", name))
        if dynamic and not keeps_xfa:
            raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, file_detail("xfa_dynamic", name))
        if pages is None:
            from tools.pdf.common import foreign_lock

            if foreign_lock(path):
                raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, file_detail("pdf_certificate", name))


def check_inputs(ctx) -> None:
    from core.registry import load_registry

    spec = load_registry().get(ctx.tool)
    password = spec is not None and "contrasena" in spec.secret_fields
    for inp in ctx.inputs:
        check_input(inp.path, inp.name, inp.ext, repair=ctx.tool == "reparar-pdf", keeps_xfa=ctx.tool in KEEPS_XFA, password=password)


def named_damage(code: str, detail: str | None, inputs, path: Path | None = None) -> str | None:
    """Detalle con el nombre para un «archivo dañado» genérico de un trabajo con una sola entrada: la persona sabe cuál
    es y qué hacer («Reparar PDF» si es un PDF). Los detalles que ya tienen su propio texto se quedan como están. Con
    varios PDF, dice también cuál (`path`) no se abre con la contraseña."""
    from core.errors import DETAILS

    if code == ErrorCode.WRONG_PASSWORD and not detail and len(inputs) > 1:
        return next((file_detail("pdf_wrong_password", i.name) for i in inputs if i.path == path), None)
    if code != ErrorCode.CORRUPT_FILE or len(inputs) != 1:
        return detail
    if detail and detail.partition(":")[0] in DETAILS:
        return detail
    inp = inputs[0]
    key = "pdf_damaged" if (inp.ext or "").lower() == "pdf" else "file_damaged"
    return file_detail(key, inp.name)
