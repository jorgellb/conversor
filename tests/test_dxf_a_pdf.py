"""DXF y DWG a PDF (D-407): que se vea en papel blanco, a escala, y una página por presentación."""
from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.errors import ErrorCode, ToolError, message
from contexto import make_ctx, run  # noqa: F401  (fixture)

ezdxf = pytest.importorskip("ezdxf")

from tools.media import dxf  # noqa: E402

OPTIONS = {"papel": "A4", "orientacion": "auto", "monocromo": False, "margenes_mm": 10, "contenido": "todo", "escala": "ajustar", "unidad": "auto"}


def _plan(units: int = 6):
    """Una habitación de 10 × 7 m."""
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = units
    doc.modelspace().add_lwpolyline([(0, 0), (10, 0), (10, 7), (0, 7)], close=True)
    return doc


def _sheets(doc, tmp_path: Path, **options):
    path = tmp_path / "plano.dxf"
    doc.saveas(path)
    return dxf.sheets(path, SimpleNamespace(**(OPTIONS | options)))


def _strokes(svg: str) -> set[str]:
    return set(re.findall(r"stroke: (#[0-9a-f]{6})", svg))


def _width_mm(sheet) -> float:
    """Lo que ocupa a lo ancho el primer trazo, en milímetros del papel."""
    box = float(re.search(r'viewBox="0 0 (\d+)', sheet.svg)[1])
    x, xs = 0.0, []
    for command, a in re.findall(r"([Ml]) (-?\d+) -?\d+", re.search(r'<path d="([^"]+)"', sheet.svg)[1]):
        x = float(a) if command == "M" else x + float(a)
        xs.append(x)
    return (max(xs) - min(xs)) * sheet.width / box


def test_what_was_white_on_white_is_seen(tmp_path):
    doc = _plan()
    doc.modelspace().add_line((0, 0), (10, 7), dxfattribs={"layer": "capa que no está en la tabla"})
    doc.modelspace().add_line((0, 7), (10, 0), dxfattribs={"true_color": 0xFFFFFF})
    done, _seen, _unit = _sheets(doc, tmp_path)
    assert _strokes(done[0].svg) == {"#000000"}


def test_light_lines_are_darkened_but_not_what_is_over_a_dark_area(tmp_path):
    assert dxf.on_paper("#ff0000") == "#ff0000" and dxf.on_paper("#ffffff80") == "#00000080"
    yellow = dxf.on_paper("#ffff00")
    assert yellow[1:3] == yellow[3:5] and yellow[5:] == "00" and 0x80 < int(yellow[1:3], 16) < 0xD0
    doc = _plan()
    space = doc.modelspace()
    space.add_hatch(color=5).paths.add_polyline_path([(6, 3), (9, 3), (9, 5), (6, 5)])
    space.add_line((7, 4), (8, 4), dxfattribs={"true_color": 0xFFFFFF})
    space.add_line((1, 1), (2, 1), dxfattribs={"color": 2})
    done, _seen, _unit = _sheets(doc, tmp_path)
    assert _strokes(done[0].svg) == {"#000000", "#ffffff", yellow}


def test_a_scale_is_exact(tmp_path):
    for options, millimetres in (({"escala": "1:50"}, 200), ({"escala": "1:20", "papel": "A2"}, 500), ({"escala": "1:100", "unidad": "ft"}, 30.48)):
        done, _seen, assumed = _sheets(_plan(), tmp_path, **options)
        assert _width_mm(done[0]) == pytest.approx(millimetres, abs=0.1) and assumed is None
    assert _sheets(_plan(0), tmp_path, escala="1:1")[2] == "mm"
    with pytest.raises(ToolError) as error:
        _sheets(_plan(), tmp_path, escala="1:20")
    text = message(error.value.code, "es", error.value.detail)
    assert error.value.code == ErrorCode.INVALID_OPTIONS and "1:20" in text and "500 × 350 mm" in text and "A4" in text


def _with_layouts():
    doc = _plan()
    first = doc.layouts.get("Layout1")
    first.page_setup(size=(420, 297), margins=(10, 10, 10, 10), units="mm")
    first.add_text("CAJETÍN", height=5, dxfattribs={"color": 1}).set_placement((300, 10))
    first.add_viewport(center=(200, 140), size=(200, 140), view_center_point=(5, 3.5), view_height=7)
    empty = doc.layouts.new("Vacía")
    empty.page_setup(size=(210, 297), margins=(0, 0, 0, 0), units="mm")
    return doc


