"""Utilidades PDF comunes: apertura con contraseña, límites de páginas y lotes."""
from __future__ import annotations

import mmap
import unicodedata
from contextlib import contextmanager
from pathlib import Path

import pikepdf

from core.errors import ErrorCode, ToolError
from tools.base import with_batch_zip  # noqa: F401 - lo importan de aquí las herramientas de PDF


def mend_trailer(pdf: pikepdf.Pdf) -> pikepdf.Pdf:
    """Un PDF cortado pierde el trailer; qpdf lo rehace solo con /Root y, al guardar con flujos de objetos, escribía la
    tabla sin /Size: el resultado no se podía abrir (D-351). Con la clave puesta, qpdf escribe el valor correcto."""
    if "/Size" not in pdf.trailer:
        pdf.trailer.Size = 0
    return pdf


def _rebuilt(pdf: pikepdf.Pdf) -> bool:
    """Si qpdf ha tenido que rehacer la tabla de objetos al abrirlo (PDF cortado o mal escrito)."""
    return "/Size" not in pdf.trailer or any("file is damaged" in w for w in pdf.get_warnings())


def is_rebuilt(path: Path) -> bool:
    """Si el PDF solo se abre rehaciendo su tabla de objetos; False si no se puede saber (contraseña, ilegible)."""
    try:
        with pikepdf.open(path) as pdf:
            return _rebuilt(pdf)
    except (pikepdf.PasswordError, pikepdf.PdfError):
        return False


def sound_copy(path: Path, dst: Path) -> Path:
    """Para los motores externos (OCRmyPDF, pdftocairo), que no siempre rehacen un PDF cortado como qpdf: la copia que
    escribe qpdf si ha tenido que repararlo; si no, el mismo archivo (D-351)."""
    try:
        with pikepdf.open(path) as pdf:
            if not _rebuilt(pdf):
                return path
            mend_trailer(pdf).save(dst)
        return dst
    except (pikepdf.PasswordError, pikepdf.PdfError):
        return path


def password_bytes(password: str) -> list[bytes]:
    """Las formas en que otro programa pudo guardar esta contraseña: AES-256 usa UTF-8 y corta a 127 bytes; RC4 y AES-128, un
    solo byte por letra, cada programa con su tabla (D-277). «ñ» puede venir en un carácter o en dos (n y ~)."""
    forms = dict.fromkeys([password, unicodedata.normalize("NFC", password), unicodedata.normalize("NFKC", password)])
    found = dict.fromkeys(f.encode()[:127] for f in forms)
    for form in forms:
        for codec in ("latin-1", "pdfdoc", "cp1252"):
            try:
                found[form.encode(codec)] = None
            except (UnicodeEncodeError, ValueError):
                continue
    return list(found)


def drop_usage_rights(pdf: pikepdf.Pdf) -> pikepdf.Pdf:
    """Quita el permiso de Adobe que activa funciones de Reader (/UR3, D-410). Va firmado sobre el archivo original: en cuanto
    se reescribe, Adobe Reader avisa de que «se ha modificado» y bloquea los campos. Lo llevan muchos impresos oficiales y no es
    la firma de nadie. Lo que firma encima sin reescribir (pyHanko) no pasa por aquí."""
    perms = pdf.Root.get("/Perms")
    if isinstance(perms, pikepdf.Dictionary):
        for key in ("/UR3", "/UR"):
            if key in perms:
                del perms[key]
        if not perms.keys():
            del pdf.Root["/Perms"]
            form = pdf.Root.get("/AcroForm")
            # El «solo se puede añadir al final» venía de ese permiso: sin firmas no tiene sentido.
            if isinstance(form, pikepdf.Dictionary) and not int(form.get("/SigFlags", 1)) & 1:
                del form["/SigFlags"]
    return pdf


def open_any(path: Path, password: str | None) -> pikepdf.Pdf:
    """`pikepdf.open` con la contraseña en todas sus formas; si no vale ninguna, `PasswordError`."""
    tries = [password or ""] if not password or password.isascii() else password_bytes(password)
    for n, secret in enumerate(tries, 1):
        try:
            return drop_usage_rights(mend_trailer(pikepdf.open(path, password=secret)))
        except pikepdf.PasswordError:
            if n == len(tries):
                raise
    raise AssertionError("sin contraseñas que probar")


