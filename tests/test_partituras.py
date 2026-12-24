"""MusicXML y MIDI a PDF con partituras como las que exportan los programas: página, cabecera, letra, partes y nombres."""
from __future__ import annotations

import unicodedata
import zipfile
from pathlib import Path

import pytest

from core.errors import ToolError
from core.settings import get_settings
from contexto import make_ctx, run  # noqa: F401  (fixture)
from muestras_midi import PPQ, meta, midi, name, notes, track

needs_mscore = pytest.mark.skipif(not Path(get_settings().MSCORE_BIN).is_file(), reason="sin MuseScore 3")
LETTER = """<defaults><scaling><millimeters>7</millimeters><tenths>40</tenths></scaling><page-layout><page-height>1596</page-height><page-width>1234</page-width>
<page-margins type="both"><left-margin>80</left-margin><right-margin>80</right-margin><top-margin>80</top-margin><bottom-margin>80</bottom-margin></page-margins></page-layout></defaults>"""
ATTRIBUTES = """<attributes><divisions>4</divisions><key><fifths>0</fifths></key><time><beats>4</beats><beat-type>4</beat-type></time>
<clef><sign>G</sign><line>2</line></clef></attributes>"""


def note(step: str = "C", duration: int = 16, kind: str = "whole", extra: str = "", lyric: str = "") -> str:
    words = f"<lyric><syllabic>single</syllabic><text>{lyric}</text></lyric>" if lyric else ""
    return f"<note><pitch><step>{step}</step><octave>5</octave></pitch><duration>{duration}</duration>{extra}<voice>1</voice><type>{kind}</type>{words}</note>"


def score(measures: list[str], head: str = "", part: str = '<score-part id="P1"><part-name>Piano</part-name></score-part>', body: str = '<part id="P1">{}</part>') -> str:
    music = "".join(f'<measure number="{i + 1}">{ATTRIBUTES if not i else ""}{m}</measure>' for i, m in enumerate(measures))
    return f'<?xml version="1.0" encoding="UTF-8"?><score-partwise version="3.1">{head}<part-list>{part}</part-list>{body.format(music)}</score-partwise>'


def credit(text: str, x: int, y: int, size: int, kind: str = "") -> str:
    said = f"<credit-type>{kind}</credit-type>" if kind else ""
    return f'<credit page="1">{said}<credit-words default-x="{x}" default-y="{y}" font-size="{size}" justify="center" valign="top">{text}</credit-words></credit>'


def plain(text: str) -> str:
    """Sin espacios ni tildes sueltas: MuseScore separa las letras y escribe la tilde aparte."""
    return "".join(c for c in unicodedata.normalize("NFC", text) if not c.isspace())


def convert(make_ctx, tool: str, path: Path):  # noqa: F811
    """El PDF y el texto de su primera página."""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(run(tool, make_ctx(tool, [path]))[0]["path"])
    return pdf, plain(pdf[0].get_textpage().get_text_range())


def engrave(make_ctx, tmp_path: Path, data: str | bytes, file: str = "obra.musicxml"):  # noqa: F811
    (tmp_path / file).write_bytes(data.encode() if isinstance(data, str) else data)
    return convert(make_ctx, "musicxml-a-pdf", tmp_path / file)


def box(pdf, text: str) -> tuple[float, float, float, float]:
    """Dónde está un texto en la primera página: izquierda, abajo, derecha y arriba."""
    page = pdf[0].get_textpage()
    letters = [(i, c) for i in range(page.count_chars()) for c in unicodedata.normalize("NFD", page.get_text_range(i, 1)) if not c.isspace() and not unicodedata.combining(c)]
    wanted = "".join(c for c in unicodedata.normalize("NFD", text) if not c.isspace() and not unicodedata.combining(c))
    at = "".join(c for _i, c in letters).find(wanted)
    assert at >= 0, f"no está «{text}»"
    boxes = [page.get_charbox(i) for i, _c in letters[at:at + len(wanted)]]
    return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)


@needs_mscore
def test_page_size_title_subtitle_and_composer_as_in_the_file(make_ctx, tmp_path):  # noqa: F811
    head = LETTER + credit("Nocturno", 617, 1500, 24, "title") + credit("para piano solo", 617, 1430, 14, "subtitle") + credit("Ana Ruiz", 1150, 1370, 11, "composer")
    pdf, _text = engrave(make_ctx, tmp_path, score([note()] * 4, head))
    width, height = pdf[0].get_size()
    assert (round(width), round(height)) == (612, 792), "es de tamaño carta"
    title, subtitle, composer = box(pdf, "Nocturno"), box(pdf, "para piano solo"), box(pdf, "Ana Ruiz")
    assert title[1] > subtitle[3] and subtitle[1] > composer[1], "uno debajo de otro, sin pisarse"
    assert composer[0] > width / 2 and abs((title[0] + title[2]) / 2 - width / 2) < 15


