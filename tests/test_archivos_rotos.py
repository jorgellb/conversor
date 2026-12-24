"""Archivos rotos y resultados vacíos (D-282): la persona ve «archivo dañado», no un error interno ni un acierto sin nada."""
from __future__ import annotations

import io
import struct
import zipfile
import zlib

import pikepdf
import pytest
from PIL import Image
from contexto import make_ctx, run  # noqa: F401  (fixture)

from core.errors import ErrorCode, ToolError
from core.filetype import detect
from tools.base import is_damaged_input, open_image
from tools.pdf.abrir import pdfium_doc


def _raised(fn) -> BaseException:
    try:
        fn()
    except Exception as exc:  # noqa: BLE001
        return exc
    raise AssertionError("no ha fallado")


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.effect_noise((300, 200), 80).convert("RGB").save(buf, "JPEG")
    return buf.getvalue()


def test_reader_errors_are_damaged_input_and_system_ones_are_not(tmp_path):
    cut = tmp_path / "cortada.jpg"
    cut.write_bytes(_jpeg()[:2000])
    for fn in (
        lambda: Image.open(cut).load(),
        lambda: zipfile.ZipFile(io.BytesIO(b"PK\x03\x04 roto")),
        lambda: zlib.decompress(b"nada"),
        lambda: struct.unpack(">I", b"1"),
        lambda: pikepdf.open(io.BytesIO(b"no es un PDF")),
    ):
        assert is_damaged_input(_raised(fn)), fn
    for fn in (
        lambda: open(tmp_path / "no-existe"),
        lambda: int("x"),
        lambda: {}["clave"],
        lambda: len(None),
        lambda: Image.new("RGB", (-1, 5)),
    ):
        assert not is_damaged_input(_raised(fn)), fn
    assert not is_damaged_input(OSError(28, "No space left on device"))


def test_open_image_reports_data_cut_in_the_middle(tmp_path):
    cut = tmp_path / "cortada.jpg"
    cut.write_bytes(_jpeg()[:2000])
    with pytest.raises(ToolError) as err, open_image(cut, 10**8) as img:
        img.load()
    assert err.value.code == ErrorCode.CORRUPT_FILE
    with pytest.raises(OSError, match="sin sitio"), open_image(cut, 10**8):
        raise OSError(28, "sin sitio")


def test_zip_with_a_future_version_or_a_bomb_as_mimetype_does_not_break_detection(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.txt", "hola")
    raw = bytearray(buf.getvalue())
    raw[raw.rindex(b"PK\x01\x02") + 6] = 230  # versión necesaria para extraer: 23.0
    path = tmp_path / "raro.zip"
    path.write_bytes(bytes(raw))
    assert detect(path, ".zip").ext == "zip"
    bomb = tmp_path / "bomba.odt"
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", b"application/vnd.oasis.opendocument.text" + b" " * 30_000_000)
    reads: list[int | None] = []
    original = zipfile.ZipExtFile.read

    def spy(self, n=-1):
        reads.append(n)
        return original(self, n)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(zipfile.ZipExtFile, "read", spy)
        assert detect(bomb, ".odt").ext == "odt"
    assert reads and all(n is not None and 0 < n <= 100 for n in reads)


def _broken_pdf(fixtures_dir, tmp_path):
    raw = (fixtures_dir / "fotos.pdf").read_bytes()
    path = tmp_path / "cortado.pdf"
    path.write_bytes(raw[: raw.rindex(b"startxref")])
    return path


def test_pdf_that_only_qpdf_can_repair_still_opens(make_ctx, fixtures_dir, tmp_path, monkeypatch):
    import pypdfium2 as pdfium

    path = _broken_pdf(fixtures_dir, tmp_path)
    real = pdfium.PdfDocument

    def picky(src, *args, **kwargs):  # PDFium se niega a abrir el archivo, pero no la copia reparada
        if isinstance(src, str):
            raise pdfium.PdfiumError("Failed to load document (PDFium: Data format error).")
        return real(src, *args, **kwargs)

    monkeypatch.setattr(pdfium, "PdfDocument", picky)
    doc = pdfium_doc(path)
    assert len(doc) >= 1
    doc.close()
    assert run("rasterizar-pdf", make_ctx("rasterizar-pdf", [path]))
    junk = tmp_path / "basura.pdf"
    junk.write_bytes(b"%PDF-1.7\nnada")
    with pytest.raises(ToolError) as err:
        pdfium_doc(junk)
    assert err.value.code == ErrorCode.CORRUPT_FILE


def test_pdfium_doc_asks_for_the_password(tmp_path, fixtures_dir):
    path = tmp_path / "cifrado.pdf"
    with pikepdf.open(fixtures_dir / "texto.pdf") as pdf:
        pdf.save(path, encryption=pikepdf.Encryption(user="clave", owner="otra"))
    for password, code in ((None, ErrorCode.PASSWORD_REQUIRED), ("mal", ErrorCode.WRONG_PASSWORD)):
        with pytest.raises(ToolError) as err:
            pdfium_doc(path, password)
        assert err.value.code == code
    doc = pdfium_doc(path, "clave")
    assert len(doc) == 3
    doc.close()


def test_spreadsheet_without_sheets_and_contacts_without_contacts(make_ctx, tmp_path):
    import openpyxl

    good = tmp_path / "bueno.xlsx"
    openpyxl.Workbook().save(good)
    bad = tmp_path / "sin-hojas.xlsx"
    with zipfile.ZipFile(good) as src, zipfile.ZipFile(bad, "w") as dst:
        for info in src.infolist():
            data = src.read(info)
            if info.filename == "xl/workbook.xml":
                data = b'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheets/></workbook>'
            dst.writestr(info, data)
    for tool in ("xlsx-a-csv", "excel-a-json"):
        with pytest.raises(ToolError) as err:
            run(tool, make_ctx(tool, [bad]))
        assert err.value.code == ErrorCode.CORRUPT_FILE
    empty = tmp_path / "nadie.csv"
    empty.write_text("Columna rara,Otra\n", encoding="utf-8")
    with pytest.raises(ToolError) as err:
        run("csv-a-vcf", make_ctx("csv-a-vcf", [empty]))
    assert (err.value.code, err.value.detail) == (ErrorCode.CORRUPT_FILE, "agenda_empty")


def test_dxf_with_broken_tags_is_a_damaged_file(tmp_path, monkeypatch):
    """ezdxf lanza IndexError y similares con etiquetas rotas, no solo sus propios errores (D-285)."""
    recover = pytest.importorskip("ezdxf.recover")
    from tools.media import dxf

    def broken(_path):
        raise IndexError("list index out of range")

    monkeypatch.setattr(recover, "readfile", broken)
    (tmp_path / "plano.dxf").write_text("0\nSECTION\n")
    with pytest.raises(ToolError) as err:
        dxf.read(tmp_path / "plano.dxf")
    assert err.value.code == ErrorCode.CORRUPT_FILE
