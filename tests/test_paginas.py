"""Lo que es del documento y no de una página, al copiar páginas en el servidor (D-377): las capas ocultas siguen ocultas (y
el OCR no las lee), los enlaces por nombre llevan a su sitio y cada documento conserva sus marcadores."""
from __future__ import annotations

from pathlib import Path

import pikepdf
import pypdfium2 as pdfium
import pytest
from pikepdf import Array, Dictionary, Name, OutlineItem, String

from contexto import make_ctx, run  # noqa: F401 - fixture compartida
from core.errors import ToolError
from tools.paginas import join, picked


def manual(path: Path, tag: str, base_off: bool = False) -> Path:
    """Tres páginas con texto y una capa oculta (un rectángulo negro abajo), un enlace por nombre a la 3 y dos marcadores."""
    with pikepdf.new() as pdf:
        font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
        layer = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("Borrador")))
        for i in (1, 2, 3):
            page = pdf.add_blank_page(page_size=(300, 400))
            page.obj.Resources = Dictionary(Font=Dictionary(F1=font), Properties=Dictionary(Capa=layer))
            page.obj.Contents = pdf.make_stream(
                f"BT /F1 24 Tf 40 300 Td ({tag} {i}) Tj ET /OC /Capa BDC 20 20 260 100 re f "
                f"BT /F1 40 Tf 40 150 Td (SECRETO) Tj ET EMC".encode())
        pdf.pages[0].obj.Annots = Array([pdf.make_indirect(Dictionary(
            Type=Name.Annot, Subtype=Name.Link, Rect=[40, 290, 200, 320], Dest=String("fin")))])
        pdf.Root.Names = Dictionary(Dests=Dictionary(Names=Array([String("fin"), Array([pdf.pages[2].obj, Name.Fit])])))
        config = Dictionary(BaseState=Name.OFF, ON=Array()) if base_off else Dictionary(OFF=Array([layer]))
        pdf.Root.OCProperties = Dictionary(OCGs=Array([layer]), D=config)
        with pdf.open_outline() as outline:
            chapter = OutlineItem(f"{tag} uno", 0)
            chapter.children.append(OutlineItem("apartado", 1))
            outline.root.extend([chapter, OutlineItem(f"{tag} dos", 2)])
        pdf.docinfo["/Title"] = f"Manual {tag}"
        pdf.Root.Lang = String("es-ES")
        pdf.save(path)
    return path


def tree(pdf: pikepdf.Pdf) -> list:
    def walk(items):
        return [(str(i.title), walk(i.children)) if i.children else str(i.title) for i in items]

    with pdf.open_outline() as outline:
        return walk(outline.root)


def hidden_layer_shows(path: Path) -> bool:
    doc = pdfium.PdfDocument(path)
    return any((doc[i].render(scale=1).to_numpy()[300:360, 100:200] < 60).any() for i in range(len(doc)))


def link_target(pdf: pikepdf.Pdf, page: int) -> int:
    name = str(pdf.pages[page].obj.Annots[0].Dest)
    dest = dict(pikepdf.NameTree(pdf.Root.Names.Dests).items())[name]
    dest = dest.D if isinstance(dest, Dictionary) else dest
    return [p.obj.objgen for p in pdf.pages].index(dest[0].objgen) + 1


@pytest.mark.parametrize("base_off", [False, True])
def test_joined_documents_keep_layers_links_and_bookmarks(tmp_path, base_off):
    parts = [("Uno", manual(tmp_path / "a.pdf", "A", base_off)), ("Dos", manual(tmp_path / "b.pdf", "B"))]
    dst = tmp_path / "unido.pdf"
    assert join(parts, dst, 10) == 6
    assert not hidden_layer_shows(dst)
    with pikepdf.open(dst) as pdf:
        assert tree(pdf) == [("Uno", [("A uno", ["apartado"]), "A dos"]), ("Dos", [("B uno", ["apartado"]), "B dos"])]
        assert (link_target(pdf, 0), link_target(pdf, 3)) == (3, 6)
    join(parts, dst, 10, bookmarks=False)
    with pikepdf.open(dst) as pdf:
        assert tree(pdf) == [("A uno", ["apartado"]), "A dos", ("B uno", ["apartado"]), "B dos"]
    with pytest.raises(ToolError) as err:
        join(parts, dst, 5)
    assert (err.value.code, err.value.detail) == ("LIMIT_EXCEEDED", "pdf_pages:6>5")


def test_join_without_own_bookmarks_and_with_a_damaged_part(tmp_path):
    with pikepdf.new() as pdf:
        pdf.add_blank_page()
        pdf.save(tmp_path / "blanco.pdf")
    dst = tmp_path / "unido.pdf"
    join([("x", tmp_path / "blanco.pdf"), ("A", manual(tmp_path / "a.pdf", "A")), ("y", tmp_path / "blanco.pdf")], dst, 10)
    with pikepdf.open(dst) as pdf:
        assert tree(pdf) == ["x", ("A", [("A uno", ["apartado"]), "A dos"]), "y"]
        with pdf.open_outline() as outline:
            assert [p.obj.objgen for p in pdf.pages].index(outline.root[2].destination[0].objgen) == 4
    (tmp_path / "roto.pdf").write_bytes(b"%PDF-1.4 nada")
    with pytest.raises(ToolError) as err:
        join([("malo", tmp_path / "roto.pdf")], dst, 10)
    assert (err.value.code, err.value.detail) == ("CORRUPT_FILE", "malo")


def test_picked_pages_keep_title_language_and_hidden_layers(tmp_path):
    dst = tmp_path / "trozo.pdf"
    with pikepdf.open(manual(tmp_path / "a.pdf", "A")) as src, picked(src, [2, 0]) as new:
        new.save(dst)
    assert not hidden_layer_shows(dst)
    with pikepdf.open(dst) as pdf:
        assert str(pdf.docinfo["/Title"]) == "Manual A" and str(pdf.Root.Lang) == "es-ES"
        assert link_target(pdf, 1) == 1
        assert [t if isinstance(t, str) else t[0] for t in tree(pdf)] == ["A uno", "A dos"]


def test_ocr_of_some_pages_does_not_read_hidden_layers(make_ctx, tmp_path):
    pytest.importorskip("ocrmypdf")
    from tools.pdf.texto import ocr_pages

    src = manual(tmp_path / "a.pdf", "Pagina")
    text = ocr_pages(make_ctx("pdf-a-txt", [src]), src, [0, 1], ["spa"])
    assert "Pagina" in text[0] and "SECRETO" not in "".join(text.values())


def test_merged_ocr_keeps_hidden_layers_hidden(make_ctx, tmp_path):
    pytest.importorskip("ocrmypdf")
    ctx = make_ctx("ocr-pdf", [manual(tmp_path / "a.pdf", "A"), manual(tmp_path / "b.pdf", "B")], {"unir": True, "idiomas": ["spa"]})
    out = Path(run("ocr-pdf", ctx)[0]["path"])
    assert not hidden_layer_shows(out)
    with pikepdf.open(out) as pdf:
        assert len(pdf.pages) == 6 and [t[0] for t in tree(pdf) if not isinstance(t, str)] == ["A uno", "B uno"]