@needs_mscore
def test_mxl_made_on_a_mac_or_without_its_index(make_ctx, tmp_path):  # noqa: F811
    path = tmp_path / "obra.mxl"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("obra.xml", score([note(lyric="Mar")]))
        zf.writestr("__MACOSX/._obra.xml", b"\0\x05\x16\x07\0\x02\0\0Mac OS X        ")
    assert "Mar" in convert(make_ctx, "musicxml-a-pdf", path)[1]


@needs_mscore
def test_instrument_change_is_only_written_when_there_is_one(make_ctx, tmp_path):  # noqa: F811
    def sounds(first: str, second: str) -> str:
        declared = "".join(f'<score-instrument id="{i}"><instrument-name>{n}</instrument-name></score-instrument>' for i, n in (("I1", first), ("I2", second)))
        music = [note(extra=""), note("D")]
        music = [m.replace("<voice>", f'<instrument id="I{i + 1}"/><voice>') for i, m in enumerate(music)]
        return score(music, part=f'<score-part id="P1"><part-name>Madera</part-name>{declared}</score-part>')

    text = engrave(make_ctx, tmp_path, sounds("Piano 1", "Piano 2"))[1]
    assert "change" not in text.lower() and "Madera" not in text.replace("Madera", "", 1)
    text = engrave(make_ctx, tmp_path, sounds("Flauta", "Oboe"))[1]
    assert "Oboe" in text and "change" not in text.lower()


@needs_mscore
@pytest.mark.parametrize("body", [
    pytest.param("<part>{}</part>", id="parte-sin-nombre"),
    pytest.param('<part id="P1">{0}</part><part id="P9">{0}</part>', id="parte-que-no-esta-en-la-lista"),
])
def test_parts_that_crash_musescore(make_ctx, tmp_path, body):  # noqa: F811
    assert "Mar" in engrave(make_ctx, tmp_path, score([note(lyric="Mar")], body=body))[1]


def test_a_score_without_bars_says_so(tmp_path):
    from tools.office.musicxml import rewrite

    path = tmp_path / "vacia.musicxml"
    path.write_text(score([], body='<part id="P1"/>'), encoding="utf-8")
    with open(path, "rb") as stream, pytest.raises(ToolError) as err:
        rewrite(stream, tmp_path / "salida.musicxml", 100)
    assert err.value.detail == "musicxml_empty"


@needs_mscore
def test_timewise_and_utf16_scores_come_out_whole(make_ctx, tmp_path):  # noqa: F811
    measures = "".join(f'<measure number="{i + 1}"><part id="P1">{ATTRIBUTES if not i else ""}{note(lyric=w)}</part></measure>' for i, w in enumerate(("Mar", "Sol", "Luz")))
    timewise = ('<?xml version="1.0"?><score-timewise version="3.1"><part-list><score-part id="P1"><part-name>Voz</part-name></score-part></part-list>'
                f"{measures}</score-timewise>")
    text = engrave(make_ctx, tmp_path, timewise)[1]
    assert all(w in text for w in ("Mar", "Sol", "Luz"))
    wide = score([note(lyric="Ñandú")]).replace("UTF-8", "UTF-16").encode("utf-16")
    assert "Ñandú" in engrave(make_ctx, tmp_path, wide, "ancha.musicxml")[1]


@needs_mscore
def test_line_breaks_that_do_not_fit_are_dropped(make_ctx, tmp_path):  # noqa: F811
    """Con sus saltos, cada línea del archivo ocupa dos y media: páginas a medias y casi el doble de hojas."""
    dense = "".join(note(s, 1, "16th") for s in "CDEFGABCDEFGABCD")
    measures = [('<print new-page="yes"/>' if i and i % 40 == 0 else '<print new-system="yes"/>' if i and i % 5 == 0 else "") + dense for i in range(120)]
    pdf, _text = engrave(make_ctx, tmp_path, score(measures, LETTER))
    assert len(pdf) <= 5


