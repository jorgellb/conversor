"""D-417: djvu-a-pdf conserva las capas, el texto, los marcadores y los enlaces, y salva lo que se pueda de un archivo a medias."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pikepdf
import pytest
from PIL import Image, ImageDraw

from contexto import make_ctx, run  # noqa: F401 - fixture compartida
from core.errors import ToolError
from tools.media import djvu

pytestmark = pytest.mark.skipif(not all(map(shutil.which, ("ddjvu", "djvused", "cjb2", "c44", "djvumake", "cpaldjvu", "djvm", "djvmcvt"))),
                                reason="DjVuLibre no instalado")

W, H = 1200, 1600  # a 200 ppp: 432 x 576 puntos


def _do(*args) -> None:
    subprocess.run([str(a) for a in args], check=True, capture_output=True)


def _ink(path: Path, boxes) -> Path:
    im = Image.new("1", (W, H), 1)
    d = ImageDraw.Draw(im)
    for box in boxes:
        d.rectangle(box, fill=0)
    im.save(path)
    return path


def _book(tmp_path: Path, script: str = "", extra: int = 0) -> Path:
    """Página 1, trazos negros; 2, trazos rojos sobre un fondo en color; 3, un dibujo de colores lisos."""
    _do("cjb2", "-dpi", "200", _ink(tmp_path / "1.pbm", [(100, 100, 700, 160)]), tmp_path / "p1.djvu")
    _do("cjb2", "-dpi", "200", _ink(tmp_path / "2.pbm", [(100, 800, 1100, 860)]), tmp_path / "m2.djvu")
    back = Image.linear_gradient("L").resize((W // 4, H // 4))
    Image.merge("RGB", (back, back.point(lambda v: 255 - v), Image.new("L", back.size, 200))).save(tmp_path / "f.ppm")
    _do("c44", "-dpi", "50", tmp_path / "f.ppm", tmp_path / "f2.djvu")
    _do("djvuextract", tmp_path / "m2.djvu", f"Sjbz={tmp_path / 'm2.jb2'}")
    _do("djvuextract", tmp_path / "f2.djvu", f"BG44={tmp_path / 'f2.iw4'}")
    _do("djvumake", tmp_path / "p2.djvu", f"INFO={W},{H},200", f"Sjbz={tmp_path / 'm2.jb2'}", "FGbz=#C00000", f"BG44={tmp_path / 'f2.iw4'}")
    flat = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(flat)
    d.rectangle((200, 200, 1000, 900), fill=(0, 0, 255))
    d.rectangle((400, 400, 800, 700), fill=(255, 255, 0))
    d.rectangle((201, 1200, 206, 1500), fill=(0, 128, 0))
    flat.save(tmp_path / "3.ppm")
    _do("cpaldjvu", "-dpi", "200", tmp_path / "3.ppm", tmp_path / "p3.djvu")
    more = []
    for k in range(extra):
        _do("cjb2", "-dpi", "200", _ink(tmp_path / "e.pbm", [(100, 100 + 40 * k, 700, 120 + 40 * k)]), tmp_path / f"p{k + 4}.djvu")
        more.append(tmp_path / f"p{k + 4}.djvu")
    book = tmp_path / "libro.djvu"
    _do("djvm", "-c", book, tmp_path / "p1.djvu", tmp_path / "p2.djvu", tmp_path / "p3.djvu", *more)
    if script:
        (tmp_path / "guion.dsed").write_text(script, encoding="utf-8")
        _do("djvused", book, "-f", tmp_path / "guion.dsed", "-s")
    return book


TEXT = """select 1
set-txt
(page 0 0 1200 1600
 (line 100 1440 700 1500
  (word 100 1440 280 1500 "Un") (word 300 1440 330 1500 "a") (word 350 1440 360 1500 "Ж") (word 380 1440 700 1500 "l\\303\\255nea")))
