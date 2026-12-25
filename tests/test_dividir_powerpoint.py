"""dividir-powerpoint (D-485): cada archivo lleva sus diapositivas tal como estaban y nada de las demás."""
from __future__ import annotations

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
from pptx.util import Inches  # noqa: E402

LO = Path("/usr/lib/libreoffice/program")
needs_lo = pytest.mark.skipif(not (shutil.which("soffice") and any(LO.glob("libsdlo.so"))), reason="LibreOffice con Impress no instalado")
P14 = 'xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main"'
P = 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _picture(colour: str) -> io.BytesIO:
    data = io.BytesIO()
    Image.new("RGB", (40, 30), colour).save(data, "PNG")
    data.seek(0)
    return data


def _deck(path: Path, *titles: str, pictures: tuple[str, ...] = (), notes: bool = False) -> Path:
    d = pptx.Presentation()
    for n, title in enumerate(titles):
        s = d.slides.add_slide(d.slide_layouts[1])
        s.shapes.title.text, s.placeholders[1].text = title, f"Texto de {title}"
        if n < len(pictures):
            s.shapes.add_picture(_picture(pictures[n]), Inches(1), Inches(1))
        if notes:
            s.notes_slide.notes_text_frame.text = f"Notas de {title}"
    d.save(path)
    return path


def _edit(path: Path, changes: dict | None = None, added: dict[str, str] | None = None) -> None:
    """Cambia partes (con una función) y añade otras."""
    with zipfile.ZipFile(path) as zf:
        parts = {n: zf.read(n) for n in zf.namelist()}
    for part, change in (changes or {}).items():
        parts[part] = change(parts[part].decode()).encode()
    parts |= {n: x.encode() for n, x in (added or {}).items()}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in parts.items():
            zf.writestr(name, data)


def _related(kind: str, target: str, i: str = "rId99", base: str = REL):
    return lambda x: x.replace("</Relationships>", f'<Relationship Id="{i}" Type="{base}/{kind}" Target="{target}"/></Relationships>')


def _typed(**parts: str):
    kind = "application/vnd.openxmlformats-officedocument.presentationml"
    return lambda x: x.replace("</Types>", "".join(f'<Override PartName="/ppt/{n.replace("__", "/")}.xml" ContentType="{kind}.{k}+xml"/>'
                                                   for n, k in parts.items()) + "</Types>")


def _split(make_ctx, path: Path, **options) -> list[dict]:
    return run("dividir-powerpoint", make_ctx("dividir-powerpoint", [path], options))


def _decks(out: list[dict]) -> list[list[str]]:
    return [[s.shapes.title.text for s in pptx.Presentation(o["path"]).slides] for o in out if o["name"].endswith(".pptx")]


def _all(out: dict) -> bytes:
    """Todo lo que lleva un archivo, descomprimido."""
    with zipfile.ZipFile(out["path"]) as zf:
        return b"\n".join(n.encode() + b"\n" + zf.read(n) for n in zf.namelist())


def _xml(out: dict, part: str) -> str:
    with zipfile.ZipFile(out["path"]) as zf:
        return zf.read(part).decode()


def _slide(out: dict) -> str:
    with zipfile.ZipFile(out["path"]) as zf:
        return zf.read(next(n for n in zf.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))).decode()


def _error(make_ctx, path: Path, **options) -> str:
    with pytest.raises(ToolError) as err:
        _split(make_ctx, path, **options)
    assert err.value.code == ErrorCode.INVALID_OPTIONS
    return err.value.detail


# --- El reparto ---


def test_each_slide_into_its_own_file(make_ctx, tmp_path):
    out = _split(make_ctx, _deck(tmp_path / "curso.pptx", "Uno", "Dos", "Tres", notes=True))
    assert [o["name"] for o in out] == ["curso-1.pptx", "curso-2.pptx", "curso-3.pptx", "curso-dividido.zip"]
    assert _decks(out) == [["Uno"], ["Dos"], ["Tres"]]
    assert out[0]["note"] == "3 diapositivas en 3 archivos."
    assert pptx.Presentation(out[1]["path"]).slides[0].notes_slide.notes_text_frame.text == "Notas de Dos"