def test_each_layout_is_a_page_on_its_own_paper(tmp_path):
    done, _seen, _unit = _sheets(_with_layouts(), tmp_path)
    assert [(s.width, s.height) for s in done] == [(297, 210), (420, 297)]
    assert _width_mm(done[0]) == pytest.approx(190 / 7 * 10, abs=0.1)  # manda el alto: 210 mm menos los márgenes
    assert "#ff0000" in done[1].svg and "#ff0000" not in done[0].svg
    page = dxf.to_html(done)
    assert "@page p0{size:297mm 210mm" in page and "@page p1{size:420" in page
    classes = [set(re.findall(r'class="(\w+)"', part)) for part in page.split('<div id="p')[1:]]
    assert classes[0] and classes[1] and not classes[0] & classes[1]
    assert all(f".{name} {{" in page for name in classes[0] | classes[1])
    assert len(_sheets(_with_layouts(), tmp_path, contenido="modelo")[0]) == 1
    assert _sheets(_with_layouts(), tmp_path, contenido="presentaciones")[0][0].width == 420
    with pytest.raises(ToolError) as error:
        _sheets(_plan(), tmp_path, contenido="presentaciones")
    assert error.value.detail == "plan_no_layouts"


def test_windows_whose_state_was_not_saved_are_drawn(tmp_path):
    doc = _with_layouts()
    layout = doc.layouts.get("Layout1")
    for vp in layout.query("VIEWPORT"):
        vp.dxf.status = vp.dxf.id = 0
    assert [vp.dxf.width for vp in dxf.windows(layout)] == [200]


def test_what_is_missing_is_said(tmp_path, make_ctx, monkeypatch):
    doc = _plan()
    doc.layers.add("GUÍAS").dxf.plot = 0
    space = doc.modelspace()
    space.add_line((0, 0), (99, 99), dxfattribs={"layer": "GUÍAS"})
    from PIL import Image

    photo = tmp_path / "foto.png"
    Image.new("RGB", (8, 8), "red").save(photo)
    space.add_image(doc.add_image_def(str(photo), (8, 8)), (1, 1), (2, 2))
    doc.saveas(tmp_path / "plano.dxf")
    sent = []
    monkeypatch.setattr(dxf.gotenberg, "chromium_html_files", lambda url, files, fields: sent.append(files[0][1].decode()) or b"%PDF-")
    out = run("dxf-a-pdf", make_ctx("dxf-a-pdf", [tmp_path / "plano.dxf"]))
    assert "GUÍAS" in out[0]["note"] and "foto.png" in out[0]["note"] and str(tmp_path) not in out[0]["note"]
    assert "<image" not in sent[0] and "@page{size:297mm 210mm" in sent[0]
    plain = _plan()
    plain.saveas(tmp_path / "limpio.dxf")
    assert "note" not in run("dxf-a-pdf", make_ctx("dxf-a-pdf", [tmp_path / "limpio.dxf"]))[0]


def test_an_empty_drawing_is_not_a_damaged_file(tmp_path):
    with pytest.raises(ToolError) as error:
        _sheets(ezdxf.new("R2010"), tmp_path)
    assert (error.value.code, error.value.detail) == (ErrorCode.UNSUPPORTED_FORMAT, "plan_empty")


def test_a_big_drawing_is_read_without_repairs_first(tmp_path, monkeypatch):
    from ezdxf import recover

    repaired = []
    original = recover.readfile
    monkeypatch.setattr(recover, "readfile", lambda path: repaired.append(path) or original(path))
    _sheets(_plan(), tmp_path)
    assert len(repaired) == 1
    monkeypatch.setattr(dxf, "BIG_BYTES", 0)
    _sheets(_plan(), tmp_path)
    assert len(repaired) == 1
    broken = tmp_path / "roto.dxf"  # con las coordenadas desordenadas solo lo abre la lectura que repara
    monkeypatch.setattr(ezdxf, "readfile", lambda path: (_ for _ in ()).throw(ezdxf.DXFStructureError("roto")))
    _plan().saveas(broken)
    assert len(dxf.read(broken).modelspace()) == 1 and len(repaired) == 2


def test_a_block_flattened_in_z_and_a_broken_element_do_not_stop_the_drawing(tmp_path, monkeypatch):
    doc = _plan()
    doc.blocks.new("TIRADOR").add_circle((0, 0), 1, dxfattribs={"color": 1})
    doc.blocks.new("PUERTA").add_blockref("TIRADOR", (0, 0), dxfattribs={"zscale": 7})
    doc.modelspace().add_blockref("PUERTA", (5, 5), dxfattribs={"zscale": 7})
    path = tmp_path / "plano.dxf"
    doc.saveas(path)
    text, changed = re.subn(r"( 43\n)7(\.0)?\n", r"\g<1>0.0\n", path.read_text(encoding="utf-8"))  # ezdxf no deja escribir un 0, pero sí leerlo
    path.write_text(text, encoding="utf-8")
    assert changed == 2
    options = SimpleNamespace(**OPTIONS)
    done, seen, _unit = dxf.sheets(path, options)
    assert "#ff0000" in _strokes(done[0].svg) and seen.broken == 0
    monkeypatch.setattr(dxf, "flat_blocks", lambda doc: None)
    done, seen, _unit = dxf.sheets(path, options)
    assert _strokes(done[0].svg) == {"#000000"} and seen.broken == 1
