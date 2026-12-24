"""MIDI como los que hay por ahí (midi-a-mp3 y midi-a-wav): cabeceras raras, notas que nadie cierra, silencios y volúmenes."""
from __future__ import annotations

import struct
import wave
from pathlib import Path

import pytest

from core.errors import ToolError
from core.settings import get_settings
from contexto import make_ctx, run  # noqa: F401  (fixture)
from muestras_midi import PPQ, chunk, meta, midi, name, notes, track

SONG = notes([60, 62, 64, 65, 67, 69, 71, 72])  # 8 negras a 120: 4 s
CLEAN = midi(track(SONG))
needs_fluidsynth = pytest.mark.skipif(not (Path(get_settings().FLUIDSYNTH_BIN).is_file() and Path(get_settings().SOUNDFONT).is_file()),
                                      reason="sin FluidSynth o FluidR3_GM")


def play(make_ctx, tmp_path: Path, data: bytes, file: str = "pieza.mid"):  # noqa: F811
    """El WAV que da la herramienta, como matriz de -1 a 1, y sus muestras por segundo."""
    np = pytest.importorskip("numpy")
    (tmp_path / file).write_bytes(data)
    out = run("midi-a-wav", make_ctx("midi-a-wav", [tmp_path / file]))
    with wave.open(out[0]["path"]) as w:
        assert w.getnchannels() == 2 and w.getsampwidth() == 2
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, 2) / 32768, w.getframerate()


def loud(sound, rate: int, start: float, end: float) -> float:
    """El volumen medio entre dos segundos, en dB."""
    import numpy as np

    return 10 * float(np.log10(np.square(sound[int(start * rate):int(end * rate)]).mean() + 1e-12))


