"""unir-powerpoint (D-479): cada presentación entra con su diseño, y lo que solo puede ser uno no cambia cómo se ve."""
from __future__ import annotations

import copy
import io
import re
import shutil
import zipfile
from pathlib import Path

import pytest
from contexto import make_ctx, run  # noqa: F401  (fixture)
from PIL import Image

from core.errors import ErrorCode, ToolError

pptx = pytest.importorskip("pptx")
from pptx.chart.data import CategoryChartData  # noqa: E402
from pptx.dml.color import RGBColor  # noqa: E402
from pptx.enum.chart import XL_CHART_TYPE  # noqa: E402
from pptx.oxml.ns import qn  # noqa: E402
from pptx.util import Emu, Inches, Pt  # noqa: E402

LO = Path("/usr/lib/libreoffice/program")
needs_lo = pytest.mark.skipif(not (shutil.which("soffice") and any(LO.glob("libsdlo.so"))), reason="LibreOffice con Impress no instalado")
WIDE, OLD = (12_192_000, 6_858_000), (9_144_000, 6_858_000)


def _deck(path: Path, *titles: str, size: tuple[int, int] = OLD, accent: str | None = None, notes: str | None = None):
    d = pptx.Presentation()
    d.slide_width, d.slide_height = (Emu(n) for n in size)
    for title in titles:
        s = d.slides.add_slide(d.slide_layouts[1])
        s.shapes.title.text, s.placeholders[1].text = title, f"Texto de {title}"
        if notes:
            s.notes_slide.notes_text_frame.text = notes
    d.save(path)
    if accent:
        _edit(path, "ppt/theme/theme1.xml", lambda x: re.sub(r"(<a:accent1><a:srgbClr val=\")\w+", rf"\g<1>{accent}", x))
    return path


def _edit(path: Path, part: str, change) -> None:
    with zipfile.ZipFile(path) as zf:
        parts = {n: zf.read(n) for n in zf.namelist()}
    parts[part] = change(parts[part].decode()).encode()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in parts.items():
            zf.writestr(name, data)


def _merge(make_ctx, paths, **options):
    [out] = run("unir-powerpoint", make_ctx("unir-powerpoint", paths, options))
    return pptx.Presentation(out["path"]), out


def _titles(deck) -> list[str]:
    return [s.shapes.title.text for s in deck.slides]


def _parts(out, pattern: str) -> list[str]:
    with zipfile.ZipFile(out["path"]) as zf:
        return sorted(n for n in zf.namelist() if re.fullmatch(pattern, n))


def _xml(out, part: str) -> str:
    with zipfile.ZipFile(out["path"]) as zf:
        return zf.read(part).decode()


def _accent(slide) -> str:
    master = slide.slide_layout.slide_master.part
    theme = next(r.target_part for r in master.rels.values() if r.reltype.endswith("/theme"))
    return re.search(r"<a:accent1>\s*<a:srgbClr val=\"(\w+)", theme.blob.decode())[1]


def test_slides_follow_in_order_each_with_its_design(make_ctx, tmp_path):
    a = _deck(tmp_path / "ventas.pptx", "Uno", "Dos", accent="AA0000")
    b = _deck(tmp_path / "compras.pptx", "Tres", accent="00BB00")
    new, out = _merge(make_ctx, [a, b])
    assert (out["name"], out["note"]) == ("presentaciones-unidas.pptx", None)
    assert _titles(new) == ["Uno", "Dos", "Tres"]
    assert [_accent(s) for s in new.slides] == ["AA0000", "AA0000", "00BB00"]
    assert len(new.slide_masters) == 2
    ids = [int(i) for part in ("ppt/presentation.xml", *_parts(out, r"ppt/slideMasters/[^/]+\.xml"))
           for i in re.findall(r"<p:sld(?:Master|Layout)Id [^>]*?\bid=\"(\d+)\"", _xml(out, part))]
    assert len(ids) == len(set(ids)) == 24, "los de patrones y diseños comparten numeración: PowerPoint repara el archivo si se repiten"


