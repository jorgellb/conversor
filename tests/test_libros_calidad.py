"""Libros que se leen bien: cubierta delante, índice que cuadra, notas de un FB2 y portada sin deformar."""
from __future__ import annotations

import base64
import dataclasses
import io
import re
import shutil
import zipfile
from pathlib import Path

import pikepdf
import pypdfium2 as pdfium
import pytest
from contexto import make_ctx, run  # noqa: F401
from PIL import Image

calibre = pytest.mark.skipif(not shutil.which("ebook-convert"), reason="Calibre no instalado")


def _jpeg(size: tuple[int, int]) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (160, 0, 0)).save(out, "JPEG")
    return out.getvalue()


def _epub(path: Path, lang: str = "es") -> Path:
    page = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>{0}</title></head>'
            "<body><h1>{0}</h1><p>{1}</p></body></html>")
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                    '<rootfiles><rootfile full-path="c.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        items = "".join(f'<item id="c{i}" href="c{i}.xhtml" media-type="application/xhtml+xml"/>' for i in (1, 2))
        zf.writestr("c.opf", '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="id"><metadata '
                    'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>El faro</dc:title><dc:creator>Ana Ruiz</dc:creator>'
                    f'<dc:identifier id="id">f-1</dc:identifier><dc:language>{lang}</dc:language><meta name="cover" content="cub"/></metadata>'
                    f'<manifest><item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/><item id="cub" href="cub.jpg" '
                    f'media-type="image/jpeg"/>{items}</manifest><spine toc="ncx"><itemref idref="c1"/><itemref idref="c2"/></spine></package>')
        zf.writestr("toc.ncx", '<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><head/><docTitle><text>El faro'
                    "</text></docTitle><navMap>" + "".join(f'<navPoint id="n{i}" playOrder="{i}"><navLabel><text>Capítulo {i}</text></navLabel>'
                                                           f'<content src="c{i}.xhtml"/></navPoint>' for i in (1, 2)) + "</navMap></ncx>")
        for i in (1, 2):
            zf.writestr(f"c{i}.xhtml", page.format(f"Capítulo {i}", "La marea subía despacio. " * 150))
        zf.writestr("cub.jpg", _jpeg((600, 600)))
    return path


def _fb2(path: Path) -> Path:
    cover = base64.b64encode(_jpeg((400, 400))).decode()
    chapter = '<section><title><p>Capítulo {0}</p></title><p>Texto del capítulo<a l:href="#n{0}" type="note">[{0}]</a>.</p></section>'
    note = '<section id="n{0}"><title><p>{0}</p></title><p>Explicación {0}.</p></section>'
    path.write_text('<?xml version="1.0" encoding="utf-8"?><FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" '
                    'xmlns:l="http://www.w3.org/1999/xlink"><description><title-info><genre>prose</genre><author><first-name>Ana</first-name>'
                    "<last-name>Ruiz</last-name></author><book-title>El faro</book-title><annotation><p>Un farero y el mar.</p></annotation>"
                    '<coverpage><image l:href="#cub.jpg"/></coverpage><lang>es</lang></title-info></description><body>'
                    + "".join(chapter.format(i) for i in (1, 2, 3)) + '</body><body name="notes">' + "".join(note.format(i) for i in (1, 2, 3))
                    + f'</body><binary id="cub.jpg" content-type="image/jpeg">{cover}</binary></FictionBook>', encoding="utf-8")
    return path


def _pages(path: str) -> list[str]:
    doc = pdfium.PdfDocument(path)
    try:
        return [page.get_textpage().get_text_range() for page in doc]
    finally:
        doc.close()


def _labels(path: str) -> list[str]:
    with pikepdf.open(path) as pdf:
        return [str(page.label) for page in pdf.pages]


