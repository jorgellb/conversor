"""ocr-pdf (A.5): OCRmyPDF 17 con rasterizador pypdfium2 y `--pdfa-backend internal` (nunca Ghostscript)."""
from __future__ import annotations

import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import pikepdf

from core.errors import ErrorCode, ToolError
from tools.base import ToolContext, derived_name
from tools.pdf.common import open_pdf, sound_copy, with_batch_zip


@lru_cache
def installed_languages() -> set[str]:
    exe = shutil.which("tesseract")
    if not exe:
        return set()
    try:
        out = subprocess.run([exe, "--list-langs"], capture_output=True, text=True, timeout=30, env={"PATH": "/usr/bin:/bin"}).stdout
    except subprocess.TimeoutExpired as exc:
        # Máquina saturada: se reintenta la tarea, y como no se guarda en la caché, la próxima vez se vuelve a preguntar.
        raise ToolError(ErrorCode.ENGINE_FAILED, "tesseract --list-langs", transient=True) from exc
    return {line.strip() for line in out.splitlines()[1:] if line.strip()}


def _merge(inputs: list[Path], dst: Path, max_pages: int) -> None:
    merged = pikepdf.Pdf.new()
    for p in inputs:
        with open_pdf(p, None, max_pages) as src:
            merged.pages.extend(src.pages)
    if len(merged.pages) > max_pages:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED)
    merged.save(dst)


# Confianza de Tesseract a partir de la cual una página está girada. OCRmyPDF pide 14, y casi ninguna llega: de 78 páginas de
# lado o del revés solo ponía derechas 6. Con 3 son 32 y no gira mal ninguna; con 2 ya estropea alguna que estaba bien.
SURE_TURN = 3.0


def _ocr_one(ctx: ToolContext, src: Path, dst: Path, sidecar: Path | None, force: bool) -> None:
    import ocrmypdf
    from ocrmypdf import exceptions as ocr_exc

    o = ctx.options
    kwargs = dict(
        language=o.idiomas,
        deskew=o.enderezar,
        rotate_pages=o.autorrotar,
        mode="force" if (force or o.texto_existente == "forzar") else "skip",
        output_type="pdfa-2" if o.salida == "pdfa" else "pdf",
        pdfa_backend="internal",
        rasterizer="pypdfium",
        jobs=max(1, ctx.threads),
        progress_bar=False,
        max_image_mpixels=ctx.settings.IMAGE_MAX_PIXELS / 1_000_000,
    )
    for key, value in (("title", o.titulo), ("author", o.autor), ("subject", o.asunto), ("keywords", o.palabras_clave)):
        value = metadata_text(value)
        if value:
            kwargs[key] = value
    if o.autorrotar:
        kwargs["rotate_pages_threshold"] = SURE_TURN
    if o.limpiar:
        kwargs["plugins"] = ["tools.ocr.limpieza"]
    if sidecar is not None:
        kwargs["sidecar"] = str(sidecar)
    try:
        ocrmypdf.ocr(str(src), str(dst), **kwargs)
    except ocr_exc.EncryptedPdfError as exc:
        raise ToolError(ErrorCode.PASSWORD_REQUIRED) from exc
    except ocr_exc.DigitalSignatureError as exc:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "pdf_signed") from exc
    except ocr_exc.InputFileError as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE) from exc
    except ocr_exc.ExitCodeException as exc:
        if getattr(exc, "exit_code", None) == 10 or "pdf/a" in str(exc).lower():
            raise ToolError(ErrorCode.PDFA_NEEDS_GHOSTSCRIPT) from exc
        raise ToolError(ErrorCode.ENGINE_FAILED, type(exc).__name__) from exc


NO_TEXT = {"es": "No se ha reconocido texto: el archivo está vacío.", "en": "No text was recognised: the file is empty."}

TURNED = {"es": ("La página {pages} está girada y su texto no se lee bien: repítelo con «Autorrotar páginas».",
                 "Las páginas {pages} están giradas y su texto no se lee bien: repítelo con «Autorrotar páginas»."),
          "en": ("Page {pages} is rotated and its text is not read well: run it again with “Auto-rotate pages”.",
                 "Pages {pages} are rotated and their text is not read well: run it again with “Auto-rotate pages”.")}
TURNED_CHECKED = 40  # páginas escaneadas que se miran como mucho: cada una es una pasada corta de Tesseract
TURNED_SHOWN = 10