def test_the_same_template_is_not_repeated(make_ctx, tmp_path):
    """Las veinte presentaciones de una empresa llevan la misma plantilla."""
    paths = [_deck(tmp_path / f"{n}.pptx", f"Título {n}") for n in range(4)]
    new, out = _merge(make_ctx, paths)
    assert len(new.slide_masters) == 1 and len(_parts(out, r"ppt/slideLayouts/[^/]+\.xml")) == 11
    assert _titles(new) == [f"Título {n}" for n in range(4)]
    paths.append(_deck(tmp_path / "otra.pptx", "Otra", accent="00BB00"))
    assert len(_merge(make_ctx, paths)[0].slide_masters) == 2


def test_all_with_the_design_of_the_first(make_ctx, tmp_path):
    a = _deck(tmp_path / "a.pptx", "Uno", accent="AA0000")
    b = _deck(tmp_path / "b.pptx", "Dos", accent="00BB00")
    new, _ = _merge(make_ctx, [a, b], aspecto="primero")
    assert [_accent(s) for s in new.slides] == ["AA0000"] * 2 and len(new.slide_masters) == 1
    assert [s.slide_layout.name for s in new.slides] == ["Title and Content"] * 2


def test_a_placeholder_the_first_design_lacks_stays_where_it_was(make_ctx, tmp_path):
    a = _deck(tmp_path / "a.pptx", "Uno")
    d = pptx.Presentation()
    s = d.slides.add_slide(d.slide_layouts[3])  # dos contenidos
    s.shapes.title.text = "Dos"
    where = [(p.placeholder_format.idx, p.left, p.top, p.width) for p in s.placeholders][1:]
    s.placeholders[1].text, s.placeholders[2].text = "izquierda", "derecha"
    d.save(tmp_path / "b.pptx")
    _edit(a, "ppt/slideLayouts/slideLayout4.xml", lambda x: x.replace('type="twoObj"', 'type="obj"').replace('sz="half" idx="2"', 'sz="half" idx="40"'))
    new, _ = _merge(make_ctx, [a, tmp_path / "b.pptx"], aspecto="primero")
    right = next(p for p in new.slides[1].placeholders if p.text == "derecha")
    assert (right.placeholder_format.idx, right.left, right.top, right.width) == where[1]


def test_another_size_is_fitted_without_distorting(make_ctx, tmp_path):
    a = _deck(tmp_path / "ancha.pptx", "Uno", size=WIDE)
    d = pptx.Presentation()
    d.slide_width, d.slide_height = Emu(4_572_000), Emu(3_429_000)  # 4:3, la mitad de alta
    s = d.slides.add_slide(d.slide_layouts[6])
    box = s.shapes.add_textbox(Emu(1_000_000), Emu(500_000), Emu(2_000_000), Emu(400_000))
    box.text_frame.text = "sin tamaño escrito"
    sized = box.text_frame.add_paragraph().add_run()
    sized.text, sized.font.size = "con tamaño", Pt(12)
    group = s.shapes.add_group_shape()
    group.shapes.add_shape(1, Emu(100_000), Emu(100_000), Emu(500_000), Emu(300_000))
    table = s.shapes.add_table(1, 2, Emu(0), Emu(2_000_000), Emu(2_000_000), Emu(300_000)).table
    d.save(tmp_path / "pequeña.pptx")
    new, out = _merge(make_ctx, [a, tmp_path / "pequeña.pptx"])
    assert (new.slide_width, new.slide_height) == WIDE
    assert out["note"] == "La primera presentación manda en el tamaño: las diapositivas de «pequeña» se han ajustado sin deformarlas."
    box, group, frame = new.slides[1].shapes
    side = (12_192_000 - 2 * 4_572_000) // 2
    assert (box.left, box.top, box.width, box.height) == (side + 2_000_000, 1_000_000, 4_000_000, 800_000)
    assert box.text_frame.paragraphs[1].runs[0].font.size == Pt(24)
    assert 'sz="3600"' in new.slides[1].shapes[0]._element.xml, "la letra que venía del estilo de la presentación también crece"
    assert (group.left, group.width) == (side + 200_000, 1_000_000)
    inner = group.shapes[0]
    assert (inner.left, inner.width) == (100_000, 500_000), "lo de dentro sigue al grupo"
    assert [c.width for c in frame.table.columns] == [c.width * 2 for c in table.columns]


