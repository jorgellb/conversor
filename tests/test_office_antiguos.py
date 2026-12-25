"""doc-a-docx, xls-a-xlsx y ppt-a-pptx (D-474): el documento entero, sin las macros, que no caben en el formato nuevo, y con
su motivo cuando no se puede abrir."""
from __future__ import annotations

import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from contexto import make_ctx, run  # noqa: F401  (fixture)

import cfb
from core.errors import ErrorCode, ToolError, message
from tools.office.antiguos import look, without_macros

LO = Path("/usr/lib/libreoffice/program")
needs_lo = pytest.mark.skipif(not (shutil.which("soffice") and all(any(LO.glob(f"lib{m}lo.so")) for m in ("sw", "sc", "sd"))),
                              reason="LibreOffice con Writer, Calc e Impress no instalado")


def _old(src: Path, ext: str) -> Path:
    """El mismo documento guardado en el formato de Office 97-2003."""
    out = src.parent / "viejo"
    subprocess.run(["soffice", f"-env:UserInstallation=file://{src.parent / 'perfil'}", "--headless", "--convert-to", ext, "--outdir",
                    str(out), str(src)], check=True, capture_output=True, timeout=180)
    return out / f"{src.stem}.{ext}"


@needs_lo
def test_an_old_word_document_keeps_its_content(make_ctx, tmp_path):
    import docx

    d = docx.Document()
    d.add_heading("Contrato de arrendamiento", 1)
    p = d.add_paragraph("La renta es de ")
    p.add_run("750 €").bold = True
    table = d.add_table(1, 2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Fianza", "1.500 €"
    d.sections[0].header.paragraphs[0].text = "Cabecera ñ"
    d.save(tmp_path / "Contrato año 2003.docx")
    for ext in ("doc", "rtf"):
        out = run("doc-a-docx", make_ctx("doc-a-docx", [_old(tmp_path / "Contrato año 2003.docx", ext)]))
        assert [(o["name"], o["note"]) for o in out] == [("Contrato año 2003.docx", None)]
        new = docx.Document(out[0]["path"])
        assert new.paragraphs[0].text == "Contrato de arrendamiento" and new.paragraphs[0].style.name.startswith("Heading")
        assert [(r.text, bool(r.bold)) for r in new.paragraphs[1].runs if r.text] == [("La renta es de ", False), ("750 €", True)]
        assert [c.text for c in new.tables[0].rows[0].cells] == ["Fianza", "1.500 €"]
        assert new.sections[0].header.paragraphs[0].text == "Cabecera ñ"


@needs_lo
def test_an_old_workbook_keeps_formulas_dates_and_formats(make_ctx, tmp_path):
    import datetime

    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Enero"
    ws.append(["Fecha", "Importe"])
    ws.append([datetime.date(2003, 5, 9), 1234.5])
    ws.append([datetime.date(2003, 5, 10), 65.5])
    ws["B4"] = "=SUM(B2:B3)"
    ws["B2"].number_format = "#,##0.00 €"
    wb.create_sheet("Oculta").sheet_state = "hidden"
    wb.save(tmp_path / "cuentas.xlsx")
    out = run("xls-a-xlsx", make_ctx("xls-a-xlsx", [_old(tmp_path / "cuentas.xlsx", "xls")]))
    new, values = openpyxl.load_workbook(out[0]["path"]), openpyxl.load_workbook(out[0]["path"], data_only=True)
    assert [(s.title, s.sheet_state) for s in new] == [("Enero", "visible"), ("Oculta", "hidden")]
    assert new["Enero"]["B4"].value == "=SUM(B2:B3)" and values["Enero"]["B4"].value == 1300
    assert new["Enero"]["A2"].value == datetime.datetime(2003, 5, 9) and "€" in new["Enero"]["B2"].number_format


@needs_lo
def test_an_old_presentation_and_several_at_once(make_ctx, tmp_path):
    import pptx

    deck = pptx.Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[1])
    slide.shapes.title.text, slide.placeholders[1].text = "Resultados", "Ventas\nGastos"
    slide.notes_slide.notes_text_frame.text = "Recordar el margen"
    deck.save(tmp_path / "junta.pptx")
    old = _old(tmp_path / "junta.pptx", "ppt")
    show = shutil.copyfile(old, tmp_path / "pase.pps")
    out = run("ppt-a-pptx", make_ctx("ppt-a-pptx", [old, show]))
    assert [o["name"] for o in out] == ["junta.pptx", "pase.pptx", "ppt-a-pptx.zip"]
    for o in out[:2]:
        [new] = pptx.Presentation(o["path"]).slides
        assert new.shapes.title.text == "Resultados" and "Ventas\nGastos" in [s.text_frame.text for s in new.shapes if s.has_text_frame]
        assert new.notes_slide.notes_text_frame.text == "Recordar el margen"


# --- Contraseñas y macros -----------------------------------------------------------------------------------------------


def _record(kind: int, data: bytes) -> bytes:
    return kind.to_bytes(2, "little") + len(data).to_bytes(2, "little") + data


BOF = _record(0x0809, b"\0\x06\x05\0" + b"\0" * 12)
PPT_VBA = b"\x02\0\0\x04\x0c\0\0\0" + b"\x07\0\0\0"