@needs_fluidsynth
@pytest.mark.parametrize("data", [
    pytest.param(b"RIFF" + struct.pack("<I", len(CLEAN) + 12) + b"RMIDdata" + struct.pack("<I", len(CLEAN)) + CLEAN, id="de-windows-rmi"),
    pytest.param(CLEAN[:14] + chunk(b"XFIH", b"yamaha!!") + CLEAN[14:], id="bloque-de-yamaha"),
    pytest.param(midi(track(SONG, end=False)), id="pista-sin-final"),
    pytest.param(midi(track([(tick * 1000 // 960, m) for tick, m in SONG]), division=0xE728), id="tiempos-en-fotogramas"),
    pytest.param(CLEAN + bytes(100), id="ceros-detras"),
])
def test_unusual_but_valid_files_sound_whole(make_ctx, tmp_path, data):  # noqa: F811
    sound, rate = play(make_ctx, tmp_path, data)
    assert 5 < len(sound) / rate < 8.5
    assert all(loud(sound, rate, k / 2 + 0.05, k / 2 + 0.4) > -40 for k in range(8)), "falta alguna nota"


@needs_fluidsynth
def test_volume_is_neither_clipped_nor_too_low(make_ctx, tmp_path):  # noqa: F811
    np = pytest.importorskip("numpy")
    band = [e for ch in range(16) if ch != 9 for e in [(0, bytes([0xB0 | ch, 7, 127])), (0, bytes([0xC0 | ch, 56 + ch % 8]))]
            + [x for p in (48, 55, 60, 64, 67, 72) for x in notes([p] * 4, channel=ch, velocity=127)]]
    whisper = [(0, b"\xb0\x07\x32"), *notes([60, 62, 64, 65], velocity=20)]
    for data in (midi(track(band)), midi(track(whisper))):
        sound, rate = play(make_ctx, tmp_path, data)
        peak = float(np.abs(sound).max())
        assert 0.8 < peak < 0.95, "el pico va a -1 dB"
        assert loud(sound, rate, 0, 2) > -30


@needs_fluidsynth
def test_a_few_loud_hits_do_not_leave_the_rest_low(make_ctx, tmp_path):  # noqa: F811
    hits = [e for i in (0, 12) for p in (36, 38, 49, 57) for e in notes([p], 0.25, i, channel=9, velocity=127)]
    pad = [(0, b"\xc0\x30"), (0, b"\xb0\x07\x46"), *notes([60, 64, 62, 65, 60, 64, 62, 65], 2, velocity=70)]
    sound, rate = play(make_ctx, tmp_path, midi(track(hits + pad)))
    assert loud(sound, rate, 1, 5) > -31 and float(abs(sound).max()) < 0.95


@needs_fluidsynth
def test_silence_after_the_last_note_is_cut_and_the_one_before_the_first_is_kept(make_ctx, tmp_path):  # noqa: F811
    sound, rate = play(make_ctx, tmp_path, midi(track(notes([60, 64, 67], start=8), rest=PPQ * 240)))  # dos minutos detrás
    assert 7 < len(sound) / rate < 10
    assert loud(sound, rate, 0, 3.9) < -65 and loud(sound, rate, 4, 5) > -40
    assert loud(sound, rate, len(sound) / rate - 0.1, len(sound) / rate) < -60, "la última nota no se corta en seco"


@needs_fluidsynth
def test_a_note_nobody_closes_does_not_sound_until_the_end(make_ctx, tmp_path):  # noqa: F811
    organ = [(0, b"\xc0\x13"), *notes([48], closed=False), *notes([60, 64], start=1), *notes([72], start=20)]
    sound, rate = play(make_ctx, tmp_path, midi(track(organ)))
    assert loud(sound, rate, 0.1, 0.5) > -40 and loud(sound, rate, 5, 9) < -60 and loud(sound, rate, 10.1, 10.4) > -40


@needs_fluidsynth
def test_every_track_sounds_even_when_there_are_more_than_the_engine_reads(make_ctx, tmp_path):  # noqa: F811
    sound, rate = play(make_ctx, tmp_path, midi(*(track(notes([60 + i % 12], 0.25, start=i / 4)) for i in range(160))))
    assert 20 < len(sound) / rate < 24 and loud(sound, rate, 18, 19.8) > -40


def test_mp3_and_score_also_reject_a_midi_without_notes(make_ctx, tmp_path):  # noqa: F811
    path = tmp_path / "ajustes.mid"
    path.write_bytes(midi(track([(0, name("Ajustes")), (0, b"\xc0\x05"), (960, b"\xb0\x07\x64")])))
    settings = get_settings()
    for tool, engine in (("midi-a-wav", settings.FLUIDSYNTH_BIN), ("midi-a-mp3", settings.FLUIDSYNTH_BIN), ("midi-a-pdf", settings.MSCORE_BIN)):
        if Path(engine).is_file():
            with pytest.raises(ToolError) as err:
                run(tool, make_ctx(tool, [path]))
            assert err.value.detail == "midi_no_notes", tool


def test_a_cut_file_is_an_error_and_not_half_a_song():
    from tools.av.midifile import read

    whole = midi(track(SONG), track(notes([48, 55], 4, channel=1)))
    for size in range(14, len(whole) - 4):
        with pytest.raises(ToolError) as err:
            read(whole[:size])
        assert err.value.code == "CORRUPT_FILE", size


def test_clean_midi_keeps_the_music():
    from tools.av.midifile import read, write

    tempo = [(0, meta(0x51, (600_000).to_bytes(3, "big"))), (4 * PPQ, meta(0x51, (300_000).to_bytes(3, "big")))]
    song = read(midi(track(tempo), track(SONG), track(notes([36] * 8, channel=9))))
    assert song.notes == 16 and song.seconds() == pytest.approx(4 * 0.6 + 4 * 0.3, abs=0.01)
    for merge in (False, True):
        again = read(write(song, merge=merge))
        assert again.notes == 16 and again.seconds() == pytest.approx(song.seconds()) and len(again.tracks) == (1 if merge else 3)
    # El final de una nota repetida es de la última: no se inventan otros por el camino.
    legato = read(midi(track([(0, b"\x90\x3c\x5a"), (480, b"\x90\x3c\x5a"), (490, b"\x80\x3c\x00"), (960, b"\x80\x3c\x00")])))
    assert len(legato.tracks[0]) == 4 and legato.end == 960
