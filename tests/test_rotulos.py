"""Subtítulos de una transcripción (D-428): cómo se unen las palabras de cada idioma y dónde se cortan. Sin modelo."""
import sys
import time
import types

import numpy as np
import pytest

from contexto import make_ctx  # noqa: F401
from tools.av import rotulos as r
from tools.av import transcribe as tr


def spoken(*pieces: str, each: float = 0.3) -> list[r.Word]:
    """Trozos como los da Whisper: el espacio, delante del que empieza palabra."""
    return r.units((i * each, (i + 1) * each - 0.02, p) for i, p in enumerate(pieces))


def lines(words: list[r.Word], width: int = 42) -> list[str]:
    return [line for cue in r.cues(words, width) for line in cue.lines]


@pytest.mark.parametrize("pieces, text", [
    ((" C", "'était", " un", " rendez", "-vous"), "C'était un rendez-vous"),
    ((" visite", " LibriVox", ".org", "."), "visite LibriVox.org."),
    ((" un", " 13", ",5", " %", " más"), "un 13,5 % más"),
    (("孫", "子", "兵", "法", " 這", "是", " Lib", "re", "Vox"), "孫子兵法 這是 LibreVox"),
    ((" 안녕", "하세요", " 여러분"), "안녕하세요 여러분"),
])
def test_pieces_join_as_they_are_written(pieces, text):
    words = spoken(*pieces)
    assert r.join(words) == text
    assert words[0].start == 0 and words[-1].end == pytest.approx(len(pieces) * 0.3 - 0.02)


def test_a_piece_of_a_word_is_never_left_alone():
    words = spoken(" Il", " fallait", " qu", "'il", " prenne", " rendez", "-vous")
    assert [w.text for w in words] == ["Il", "fallait", "qu'il", "prenne", "rendez-vous"]
    assert words[2].start == pytest.approx(0.6) and words[2].end == pytest.approx(1.18)


def test_scripts_without_spaces_are_cut_too():
    text = "リブリボックスの録音は全てパブリックドメインです。詳しくはサイトをご覧ください。"
    words = r.split(text)
    assert r.join(words) == text
    found = r.wrap(text, 42)
    assert found == ["リブリボックスの録音は全て", "パブリックドメインです。", "詳しくはサイトをご覧ください。"]
    assert not any(line[0] in r.NOT_FIRST for line in found)
    # Un ideograma ocupa el doble que una letra: 21 por línea, no 42.
    assert max(len(line) for line in r.wrap("孫" * 63, 42)) == 21
    assert r.columns("éa") == 2 and r.columns("e\u0301") == 1


def test_lines_break_where_the_sentence_breathes():
    text = "Cuando el temporal se hubo apaciguado, dispusieron el viaje hacia Flandes"
    assert r.wrap(text, 42) == ["Cuando el temporal se hubo apaciguado,", "dispusieron el viaje hacia Flandes"]
    # No se queda un artículo ni una preposición al final de la línea.
    for line in r.wrap("Capítulo segundo de la historia de la célebre reina de España", 42)[:-1]:
        assert line.split()[-1] not in r.WEAK
    assert r.wrap("où Passepartout est convaincu qu'il a enfin trouvé son idéal.", 42)[1].startswith("qu'il")


def test_no_cue_is_left_with_a_loose_word():
    sentence = "Capítulo segundo de la historia de la célebre reina de España, doña Juana, llamada vulgarmente la loca."
    items = r.cues(spoken(*(f" {w}" for w in sentence.split()), each=0.25))
    assert " ".join(line for c in items for line in c.lines) == sentence
    assert all(r.columns(" ".join(c.lines)) >= 25 and len(c.lines) <= 2 for c in items)
    assert all(a.end <= b.start for a, b in zip(items, items[1:]))


def test_a_cue_stays_long_enough_to_be_read():
    quick = " Esto se ha dicho muy deprisa y cuesta leerlo".split()
    words = r.units((i * 0.1, i * 0.1 + 0.09, f" {w}") for i, w in enumerate(quick))
    [cue] = r.cues(words)
    assert cue.end - cue.start == pytest.approx(len(" ".join(quick)) / r.READING, abs=0.1)
    after = r.cues([*words, r.Word(2.5, 3, "Fin.")])
    assert after[0].end == pytest.approx(2.45)  # sin pisar el siguiente


def test_a_sentence_may_end_with_a_quote():
    assert r.ends_sentence("vale».") and r.ends_sentence("«¿Vale?»") and r.ends_sentence("です。") and not r.ends_sentence("vale,")


def test_long_unbroken_speech_is_quick():
    words = [r.Word(i * 0.3, i * 0.3 + 0.28, "palabra") for i in range(30_000)]
    begin = time.perf_counter()
    assert len(r.cues(words)) > 2000
    assert time.perf_counter() - begin < 10