.
set-page-title "iv"
set-ant
(maparea "#p3.djvu" "" (rect 100 1440 180 60))
(maparea "#+1" "" (rect 300 1440 30 60))
(maparea "https://ejemplo.com/a b" "" (rect 1 1 2 2))
(maparea (url "https://ejemplo.com/?q=1" "_blank") "" (poly 400 100 500 100 500 200))
(maparea "javascript:alert(1)" "" (rect 0 0 90 90))
(maparea "file:///etc/passwd" "" (rect 0 0 90 90))
(maparea "#no-existe" "" (rect 0 0 90 90))
.
select
set-meta
Title "Libro de prueba"
author "Ana Pérez"
.
set-outline
(bookmarks ("Principio" "#p1.djvu" ("Dibujo" "#3")) ("Sin destino" ""))
.
"""


def _render(path: Path, page: int, scale: float = 1.0) -> Image.Image:
    pdfium = pytest.importorskip("pypdfium2")
    pdf = pdfium.PdfDocument(path)
    return pdf[page].render(scale=scale).to_pil().convert("RGB")


def _text(path: Path, page: int = 0) -> str:
    pdfium = pytest.importorskip("pypdfium2")
    return " ".join(pdfium.PdfDocument(path)[page].get_textpage().get_text_range().split())


def _near(a, b, slack: int = 14) -> bool:
    return all(abs(x - y) <= slack for x, y in zip(a, b))


@pytest.fixture()
def convert(make_ctx):  # noqa: F811
    def go(path: Path, options: dict | None = None):
        out = run("djvu-a-pdf", make_ctx("djvu-a-pdf", [path], options))
        return Path(out[0]["path"]), out[0].get("note")

    return go


def test_text_bookmarks_links_and_data_survive(tmp_path, convert):
    path, note = convert(_book(tmp_path, TEXT))
    assert note is None
    assert _text(path) == "Un a Ж línea"
    with pikepdf.open(path) as pdf:
        assert [tuple(round(float(v)) for v in p.mediabox) for p in pdf.pages] == [(0, 0, 432, 576)] * 3
        assert str(pdf.docinfo["/Title"]) == "Libro de prueba" and str(pdf.docinfo["/Author"]) == "Ana Pérez"
        with pdf.open_outline() as outline:
            first, second = outline.root
            assert (first.title, first.children[0].title, second.title) == ("Principio", "Dibujo", "Sin destino")
            assert first.children[0].destination[0].objgen == pdf.pages[2].obj.objgen and second.destination is None
        links = list(pdf.pages[0].obj.Annots)
        assert [a.Dest[0].objgen for a in links if "/Dest" in a] == [pdf.pages[2].obj.objgen, pdf.pages[1].obj.objgen]
        assert [str(a.A.URI) for a in links if "/A" in a] == ["https://ejemplo.com/?q=1"]  # ni guiones, ni rutas, ni direcciones a medias
        assert [round(float(v), 1) for v in links[0].Rect] == [36.0, 518.4, 100.8, 540.0]
        assert str(pdf.Root.PageLabels.Nums[1].P) == "iv" and int(pdf.Root.PageLabels.Nums[3].St) == 2


def test_each_layer_keeps_its_own_resolution_and_colour(tmp_path, convert):
    path, note = convert(_book(tmp_path))
    assert "OCR" in note
    with pikepdf.open(path) as pdf:
        images = [list(p.obj.Resources.XObject.values()) for p in pdf.pages]
        assert [(int(i.Width), bool(i.get("/ImageMask", False))) for i in images[0]] == [(W, True)]
        assert [(int(i.Width), bool(i.get("/ImageMask", False))) for i in images[1]] == [(W // 4, False), (W, True)]
        assert all(i.ImageMask and int(i.Width) == W for i in images[2])  # un juego de trazos por color, sin imagen a cuadros
        assert {str(i.Filter) for page in images for i in page} <= {"/JBIG2Decode", "/CCITTFaxDecode", "/DCTDecode"}
    one, two, three = (_render(path, n) for n in range(3))
    assert one.getpixel((100, 46)) == (0, 0, 0) and one.getpixel((100, 100)) == (255, 255, 255)
    assert _near(two.getpixel((200, 298)), (192, 0, 0)) and _near(two.getpixel((200, 100)), (44, 211, 200), 20)
    assert _near(three.getpixel((90, 90)), (0, 0, 255)) and _near(three.getpixel((216, 200)), (255, 255, 0)) and three.getpixel((20, 20)) == (255, 255, 255)
    assert _near(_render(path, 2, 200 / 72).getpixel((203, 1300)), (0, 128, 0))  # el trazo fino conserva su color
    # Donde se tocan dos colores no asoma el papel.
    edge = [three.getpixel((x, 200)) for x in range(140, 150)]
    assert all(min(p[2], 255 - p[0]) > 200 or min(p[0], p[1]) > 200 or p[2] < 200 for p in edge) and (255, 255, 255) not in edge


def test_strokes_are_lossless_with_and_without_jbig2(tmp_path, convert, monkeypatch):
    book = _book(tmp_path)
    path, _ = convert(book)
    drawn = _render(path, 0, 200 / 72)
    with Image.open(tmp_path / "1.pbm") as im:
        assert drawn.size == im.size and drawn.convert("1").tobytes() == im.convert("1").tobytes()
    if shutil.which("jbig2"):
        with pikepdf.open(path) as pdf:
            assert str(next(iter(pdf.pages[0].obj.Resources.XObject.values())).Filter) == "/JBIG2Decode"
    monkeypatch.setattr(djvu, "JBIG2_SECONDS", -1)  # agotado el tiempo de JBIG2, sigue en G4
    path, _ = convert(book)
    with pikepdf.open(path) as pdf:
        assert str(next(iter(pdf.pages[0].obj.Resources.XObject.values())).Filter) == "/CCITTFaxDecode"
    assert _render(path, 0, 200 / 72).tobytes() == drawn.tobytes()


def test_a_heavy_book_goes_to_disk_and_comes_out_the_same(tmp_path, convert, monkeypatch):
    book = _book(tmp_path, TEXT, extra=22)
    one, two = tmp_path / "una.pdf", tmp_path / "dos.pdf"
    convert(book)[0].rename(one)
    monkeypatch.setattr(djvu, "HELD", 0)  # a disco en cada tanda
    turns = []
    to_disk = djvu._to_disk
    monkeypatch.setattr(djvu, "_to_disk", lambda *args: turns.append(1) or to_disk(*args))
    convert(book)[0].rename(two)
    assert len(turns) == 3
    with pikepdf.open(one) as a, pikepdf.open(two) as b:
        assert len(b.pages) == 25 and "/Fuente" not in b.Root
        assert [p.Contents.read_bytes() for p in a.pages] == [p.Contents.read_bytes() for p in b.pages]
        with b.open_outline() as outline:
            assert outline.root[0].children[0].destination[0].objgen == b.pages[2].obj.objgen
    assert _text(two) == "Un a Ж línea" and all(_render(one, n).tobytes() == _render(two, n).tobytes() for n in (0, 1, 2, 24))


def test_a_turned_page_keeps_text_and_links_in_place(tmp_path, convert):
    """Escaneada tumbada y con la marca de giro: el texto va en vertical en el archivo y derecho en la página que se ve."""
    pdfium = pytest.importorskip("pypdfium2")
    for turns, boxes in ((1, ((1100, 100, 1160, 400), (1100, 420, 1160, 700))), (2, ((400, 100, 700, 160), (100, 100, 380, 160))),
                         (3, ((40, 1200, 100, 1500), (40, 900, 100, 1180)))):
        folder = tmp_path / str(turns)
        folder.mkdir()
        pixels = [(x0, H - y1, x1 - 1, H - y0 - 1) for x0, y0, x1, y1 in boxes]
        _do("cjb2", "-dpi", "200", _ink(folder / "g.pbm", pixels), folder / "g.djvu")
        words = " ".join(f'(word {" ".join(map(str, box))} "{text}")' for box, text in zip(boxes, ("página", "girada")))
        x0, y0, x1, y1 = boxes[0]
        (folder / "g.dsed").write_text(f'select 1\nset-txt\n(page 0 0 {W} {H} (line 1 1 2 2 {words}))\n.\nset-ant\n(maparea "https://ejemplo.com/" "" '
                                       f"(rect {x0} {y0} {x1 - x0} {y1 - y0}))\n.\nset-rotation {(-turns) % 4}\n", encoding="utf-8")
        _do("djvused", folder / "g.djvu", "-f", folder / "g.dsed", "-s")
        path, _ = convert(folder / "g.djvu")
        page = pdfium.PdfDocument(path)[0]
        assert (round(page.get_width()), round(page.get_height())) == ((576, 432) if turns % 2 else (432, 576))
        dark = page.render(scale=1).to_pil().convert("L").point(lambda v: 255 if v < 128 else 0).getbbox()  # el renglón pintado
        assert dark[2] - dark[0] > 5 * (dark[3] - dark[1])  # se ve derecho
        text = page.get_textpage()
        assert " ".join(text.get_text_range().split()) == "página girada"
        seen = [text.get_charbox(i) for i in range(text.count_chars()) if text.get_text_range(i, 1).strip()]
        left, bottom, right, top = min(b[0] for b in seen), min(b[1] for b in seen), max(b[2] for b in seen), max(b[3] for b in seen)
        assert _near((left, page.get_height() - top, right, page.get_height() - bottom), dark, 3)
        with pikepdf.open(path) as pdf:
            rect = [float(v) for v in pdf.pages[0].obj.Annots[0].Rect]
        assert _near(rect, (left, bottom, left + 300 * 72 / 200, top), 3)


def test_vertical_labels_are_selectable(tmp_path, convert):
    script = 'select 1\nset-txt\n(page 0 0 1200 1600 (line 100 400 160 900 (word 100 400 160 600 "Total") (word 100 620 160 900 "anual")))\n.\n'
    path, _ = convert(_book(tmp_path, script))
    pdfium = pytest.importorskip("pypdfium2")
    text = pdfium.PdfDocument(path)[0].get_textpage()
    assert " ".join(text.get_text_range().split()) == "Total anual"
    box = text.get_charbox(0)
    assert _near(box, (36, 144, 57.6, 158.4), 1)


def test_a_cut_download_gives_the_pages_that_arrived(tmp_path, convert):
    book = _book(tmp_path, extra=9)
    data = book.read_bytes()
    cut = tmp_path / "a-medias.djvu"
    cut.write_bytes(data[: int(len(data) * 0.93)])
    path, note = convert(cut)
    with pikepdf.open(path) as pdf:
        assert len(pdf.pages) == 12
    assert re.search(r"dañada.* en blanco", note) and _render(path, 0).getpixel((100, 46)) == (0, 0, 0)
    cut.write_bytes(data[:60])
    with pytest.raises(ToolError) as caught:
        convert(cut)
    assert caught.value.code == "CORRUPT_FILE"


def test_a_document_in_several_files_says_what_to_do(tmp_path, convert):
    folder = tmp_path / "suelto"
    folder.mkdir()
    _do("djvmcvt", "-i", _book(tmp_path), folder, "indice.djvu")
    with pytest.raises(ToolError) as caught:
        convert(folder / "indice.djvu")
    assert (caught.value.code, caught.value.detail) == ("UNSUPPORTED_FORMAT", "djvu_indirect")


def test_black_mode_and_the_plan_limit(tmp_path, convert, make_ctx):  # noqa: F811
    path, _ = convert(_book(tmp_path, TEXT), {"modo": "black"})
    assert _text(path) == "Un a Ж línea"
    page = _render(path, 1)
    assert page.getpixel((200, 298)) == (0, 0, 0) and page.getpixel((200, 100)) == (255, 255, 255)
    many = tmp_path / "muchas"
    many.mkdir()
    ctx = make_ctx("djvu-a-pdf", [_book(many)])
    ctx.plan = ctx.plan.model_copy(update={"pdf_pages": 2})
    with pytest.raises(ToolError) as caught:
        run("djvu-a-pdf", ctx)
    assert (caught.value.code, caught.value.detail) == ("LIMIT_EXCEEDED", "pdf_pages:3>2")


def test_split_words_are_joined_and_loose_text_is_kept():
    page = djvu.parse('(page 0 0 100 100 (line 10 10 20 20 (word 10 10 20 20 "R")) (line 20 10 60 20 (word 20 10 60 20 "elease") (word 20 10 60 20 "Copy"))'
                      ' (para 0 40 100 80 "dos\\nrenglones") (line 5 0 9 5 (word 5 0 9 5 (char 5 0 7 5 "o") (char 7 0 9 5 "k"))))')[0]
    lines = djvu.text_lines(page)
    assert [[w.text for w in line] for line in lines] == [["Release Copy"], ["dos"], ["renglones"], ["ok"]]
    assert (lines[1][0].y0, lines[1][0].y1, lines[2][0].y0) == (60, 80, 40)


def test_the_reader_of_lists_stands_anything():
    deep = djvu.parse("(" * 200_000 + '"x"' + ")" * 5)
    assert isinstance(deep[0], list)
    assert djvu.text_lines(["page", "0", "0", "9", "9", *deep]) == []
    assert djvu.parse(r'(a "\"\\ \303\261\n" b))) c') == [["a", '"\\ ñ\n', "b"], "c"]
    assert djvu.text_lines(djvu.parse('(page x 0 1 1 "a")')[0]) == []