@calibre
def test_cover_goes_before_the_index_and_page_numbers_match(make_ctx, tmp_path):
    out = run("epub-a-pdf", make_ctx("epub-a-pdf", [_epub(tmp_path / "faro.epub")]))[0]["path"]
    text, labels = _pages(out), _labels(out)
    assert not text[0].strip() and "Índice" in text[1] and labels[:3] == ["i", "ii", "1"]
    second = next(i for i in range(2, len(text)) if "Capítulo 2" in text[i])
    # Lo que dice el índice, lo que dice el visor y lo que lleva escrito la página son el mismo número.
    assert re.findall(r"\b\d+\b", text[1])[-1] == labels[second] and int(labels[second]) > 1
    assert all(re.search(rf"(?m)^{label}\s*$", page) for label, page in zip(labels[2:], text[2:], strict=True))


@calibre
def test_square_cover_is_not_stretched(make_ctx, tmp_path):
    out = run("epub-a-pdf", make_ctx("epub-a-pdf", [_epub(tmp_path / "faro.epub")]))[0]["path"]
    doc = pdfium.PdfDocument(out)
    try:
        pages = [doc[i].render(scale=0.5).to_pil().convert("RGB") for i in range(2)]
    finally:
        doc.close()
    cover = next(p for p in pages if p.getpixel((p.width // 2, p.height // 2))[0] < 200)
    assert cover.getpixel((cover.width // 2, 10)) == (255, 255, 255)


@calibre
def test_page_numbers_are_not_written_without_margin(make_ctx, tmp_path):
    out = run("epub-a-pdf", make_ctx("epub-a-pdf", [_epub(tmp_path / "faro.epub")], {"margenes_mm": 0}))[0]["path"]
    with pikepdf.open(out) as pdf:
        assert not any("/NumeroPagina" in p.obj.Resources.get("/Font", {}) for p in pdf.pages)


@calibre
def test_fb2_notes_share_a_page_and_stay_out_of_the_index(make_ctx, tmp_path):
    out = run("fb2-a-pdf", make_ctx("fb2-a-pdf", [_fb2(tmp_path / "faro.fb2")]))[0]["path"]
    text = _pages(out)
    whole = "\n".join(text)
    assert "Annotation" not in whole and "notes" not in whole and "Sinopsis" in whole and "Un farero y el mar." in whole
    notes = [page for page in text if "Explicación" in page]
    assert len(notes) == 1 and all(re.search(rf"{i}\s+Explicación {i}\.", notes[0]) for i in (1, 2, 3))
    with pikepdf.open(out) as pdf, pdf.open_outline() as outline:
        assert [item.title for item in outline.root] == ["Sinopsis", "Capítulo 1", "Capítulo 2", "Capítulo 3", "Notas"]


@calibre
def test_fb2_words_follow_the_page_language(make_ctx, tmp_path):
    ctx = dataclasses.replace(make_ctx("fb2-a-pdf", [_fb2(tmp_path / "faro.fb2")]), locale="en")
    whole = "\n".join(_pages(run("fb2-a-pdf", ctx)[0]["path"]))
    assert "Synopsis" in whole and "Notes" in whole and "Notas" not in whole


@calibre
@pytest.mark.parametrize("target", ["mobi", "azw3"])
def test_kindle_index_is_in_the_language_of_the_book_and_author_sorts_by_name(make_ctx, tmp_path, target):
    book = run(f"epub-a-{target}", make_ctx(f"epub-a-{target}", [_epub(tmp_path / "faro.epub")]))[0]["path"]
    copy = tmp_path / f"vuelta.{target}"
    shutil.copyfile(book, copy)
    back = run(f"{target}-a-epub", make_ctx(f"{target}-a-epub", [copy], {"epub3": False}))[0]["path"]
    with zipfile.ZipFile(back) as zf:
        assert zf.testzip() is None and zf.infolist()[0].filename == "mimetype" and zf.infolist()[0].compress_type == zipfile.ZIP_STORED
        opf = next(zf.read(n).decode() for n in zf.namelist() if n.endswith(".opf"))
        text = "".join(zf.read(n).decode() for n in zf.namelist() if n.endswith((".html", ".xhtml")))
    assert "Table of Contents" not in text and "Índice" in text
    assert "Ana Ruiz" in opf and "Unknown" not in opf
    assert 'preserveAspectRatio="none"' not in text