def turned_note(ctx: ToolContext, src: Path) -> str | None:
    """Aviso con las páginas escaneadas de lado o del revés: sin «Autorrotar páginas», de ellas sale un texto sin sentido."""
    import pypdfium2 as pdfium

    from tools.ocr.imagen import osd_rotation

    turned, checked = [], 0
    image = ctx.work / "orientacion.png"
    doc = pdfium.PdfDocument(str(src))
    try:
        for i in range(len(doc)):
            if checked == TURNED_CHECKED:
                break
            page = doc[i]
            tp = page.get_textpage()
            scanned = len(tp.get_text_range(0, 60).strip()) < 20
            tp.close()
            if scanned:
                checked += 1
                page.render(scale=min(3.0, 2000 / max(page.get_size())), grayscale=True).to_pil().save(image)
                if osd_rotation(ctx, image, sure=SURE_TURN):
                    turned.append(i + 1)
            page.close()
    finally:
        doc.close()
        image.unlink(missing_ok=True)
    if not turned:
        return None
    pages = ", ".join(str(n) for n in turned[:TURNED_SHOWN]) + ("…" if len(turned) > TURNED_SHOWN else "")
    return TURNED.get(ctx.locale, TURNED["es"])[len(turned) > 1].format(pages=pages)


def metadata_text(value: str) -> str:
    """OCRmyPDF no admite en los metadatos caracteres fuera del plano básico (emojis) ni de control: se quitan (D-284)."""
    return " ".join("".join(c if 0x20 <= ord(c) <= 0xFFFF and not 0xD800 <= ord(c) <= 0xDFFF else " " for c in value or "").split())


SKIPPED = re.compile(r"\s*\[OCR skipped on page\(s\) (\d+)(?:-(\d+))?\]\s*")


def full_text(sidecar: Path, pdf: Path) -> str:
    """El texto de Tesseract y, en las páginas que ya tenían texto y no se han reconocido, el del propio PDF (D-277)."""
    import pypdfium2 as pdfium

    pages: dict[int, str | None] = {}
    current = 1
    for chunk in sidecar.read_text(encoding="utf-8").removesuffix("\f").split("\f"):
        m = SKIPPED.fullmatch(chunk)
        if m:
            first, last = int(m.group(1)), int(m.group(2) or m.group(1))
            pages.update(dict.fromkeys(range(first, last + 1)))
            current = last + 1
        else:
            pages[current] = chunk
            current += 1
    doc = pdfium.PdfDocument(str(pdf))
    try:
        out = []
        for i in range(len(doc)):
            text = pages.get(i + 1)
            if text is None:
                page = doc[i]
                tp = page.get_textpage()
                text = tp.get_text_range().replace("\r\n", "\n")
                tp.close()
                page.close()
            out.append(text)
        return "\f".join(out)
    finally:
        doc.close()


def run(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    available = installed_languages()
    missing = [code for code in o.idiomas if code not in available]
    if missing:
        raise ToolError(ErrorCode.INVALID_OPTIONS, f"ocr_language_missing:{', '.join(missing)}")
    if len(o.idiomas) > ctx.settings.OCR_MAX_LANGUAGES:
        raise ToolError(ErrorCode.INVALID_OPTIONS, f"ocr_languages:>{ctx.settings.OCR_MAX_LANGUAGES}")
    sources: list[tuple[Path, str]] = [(i.path, i.name) for i in ctx.inputs]
    if o.unir and len(sources) > 1:
        merged = ctx.work / "unidos.pdf"
        _merge([p for p, _ in sources], merged, ctx.plan.pdf_pages)
        sources = [(merged, "documentos-unidos.pdf")]
    outputs = []
    for n, (src, name) in enumerate(sources):
        ctx.report(n / len(sources), None)
        with open_pdf(src, None, ctx.plan.pdf_pages):
            pass
        src = sound_copy(src, ctx.work / f"reparado-{n}.pdf")  # OCRmyPDF no rehace un PDF cortado (D-351)
        if o.quitar_fondo:
            from tools.ocr.limpieza import remove_background

            white = ctx.work / f"sin-fondo-{n}.pdf"
            remove_background(src, white, ctx.settings.RENDER_MAX_PIXELS)
            src = white
        pdf_out = ctx.work / f"ocr-{n}.pdf"
        sidecar = ctx.work / f"ocr-{n}.txt" if o.salida == "txt" else None
        try:
            _ocr_one(ctx, src, pdf_out, sidecar, force=False)
        except ToolError as err:
            if err.code == ErrorCode.PDFA_NEEDS_GHOSTSCRIPT and o.rasterizar_si_falla_pdfa:
                _ocr_one(ctx, src, pdf_out, sidecar, force=True)
            else:
                raise
        turned = None if o.autorrotar else turned_note(ctx, src)
        if o.salida == "txt":
            final = ctx.output(derived_name(name, "", "txt"))
            text = full_text(sidecar, pdf_out)
            final.write_text(text, encoding="utf-8")
            note = turned if text.strip() else NO_TEXT.get(ctx.locale, NO_TEXT["es"])
            outputs.append({"path": str(final), "name": derived_name(name, "", "txt"), "note": note})
        else:
            final = ctx.output(derived_name(name, "-ocr", "pdf"))
            shutil.copyfile(pdf_out, final)
            outputs.append({"path": str(final), "name": derived_name(name, "-ocr", "pdf"), "note": turned})
    return with_batch_zip(ctx, outputs, "ocr.zip")