@pytest.mark.parametrize(("tree", "expected"), [
    ({"WordDocument": b"\xec\xa5\xc1\0" + b"\0" * 6 + b"\0\x01" + b"\0" * 500}, (True, False)),
    ({"WordDocument": b"\xec\xa5\xc1\0" + b"\0" * 6 + b"\0\x12" + b"\0" * 500}, (False, False)),
    ({"WordDocument": b"\0" * 512, "Macros": {"VBA": {"dir": b"x"}}}, (False, True)),
    ({"Workbook": BOF + _record(0x002F, b"\x01" * 54) + b"\0" * 500}, (True, False)),
    # El número del registro de la contraseña dentro de otro registro no cuenta.
    ({"Workbook": BOF + _record(0x00E1, b"\x2f\0\x02\0" * 9) + b"\0" * 500, "_VBA_PROJECT_CUR": {"VBA": {"dir": b"x"}}}, (False, True)),
    ({"PowerPoint Document": b"\0" * 64, "Current User": b"\0" * 12 + b"\xdf\xc4\xd1\xf3" + b"\0" * 20}, (True, False)),
    ({"PowerPoint Document": b"\0" * 64 + PPT_VBA + b"\x01\0\0\0\x02\0\0\0", "Current User": b"\0" * 12 + b"\x5f\xc0\x91\xe3"}, (False, True)),
    ({"PowerPoint Document": b"\0" * 64 + PPT_VBA + b"\0\0\0\0\x02\0\0\0"}, (False, False)),
    ({"EncryptedPackage": b"\0" * 64, "EncryptionInfo": b"\0" * 64}, (True, False)),
])
def test_password_and_macros_are_seen_in_the_old_formats(tmp_path, tree, expected):
    path = tmp_path / "x.doc"
    path.write_bytes(cfb.build(tree))
    assert look(path) == expected


def test_a_file_that_is_not_ole_has_neither(tmp_path):
    for data in (b"", b"{\\rtf1 hola}", cfb.build({"WordDocument": b"\0" * 512})[:700]):
        (tmp_path / "x.doc").write_bytes(data)
        assert look(tmp_path / "x.doc") == (False, False)


def test_password_is_the_reason_when_it_does_not_open(make_ctx, tmp_path, monkeypatch):
    def fails(*_):
        raise ToolError(ErrorCode.CORRUPT_FILE, "LibreOffice no ha podido abrir el documento")

    monkeypatch.setattr("tools.office.antiguos.libreoffice", fails)
    locked, broken = tmp_path / "nómina.xls", tmp_path / "rota.xls"
    locked.write_bytes(cfb.build({"Workbook": BOF + _record(0x002F, b"\x01" * 54)}))
    broken.write_bytes(cfb.build({"Workbook": BOF + b"\0" * 400}))
    with pytest.raises(ToolError) as err:
        run("xls-a-xlsx", make_ctx("xls-a-xlsx", [locked]))
    assert (err.value.code, err.value.detail) == (ErrorCode.PASSWORD_REQUIRED, "office_password_save")
    assert "guárdalo sin contraseña" in message(err.value.code, "es", err.value.detail)
    with pytest.raises(ToolError) as err:
        run("xls-a-xlsx", make_ctx("xls-a-xlsx", [broken]))
    assert err.value.code == ErrorCode.CORRUPT_FILE


VBA = "http://schemas.microsoft.com/office/2006/relationships/vbaProject"


def test_macros_are_taken_out_and_said(make_ctx, tmp_path, monkeypatch):
    """LibreOffice copia el proyecto de VBA al DOCX sin cambiarle el tipo."""
    import docx

    docx.Document().save(tmp_path / "limpio.docx")

    def with_macros(ctx, src, target):
        dst = ctx.work / "convertido.docx"
        with zipfile.ZipFile(tmp_path / "limpio.docx") as zf, zipfile.ZipFile(dst, "w") as out:
            for name in zf.namelist():
                data = zf.read(name).decode("utf-8", "surrogateescape")
                if name == "[Content_Types].xml":
                    data = data.replace("</Types>", '<Override PartName="/word/vbaProject.bin" ContentType="application/vnd.ms-office.vbaProject"/></Types>')
                elif name == "word/_rels/document.xml.rels":
                    data = data.replace("</Relationships>", f'<Relationship Id="rId99" Type="{VBA}" Target="vbaProject.bin"/></Relationships>')
                out.writestr(name, data.encode("utf-8", "surrogateescape"))
            out.writestr("word/vbaProject.bin", b"vba")
        return dst

    monkeypatch.setattr("tools.office.antiguos.libreoffice", with_macros)
    old = tmp_path / "acta.doc"
    old.write_bytes(cfb.build({"WordDocument": b"\0" * 512, "Macros": {"VBA": {"dir": b"x"}}}))
    [out] = run("doc-a-docx", make_ctx("doc-a-docx", [old]))
    assert out["note"] == "Tenía macros. Un archivo .docx no puede llevarlas, así que se han quitado: guarda también el original."
    with zipfile.ZipFile(out["path"]) as new, zipfile.ZipFile(tmp_path / "limpio.docx") as clean:
        assert new.namelist() == clean.namelist()
        assert all(new.read(n) == clean.read(n) for n in clean.namelist())
    docx.Document(out["path"])


def test_a_document_without_macros_is_not_rewritten(tmp_path):
    import docx

    docx.Document().save(tmp_path / "limpio.docx")
    before = (tmp_path / "limpio.docx").stat()
    without_macros(tmp_path / "limpio.docx")
    assert (tmp_path / "limpio.docx").stat() == before