def test_paragraphs_of_chinese_do_not_gain_spaces():
    assert tr.paragraphs([tr.Segment(0, 2, "這是第一句。"), tr.Segment(2.1, 4, "這是第二句。")]) == [(0, "這是第一句。這是第二句。")]
    assert tr.words_of(tr.Segment(1, 3, "孫子兵法"))[-1].end == pytest.approx(3)


# ——— La transcripción, con un modelo de mentira (D-428) ———

class Model:
    """Responde con lo que toca en cada llamada y apunta con qué se le ha llamado."""

    def __init__(self, *answers, languages=()):
        self.answers, self.languages, self.calls, self.heard = list(answers), list(languages), [], 0

    def transcribe(self, audio, **options):
        self.calls.append((len(audio) / tr.RATE, options))
        said = self.answers.pop(0)
        info = types.SimpleNamespace(language=options["language"] or "es", language_probability=0.9)
        return (types.SimpleNamespace(start=a, end=b, text=f" {t}", words=None) for a, b, t in said), info

    def detect_language(self, audio, language_detection_threshold):
        found = self.languages[self.heard]
        self.heard += 1
        return found[0][0], found[0][1], found


@pytest.fixture
def transcribe(make_ctx, monkeypatch, tmp_path):
    vad = types.ModuleType("faster_whisper.vad")
    vad.get_speech_timestamps = lambda audio: [{"start": 0, "end": len(audio)}] if audio.any() else []
    monkeypatch.setitem(sys.modules, "faster_whisper", types.ModuleType("faster_whisper"))
    monkeypatch.setitem(sys.modules, "faster_whisper.vad", vad)
    source = tmp_path / "voz.mp3"
    source.write_bytes(b"ID3")

    def call(model, seconds, language=None):
        monkeypatch.setattr(tr, "load_model", lambda *a: model)
        return tr.transcribe(make_ctx("transcribir-audio", [source]), np.ones(int(seconds * tr.RATE), np.int16), language, "small", words=False)

    return call


def test_a_loop_is_done_again_without_what_led_to_it(transcribe):
    model = Model([(0, 5, "Cuando el temporal se hubo"), (5, 8, "a P.P."), (8, 20, "P. P. P. P. P. P."), (20, 60, "nunca se pide")],
                  [(0, 4, "apaciguado, dispusieron el viaje."), (4, 30, "Fin.")])
    result = transcribe(model, 60, "es")
    assert [(s.start, s.text) for s in result.segments] == [(0, "Cuando el temporal se hubo"), (5, "apaciguado, dispusieron el viaje."), (9, "Fin.")]
    assert [round(seconds) for seconds, _ in model.calls] == [60, 55]


def test_a_song_that_really_repeats_is_kept(transcribe):
    chorus = [(i * 4, i * 4 + 4, "Ay, ay, ay, ay, canta y no llores.") for i in range(1, 9)]
    model = Model([(0, 4, "De la sierra morena"), *chorus], *([(a - 4, b - 4, t) for a, b, t in chorus] for _ in range(3)))
    result = transcribe(model, 40, "es")
    assert len(result.segments) == 9 and len(model.calls) == 2


@pytest.mark.parametrize("text, stuck", [("no, no, no, no", False), ("no, no, no, no, no", True), ("it's, it's, it's", False),
                                         ("Gracias por ver. Gracias por ver. Gracias por ver.", True), ("謝謝。謝謝。謝謝。謝謝。", True),
                                         ("uno dos tres cuatro uno dos tres cinco uno dos", False)])
def test_what_counts_as_a_loop(text, stuck):
    assert (tr.stuck_at([tr.Segment(0, 1, "Hola."), tr.Segment(1, 9, text)]) == 1) is stuck


def test_a_foreign_introduction_does_not_decide_the_language(transcribe):
    english, spanish = [("en", 0.98), ("es", 0.01)], [("es", 0.97), ("pt", 0.02)]
    model = Model([(0, 5, "Hola.")], languages=[english, *[spanish] * 7])
    result = transcribe(model, 600)
    assert (result.language, result.others) == ("es", ["en"]) and 0.8 < result.probability < 0.9
    assert model.calls[0][1]["language"] == "es" and model.calls[0][1]["multilingual"] is True


def test_similar_languages_are_not_mixed_up(transcribe):
    model = Model([(0, 5, "Hola.")], languages=[[("gl", 0.55), ("es", 0.4)], *[[("es", 0.9), ("gl", 0.08)]] * 7])
    result = transcribe(model, 600)
    assert (result.language, result.others) == ("es", []) and model.calls[0][1]["multilingual"] is False
    # Con el idioma elegido no se escucha nada antes, y en una nota corta lo decide el modelo.
    chosen = Model([(0, 5, "Hola.")])
    assert transcribe(chosen, 600, "ca").language == "ca" and chosen.heard == 0
    short = Model([(0, 5, "Hola.")])
    assert transcribe(short, 20).probability == 0.9 and short.calls[0][1]["language"] is None