def test_every_so_many_and_in_equal_parts(make_ctx, tmp_path):
    deck = _deck(tmp_path / "a.pptx", *"ABCDEFG")
    assert _decks(_split(make_ctx, deck, modo="cada", diapositivas=3)) == [list("ABC"), list("DEF"), ["G"]]
    assert _decks(_split(make_ctx, deck, modo="partes", partes=2)) == [list("ABCD"), list("EFG")]
    assert len(_decks(_split(make_ctx, deck, modo="partes", partes=50))) == 7


def test_the_slides_chosen(make_ctx, tmp_path):
    deck = _deck(tmp_path / "a.pptx", *"ABCDEF")
    out = _split(make_ctx, deck, modo="rangos", rangos="1-2; 5, 4-, 2")
    assert [o["name"] for o in out[:-1]] == ["a-1-2.pptx", "a-5.pptx", "a-4-6.pptx", "a-2.pptx"]
    assert _decks(out) == [list("AB"), ["E"], list("DEF"), ["B"]]
    [one] = _split(make_ctx, deck, modo="rangos", rangos="3-4")  # sacar unas cuantas: un archivo y sin ZIP
    assert _decks([one]) == [list("CD")] and one["note"] == "2 diapositivas en un archivo."
    assert _error(make_ctx, deck, modo="rangos", rangos=" , ") == "split_ranges"
    assert _error(make_ctx, deck, modo="rangos", rangos="1-2, x").startswith("range_invalid:x")
    assert _error(make_ctx, deck, modo="rangos", rangos="9").startswith("range_empty:6")


def _sectioned(path: Path, *sections: tuple[str, list[int]]) -> None:
    inside = "".join(f'<p14:section name="{name}" id="{{6E1B5C1C-0000-4000-A000-00000000000{n}}}"><p14:sldIdLst>'
                     + "".join(f'<p14:sldId id="{i}"/>' for i in ids) + "</p14:sldIdLst></p14:section>" for n, (name, ids) in enumerate(sections))
    own = f'<p:extLst><p:ext uri="{{521415D9-36F7-43E2-AB2F-B90AF26B5E84}}"><p14:sectionLst {P14}>{inside}</p14:sectionLst></p:ext></p:extLst></p:presentation>'
    _edit(path, {"ppt/presentation.xml": lambda x: re.sub(r"(<p:extLst>.*</p:extLst>)?\s*</p:presentation>", own, x, flags=re.S)})


def test_each_section_into_its_own_file(make_ctx, tmp_path):
    deck = _deck(tmp_path / "a.pptx", *"ABCD")
    assert _error(make_ctx, deck, modo="secciones") == "split_no_sections"
    _sectioned(deck, ("Inicio", [256]), ("Vacía", []), ("Datos: 2026/27", [257, 259]))  # la C no está en ninguna
    out = _split(make_ctx, deck, modo="secciones")
    assert [o["name"] for o in out[:-1]] == ["a-1 Inicio.pptx", "a-2 Datos 2026 27.pptx"]
    assert _decks(out) == [["A"], list("BCD")]
    assert re.findall(r'<p14:section name="([^"]+)"', _xml(out[0], "ppt/presentation.xml")) == ["Inicio"]
    assert re.findall(r'<p14:sldId id="(\d+)"', _xml(out[1], "ppt/presentation.xml")) == ["257", "259"]


def test_nothing_to_split(make_ctx, tmp_path):
    assert _error(make_ctx, _deck(tmp_path / "a.pptx", "Sola")) == "split_one_slide"
    assert _error(make_ctx, _deck(tmp_path / "b.pptx")) == "split_no_slides"
    [out] = _split(make_ctx, _deck(tmp_path / "c.pptx", "A", "B"), modo="cada", diapositivas=10)
    assert "no había nada que dividir" in out["note"]


def test_too_many_files(make_ctx, tmp_path):
    deck = _deck(tmp_path / "a.pptx", "A", "B")
    with pytest.raises(ToolError) as err:
        _split(make_ctx, deck, modo="rangos", rangos=",".join(["1"] * 501))
    assert (err.value.code, err.value.detail) == (ErrorCode.LIMIT_EXCEEDED, "split_parts:501>500")