def test_what_reached_the_edge_still_does(make_ctx, tmp_path):
    """Una franja del diseño que cruza la diapositiva de 4:3 no se queda a medias en la panorámica."""
    a = _deck(tmp_path / "ancha.pptx", "Uno", size=WIDE)
    d = pptx.Presentation()
    layout = d.slide_layouts[6].shapes._spTree
    s = d.slides.add_slide(d.slide_layouts[6])
    band = s.shapes.add_shape(1, 0, Emu(100_000), Emu(OLD[0]), Emu(300_000))
    left = s.shapes.add_shape(1, 0, Emu(500_000), Emu(2_000_000), Emu(300_000))
    label = s.shapes.add_shape(1, 0, Emu(900_000), Emu(OLD[0]), Emu(300_000))
    label.text_frame.text = "con texto"
    picture = io.BytesIO()
    Image.new("RGB", (20, 20), "red").save(picture, "PNG")
    logo = s.shapes.add_picture(picture, Emu(OLD[0] - 1_000_000), Emu(1_300_000), Emu(1_000_000), Emu(1_000_000))
    for shape in (band, left, label):  # las dos primeras también en el diseño, donde se arriman aunque solo toquen un lado
        layout.append(copy.deepcopy(shape._element))
    d.save(tmp_path / "antigua.pptx")
    new, _ = _merge(make_ctx, [a, tmp_path / "antigua.pptx"])
    side = (WIDE[0] - OLD[0]) // 2
    slide = new.slides[1]
    places = [(x.left, x.width) for x in slide.shapes]
    assert places == [(0, WIDE[0]), (side, 2_000_000), (side, OLD[0]), (side + OLD[0] - 1_000_000, 1_000_000)], places
    assert logo.width == 1_000_000
    design = [(x.left, x.width) for x in list(slide.slide_layout.shapes)[-3:]]
    assert design == [(0, WIDE[0]), (0, side + 2_000_000), (side, OLD[0])], design


def test_the_margins_nobody_wrote_are_fitted_too(make_ctx, tmp_path):
    a = _deck(tmp_path / "grande.pptx", "Uno", size=(18_288_000, 13_716_000))
    d = pptx.Presentation()
    s = d.slides.add_slide(d.slide_layouts[6])
    s.shapes.add_textbox(0, 0, Inches(3), Inches(1)).text_frame.text = "cuadro"
    s.shapes.add_table(1, 1, 0, Inches(2), Inches(3), Inches(1)).table.cell(0, 0).text = "celda"
    d.save(tmp_path / "b.pptx")
    new, _ = _merge(make_ctx, [a, tmp_path / "b.pptx"])
    box, frame = new.slides[1].shapes
    assert (box.text_frame.margin_left, box.text_frame.margin_top) == (182_880, 91_440)
    assert (frame.table.cell(0, 0).margin_left, frame.table.cell(0, 0).margin_top) == (182_880, 91_440)


def test_almost_the_same_size_is_the_same(make_ctx, tmp_path):
    a, b = _deck(tmp_path / "a.pptx", "Uno", size=WIDE), _deck(tmp_path / "b.pptx", "Dos", size=(12_193_587, 6_858_000))
    assert _merge(make_ctx, [a, b])[1]["note"] is None


