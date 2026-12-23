"""El modo «Fiel al diseño» de PDF a Word y a RTF: la importación de LibreOffice con lo que estropea al guardar arreglado."""
from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path

import pikepdf
import pytest

from test_tools import make_ctx, run  # noqa: F401 - fixture compartida

from test_entradas_hostiles_retoques import LIMIT, SIZE, cpu, many

from tools.convert.fiel import tidy, tidy_docx, tidy_rtf

needs_soffice = pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice no instalado")
PT = 12700


def page(path: Path) -> Path:
    """Un currículum: una columna azul con el texto en blanco, y a la derecha una línea que llega casi al margen."""
    pdf = pikepdf.new()
    sheet = pdf.add_blank_page(page_size=(595, 842))
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
    sheet.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
    sheet.Contents = pdf.make_stream("0.12 0.23 0.37 rg 34 330 264 478 re f 1 1 1 rg BT /F1 12 Tf 50 700 Td (Contacto en Logroño) Tj ET "
                                     "0 0 0 rg BT /F1 12 Tf 310 700 Td (Ocho años en banca y distribución comercial) Tj ET".encode("cp1252"))
    pdf.save(path)
    return path


def anchors(xml: str) -> list[dict]:
    found = []
    for box in re.findall(r"<wp:anchor [^>]*>.*?</wp:anchor>", xml, re.S):
        left, top = (int(x) / PT for x in re.findall(r"<wp:posOffset>(-?\d+)<", box)[:2])
        found.append({"text": "".join(re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", box)), "order": int(re.search(r'relativeHeight="(\d+)"', box)[1]), "left": left, "top": top,
                      "wide": int(re.search(r'<wp:extent cx="(\d+)"', box)[1]) / PT, "from": re.findall(r'relativeFrom="(\w+)"', box), "xml": box})
    return found


@pytest.mark.needs_soffice
@needs_soffice
def test_word_keeps_text_over_colour_and_in_its_place(make_ctx, tmp_path):
    out = run("pdf-a-word", make_ctx("pdf-a-word", [page(tmp_path / "cv.pdf")], {"modo": "fiel"}))
    with zipfile.ZipFile(out[0]["path"]) as zf:
        assert zf.testzip() is None
        xml = zf.read("word/document.xml").decode()
    found = anchors(xml)
    column = next(a for a in found if not a["text"] and a["wide"] > 200)  # antes iba en VML, sin orden, tapando el texto
    white = next(a for a in found if "Contacto" in a["text"])
    line = next(a for a in found if "Ocho" in a["text"])
    assert "1F3B5E" in column["xml"] and column["order"] < min(white["order"], line["order"])
    assert all(a["from"] == ["page", "page"] for a in found)  # antes, corrido lo que miden los márgenes
    assert abs(column["left"] - 34) < 1 and abs(column["top"] - 34) < 1 and abs(white["left"] - 50) < 1
    assert 'wrap="none"' in line["xml"] and line["left"] + line["wide"] <= 595.5  # antes, la última palabra se perdía con otra letra
    assert set(re.findall(r'w:ascii="([^"]*)"', xml)) == {"Arial"}  # y no el nombre de la letra libre, que Word no tiene


@pytest.mark.needs_soffice
@needs_soffice
def test_rtf_has_the_text(make_ctx, tmp_path):
    out = run("pdf-a-rtf", make_ctx("pdf-a-rtf", [page(tmp_path / "cv.pdf")], {"modo": "fiel"}))
    rtf = Path(out[0]["path"]).read_text(encoding="ascii")
    boxes = rtf.split("{\\shptxt")[1:]
    assert any("Contacto en Logro" in b for b in boxes) and any("Ocho a" in b for b in boxes)  # antes, solo como rótulo de WordArt: salía vacío
    assert "gtextUNICODE" not in rtf and rtf.count("{\\sp{\\sn fFilled}{\\sv 0}}{\\shptxt") == len(boxes)
    assert "{\\sn posrelh}{\\sv 3}" not in rtf


def vml(path: str, size: str = "9303,16835", style: str = "margin-left:34pt;margin-top:34pt;width:263.6pt;height:477.1pt", extra: str = 'stroked="f"') -> str:
    return (f'<w:r><w:pict><v:shape id="shape_0" coordsize="{size}" fillcolor="#1f3a5f" {extra} o:allowincell="f" style="position:absolute;{style};mso-wrap-style:none" path="{path}">'
            '<v:fill type="solid" color2="black" opacity="0.5"/><v:stroke color="black" weight="1440" joinstyle="miter"/><w10:wrap type="square"/></v:shape></w:pict></w:r>')


def test_shapes_of_a_wide_page():
    """En una hoja de 960 puntos, LibreOffice escribe el ancho en 16 bits y sale negativo: el fondo se pintaba del revés."""
    xml = tidy(vml("m0,0l-31670,0l-31670,19050l0,19050l0,0xe", "33867,19051", "margin-left:0pt;margin-top:0pt;width:959.95pt;height:539.95pt") + '<w:pgSz w:w="19199" w:h="10800"/>')
    shape, = anchors(xml)
    assert '<a:pt x="33866" y="19050"/>' in shape["xml"] and "<a:close/>" in shape["xml"] and '<a:alpha val="50000"/>' in shape["xml"]
    assert "<a:ln><a:noFill/></a:ln>" in shape["xml"] and "<mc:Fallback><w:pict>" in xml


def test_small_negative_numbers_curves_and_lines():
    shape, = anchors(tidy(vml("m-1,0l5082,0c5082,10,5080,19,5070,19l0,19e", "5083,20", extra='filled="f" stroked="t"')))
    assert '<a:moveTo><a:pt x="-1" y="0"/></a:moveTo>' in shape["xml"] and shape["xml"].count("<a:cubicBezTo>") == 1
    assert '<a:ln w="1440">' in shape["xml"] and "<a:noFill/><a:ln" in shape["xml"]  # el grueso, sin unidad, ya va en EMU


@pytest.mark.parametrize("broken", [vml(""), vml("m0,0l5,5e", size="ancho"), vml("m0,0l5,5e", style="width:3pt"), "<w:pict><v:oval/></w:pict>"])
def test_shapes_not_understood_stay_as_they_were(broken):
    assert tidy(broken) == broken


def test_big_shapes_go_behind():
    small, big = vml("m0,0l9,9e", style="margin-left:1pt;margin-top:1pt;width:10pt;height:10pt"), vml("m0,0l9,9e")
    first, second = anchors(tidy(small + big))
    assert first["order"] > second["order"]


def test_a_full_page_photo_goes_over_the_paper_colour():
    size = f'<wp:extent cx="{595 * PT}" cy="{842 * PT}"/>'
    photo = f'<wp:anchor relativeHeight="3" behindDoc="1">{size}<wp:posOffset>0</wp:posOffset><wp:posOffset>0</wp:posOffset><pic:pic/></wp:anchor>'
    paper = vml("m0,0l9,9e", style="margin-left:0pt;margin-top:0pt;width:595.3pt;height:841.9pt")
    first, second = anchors(tidy(photo + paper + '<w:pgSz w:w="11906" w:h="16838"/>'))
    assert first["order"] > second["order"]


def test_a_file_that_cannot_be_tidied_is_kept(tmp_path):
    path = tmp_path / "x.docx"
    path.write_bytes(b"no es un zip")
    assert tidy_docx(path).read_bytes() == b"no es un zip"
    rtf = tmp_path / "x.rtf"
    rtf.write_bytes(b"{\\rtf1 {\\*\\shpinst\\shpwr3\\shptop9}}")
    assert tidy_rtf(rtf).read_bytes() == b"{\\rtf1 {\\*\\shpinst\\shpbxpage\\shpbypage\\shpwr3\\shptop9}}"


HOSTILE = {
    "anclas sin cerrar": many("<wp:anchor >"), "anclas con comillas": many('<wp:anchor "'), "copias sin cerrar": many("<mc:Fallback><w:pict>"),
    "una palabra larga": "<w:t>" + "a" * SIZE + "</w:t>", "nombres con dos puntos": "<w:t>" + many("a:") + "</w:t>", "hojas": many("<w:pgSz "), "hojas sin cerrar": "<w:pgSz " + many("w:w="),
    "letras": many('w:ascii="'), "forma con un nombre largo": f"<w:pict><v:shape {'a' * SIZE}></w:pict>", "forma con muchos": f"<w:pict><v:shape {many('a:b ')}></w:pict>",
    "formas abiertas": "<w:pict>" + many("<v:shape ") + "</w:pict>", "trazado": vml(many("m0,0l")), "trazado de letras": vml("m" * SIZE), "números": vml("m" + "1" * 4000 + many(",1")),
    "caja con posiciones": "<wp:anchor >" + many("<wp:positionH ") + "</wp:anchor>", "caja con medidas": "<wp:anchor ><wps:txbx>" + many('<wp:extent cx="1') + "</wp:anchor>",
    "muchas formas": vml("m0,0l9,9e") * (SIZE // 400),
}


@pytest.mark.parametrize("name", HOSTILE)
def test_faithful_in_linear_time(name):
    assert cpu(lambda: [tidy(HOSTILE[name]), tidy(HOSTILE[name], for_rtf=True)]) < LIMIT