# --- Nada de las demás ---


def test_nothing_of_the_other_slides_travels_hidden(make_ctx, tmp_path):
    deck = _deck(tmp_path / "a.pptx", "Pública", "Reservada", pictures=("red", "blue"), notes=True)
    names = '<TitlesOfParts><vt:vector size="1" baseType="lpstr"><vt:lpstr>Reservada</vt:lpstr></vt:vector></TitlesOfParts>'
    ns = 'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"'
    _edit(deck, {"ppt/_rels/presentation.xml.rels": lambda x: _related("changesInfo", "changesInfos/changesInfo1.xml", "rId98")(
                     _related("customXml", "../customXml/item1.xml", "rId97")(x))},
          {"ppt/changesInfos/changesInfo1.xml": "<c>Reservada, por Luis</c>", "customXml/item1.xml": "<d>Reservada</d>",
           "docProps/app.xml": f'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" {ns}><Slides>2</Slides>{names}</Properties>'})
    out = _split(make_ctx, deck)
    first, second = _all(out[0]), _all(out[1])
    assert "Pública".encode() in first and b"Reservada" not in first
    assert "Pública".encode() not in second
    pictures = [sum(n.startswith("ppt/media/") for n in zipfile.ZipFile(o["path"]).namelist()) for o in out[:2]]
    assert pictures == [1, 1]
    assert "<Slides>1</Slides>" in _xml(out[0], "docProps/app.xml")


def test_only_who_commented_these_slides(make_ctx, tmp_path):
    deck = _deck(tmp_path / "a.pptx", "A", "B", "C")
    author = '<p:cmAuthor id="{}" name="{}" initials="X" lastIdx="1" clrIdx="0"/>'
    said = '<p:cmLst ' + P + '><p:cm authorId="{}" dt="2026-01-01T00:00:00" idx="1"><p:pos x="1" y="1"/><p:text>Hola</p:text></p:cm></p:cmLst>'
    _edit(deck, {"[Content_Types].xml": _typed(commentAuthors="commentAuthors", comments__comment1="comments", comments__comment2="comments"),
                 "ppt/_rels/presentation.xml.rels": _related("commentAuthors", "commentAuthors.xml"),
                 "ppt/slides/_rels/slide1.xml.rels": _related("comments", "../comments/comment1.xml"),
                 "ppt/slides/_rels/slide2.xml.rels": _related("comments", "../comments/comment2.xml")},
          {"ppt/commentAuthors.xml": f"<p:cmAuthorLst {P}>{author.format(0, 'Ana')}{author.format(1, 'Luis')}</p:cmAuthorLst>",
           "ppt/comments/comment1.xml": said.format(0), "ppt/comments/comment2.xml": said.format(1)})
    out = _split(make_ctx, deck)
    assert [re.findall(r'name="(Ana|Luis)"', _all(o).decode("utf-8", "replace")) for o in out[:3]] == [["Ana"], ["Luis"], []]
    assert b"commentAuthors" not in _all(out[2])


def test_only_the_designs_in_use(make_ctx, tmp_path):
    a, b = _deck(tmp_path / "a.pptx", "A"), _deck(tmp_path / "b.pptx", "B")
    _edit(b, {"ppt/theme/theme1.xml": lambda x: re.sub(r"(<a:accent1><a:srgbClr val=\")\w+", r"\g<1>123456", x)})
    [both] = run("unir-powerpoint", make_ctx("unir-powerpoint", [a, b]))
    out = _split(make_ctx, Path(both["path"]))
    for o, has in zip(out, (False, True), strict=False):
        assert len(re.findall(r"<p:sldMasterId ", _xml(o, "ppt/presentation.xml"))) == 1
        assert (b'val="123456"' in _all(o)) is has