def test_text_boxes_keep_the_default_style_of_their_file(make_ctx, tmp_path):
    """Hay presentaciones cuyo texto por defecto es Arial de 24 centrada, y eso se guarda una vez para todo el archivo."""
    a = _deck(tmp_path / "a.pptx", "Uno")
    d = pptx.Presentation()
    s = d.slides.add_slide(d.slide_layouts[6])
    s.shapes.add_textbox(0, 0, Inches(3), Inches(1)).text_frame.text = "cuadro"
    shape = s.shapes.add_shape(1, 0, Inches(2), Inches(3), Inches(1))
    shape.text_frame.text = "forma"
    d.save(tmp_path / "b.pptx")
    style = ('<p:defaultTextStyle><a:lvl1pPr algn="ctr"><a:defRPr sz="2400"><a:solidFill><a:srgbClr val="123456"/></a:solidFill><a:latin typeface="Arial"/>'
             "</a:defRPr></a:lvl1pPr></p:defaultTextStyle>")
    _edit(tmp_path / "b.pptx", "ppt/presentation.xml", lambda x: re.sub(r"<p:defaultTextStyle>.*</p:defaultTextStyle>", style, x, flags=re.S))
    new, _ = _merge(make_ctx, [a, tmp_path / "b.pptx"])
    box, shape = (s._element.txBody.find(qn("a:lstStyle")).find(qn("a:lvl1pPr")) for s in new.slides[1].shapes)
    assert box.get("algn") == "ctr" and box.find(qn("a:defRPr")).get("sz") == "2400"
    assert box.find(f"{qn('a:defRPr')}/{qn('a:latin')}").get("typeface") == "Arial"
    assert box.find(f".//{qn('a:srgbClr')}").get("val") == "123456"
    assert shape.find(qn("a:defRPr")).get("sz") == "2400" and not len(shape.find(qn("a:defRPr"))), "su letra y su color los da el estilo de la forma"


def test_the_default_style_of_the_first_does_not_leak(make_ctx, tmp_path):
    """Lo que la segunda no dice (interlineado sencillo, sin negrita) no lo pone la primera."""
    a, b = _deck(tmp_path / "a.pptx", "Uno"), tmp_path / "b.pptx"
    style = "<p:defaultTextStyle>{}</p:defaultTextStyle>"
    loud = ('<a:lvl1pPr marL="500000" algn="ctr" defTabSz="457200"><a:lnSpc><a:spcPct val="90000"/></a:lnSpc><a:spcBef><a:spcPts val="600"/></a:spcBef>'
            '<a:buChar char="•"/><a:defRPr sz="2400" b="1"/></a:lvl1pPr>')
    _edit(a, "ppt/presentation.xml", lambda x: re.sub(r"<p:defaultTextStyle>.*</p:defaultTextStyle>", style.format(loud), x, flags=re.S))
    d = pptx.Presentation()
    d.slides.add_slide(d.slide_layouts[6]).shapes.add_textbox(0, 0, Inches(3), Inches(1)).text_frame.text = "cuadro"
    d.save(b)
    quiet = '<a:lvl1pPr><a:defRPr><a:latin typeface="Arial"/></a:defRPr></a:lvl1pPr>'
    _edit(b, "ppt/presentation.xml", lambda x: re.sub(r"<p:defaultTextStyle>.*</p:defaultTextStyle>", style.format(quiet), x, flags=re.S))
    new, _ = _merge(make_ctx, [a, b])
    [box] = new.slides[1].shapes
    level = box._element.txBody.find(qn("a:lstStyle")).find(qn("a:lvl1pPr"))
    assert {n: level.get(n) for n in ("marL", "algn", "defTabSz")} == {"marL": "0", "algn": "l", "defTabSz": "914400"}
    assert [e.tag for e in level] == [qn(f"a:{n}") for n in ("lnSpc", "spcBef", "buNone", "defRPr")]
    assert level.find(f"{qn('a:lnSpc')}/{qn('a:spcPct')}").get("val") == "100000"
    letters = level.find(qn("a:defRPr"))
    assert (letters.get("sz"), letters.get("b")) == ("1800", "0") and letters.find(qn("a:latin")).get("typeface") == "Arial"


def test_pictures_charts_and_notes_come_along(make_ctx, tmp_path):
    a = _deck(tmp_path / "a.pptx", "Uno", notes="nota de a")
    d = pptx.Presentation(_deck(tmp_path / "b.pptx", "Dos", notes="nota de b", accent="00BB00"))
    picture = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(picture, "PNG")
    d.slides[0].shapes.add_picture(io.BytesIO(picture.getvalue()), 0, 0)
    data = CategoryChartData()
    data.categories = ["x", "y"]
    data.add_series("serie", (3, 7))
    d.slides[0].shapes.add_chart(XL_CHART_TYPE.PIE, 0, 0, Inches(3), Inches(3), data)
    d.save(tmp_path / "b.pptx")
    new, out = _merge(make_ctx, [a, tmp_path / "b.pptx"])
    slide = new.slides[1]
    assert next(s for s in slide.shapes if s.shape_type == 13).image.blob == picture.getvalue()
    chart = next(s for s in slide.shapes if s.has_chart).chart
    assert list(chart.plots[0].series[0].values) == [3, 7]
    assert chart.part.chart_workbook.xlsx_part is not None
    assert [s.notes_slide.notes_text_frame.text for s in new.slides] == ["nota de a", "nota de b"]
    assert len(_parts(out, r"ppt/notesMasters/[^/]+\.xml")) == 1, "PowerPoint solo admite un patrón de notas"


