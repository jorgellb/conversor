"""Pages, Keynote y Numbers a PDF (D-406): el PDF que llevan dentro, los guardados como paquete y por qué no se abre uno."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.errors import ErrorCode, ToolError
from core.filetype import detect, matches
from contexto import make_ctx, run  # noqa: F401  (fixture)

pikepdf = pytest.importorskip("pikepdf")


def _pdf(pages: int) -> bytes:
    out = io.BytesIO()
    with pikepdf.new() as pdf:
        for n in range(pages):
            pdf.add_blank_page(page_size=(300 + n, 400))
            pdf.pages[-1].Contents = pdf.make_stream(b"0 0 50 50 re f")
        pdf.save(out)
    return out.getvalue()


def _document(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return path


def _widths(path: str) -> list[int]:
    with pikepdf.open(path) as pdf:
        return [int(page.mediabox[2]) for page in pdf.pages]


@pytest.fixture
def gotenberg(monkeypatch):
    from tools.office import gotenberg as module

    engine = SimpleNamespace(asked=[], fails=False)

    def convert(url, path, name, fields):
        engine.asked.append(name)
        if engine.fails:
            raise ToolError(ErrorCode.ENGINE_FAILED, "500")
        return _pdf(1)

    monkeypatch.setattr(module, "libreoffice", convert)
    return engine


@pytest.mark.parametrize("folder", ["", "Carta.pages/"])
def test_the_pdf_made_by_the_app_is_used(tmp_path, make_ctx, gotenberg, folder):
    source = _document(tmp_path / "Carta.pages", {f"{folder}index.xml": b"<x/>", f"{folder}QuickLook/Preview.pdf": _pdf(3)})
    out = run("pages-a-pdf", make_ctx("pages-a-pdf", [source]))
    assert _widths(out[0]["path"]) == [300, 301, 302] and "aplicación de Apple" in out[0]["note"] and gotenberg.asked == []
    out = run("pages-a-pdf", make_ctx("pages-a-pdf", [source], {"paginas": "2-"}))
    assert _widths(out[0]["path"]) == [301, 302]


def test_libreoffice_does_what_the_embedded_pdf_cannot(tmp_path, make_ctx, gotenberg):
    source = _document(tmp_path / "gastos.numbers", {"index.xml": b"<x/>", "QuickLook/Preview.pdf": _pdf(2)})
    for options in ({"formato": "pdfa"}, {"hoja_una_pagina": True}):
        assert "solo en parte" in run("numbers-a-pdf", make_ctx("numbers-a-pdf", [source], options))[0]["note"]
    broken = _document(tmp_path / "rota.numbers", {"index.xml": b"<x/>", "QuickLook/Preview.pdf": b"%PDF-1.4 nada"})
    assert "solo en parte" in run("numbers-a-pdf", make_ctx("numbers-a-pdf", [broken]))[0]["note"]
    assert gotenberg.asked == ["documento.numbers"] * 3


@pytest.mark.parametrize(("files", "detail"), [
    ({"Index/Document.iwa": b"x", ".iwpv2": b"x"}, "iwork_locked"),
    ({"Index/Document.iwa": b"x"}, "iwork_unreadable"),
])
def test_a_document_that_cannot_be_read_says_what_to_do(tmp_path, make_ctx, gotenberg, files, detail):
    gotenberg.fails = True
    with pytest.raises(ToolError) as error:
        run("keynote-a-pdf", make_ctx("keynote-a-pdf", [_document(tmp_path / "charla.key", files)]))
    assert (error.value.code, error.value.detail) == (ErrorCode.UNSUPPORTED_FORMAT, detail)


def test_the_password_of_an_old_document_is_noticed(tmp_path):
    from tools.office.iwork import locked

    source = _document(tmp_path / "vieja.pages", {"index.xml": b"cifrado"})
    raw = bytearray(source.read_bytes())
    raw[raw.index(b"PK\x01\x02") + 10] = 92  # el método de compresión que pone Pages '09 al cifrar
    assert not locked(source)
    source.write_bytes(raw)
    assert locked(source)


def test_a_document_saved_as_a_package_is_accepted(tmp_path):
    source = _document(tmp_path / "charla.key", {"Presentation.key/Index.zip": b"PK", "Presentation.key/Metadata/Properties.plist": b"x"})
    found = detect(source, "key")
    assert matches(found, "key", ("key",)) and not matches(found, "docx", ("docx",)) and not matches(found, "key", ("pptx",))
    assert not matches(detect(_document(tmp_path / "a.docx", {"a.txt": b"x"}), "docx"), "docx", ("docx",))
