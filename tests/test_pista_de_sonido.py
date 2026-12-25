"""De un vídeo con varias pistas de sonido se usa la que toca, y se dice cuál (D-436)."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from contexto import make_ctx, run  # noqa: F401 - fixture compartida
from tools.av import sonido
from tools.av import transcribe as tr

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg no instalado")
SPANISH, ENGLISH, DIRECTOR = 300, 900, 2000  # un tono por pista, para reconocerla en el resultado


def _ffmpeg(*args) -> None:
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


def _film(path: Path, main: int | None = None, codec: str = "aac") -> Path:
    """Tres pistas: español, inglés y los comentarios, también en inglés. `main`: la marcada como predeterminada."""
    tones = [x for hz in (SPANISH, ENGLISH, DIRECTOR) for x in ("-f", "lavfi", "-i", f"sine={hz}:d=3")]
    flags = [x for n in range(3) for x in (f"-disposition:a:{n}", "default" if n == main else "0")]
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=128x96:r=10:d=3", *tones, "-map", "0:v", "-map", "1:a", "-map", "3:a", "-map", "2:a", "-c:v", "mpeg4",
            "-c:a", codec, "-metadata:s:a:0", "language=spa", "-metadata:s:a:1", "language=eng", "-metadata:s:a:1", "title=Director's commentary",
            "-metadata:s:a:2", "language=eng", *flags, path)
    return path


def _tone(path) -> int:
    pcm = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    return _pitch(np.frombuffer(pcm, np.int16), 8000)


def _pitch(samples: np.ndarray, rate: int) -> int:
    spectrum = np.abs(np.fft.rfft(samples[rate // 2:rate // 2 + rate]))
    return round(int(np.argmax(spectrum[50:]) + 50) / 100) * 100


@needs_ffmpeg
def test_mp4_a_mp3_saca_la_principal_o_la_que_se_pide(make_ctx, tmp_path):
    film = _film(tmp_path / "peli.mkv", main=2)
    out = run("mp4-a-mp3", make_ctx("mp4-a-mp3", [film]))[0]
    assert _tone(out["path"]) == ENGLISH  # la predeterminada, que es la que suena al abrir el vídeo, y no la primera
    assert out["note"] == ("El vídeo tiene 3 pistas de sonido (1: español; 2: inglés, Director's commentary; 3: inglés) y se ha usado la 3. "
                           "Para otra, pon su número en «Pista de sonido».")
    out = run("mp4-a-mp3", make_ctx("mp4-a-mp3", [film], {"pista": 1, "normalizar": True}))[0]
    assert _tone(out["path"]) == SPANISH and "note" not in out
    out = run("mp4-a-mp3", make_ctx("mp4-a-mp3", [film], {"pista": 7}))[0]
    assert _tone(out["path"]) == ENGLISH and "solo tiene 3 pistas de sonido" in out["note"]


@needs_ffmpeg
@pytest.mark.parametrize("ext", ["mov", "mkv", "webm", "avi"])
def test_mp4_a_mp3_admite_los_demas_videos(make_ctx, tmp_path, ext):
    src = tmp_path / f"v.{ext}"
    codecs = {"webm": ["-c:v", "libvpx", "-c:a", "libopus"], "avi": ["-c:v", "mpeg4", "-c:a", "libmp3lame", "-b:a", "128k"]}.get(ext, ["-c:v", "mpeg4", "-c:a", "aac"])
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=128x96:r=10:d=3", "-f", "lavfi", "-i", "sine=900:d=3", *codecs, src)
    out = run("mp4-a-mp3", make_ctx("mp4-a-mp3", [src]))[0]
    assert out["name"] == "v.mp3" and _tone(out["path"]) == 900 and "note" not in out


@needs_ffmpeg
def test_el_mp3_de_un_avi_se_copia_si_no_pesa_mas_de_lo_pedido(make_ctx, tmp_path):
    src = tmp_path / "v.avi"
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=128x96:r=10:d=3", "-f", "lavfi", "-i", "sine=900:d=3", "-c:v", "mpeg4", "-c:a", "libmp3lame", "-b:a", "160k", src)

    def rate(calidad: str) -> int:
        path = run("mp4-a-mp3", make_ctx("mp4-a-mp3", [src], {"calidad": calidad}))[0]["path"]
        info = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=bit_rate", "-of", "json", path], capture_output=True, check=True).stdout
        return int(json.loads(info)["streams"][0]["bit_rate"])

    assert rate("320") == 160_000 and rate("128") == 128_000


@needs_ffmpeg
@pytest.mark.parametrize("idioma,options,heard", [("auto", {}, SPANISH), ("es", {}, SPANISH), ("en", {}, ENGLISH), ("fr", {}, SPANISH), ("en", {"pista": 2}, DIRECTOR)])
def test_transcribir_escucha_la_pista_del_idioma_elegido(make_ctx, tmp_path, monkeypatch, idioma, options, heard):
    pitches = []

    def fake(ctx, pcm, language, model, share=(0.0, 1.0), words=True):
        pitches.append(_pitch(np.asarray(pcm), tr.RATE))
        return tr.Transcript([tr.Segment(0, 1, "Hola.")], language or "es", 0.9, 3.0, model)

    monkeypatch.setattr(tr, "transcribe", fake)
    out = run("video-a-subtitulos", make_ctx("video-a-subtitulos", [_film(tmp_path / "peli.mkv")], {"idioma": idioma, **options}))[0]
    assert pitches == [heard]  # nunca los comentarios del director, salvo que se pidan
    assert ("3 pistas de sonido" in out["note"]) == ("pista" not in options)


def _track(index: int, language: str = "", title: str = "", key: str = "title", **flags) -> dict:
    return {"index": index, "codec_type": "audio", "tags": {**({"language": language} if language else {}), **({key: title} if title else {})}, "disposition": flags}


def test_una_sola_pista_no_dice_nada_y_los_nombres_de_relleno_no_salen():
    assert sonido.pick([_track(1, "spa")]).note == ""
    assert sonido.pick([_track(1, "spa")], number=1).note == ""
    assert sonido.pick([_track(1, "spa")], number=2).note == "El vídeo solo tiene una pista de sonido."
    tracks = [_track(1, "und", "SoundHandler", "handler_name"), _track(2, "ger", "Deutsch 5.1"), _track(4)]
    picked = sonido.pick(tracks, "en", hint="language")
    assert picked.map == "0:1"
    assert picked.note == "The video has 3 audio tracks (1: no name; 2: German, Deutsch 5.1; 3: no name) and number 1 was used. For another one, choose its language."
    assert sonido.pick(tracks, language="de").map == "0:2"
    # Un MKV de verdad: la principal no dice su idioma y los comentarios sí.
    assert sonido.pick([_track(1, default=1), _track(8, "eng", "Commentary")], language="en").map == "0:1"
    assert sonido.pick([_track(1, "spa", default=1), _track(8, "eng", "Commentary")], language="en").map == "0:8"
    assert sonido.pick([_track(1, "eng"), _track(2, "eng", default=1)], language="en").map == "0:2"
    assert sonido.pick([_track(1), _track(2)]).note.startswith("El vídeo tiene 2 pistas de sonido y se ha usado la 1.")
    assert sonido.pick([_track(n, "spa") for n in range(40)]).note.count("español") == 8  # con muchas, no se enumeran todas