def test_notes_when_the_first_has_none(make_ctx, tmp_path):
    a, b = _deck(tmp_path / "a.pptx", "Uno"), _deck(tmp_path / "b.pptx", "Dos", notes="la única")
    new, out = _merge(make_ctx, [a, b])
    assert new.slides[1].notes_slide.notes_text_frame.text == "la única"
    order = re.findall(r"<p:(sldMasterIdLst|notesMasterIdLst|sldIdLst|sldSz)\b", _xml(out, "ppt/presentation.xml"))
    assert order == ["sldMasterIdLst", "notesMasterIdLst", "sldIdLst", "sldSz"]


def test_links_between_slides_and_hidden_ones(make_ctx, tmp_path):
    a = _deck(tmp_path / "a.pptx", "Uno")
    d = pptx.Presentation(_deck(tmp_path / "b.pptx", "Dos", "Tres"))
    d.slides[0].shapes.title.click_action.target_slide = d.slides[1]
    d.slides[1]._element.set("show", "0")
    d.save(tmp_path / "b.pptx")
    new, _ = _merge(make_ctx, [a, tmp_path / "b.pptx"])
    assert new.slides[1].shapes.title.click_action.target_slide.shapes.title.text == "Tres"
    assert [s._element.get("show") for s in new.slides] == [None, None, "0"]


def test_each_file_is_a_section(make_ctx, tmp_path):
    a, b = _deck(tmp_path / "enero.pptx", "Uno", "Dos"), _deck(tmp_path / "febrero.pptx", "Tres")
    own = ('<p:extLst><p:ext uri="{521415D9-36F7-43E2-AB2F-B90AF26B5E84}"><p14:sectionLst xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main">'
           '<p14:section name="Cierre" id="{6E1B5C1C-0000-4000-A000-000000000001}"><p14:sldIdLst><p14:sldId id="256"/></p14:sldIdLst></p14:section>'
           "</p14:sectionLst></p:ext></p:extLst></p:presentation>")
    c = _deck(tmp_path / "marzo.pptx", "Cuatro")
    _edit(c, "ppt/presentation.xml", lambda x: re.sub(r"(<p:extLst>.*</p:extLst>)?\s*</p:presentation>", own, x, flags=re.S))
    _, out = _merge(make_ctx, [a, b, c])
    xml = _xml(out, "ppt/presentation.xml")
    found = [(name, re.findall(r'<p14:sldId id="(\d+)"', body)) for name, body in re.findall(r'<p14:section name="([^"]+)"[^>]*>(.*?)</p14:section>', xml, re.S)]
    slides = re.findall(r'<p:sldId id="(\d+)"', xml)
    assert found == [("enero", slides[:2]), ("febrero", slides[2:3]), ("Cierre", slides[3:])]


