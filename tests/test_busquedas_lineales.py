"""Un texto hecho a mala idea no ocupa un proceso: las búsquedas crecen con el tamaño del archivo, no con su cuadrado (D-364).

Cada caso tardaba entre varios segundos y horas. Se mide CPU, no reloj, para que no dependa de lo cargada que esté la máquina.
"""
from __future__ import annotations

import time

import pytest

N = 60_000


def _ranges(text):
    from core.options import parse_page_ranges

    with pytest.raises(ValueError, match="range_invalid"):
        parse_page_ranges(text, 10)


def _total(text):
    from tools.utils.facturas.desde_pdf import TOTAL_RE

    assert TOTAL_RE.findall(text) == []


def _duration(text):
    from tools.mesh.gcode_tools import _duration

    assert _duration(text) is None


def _sentences(text):
    from tools.av.lectura import paragraphs

    paragraphs([text])


def _end(text):
    from tools.av.lectura import _end_mark

    _end_mark(text)


def _css(text):
    from tools.office.chromium_a_pdf import _CSS_URL_RE

    assert _CSS_URL_RE.search(text) is None


def _vtt(text):
    from tools.subs import VTT_SETTINGS

    assert VTT_SETTINGS.search(text) is None


def _braces(text):
    from types import SimpleNamespace

    from tools.utils.subtitulos import cue_text

    assert cue_text(SimpleNamespace(text=text), None, keep_tags=False)


def _gcode(text):
    from tools.mesh.gcode import split_gcode

    split_gcode(f"; prusaslicer_config = begin\n;{text}\n; prusaslicer_config = end\n".encode())


@pytest.mark.parametrize(("run", "text"), [
    (_ranges, "1" * N + "x"), (_ranges, "1" + " " * N + "x"), (_ranges, "1-" + " " * N + "x"),
    (_total, "total" + " " * N + "x"), (_total, "total " * (N // 6)),
    (_duration, "1" * N + "x"), (_duration, "1 " * (N // 2)),
    (_sentences, "Índice " + "." * N + "x"), (_sentences, "p" + " " * N + "x"), (_sentences, "." + '"' * N + "x"),
    (_end, '"' * N + "x"),
    (_css, "url(" * (N // 4)), (_css, "url(" + " " * N), (_css, "url(a" + " " * N),
    (_vtt, "-->" * (N // 3)),
    (_braces, "{" * N), (_braces, "{\\a" * (N // 3)),
    (_gcode, "a" + " " * N + "b"), (_gcode, " " * N + "a"),
], ids=lambda v: v.__name__.strip("_") if callable(v) else repr(v[:8]))
def test_hostile_text_takes_linear_time(run, text):
    started = time.process_time()
    run(text)
    assert time.process_time() - started < 1.5


def test_the_same_things_are_still_found():
    from tools.av.lectura import SENTENCE_END, _end_mark
    from tools.mesh.gcode import split_gcode
    from tools.mesh.gcode_tools import _duration as duration
    from tools.office.chromium_a_pdf import _CSS_URL_RE
    from tools.subs import VTT_SETTINGS
    from tools.utils.facturas.desde_pdf import TOTAL_RE

    for text, amount in (("TOTAL: 121,00 €", "121,00"), ("Total factura" + " " * 90 + "1.210,50 €", "1.210,50"),
                         ("Importe total = € 45", "45"), ("total EUR 12.30", "12.30"), ("Total 99", "99")):
        assert TOTAL_RE.findall(text) == [amount]
    assert duration("1d 2h 3m 4s") == 93784 and duration("12m 5s") == 725 and duration("90") == 90
    assert [m.group(0) for m in SENTENCE_END.finditer("Sí... No. «Qué?» Bueno")] == ["... ", ". ", "?» "]
    assert _end_mark("¿Vienes?»") == "?" and _end_mark("¡Ya!\"") == "!"
    found = [m["url"] for m in _CSS_URL_RE.finditer("url(a.png) url( 'b c.png' ) url(\"data:image/png;base64,AA==\") url( d.png )")]
    assert [u.strip() for u in found] == ["a.png", "b c.png", "data:image/png;base64,AA==", "d.png"]
    assert VTT_SETTINGS.search("00:01.000 --> 00:02.000 align:start") and not VTT_SETTINGS.search("00:01.000 --> 00:02.000\nHola")
    doc = split_gcode(b"; prusaslicer_config = begin\n; layer_height = 0.2\n; notes = a = b\n; vacia =\n; prusaslicer_config = end\n")
    assert doc.slicer_meta == [("layer_height", "0.2"), ("notes", "a = b"), ("vacia", "")]


def test_page_ranges_do_not_drop_a_number_in_silence():
    from core.options import parse_page_ranges

    assert parse_page_ranges(" 2 - 4 , 7, 9 -, - 1", 10) == [1, 2, 3, 6, 8, 9, 0]
    for bad in ("2 4", "1-3 5", "-", "3-2", "0"):
        with pytest.raises(ValueError, match="range_invalid"):
            parse_page_ranges(bad, 10)
    started = time.process_time()
    assert len(parse_page_ranges("1-5000," * 300, 5000)) == 5000
    assert time.process_time() - started < 1.5


@pytest.mark.parametrize(("text", "total"), [
    ("Total 1234,56 €", 1234.56), ("Total 1.234,56 €", 1234.56), ("TOTAL 1 234,56 €", 1234.56), ("Total 1\u202f234,56 €", 1234.56),
    ("Total: 1234.56", 1234.56), ("Total 1,234.56", 1234.56), ("Total 12.345.678,90", 12345678.9), ("Total 1.234 €", 1234.0),
    ("Total 12.30", 12.3), ("Total 21 % 121,00", None),
])
def test_invoice_total_is_read_whole(text, total):
    """«1234,56», sin punto de millares, se leía como 123, y el IVA de «Total 21 %», como el total."""
    from tools.utils.facturas.desde_pdf import rules

    assert rules(text)[1] == ([] if total is None else [f"total:{total}"])