def test_a_signature_that_would_not_be_valid_is_left_out(make_ctx, tmp_path):
    deck = _deck(tmp_path / "a.pptx", "A", "B")
    base = "http://schemas.openxmlformats.org/package/2006/relationships/digital-signature"
    _edit(deck, {"_rels/.rels": _related("origin", "_xmlsignatures/origin.sigs", base=base),
                 "[Content_Types].xml": lambda x: x.replace("</Types>", '<Default Extension="sigs" ContentType="application/vnd.openxmlformats-package.digital-signature-origin"/></Types>')},
          {"_xmlsignatures/origin.sigs": "", "_xmlsignatures/sig1.xml": "<Signature/>"})
    merged = run("unir-powerpoint", make_ctx("unir-powerpoint", [deck, _deck(tmp_path / "b.pptx", "C")]))
    for out in (*_split(make_ctx, deck)[:2], *merged):
        with zipfile.ZipFile(out["path"]) as zf:
            assert not [n for n in zf.namelist() if "signature" in n] and b"origin" not in zf.read("_rels/.rels")


# --- Lo que apuntaba a otra diapositiva ---


def test_links_that_can_follow_do_and_the_rest_go(make_ctx, tmp_path):
    d = pptx.Presentation(_deck(tmp_path / "a.pptx", "A", "B", "C"))
    d.slides[0].shapes.title.click_action.target_slide = d.slides[1]
    d.slides[1].shapes.title.click_action.target_slide = d.slides[2]
    d.save(tmp_path / "a.pptx")
    out = _split(make_ctx, tmp_path / "a.pptx", modo="cada", diapositivas=2)
    first = pptx.Presentation(out[0]["path"])
    assert first.slides[0].shapes.title.click_action.target_slide.shapes.title.text == "B"
    assert first.slides[1].shapes.title.click_action.action.name == "NONE"
    assert out[0]["note"] == "3 diapositivas en 2 archivos. Se han quitado 1 enlace(s) a diapositivas que están en otro archivo."


def test_a_menu_in_the_design_keeps_the_links_it_can(make_ctx, tmp_path):
    deck = _deck(tmp_path / "a.pptx", "A", "B")
    link = '<a:hlinkClick xmlns:r="{}" r:id="rId{}" action="ppaction://hlinksldjump"/></p:cNvPr>'
    _edit(deck, {"ppt/slideMasters/_rels/slideMaster1.xml.rels": lambda x: _related("slide", "../slides/slide1.xml", "rId91")(_related("slide", "../slides/slide2.xml", "rId92")(x)),
                 "ppt/slideMasters/slideMaster1.xml": lambda x: re.sub(r'(<p:cNvPr id="[23]"[^>]*)/>', lambda m, n=iter((91, 92)): f"{m[1]}>" + link.format(REL, next(n)), x)})
    out = _split(make_ctx, deck)
    for o, stays, gone in ((out[0], "rId91", "rId92"), (out[1], "rId92", "rId91")):
        text = _xml(o, "ppt/slideMasters/slideMaster1.xml")
        assert f'r:id="{stays}"' in text and f'r:id="{gone}"' not in text
        pptx.Presentation(o["path"])


def test_custom_shows_keep_their_slides(make_ctx, tmp_path):
    deck = _deck(tmp_path / "a.pptx", "A", "B", "C")
    ids = re.findall(r'<p:sldId [^>]*r:id="(\w+)"', zipfile.ZipFile(deck).read("ppt/presentation.xml").decode())
    shows = "".join(f'<p:custShow name="{name}" id="{n}"><p:sldLst>' + "".join(f'<p:sld r:id="{ids[k]}"/>' for k in slides) + "</p:sldLst></p:custShow>"
                    for n, (name, slides) in enumerate((("Corta", [0, 2]), ("Otra", [2]))))
    _edit(deck, {"ppt/presentation.xml": lambda x: x.replace("<p:defaultTextStyle", f"<p:custShowLst>{shows}</p:custShowLst><p:defaultTextStyle", 1),
                 "ppt/presProps.xml": lambda x: re.sub(r"<p:presentationPr([^>]*?)/?>.*", rf'<p:presentationPr\1><p:showPr><p:custShow id="1"/></p:showPr></p:presentationPr>', x, flags=re.S)})
    out = _split(make_ctx, deck)
    assert [re.findall(r'<p:custShow name="(\w+)"', _xml(o, "ppt/presentation.xml")) for o in out[:3]] == [["Corta"], [], ["Corta", "Otra"]]
    assert "custShowLst" not in _xml(out[1], "ppt/presentation.xml")
    assert ["sldAll" in _xml(o, "ppt/presProps.xml") for o in out[:3]] == [True, True, False]