def test_comments_keep_their_author(make_ctx, tmp_path):
    def commented(path: Path, title: str, author: str) -> Path:
        _deck(path, title)
        _edit(path, "[Content_Types].xml", lambda x: x.replace("</Types>", "".join(
            f'<Override PartName="/ppt/{n}" ContentType="application/vnd.openxmlformats-officedocument.presentationml.{k}+xml"/>'
            for n, k in (("commentAuthors.xml", "commentAuthors"), ("comments/comment1.xml", "comments"))) + "</Types>"))
        ns = 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
        rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        for part, kind, target in (("ppt/_rels/presentation.xml.rels", "commentAuthors", "commentAuthors.xml"),
                                   ("ppt/slides/_rels/slide1.xml.rels", "comments", "../comments/comment1.xml")):
            _edit(path, part, lambda x, k=kind, t=target: x.replace("</Relationships>", f'<Relationship Id="rId99" Type="{rel}/{k}" Target="{t}"/></Relationships>'))
        with zipfile.ZipFile(path, "a") as zf:
            zf.writestr("ppt/commentAuthors.xml", f'<p:cmAuthorLst {ns}><p:cmAuthor id="0" name="{author}" initials="X" lastIdx="1" clrIdx="0"/></p:cmAuthorLst>')
            zf.writestr("ppt/comments/comment1.xml", f'<p:cmLst {ns}><p:cm authorId="0" dt="2026-01-01T00:00:00" idx="1"><p:pos x="1" y="1"/><p:text>{title}</p:text></p:cm></p:cmLst>')
        return path

    _, out = _merge(make_ctx, [commented(tmp_path / "a.pptx", "Uno", "Ana"), commented(tmp_path / "b.pptx", "Dos", "Luis")])
    authors = dict(re.findall(r'<p:cmAuthor id="(\d+)" name="(\w+)"', _xml(out, "ppt/commentAuthors.xml")))
    said = [re.search(r'authorId="(\d+)".*<p:text>(\w+)', _xml(out, n), re.S).groups() for n in _parts(out, r"ppt/comments/[^/]+\.xml")]
    assert {text: authors[who] for who, text in said} == {"Uno": "Ana", "Dos": "Luis"}


def test_a_shape_with_a_colour_keeps_it(make_ctx, tmp_path):
    a = _deck(tmp_path / "a.pptx", "Uno", accent="AA0000")
    d = pptx.Presentation(_deck(tmp_path / "b.pptx", "Dos", accent="00BB00"))
    shape = d.slides[0].shapes.add_shape(1, 0, 0, Inches(1), Inches(1))
    shape.fill.solid()
    shape.fill.fore_color.rgb = RGBColor(1, 2, 3)
    d.save(tmp_path / "b.pptx")
    new, _ = _merge(make_ctx, [a, tmp_path / "b.pptx"])
    assert new.slides[1].shapes[-1].fill.fore_color.rgb == RGBColor(1, 2, 3)


def test_english_names(make_ctx, tmp_path):
    ctx = make_ctx("unir-powerpoint", [_deck(tmp_path / "a.pptx", "One"), _deck(tmp_path / "b.pptx", "Two", size=WIDE)])
    ctx.locale = "en"
    [out] = run("unir-powerpoint", ctx)
    assert out["name"] == "merged-presentations.pptx" and "“b”" in out["note"]


@pytest.mark.parametrize("bad", ["roto", "sin-presentacion"])
def test_a_damaged_file_is_named(make_ctx, tmp_path, bad):
    path = tmp_path / f"{bad}.pptx"
    if bad == "roto":
        path.write_bytes(b"PK\x03\x04" + b"x" * 500)
    else:
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
    with pytest.raises(ToolError) as err:
        run("unir-powerpoint", make_ctx("unir-powerpoint", [_deck(tmp_path / "a.pptx", "Uno"), path]))
    assert err.value.detail == f"file_damaged:{bad}.pptx"


def test_one_file_is_not_enough(make_ctx, tmp_path):
    with pytest.raises(ToolError) as err:
        run("unir-powerpoint", make_ctx("unir-powerpoint", [_deck(tmp_path / "a.pptx", "Uno")]))
    assert (err.value.code, err.value.detail) == (ErrorCode.INVALID_OPTIONS, "merge_one")


@needs_lo
def test_old_and_opendocument_files(make_ctx, tmp_path):
    import subprocess

    source = _deck(tmp_path / "vieja.pptx", "Antigua")
    for ext in ("ppt", "odp"):
        subprocess.run(["soffice", f"-env:UserInstallation=file://{tmp_path}/perfil", "--headless", "--convert-to", ext, "--outdir", tmp_path, source],
                       check=True, capture_output=True, timeout=120)
    new, _ = _merge(make_ctx, [_deck(tmp_path / "a.pptx", "Uno"), tmp_path / "vieja.ppt", tmp_path / "vieja.odp"])
    assert len(new.slides) == 3
    assert all(any("Antigua" in s.text_frame.text for s in slide.shapes if s.has_text_frame) for slide in list(new.slides)[1:])
