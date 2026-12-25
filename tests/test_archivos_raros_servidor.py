"""Archivos raros en las herramientas del servidor (D-351, como D-349 en el navegador): vacíos, cortados, con otra
extensión, sin páginas, enormes o con nombres raros. La persona ve qué le pasa y a qué archivo, nunca un error interno,
un «convertido» vacío ni una conversión de basura."""
from __future__ import annotations

import json
import mailbox
import shutil
import struct
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace

import pikepdf
import pytest
import respx
from httpx import Response
from test_media_tools import _gotenberg
from contexto import make_ctx, run  # noqa: F401  (fixture)

import cfb
from core.errors import ErrorCode, ToolError, file_detail, message
from core.filetype import detect, matches, office_locked
from tools.base import InputFile, open_image
from tools.entradas import check_input, named_damage, ole2_truncated

WEIRD = 'Informe «año» 100%: ¿v2?<>|*" – ñ 😀 a\\b'
LONG = "Informe trimestral " + "ñ" * 115  # 249 bytes: cabe en un nombre de archivo, pero no con un prefijo o un sufijo
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg no instalado")


def _err(fn) -> ToolError:
    with pytest.raises(ToolError) as err:
        fn()
    return err.value


def _cut(raw: bytes) -> bytes:
    """Primeros bytes buenos y luego basura: una descarga cortada que conserva la cabecera."""
    return raw[: len(raw) // 2] + bytes(range(256)) * 2


def _zero_pages(path: Path) -> Path:
    pikepdf.new().save(path)
    return path


def _png(width: int, height: int) -> bytes:
    """PNG con esas medidas en la cabecera y casi sin datos (como una bomba de píxeles)."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(b"\x00" * 64)) + chunk(b"IEND", b"")


# --- Comprobación común de las entradas (tools/entradas.py) -----------------------------------------------------------


def test_empty_cut_and_pageless_inputs_say_which_file(tmp_path, fixtures_dir):
    empty = tmp_path / "vacío.pdf"
    empty.write_bytes(b"")
    err = _err(lambda: check_input(empty, "Informe final.pdf", "pdf"))
    assert (err.code, err.detail) == (ErrorCode.CORRUPT_FILE, "file_empty:Informe final.pdf")
    assert message(err.code, "es", err.detail) == "«Informe final.pdf» está vacío (0 bytes): vuelve a descargarlo o a guardarlo."

    err = _err(lambda: check_input(_zero_pages(tmp_path / "cero.pdf"), "cero.pdf", "pdf"))
    assert err.detail == "pdf_no_pages:cero.pdf"
    assert message(err.code, "en", err.detail).startswith("“cero.pdf” has no readable pages")

    import docx

    good = tmp_path / "carta.docx"
    docx.Document().save(good)
    cut = tmp_path / "cortada.docx"
    cut.write_bytes(_cut(good.read_bytes()))
    assert detect(cut, ".docx").ext == "zip"  # empieza como un ZIP, pero sin el índice del final
    err = _err(lambda: check_input(cut, "Carta 😀.docx", "docx"))
    assert (err.code, err.detail) == (ErrorCode.CORRUPT_FILE, "file_damaged:Carta 😀.docx")

    # Lo que está bien pasa sin tocar nada, también un PDF con contraseña (lo decide la herramienta).
    check_input(good, "carta.docx", "docx")
    check_input(fixtures_dir / "texto.pdf", "texto.pdf", "pdf")
    check_input(fixtures_dir / "cifrado.pdf", "cifrado.pdf", "pdf")


def test_cut_ole2_document_is_caught_before_libreoffice(tmp_path):
    """LibreOffice leía un .doc, .xls o .ppt cortado como texto y sacaba cientos de páginas de basura (ppt-a-pdf: 249)."""
    raw = cfb.build({"WordDocument": bytes(range(256)) * 40, "1Table": b"t" * 9000})
    good = tmp_path / "bueno.doc"
    good.write_bytes(raw)
    assert not ole2_truncated(good)
    check_input(good, "bueno.doc", "doc")
    for keep in (len(raw) // 2, len(raw) - 600):
        cut = tmp_path / "cortado.doc"
        cut.write_bytes(raw[:keep])
        assert ole2_truncated(cut), keep
        assert _err(lambda: check_input(cut, "Acta.doc", "doc")).detail == "file_damaged:Acta.doc"


# --- Office con contraseña de apertura: un OLE2 con el documento cifrado dentro (D-480) ---------------------------------


def _locked(path: Path) -> Path:
    path.write_bytes(cfb.build({"EncryptionInfo": b"i" * 1200, "EncryptedPackage": b"p" * 9000, "\x06DataSpaces": {"Version": b"v" * 76}}))
    return path


@pytest.mark.parametrize("ext", ["docx", "xlsx", "pptx"])
def test_a_locked_office_file_is_what_its_name_says(tmp_path, ext):
    """Se rechazaba al subirlo («es en realidad un archivo Office 97-2003») y el campo de la contraseña no servía de nada."""
    path = _locked(tmp_path / f"nómina.{ext}")
    found = detect(path, f".{ext}")
    assert (found.ext, found.family) == (ext, "locked") and matches(found, ext, (ext,)) and office_locked(path)
    check_input(path, path.name, ext, password=True)
    err = _err(lambda: check_input(path, path.name, ext))
    assert (err.code, err.detail) == (ErrorCode.PASSWORD_REQUIRED, f"file_locked:nómina.{ext}")
    assert message(err.code, "es", err.detail).startswith(f"«nómina.{ext}» está protegido con contraseña")
    path.write_bytes(path.read_bytes()[:3000])
    assert _err(lambda: check_input(path, path.name, ext, password=True)).detail == f"file_damaged:nómina.{ext}"


def test_an_old_document_with_a_new_extension_is_still_refused(tmp_path):
    path = tmp_path / "vieja.docx"
    path.write_bytes(cfb.build({"WordDocument": b"w" * 9000, "1Table": b"t" * 5000}))
    assert not office_locked(path) and detect(path, ".docx").ext == "ole2"
    path.write_bytes(path.read_bytes()[:512])
    assert not office_locked(path), "sin índice no se queda dando vueltas"


def test_generic_damage_gets_the_file_name_when_there_is_one_input():
    pdf = [InputFile(Path("/x/000-a.pdf"), "Contrato.pdf", "pdf", 10, "")]
    img = [InputFile(Path("/x/000-a.png"), "foto.png", "png", 10, "")]
    assert named_damage(ErrorCode.CORRUPT_FILE, None, pdf) == "pdf_damaged:Contrato.pdf"
    assert named_damage(ErrorCode.CORRUPT_FILE, "Imagen no válida", img) == "file_damaged:foto.png"
    assert named_damage(ErrorCode.CORRUPT_FILE, "mail_empty", img) == "mail_empty"  # ya tiene su texto
    assert named_damage(ErrorCode.CORRUPT_FILE, None, pdf + img) is None  # con varios no se sabe cuál
    assert named_damage(ErrorCode.ENGINE_FAILED, "x", pdf) == "x"
    assert file_detail("file_damaged", "a" * 300).endswith("…") and len(file_detail("file_damaged", "a" * 300)) < 120
    assert file_detail("file_empty", "a\x00b\nc.pdf") == "file_empty:abc.pdf"


# --- Subida: vacía, cortada o con otra extensión (core.jobs._rejected) -------------------------------------------------


def test_rejected_upload_says_empty_cut_or_real_type(tmp_path, fixtures_dir):
    from core.jobs import _rejected

    def rejected(path: Path, name: str):
        found = detect(path, Path(name).suffix) if path.stat().st_size else None
        return _rejected(SimpleNamespace(size=path.stat().st_size, detected_ext=found.ext if found else None, original_name=name), path)

    empty = tmp_path / "vacio"
    empty.write_bytes(b"")
    err = rejected(empty, "notas.pdf")
    assert (err.code, err.status, err.detail) == (ErrorCode.UNSUPPORTED_FORMAT, 415, "file_empty:notas.pdf")

    garbage = tmp_path / "cortado.csv"
    garbage.write_bytes(b"nombre;correo\nAna;ana@ej.test\n" + bytes(range(256)) * 4)
    assert rejected(garbage, "contactos.csv").detail == "file_damaged:contactos.csv"

    err = rejected(fixtures_dir / "imagen.png", "foto.pdf")
    assert err.detail == "wrong_type:PNG>foto.pdf"
    assert message(err.code, "es", err.detail) == "«foto.pdf» es en realidad un archivo PNG: elige el archivo correcto o conviértelo antes."
    assert rejected(fixtures_dir / "texto.pdf", "carta.docx").detail == "wrong_type:PDF>carta.docx"

    other_zip = tmp_path / "otro.zip"
    with zipfile.ZipFile(other_zip, "w") as zf:
        zf.writestr("hola.txt", "hola")
    assert rejected(other_zip, "hoja.xlsx").detail == "wrong_type:ZIP>hoja.xlsx"
    import openpyxl

    sheet = tmp_path / "hoja.xlsx"
    openpyxl.Workbook().save(sheet)
    cut = tmp_path / "cortado"
    cut.write_bytes(_cut(sheet.read_bytes()))
    err = rejected(cut, "hoja.xlsx")
    assert (err.code, err.detail) == (ErrorCode.CORRUPT_FILE, "file_damaged:hoja.xlsx")


@pytest.mark.integration
def test_api_names_the_file_of_the_wrong_type(api, anon_token, tus_upload, fixtures_dir):
    token = anon_token()
    uid, fin = tus_upload(token, "comprimir-pdf", fixtures_dir / "imagen.png", filename="foto.pdf")
    assert fin["HTTPResponse"]["Header"]["Upload-State"] == "rejected"
    resp = api.post("/v1/jobs", json={"tool": "comprimir-pdf", "upload_ids": [uid]}, headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 415
    assert resp.json()["error"] == {"code": "UNSUPPORTED_FORMAT",
                                    "message": "«foto.pdf» es en realidad un archivo PNG: elige el archivo correcto o conviértelo antes."}


@pytest.mark.integration
def test_api_takes_a_locked_document_only_where_the_password_can_be_written(api, anon_token, tus_upload, tmp_path):
    token, path = anon_token(), _locked(tmp_path / "acta.docx")
    for tool, status in (("word-a-pdf", 201), ("docx-a-odt", 422)):
        uid, fin = tus_upload(token, tool, path)
        assert fin["HTTPResponse"]["Header"]["Upload-State"] == "ready"
        resp = api.post("/v1/jobs", json={"tool": tool, "upload_ids": [uid]}, headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == status, resp.text
    assert resp.json()["error"]["code"] == "PASSWORD_REQUIRED" and "«acta.docx»" in resp.json()["error"]["message"]


@pytest.mark.integration
def test_worker_stops_a_pdf_without_pages_with_its_name(api, anon_token, tus_upload, tmp_path):
    """Girar, desbloquear, reparar, metadatos… daban por bueno un PDF sin páginas; OCR y PDF/A, un error interno."""
    token = anon_token()
    uid, _ = tus_upload(token, "desbloquear-pdf", _zero_pages(tmp_path / "cero.pdf"), filename="Escaneo vacío.pdf")
    job = api.post("/v1/jobs", json={"tool": "desbloquear-pdf", "upload_ids": [uid]},
                   headers={"Authorization": f"Bearer {token}"}).json()
    assert job["status"] == "failed", job
    assert job["error"]["code"] == "CORRUPT_FILE"
    assert job["error"]["message"].startswith("«Escaneo vacío.pdf» no tiene ninguna página legible")


# --- PDF cortados -------------------------------------------------------------------------------------------------------


def test_compressing_a_cut_pdf_gives_a_pdf_that_opens(make_ctx, fixtures_dir, tmp_path):
    """qpdf rehacía el trailer sin /Size y, con flujos de objetos, el PDF comprimido no se podía abrir."""
    cut = tmp_path / "cortado.pdf"
    cut.write_bytes(_cut((fixtures_dir / "texto.pdf").read_bytes()))
    with pikepdf.open(cut) as pdf:
        assert "/Size" not in pdf.trailer and len(pdf.pages) == 3
    out = run("comprimir-pdf", make_ctx("comprimir-pdf", [cut]))
    with pikepdf.open(out[0]["path"]) as pdf:
        assert len(pdf.pages) == 3


def test_validating_a_cut_pdf_says_repair_it(make_ctx, fixtures_dir, tmp_path):
    cut = tmp_path / "cortado.pdf"
    cut.write_bytes(_cut((fixtures_dir / "texto.pdf").read_bytes()))
    err = _err(lambda: run("validar-pdfa", make_ctx("validar-pdfa", [cut])))
    assert (err.code, err.detail) == (ErrorCode.CORRUPT_FILE, "pdf_damaged:cortado.pdf")


@pytest.mark.skipif(shutil.which("pdftocairo") is None, reason="poppler-utils no instalado")
def test_pdf_to_svg_with_a_cut_pdf_and_a_long_name(make_ctx, fixtures_dir, tmp_path):
    cut = tmp_path / f"{LONG}.pdf"
    cut.write_bytes(_cut((fixtures_dir / "texto.pdf").read_bytes()))
    out = run("pdf-a-svg", make_ctx("pdf-a-svg", [cut]))
    with zipfile.ZipFile(out[0]["path"]) as zf:
        assert len(zf.namelist()) == 3 and all(n.endswith(".svg") for n in zf.namelist())


# --- Imágenes enormes y medios cortados -------------------------------------------------------------------------------


def test_huge_declared_image_says_megapixels(tmp_path):
    path = tmp_path / "enorme.png"
    path.write_bytes(_png(60000, 60000))
    with pytest.raises(ToolError) as err, open_image(path, 100_000_000):
        pass
    assert (err.value.code, err.value.detail) == (ErrorCode.LIMIT_EXCEEDED, "image_pixels:3600>100")
    small = tmp_path / "grande.png"
    small.write_bytes(_png(12000, 10000))
    with pytest.raises(ToolError) as err, open_image(small, 100_000_000):
        pass
    assert err.value.detail == "image_pixels:120>100"
    assert message("LIMIT_EXCEEDED", "es", "image_pixels:120>100").startswith("La imagen tiene 120 megapíxeles y aquí se admiten 100")


def test_image_to_stl_with_a_pixel_bomb_is_a_limit_not_a_damaged_file(tmp_path):
    pytest.importorskip("trimesh")
    from tools.mesh.generadores import _open_gray

    path = tmp_path / "enorme.png"
    path.write_bytes(_png(60000, 60000))
    err = _err(lambda: _open_gray(path))
    assert (err.code, err.detail) == (ErrorCode.LIMIT_EXCEEDED, "image_pixels:3600>200")


@needs_ffmpeg
def test_cut_audio_that_ffprobe_cannot_read_is_a_damaged_file(make_ctx, tmp_path):
    import subprocess

    good = tmp_path / "voz.ogg"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=duration=2", "-c:a", "libvorbis", str(good)], check=True)
    cut = tmp_path / "cortado.ogg"
    cut.write_bytes(good.read_bytes()[:3000] + bytes(range(256)) * 8)
    err = _err(lambda: run("ogg-a-mp3", make_ctx("ogg-a-mp3", [cut])))
    assert (err.code, err.detail) == (ErrorCode.CORRUPT_FILE, "engine_input")
    assert named_damage(err.code, err.detail, [InputFile(cut, "Nota de voz.ogg", "ogg", 1, "")]) == "file_damaged:Nota de voz.ogg"


# --- Nombres raros y largos -------------------------------------------------------------------------------------------


def test_contacts_to_excel_with_colons_and_question_marks_in_the_name(make_ctx, tmp_path):
    """El título de la hoja salía del nombre del archivo y Excel no admite «:» ni «?»: error interno."""
    vcf = tmp_path / "contactos.vcf"
    vcf.write_text("BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Ana Prueba\r\nEMAIL:ana@ej.test\r\nEND:VCARD\r\n", encoding="utf-8")
    ctx = make_ctx("vcf-a-excel", [vcf])
    ctx.inputs[0].name = f"{WEIRD}.vcf"
    out = run("vcf-a-excel", ctx)
    import openpyxl

    wb = openpyxl.load_workbook(out[0]["path"])
    assert ":" not in wb.sheetnames[0] and "?" not in wb.sheetnames[0]
    assert out[0]["name"].startswith("Informe «año»")


def test_mailbox_with_a_long_name(make_ctx, tmp_path):
    """La carpeta de trabajo llevaba el nombre entero y pasaba de los 255 bytes: error interno."""
    path = tmp_path / "buzon.mbox"
    box = mailbox.mbox(str(path))
    box.add(b"From: Ana <ana@ej.test>\nSubject: Hola\nDate: Mon, 02 Mar 2026 10:30:00 +0100\n\nCuerpo.\n")
    box.flush()
    box.close()
    ctx = make_ctx("mbox-a-eml", [path])
    ctx.inputs[0].name = f"{LONG}.mbox"
    out = run("mbox-a-eml", ctx)
    assert out[0]["name"] == f"{LONG}-eml.zip"


@pytest.mark.skipif(shutil.which("verapdf") is None, reason="veraPDF no instalado (la CI lo instala)")
@pytest.mark.parametrize("name", [WEIRD, LONG])
def test_pdfa_report_with_odd_names(make_ctx, fixtures_dir, name):
    """Con espacios o comillas, la carpeta temporal de veraPDF se partía; con un nombre largo no se podía crear."""
    ctx = make_ctx("validar-pdfa", [fixtures_dir / "texto.pdf"])
    ctx.inputs[0].name = f"{name}.pdf"
    out = run("validar-pdfa", ctx)
    assert out[0]["name"].endswith(".html") and Path(out[0]["path"]).stat().st_size > 0


# --- Gotenberg (ruta de LibreOffice, textos de la 8.40) ----------------------------------------------------------------


@respx.mock
def test_office_password_errors_from_gotenberg(make_ctx, fixtures_dir, tmp_path):
    import docx

    path = tmp_path / "carta.docx"
    docx.Document().save(path)
    pdf_bytes = (fixtures_dir / "texto.pdf").read_bytes()
    route = respx.post(_gotenberg("/forms/libreoffice/convert"))

    route.mock(return_value=Response(400, text="The document 'documento.docx' is password-protected. Provide its password in the 'password' form field."))
    err = _err(lambda: run("word-a-pdf", make_ctx("word-a-pdf", [path])))
    assert (err.code, err.detail) == (ErrorCode.PASSWORD_REQUIRED, "office_password")
    assert "Word, Excel o LibreOffice" in message(err.code, "es", err.detail)

    route.mock(return_value=Response(400, text="The password for the document 'documento.docx' is incorrect. Check the 'password' form field."))
    err = _err(lambda: run("word-a-pdf", make_ctx("word-a-pdf", [path], secrets={"contrasena": "mala"})))
    assert err.code == ErrorCode.WRONG_PASSWORD

    route.mock(return_value=Response(400, text="LibreOffice could not read the document 'documento.docx'. Ensure the file is not corrupted and that its extension matches its actual format."))
    err = _err(lambda: run("word-a-pdf", make_ctx("word-a-pdf", [path])))
    assert err.code == ErrorCode.CORRUPT_FILE

    # Contraseña escrita para un documento que no la tiene: se convierte otra vez sin ella.
    route.mock(side_effect=[
        Response(400, text="The document 'documento.docx' is not password-protected. Remove the 'password' form field."),
        Response(200, content=pdf_bytes),
    ])
    out = run("word-a-pdf", make_ctx("word-a-pdf", [path], secrets={"contrasena": "sobra"}))
    assert Path(out[0]["path"]).read_bytes()[:5] == b"%PDF-"
    assert b'name="password"' not in route.calls.last.request.content


def test_zip_bomb_text_explains_office_files_are_zips():
    assert "DOCX" in message("LIMIT_EXCEEDED", "es", "zip_too_big")


def test_pdf_fixture_cut_keeps_header(fixtures_dir, tmp_path):
    """Los casos de arriba usan archivos que la subida deja pasar: la cabecera sigue siendo buena."""
    cut = tmp_path / "c.pdf"
    cut.write_bytes(_cut((fixtures_dir / "texto.pdf").read_bytes()))
    assert detect(cut, ".pdf").ext == "pdf"


def _dynamic_xfa(path):
    """Como los formularios de Adobe LiveCycle: una sola página («Please wait…») y el formulario entero en el XFA."""
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(595, 842))
    pdf.Root.NeedsRendering = True
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array(), XFA=pdf.make_stream(b"<template/>"))
    pdf.save(path)
    return path


def test_dynamic_xfa_is_refused_by_name(tmp_path):
    """Se convertía la página «Please wait…» y salía un Word con esa frase (D-410)."""
    form = _dynamic_xfa(tmp_path / "visado.pdf")
    err = _err(lambda: check_input(form, "visado.pdf", "pdf"))
    assert (err.code, err.detail) == ("UNSUPPORTED_FORMAT", "xfa_dynamic:visado.pdf")
    check_input(form, "visado.pdf", "pdf", keeps_xfa=True)  # protegerlo o quitarle los metadatos no mira las páginas
    with pikepdf.open(form, allow_overwriting_input=True) as pdf:  # el mismo aviso, con campos normales en la hoja
        pdf.pages[0].Annots = pikepdf.Array([pikepdf.Dictionary(Subtype=pikepdf.Name.Widget) for _ in range(3)])
        pdf.save(form)
    check_input(form, "visado.pdf", "pdf")




def test_every_tool_that_keeps_xfa_exists():
    from tools.entradas import KEEPS_XFA

    registry = json.loads((Path(__file__).parents[1] / "packages/registry/registry.json").read_text())
    assert KEEPS_XFA <= {t["slug_es"] for t in registry["tools"]}


def test_stale_adobe_permission_is_dropped(tmp_path):
    """Muchos impresos oficiales llevan un permiso firmado por Adobe que caduca al cambiarlos: Reader avisaba y bloqueaba los
    campos. La firma de una persona no se toca (D-410)."""
    from tools.pdf.common import is_signed, open_pdf

    def make(name, flags, **perms):
        pdf = pikepdf.new()
        pdf.add_blank_page()
        sig = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Sig, ByteRange=pikepdf.Array([0, 1, 2, 3])))
        pdf.Root.Perms = pikepdf.Dictionary({f"/{k}": sig for k in perms})
        pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array(), SigFlags=flags)
        pdf.save(tmp_path / name)
        with open_pdf(tmp_path / name, None) as again:
            again.save(tmp_path / f"out-{name}")
        return pikepdf.open(tmp_path / f"out-{name}"), tmp_path / f"out-{name}"

    pdf, path = make("impreso.pdf", 2, UR3=1)
    assert "/Perms" not in pdf.Root and "/SigFlags" not in pdf.Root.AcroForm and not is_signed(path)
    pdf, path = make("certificado.pdf", 3, UR3=1, DocMDP=1)
    assert list(pdf.Root.Perms.keys()) == ["/DocMDP"] and pdf.Root.AcroForm.SigFlags == 3 and is_signed(path)