def test_a_zoom_to_a_slide_that_is_gone_is_left_as_a_picture(make_ctx, tmp_path):
    deck = _deck(tmp_path / "a.pptx", "A", "B")
    zoom = ('<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:pslz="http://schemas.microsoft.com/office/powerpoint/2016/slidezoom">'
            '<mc:Choice Requires="pslz"><p:graphicFrame><pslz:sldZm><pslz:sldZmObj sldId="257" cId="0"/></pslz:sldZm></p:graphicFrame></mc:Choice>'
            '<mc:Fallback><p:sp><p:nvSpPr><p:cNvPr id="77" name="Imagen del zoom"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr/></p:sp></mc:Fallback></mc:AlternateContent>')
    _edit(deck, {"ppt/slides/slide1.xml": lambda x: x.replace("</p:spTree>", zoom + "</p:spTree>")})
    alone, whole = _split(make_ctx, deck)[0], _split(make_ctx, deck, modo="cada", diapositivas=2)[0]
    assert "sldZm" not in _slide(alone) and "AlternateContent" not in _slide(alone) and "Imagen del zoom" in _slide(alone)
    assert "sldZmObj" in _xml(whole, "ppt/slides/slide1.xml")


def test_hidden_slides_go_too_and_it_says_so(make_ctx, tmp_path):
    d = pptx.Presentation(_deck(tmp_path / "a.pptx", "A", "B", "C"))
    d.slides[1]._element.set("show", "0")
    d.save(tmp_path / "a.pptx")
    whole = _split(make_ctx, tmp_path / "a.pptx", modo="partes", partes=2)
    assert [s._element.get("show") for s in pptx.Presentation(whole[0]["path"]).slides] == [None, "0"]
    alone = _split(make_ctx, tmp_path / "a.pptx")
    assert pptx.Presentation(alone[1]["path"]).slides[0]._element.get("show") is None  # sola y oculta no se vería al proyectarla
    assert alone[0]["note"].endswith("Diapositivas ocultas que también van: 2.")


def test_the_slide_number_already_written_is_the_new_one(make_ctx, tmp_path):
    deck = _deck(tmp_path / "a.pptx", "A", "B")
    field = '<a:fld id="{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}" type="slidenum"><a:rPr lang="es-ES"/><a:t>2</a:t></a:fld>'
    _edit(deck, {"ppt/slides/slide2.xml": lambda x: x.replace("<a:r>", f"{field}<a:r>", 1)})
    assert re.search(r'type="slidenum">.*?<a:t>(\d+)', _slide(_split(make_ctx, deck)[1]))[1] == "1"


# --- Lo demás ---


def test_english(make_ctx, tmp_path):
    ctx = make_ctx("dividir-powerpoint", [_deck(tmp_path / "talk.pptx", "A", "B")])
    ctx.locale = "en"
    out = run("dividir-powerpoint", ctx)
    assert out[-1]["name"] == "talk-split.zip" and out[0]["note"] == "2 slides in 2 files."


@needs_lo
@pytest.mark.parametrize("ext", ["ppt", "odp"])
def test_old_and_opendocument_files(make_ctx, tmp_path, ext):
    import subprocess

    source = _deck(tmp_path / "vieja.pptx", "Primera", "Segunda")
    subprocess.run(["soffice", f"-env:UserInstallation=file://{tmp_path}/perfil", "--headless", "--convert-to", ext, "--outdir", tmp_path, source],
                   check=True, capture_output=True, timeout=120)
    out = _split(make_ctx, tmp_path / f"vieja.{ext}")
    assert [o["name"] for o in out[:2]] == ["vieja-1.pptx", "vieja-2.pptx"]
    for o, mine, other in ((out[0], "Primera", "Segunda"), (out[1], "Segunda", "Primera")):
        text = "".join(s.text_frame.text for s in pptx.Presentation(o["path"]).slides[0].shapes if s.has_text_frame)
        assert mine in text and other not in text