def locked(path: Path, password: str | None) -> ToolError:
    """El error de un PDF que no se abre con esa contraseña, o sin ninguna. Con varios, `path` dice cuál es."""
    err = ToolError(ErrorCode.WRONG_PASSWORD if password else ErrorCode.PASSWORD_REQUIRED)
    err.path = path
    return err


def foreign_lock(path: Path) -> bool:
    """Cifrado con un certificado o con la licencia de otro programa (DRM): ninguna contraseña lo abre."""
    try:
        with pikepdf.open(path):
            return False
    except pikepdf.PasswordError:
        return False
    except pikepdf.PdfError as exc:
        return "unsupported encryption filter" in str(exc)


def compact(pdf: pikepdf.Pdf) -> pikepdf.ObjectStreamMode:
    """Con los objetos sueltos comprimidos en grupos, que ocupa menos. PDF/A-1 no los admite (D-444)."""
    try:
        with pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False) as meta:
            first = str(meta.pdfa_status).startswith("1")
    except Exception:  # noqa: BLE001 - unos metadatos ilegibles no son de un PDF/A
        first = False
    return pikepdf.ObjectStreamMode.disable if first else pikepdf.ObjectStreamMode.generate


def is_signed(path: Path) -> bool:
    """Si lleva alguna firma digital. `/ByteRange` va siempre a la vista: la firma dice con él qué bytes cubre. La marca de
    Adobe que activa funciones de Reader (/UR3) se guarda igual y no es una firma de nadie."""
    with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
        def count(token: bytes) -> int:
            n, at = 0, data.find(token)
            while at >= 0:
                n, at = n + 1, data.find(token, at + 1)
            return n

        return count(b"/ByteRange") > count(b"/UR3")


def _extends(original: Path, result: Path) -> bool:
    """El resultado empieza con los mismos bytes: copia igual o guardado incremental, que respeta las firmas."""
    with open(original, "rb") as a, open(result, "rb") as b:
        while chunk := a.read(1024 * 1024):
            if b.read(len(chunk)) != chunk:
                return False
    return True


SIGNATURE_LOST = {
    "es": "«{name}» lleva una firma digital y, al cambiarlo, la firma deja de ser válida: guarda también el original firmado.",
    "en": "“{name}” carries a digital signature, and changing it makes that signature invalid: keep the signed original too.",
}


def with_signature_notes(ctx, outputs: list[dict]) -> list[dict]:
    """Avisa cuando un PDF firmado sale con su firma dentro pero rota: el lector diría «firma no válida» sin que nadie supiera
    por qué. Un informe o un resumen no la llevan, y una firma nueva se añade sin tocar las anteriores."""
    signed = [i for i in ctx.inputs if i.ext == "pdf" and is_signed(i.path)]
    if not signed:
        return outputs
    pdfs = [o for o in outputs if str(o["path"]).lower().endswith(".pdf")]
    for n, inp in enumerate(ctx.inputs):
        if inp not in signed or not pdfs:
            continue
        out = pdfs[n] if len(pdfs) == len(ctx.inputs) else pdfs[0]
        path = Path(out["path"])
        if not is_signed(path) or _extends(inp.path, path):
            continue
        text = SIGNATURE_LOST.get(ctx.locale, SIGNATURE_LOST["es"]).format(name=inp.name)
        out["note"] = f"{out['note']} {text}" if out.get("note") else text
    return outputs


@contextmanager
def open_pdf(path: Path, password: str | None, max_pages: int | None = None):
    try:
        pdf = open_any(path, password)
    except pikepdf.PasswordError as exc:
        raise locked(path, password) from exc
    except pikepdf.PdfError as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE) from exc
    try:
        if max_pages is not None and len(pdf.pages) > max_pages:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"pdf_pages:{len(pdf.pages)}>{max_pages}")
        yield pdf
    finally:
        pdf.close()