def test_other_xml_files_of_the_mxl_cannot_bring_entities(tmp_path):
    from types import SimpleNamespace

    from tools.office.partitura import _checked

    path = tmp_path / "obra.mxl"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("obra.xml", score([note()]))
        zf.writestr("parte.xml", '<?xml version="1.0"?><!DOCTYPE s [<!ENTITY x SYSTEM "file:///etc/passwd">]><score-partwise>&x;</score-partwise>')
    with pytest.raises(ToolError) as err:
        _checked(SimpleNamespace(path=path, name=path.name, ext="mxl"), tmp_path / "salida.musicxml")
    assert err.value.detail == "xml_entities"


@needs_mscore
@pytest.mark.parametrize(("encoding", "title", "part"), [("latin-1", "Canción de cuña", "Violín I"), ("cp850", "Canción de cuña", "Violín I"), ("utf-8", "Canción — cuña", "Violín I"),
                                                         ("shift-jis", "さくらさくら", "ピアノ"), ("cp1251", "Подмосковные вечера", "Скрипка"), ("gb18030", "月亮代表我的心", "小提琴"), ("cp949", "아리랑 아리랑 아라리요", "바이올린")])
def test_midi_title_and_names_in_their_encoding(make_ctx, tmp_path, encoding, title, part):  # noqa: F811
    (tmp_path / "pieza.mid").write_bytes(midi(track([(0, name(title, encoding))]), track([(0, name(part, encoding)), *notes([60, 62, 64, 65])]),
                                              track([(0, name("Cello")), (0, b"\xc1\x2a"), *notes([48, 43], 2, channel=1)])))
    pdf, text = convert(make_ctx, "midi-a-pdf", tmp_path / "pieza.mid")
    assert plain(title) in text and plain(part) in text and "\ufffd" not in text and "Cello,Cello" not in text
    assert box(pdf, title)[1] > box(pdf, part)[3], "el título va arriba"


@needs_mscore
def test_karaoke_words_go_under_their_notes(make_ctx, tmp_path):  # noqa: F811
    words = [meta(1, t.encode("latin-1")) for t in ("@KMIDI KARAOKE FILE", "@LSPAN", "@TLa niña", "@TAnónimo")]
    sung = [(i * PPQ + (7 if i == 2 else 0), meta(1, s.encode("latin-1"))) for i, s in enumerate(["\\Duér", "me", "te ", "ni", "ña", "/mi", "a"])]
    (tmp_path / "nana.kar").write_bytes(midi(track([(0, name("Words")), *((0, w) for w in words), *sung]), track([(0, name("Melody")), *notes([60, 62, 64, 65, 67, 69, 71])])))
    pdf, text = convert(make_ctx, "midi-a-pdf", tmp_path / "nana.kar")
    for word in ("La niña", "Anónimo", "Duér-", "me-", "te", "ni-", "ña", "mi-"):
        assert plain(word) in text, word
    assert "@" not in text and "/" not in text and "\\" not in text
    assert box(pdf, "Duér-")[2] < box(pdf, "ni-")[0]


@needs_mscore
def test_a_comment_is_not_lyrics(make_ctx, tmp_path):  # noqa: F811
    (tmp_path / "pieza.mid").write_bytes(midi(track([(0, meta(1, b"Sequenced with ACME")), *notes([60, 62, 64, 65])])))
    assert "ACME" not in convert(make_ctx, "midi-a-pdf", tmp_path / "pieza.mid")[1]


def test_key_signature_of_the_tempo_track_reaches_the_staves():
    from tools.av.midifile import for_score, read

    flat = (0, meta(0x59, b"\xfd\x00"))
    song = for_score(read(midi(track([flat]), track(notes([36] * 4, channel=9)), track(notes([60, 62, 63, 65])))))
    assert flat in song.tracks[2] and flat not in song.tracks[1]
    song = for_score(read(midi(track([(0, meta(0x59, b"\0\0"))]), track(notes([60, 62, 63, 65])))))  # do mayor: puede ser solo la de fábrica
    assert not any(m[:2] == b"\xff\x59" for _tick, m in song.tracks[1])


@needs_mscore
def test_midi_files_musescore_alone_cannot_open(make_ctx, tmp_path):  # noqa: F811
    from muestras_midi import chunk

    melody = [(0, name("Paseo")), *notes([60, 62, 64, 65])]
    whole = midi(track(melody))
    for n, data in enumerate((midi(track(melody, end=False)), whole[:14] + chunk(b"XFIH", b"yamaha!!") + whole[14:])):
        (tmp_path / f"pieza{n}.mid").write_bytes(data)
        assert "Paseo" in convert(make_ctx, "midi-a-pdf", tmp_path / f"pieza{n}.mid")[1]
