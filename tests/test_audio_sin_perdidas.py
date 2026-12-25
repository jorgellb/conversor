"""Editar un audio no le quita nada que no se haya pedido (D-431): bits, tasa, contraste, capítulos ni el propio sonido."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from contexto import make_ctx, run  # noqa: F401 - fixture compartida
from core.errors import ToolError
from tools.av import formato
from tools.av.audio import Chapter, moved

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg no instalado")

RATE = 48000


def _ffmpeg(*args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *args], input=data, capture_output=True, check=True).stdout if data is None else \
        subprocess.run(["ffmpeg", "-v", "error", *args], input=data, capture_output=True, check=True).stdout


def _save(path: Path, sound: np.ndarray, *codec: str) -> Path:
    channels = 1 if sound.ndim == 1 else sound.shape[1]
    _ffmpeg("-f", "f32le", "-ar", str(RATE), "-ac", str(channels), "-i", "pipe:0", *codec, "-y", str(path), data=sound.astype("<f4").tobytes())
    return path


def _sound(path) -> np.ndarray:
    return np.frombuffer(_ffmpeg("-i", str(path), "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"), "<f4")


def _stream(path) -> dict:
    out = json.loads(_probe("-show_entries", "stream=codec_name,sample_fmt,bit_rate,bits_per_sample,bits_per_raw_sample,sample_rate,channels", path))
    return {**out["streams"][0], "bits": formato.bits_of(out["streams"][0])}


def _probe(*args) -> bytes:
    return subprocess.run(["ffprobe", "-v", "error", *map(str, args), "-of", "json"], capture_output=True, check=True).stdout


def _voice(seconds: float, level: float = 0.1, seed: int = 1) -> np.ndarray:
    """Ruido con altibajos, como el habla: no se repite, así que un corte solo encaja en su sitio."""
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    noise = np.convolve(rng.standard_normal(n), np.ones(24) / 24, "same")
    beat = np.interp(np.arange(n), np.arange(0, n + RATE, RATE // 4), rng.uniform(0.3, 1, n // (RATE // 4) + 5)[: len(np.arange(0, n + RATE, RATE // 4))])
    return level * noise / noise.std() * beat


def _loudness(path) -> tuple[float, float]:
    err = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", str(path), "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    end = err[err.rindex("Summary:"):]
    return float(re.search(r"\bI:\s+(-?[\d.]+)", end)[1]), float(re.search(r"Peak:\s+(-?[\d.]+)", end)[1])


@pytest.mark.parametrize(("name", "codec", "kept"), [
    ("a.wav", ["-c:a", "pcm_s24le"], ("pcm_s24le", 24)), ("b.wav", ["-c:a", "pcm_f32le"], ("pcm_f32le", 32)),
    ("c.aiff", ["-c:a", "pcm_s24be"], ("pcm_s24be", 24)), ("d.m4a", ["-c:a", "alac", "-sample_fmt", "s32p"], ("alac", 24)),
    ("e.flac", ["-c:a", "flac", "-sample_fmt", "s16"], ("flac", 16)), ("f.wav", ["-c:a", "pcm_s16le"], ("pcm_s16le", 16))])
@pytest.mark.parametrize(("tool", "options"), [("cortar-audio", {"inicio": "0:01", "fin": "0:03"}), ("normalizar-volumen", {}),
                                               ("cambiar-velocidad-audio", {"velocidad": 1.5})])
def test_lossless_stays_lossless_with_its_bits(make_ctx, tmp_path, tool, options, name, codec, kept):
    out = _stream(run(tool, make_ctx(tool, [_save(tmp_path / name, _voice(4), *codec)], options))[0]["path"])
    assert (out["codec_name"], out["bits"]) == kept and out["sample_rate"] == str(RATE)


def test_an_exact_cut_has_the_same_samples(make_ctx, tmp_path):
    src = _save(tmp_path / "a.wav", _voice(4), "-c:a", "pcm_s24le")
    out = run("cortar-audio", make_ctx("cortar-audio", [src], {"inicio": "0:01", "fin": "0:03"}))[0]
    assert np.array_equal(_sound(out["path"]), _sound(src)[RATE:3 * RATE]) and out["note"] is None


@pytest.mark.parametrize(("name", "codec"), [("a.mp3", ["-c:a", "libmp3lame", "-b:a", "320k"]), ("b.m4a", ["-c:a", "aac", "-b:a", "96k"]),
                                             ("c.aac", ["-c:a", "aac", "-b:a", "96k"]), ("d.opus", ["-c:a", "libopus", "-b:a", "16k"]),
                                             ("e.ogg", ["-c:a", "libvorbis", "-q:a", "3"]), ("f.wma", ["-c:a", "wmav2", "-b:a", "96k"])])
def test_a_plain_cut_copies_the_original_sound(make_ctx, tmp_path, name, codec):
    src = _save(tmp_path / name, _voice(12), *codec)
    out = run("cortar-audio", make_ctx("cortar-audio", [src], {"inicio": "0:04,2", "fin": "0:09,7"}))[0]
    assert out["note"] == "Cortado sin volver a comprimir: el sonido es el original."
    whole, cut = _sound(src), _sound(out["path"])
    # Dónde cae: lo pedido entra entero, con unas centésimas de más como mucho.
    piece, around = cut[RATE:2 * RATE], whole[int(4.2 * RATE):int(7 * RATE)]
    found = int(np.argmax(np.correlate(around, piece, "valid")))
    offset = (found - RATE) / RATE
    assert -0.08 < offset < 0.002 and 5.499 < offset + len(cut) / RATE < 5.6
    same = whole[int(4.2 * RATE) + found:][: len(piece)]
    if not name.endswith(("m4a", "aac")):  # el AAC rellena los agudos con ruido al azar
        assert np.abs(same - piece).max() < 1e-3
    assert np.corrcoef(same, piece)[0, 1] > 0.99


def test_a_cut_that_changes_the_sound_encodes_it_with_enough_quality(make_ctx, tmp_path):
    loud = _save(tmp_path / "a.mp3", _voice(5), "-c:a", "libmp3lame", "-b:a", "320k")
    note = _save(tmp_path / "b.opus", _voice(5), "-c:a", "libopus", "-b:a", "16k")
    options = {"inicio": "0:01", "fin": "0:04", "fundido_entrada": 0.5}
    out = run("cortar-audio", make_ctx("cortar-audio", [loud], options))[0]
    assert out["note"] is None and int(_stream(out["path"])["bit_rate"]) == 320_000
    small = Path(run("cortar-audio", make_ctx("cortar-audio", [note], options))[0]["path"])
    assert small.stat().st_size < 15_000  # antes, a 96 kbps fijos, un trozo pesaba más que la nota entera


def test_volume_uses_a_single_gain_and_says_the_truth(make_ctx, tmp_path):
    # Mucho contraste: `loudnorm` lo comprimía aunque ningún pico se saliera.
    tone = np.sin(2 * np.pi * 440 * np.arange(12 * RATE) / RATE)
    src = _save(tmp_path / "a.wav", tone * np.where(np.arange(12 * RATE) < 8 * RATE, 0.004, 0.04), "-c:a", "pcm_f32le")
    out = run("normalizar-volumen", make_ctx("normalizar-volumen", [src]))[0]
    before, after = _sound(src), _sound(out["path"])
    gain = after[1000:-1000] / np.where(np.abs(before[1000:-1000]) > 1e-3, before[1000:-1000], np.nan)
    assert np.nanstd(gain) < 1e-3 * np.nanmean(gain)
    assert abs(_loudness(out["path"])[0] + 16) < 0.2 and out["note"].endswith("a −16 LUFS.")


def test_a_few_knocks_do_not_keep_a_quiet_voice_quiet(make_ctx, tmp_path):
    voice = _voice(12, 0.01)
    for at in (2, 6, 10):
        voice[at * RATE:at * RATE + 200] = 0.95 * np.sign(np.sin(np.arange(200)))
    src = _save(tmp_path / "a.wav", voice, "-c:a", "pcm_s16le")
    out = run("normalizar-volumen", make_ctx("normalizar-volumen", [src]))[0]
    loud, peak = _loudness(out["path"])
    assert loud > -17.5 and peak < -1
    told = float(re.search(r"a −([\d,]+) LUFS", out["note"])[1].replace(",", "."))
    assert abs(told + loud) < 1  # lo que dice la nota es lo que mide


def test_dense_sound_is_not_crushed_and_it_says_so(make_ctx, tmp_path):
    rng = np.random.default_rng(3)
    dense = np.where(rng.random(8 * RATE) < 0.002, 0.9, 0.002) * rng.choice([-1, 1], 8 * RATE)  # picos por todas partes
    src = _save(tmp_path / "a.wav", dense, "-c:a", "pcm_s16le")
    out = run("normalizar-volumen", make_ctx("normalizar-volumen", [src], {"objetivo": "-14"}))[0]
    loud, peak = _loudness(out["path"])
    assert peak < -1 and loud < -15 and "No llega a −14" in out["note"]


def test_silence_is_said_and_a_silent_track_does_not_stop_a_join(make_ctx, tmp_path):
    silence = _save(tmp_path / "nada.wav", np.zeros(2 * RATE), "-c:a", "pcm_s16le")
    with pytest.raises(ToolError, match="audio_silence"):
        run("normalizar-volumen", make_ctx("normalizar-volumen", [silence]))
    with pytest.raises(ToolError, match="audio_too_short"):
        run("normalizar-volumen", make_ctx("normalizar-volumen", [_save(tmp_path / "clic.wav", _voice(0.2), "-c:a", "pcm_s16le")]))
    # Al unir, cada pista a su nivel: la floja y la fuerte acaban igual.
    soft = _save(tmp_path / "floja.wav", _voice(4, 0.005), "-c:a", "pcm_s24le")
    loud = _save(tmp_path / "fuerte.mp3", np.stack([_voice(4, 0.2, seed=2)] * 2, 1), "-c:a", "libmp3lame")
    out = run("unir-audios", make_ctx("unir-audios", [soft, silence, loud], {"normalizar": True, "salida": "mismo"}))[0]
    stream, sound = _stream(out["path"]), _sound(out["path"])
    assert (stream["codec_name"], stream["channels"], stream["sample_rate"]) == ("pcm_s24le", 2, str(RATE))
    levels = [20 * np.log10(sound[a * RATE:b * RATE].std()) for a, b in ((0, 4), (6, 10))]
    assert abs(levels[0] - levels[1]) < 3.5  # el mono se mide con un canal y el estéreo con dos: 3 dB


def _chapters(path) -> list[tuple[float, str]]:
    return [(round(float(c["start_time"]), 1), c.get("tags", {}).get("title", "")) for c in json.loads(_probe("-show_chapters", path))["chapters"]]


@pytest.mark.parametrize("ext", ["mp3", "m4a"])
def test_chapters_keep_their_title_and_their_place(make_ctx, tmp_path, ext):
    plain = _save(tmp_path / f"plano.{ext}", _voice(12), "-c:a", "libmp3lame" if ext == "mp3" else "aac")
    marks = tmp_path / "marcas.txt"
    marks.write_text(";FFMETADATA1\n" + "".join(f"[CHAPTER]\nTIMEBASE=1/1\nSTART={a}\nEND={b}\ntitle={t}\n" for a, b, t in
                                                ((0, 4, "Entrada"), (4, 8, "¿Y luego\\; qué\\=?"), (8, 12, "Cierre"))), encoding="utf-8")
    src = tmp_path / f"podcast.{ext}"
    _ffmpeg("-i", str(plain), "-i", str(marks), "-map", "0:a", "-map_chapters", "1", "-c", "copy", "-y", str(src))
    title = "¿Y luego; qué=?"
    assert _chapters(src) == [(0, "Entrada"), (4, title), (8, "Cierre")]

    def after(tool, **options):
        return _chapters(run(tool, make_ctx(tool, [src], options))[0]["path"])

    assert after("normalizar-volumen") == [(0, "Entrada"), (4, title), (8, "Cierre")]
    assert after("cambiar-velocidad-audio", velocidad=2) == [(0, "Entrada"), (2, title), (4, "Cierre")]
    for options in ({}, {"fundido_salida": 0.5}):  # copiando y recodificando
        cut = after("cortar-audio", inicio="0:02", fin="0:07", **options)
        assert [t for _, t in cut] == ["Entrada", title] and cut[0][0] == 0 and abs(cut[1][0] - 2) <= 0.1
    if ext == "m4a":
        assert after("m4a-a-mp3") == [(0, "Entrada"), (4, title), (8, "Cierre")]


def test_a_song_cut_without_compressing_keeps_its_cover(make_ctx, tmp_path):
    from PIL import Image

    picture = tmp_path / "c.jpg"
    Image.new("RGB", (300, 300), (200, 40, 40)).save(picture)
    plain = _save(tmp_path / "x.mp3", _voice(6), "-c:a", "libmp3lame")
    src = tmp_path / "cancion.mp3"
    _ffmpeg("-i", str(plain), "-i", str(picture), "-map", "0:a", "-map", "1:v", "-c", "copy", "-disposition:v", "attached_pic",
            "-metadata", "artist=Ana", "-metadata", "title=Señal", "-metadata", "comment=privado", "-y", str(src))
    out = run("cortar-audio", make_ctx("cortar-audio", [src], {"inicio": "0:02", "fin": "0:05"}))[0]
    data = json.loads(_probe("-show_entries", "format_tags:stream=codec_type:stream_disposition=attached_pic", out["path"]))
    assert "sin volver a comprimir" in out["note"] and [s["codec_type"] for s in data["streams"]] == ["audio", "video"]
    assert data["format"]["tags"]["artist"] == "Ana" and "comment" not in data["format"]["tags"]


def test_al_unir_cada_pista_puede_ser_un_capitulo_y_los_que_traia_se_conservan(make_ctx, tmp_path):
    """D-445: el nombre del archivo no entra en el audio si no se pide."""
    plain, one, two = tmp_path / "Libro.mp3", tmp_path / "Prólogo.mp3", tmp_path / "Epílogo.mp3"
    for path, seconds in ((plain, 6), (one, 3), (two, 2)):
        _ffmpeg("-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-ar", "44100", "-y", str(path))
    marks = tmp_path / "marcas.txt"
    marks.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=4000\ntitle=Uno\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=4000\nEND=6000\ntitle=Dos\n")
    book = tmp_path / "Con capítulos.mp3"
    _ffmpeg("-i", str(plain), "-i", str(marks), "-map", "0:a", "-map_chapters", "1", "-c", "copy", "-y", str(book))

    def joined(files, **options):
        return [(round(t), title) for t, title in _chapters(run("unir-audios", make_ctx("unir-audios", files, options))[0]["path"])]

    assert joined([one, two]) == []
    assert joined([one, two], capitulos=True, pausa=2) == [(0, "Prólogo"), (5, "Epílogo")]
    assert joined([one, two], capitulos=True, fundido_cruzado=1) == [(0, "Prólogo"), (2, "Epílogo")]
    assert joined([one, book, two]) == [(3, "Uno"), (7, "Dos")]
    assert joined([one, book, two], capitulos=True) == [(0, "Prólogo"), (3, "Uno"), (7, "Dos"), (9, "Epílogo")]


def test_rates_and_chapters_without_ffmpeg():
    lossy = {"codec_name": "mp3", "sample_rate": "44100", "channels": 2}
    assert formato.mp3({**lossy, "kbps": 128})[1][-1] == "160k" and formato.mp3({**lossy, "kbps": 320})[1][-1] == "320k"
    assert formato.mp3({**lossy, "sample_rate": "8000", "channels": 1, "kbps": 100})[1][-1] == "64k"  # no admite más
    assert formato.mp3({"codec_name": "flac", "bits_per_raw_sample": "24", "kbps": 2000})[1][-2:] == ["-q:a", "2"]
    assert formato.same("wav", {"codec_name": "adpcm_ms"})[1] == ["-c:a", "pcm_s16le"]
    assert formato.same("ogg", {"codec_name": "opus", "kbps": 24, "channels": 1})[1][:2] == ["-c:a", "libopus"]
    assert formato.same("amr", {"codec_name": "amrnb"}) is None
    parts = [Chapter(0, 10, "a"), Chapter(10, 20, "b"), Chapter(20, 30, "c")]
    assert moved(parts, 12, 10, 2) == [Chapter(0, 4, "b"), Chapter(4, 5, "c")]
