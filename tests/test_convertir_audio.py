"""convertir-audio (D-466) con FFmpeg real: todas las salidas, copia sin recodificar y sin inflar ni perder lo que traía."""
from __future__ import annotations

import dataclasses
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from contexto import make_ctx, run  # noqa: F401 - fixture compartida
from core.filetype import detect

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg no instalado")

SLUG = "convertir-audio"
ENCODE = {"mp3": ["-c:a", "libmp3lame", "-b:a", "192k"], "m4a": ["-c:a", "aac", "-b:a", "128k"], "wav": ["-c:a", "pcm_s16le"], "flac": ["-c:a", "flac", "-sample_fmt", "s16"],
          "ogg": ["-c:a", "libvorbis"], "opus": ["-c:a", "libopus", "-b:a", "96k"], "aiff": ["-c:a", "pcm_s16be", "-f", "aiff"],
          "aac": ["-c:a", "aac", "-f", "adts"], "wma": ["-c:a", "wmav2", "-f", "asf"]}
CODEC = {"mp3": "mp3", "m4a": "aac", "wav": "pcm_s16le", "flac": "flac", "ogg": "vorbis", "opus": "opus", "aiff": "pcm_s16be"}


def audio(path: Path, *codec: str, seconds: float = 3, layout: str = "stereo", rate: int = 44100, extra: tuple[str, ...] = ()) -> Path:
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", f"anoisesrc=d={seconds}:a=0.2:r={rate}", *extra,
                    "-af", f"aformat=channel_layouts={layout}", *(codec or ENCODE[path.suffix[1:]]), "-y", str(path)], check=True)
    return path


def info(path: str) -> dict:
    data = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration,bit_rate:format_tags:stream=codec_type,codec_name,sample_rate,channels"
                                      ",bits_per_raw_sample,bits_per_sample:stream_tags", "-of", "json", str(path)], capture_output=True, text=True, check=True).stdout)
    sound = next(s for s in data["streams"] if s["codec_type"] == "audio")
    return {"codec": sound["codec_name"], "channels": sound["channels"], "rate": int(sound["sample_rate"]), "seconds": float(data["format"]["duration"]),
            "bits": max(int(sound.get("bits_per_raw_sample") or 0), int(sound.get("bits_per_sample") or 0)), "kbps": int(data["format"]["bit_rate"]) / 1000,
            "tags": {k.lower(): v for k, v in {**sound.get("tags", {}), **data["format"].get("tags", {})}.items()}, "streams": len(data["streams"])}


def packets(path) -> bytes:
    return subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(path), "-map", "0:a:0", "-c", "copy", "-f", "md5", "-"], capture_output=True, check=True).stdout


def samples(path) -> bytes:
    return subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(path), "-map", "0:a:0", "-c:a", "pcm_s24le", "-f", "md5", "-"], capture_output=True, check=True).stdout


def one(make_ctx, src: Path, options: dict, locale: str = "es") -> tuple[dict, dict]:
    out = run(SLUG, dataclasses.replace(make_ctx(SLUG, [src], options), locale=locale))[0]
    return out, info(out["path"])


@pytest.mark.parametrize("target", list(CODEC))
@pytest.mark.parametrize("source", ["mp3", "wav", "m4a", "opus", "wma", "flac"])
def test_every_pair(make_ctx, tmp_path, source, target):
    src = audio(tmp_path / f"cancion.{source}")
    out, meta = one(make_ctx, src, {"formato": target})
    assert out["name"] == f"cancion.{target}" and meta["codec"] == CODEC[target] and meta["channels"] == 2 and abs(meta["seconds"] - 3) < 0.15
    assert detect(Path(out["path"]), target).ext == target
    if source == target:
        assert packets(out["path"]) == packets(src)


def test_the_sound_of_a_video_is_copied(make_ctx, tmp_path):
    video = ("-f", "lavfi", "-i", "testsrc=d=3:s=64x64:r=5", "-map", "0:a", "-map", "1:v")
    for name, codec, target in (("clip.mp4", ["-c:a", "aac", "-c:v", "mpeg4"], "m4a"), ("clip.webm", ["-c:a", "libopus", "-c:v", "libvpx"], "opus"),
                                ("clip.mkv", ["-c:a", "libvorbis", "-c:v", "mpeg4"], "ogg")):
        src = audio(tmp_path / name, *codec, extra=video)
        out, meta = one(make_ctx, src, {"formato": target})
        assert out["name"] == f"clip.{target}" and meta["streams"] == 1 and packets(out["path"]) == packets(src)
        assert out["note"] == "El sonido es el original, sin volver a comprimir."
    # Con otra cosa pedida ya no es una copia.
    out, meta = one(make_ctx, tmp_path / "clip.mp4", {"formato": "m4a", "canales": "mono"})
    assert meta["channels"] == 1 and out["note"] is None


def test_lossless_keeps_every_bit(make_ctx, tmp_path):
    src = audio(tmp_path / "master.wav", "-c:a", "pcm_s24le", rate=96000)
    for target in ("flac", "aiff"):
        out, meta = one(make_ctx, src, {"formato": target})
        assert meta["bits"] == 24 and meta["rate"] == 96000 and samples(out["path"]) == samples(src) and out["note"] is None


def test_lossless_from_a_compressed_file_is_honest(make_ctx, tmp_path):
    src = audio(tmp_path / "a.mp3")
    assert "pasar a FLAC no recupera" in one(make_ctx, src, {"formato": "flac"})[0]["note"]
    assert "turning it into WAV does not bring back" in one(make_ctx, src, {"formato": "wav"}, "en")[0]["note"]


def test_a_small_voice_note_is_not_inflated(make_ctx, tmp_path):
    src = audio(tmp_path / "nota.opus", "-c:a", "libopus", "-b:a", "16k", layout="mono", seconds=10)
    for target in ("mp3", "m4a", "ogg"):
        _, meta = one(make_ctx, src, {"formato": target, "calidad": "alta"})
        assert meta["kbps"] < 75 and meta["channels"] == 1


def test_quality_changes_the_size(make_ctx, tmp_path):
    src = audio(tmp_path / "a.wav", seconds=10)
    for target in ("mp3", "m4a", "ogg", "opus"):
        kbps = [one(make_ctx, src, {"formato": target, "calidad": q})[1]["kbps"] for q in ("baja", "normal", "alta")]
        assert kbps[0] * 1.25 < kbps[1] and kbps[1] * 1.15 < kbps[2], (target, kbps)
    # «Baja» es para que ocupe poco: un M4A de 256 kbps se vuelve a comprimir.
    big = audio(tmp_path / "b.m4a", "-c:a", "aac", "-b:a", "256k", seconds=10)
    assert one(make_ctx, big, {"formato": "m4a", "calidad": "baja"})[1]["kbps"] < 130


def test_surround_goes_to_stereo_only_when_compressed(make_ctx, tmp_path):
    src = audio(tmp_path / "peli.wav", "-c:a", "pcm_s16le", layout="5.1(side)", rate=48000)
    for target in ("mp3", "m4a", "ogg", "opus"):
        assert one(make_ctx, src, {"formato": target})[1]["channels"] == 2
    assert one(make_ctx, src, {"formato": "flac"})[1]["channels"] == 6


def test_songs_keep_their_tags_and_recordings_do_not(make_ctx, tmp_path):
    song = audio(tmp_path / "a.flac", "-c:a", "flac", "-metadata", "artist=Trío", "-metadata", "title=Uno", "-metadata", "comment=ana@ejemplo.test")
    for target in ("mp3", "m4a", "ogg", "opus", "aiff"):
        tags = one(make_ctx, song, {"formato": target})[1]["tags"]
        assert (tags["artist"], tags["title"]) == ("Trío", "Uno") and "comment" not in tags, target
    note = audio(tmp_path / "b.m4a", "-c:a", "aac", "-metadata", "title=Calle Mayor 3")
    assert "title" not in one(make_ctx, note, {"formato": "m4a"})[1]["tags"]


def test_volume_and_several_files(make_ctx, tmp_path):
    src = audio(tmp_path / "a.mp3", seconds=5)
    out, _ = one(make_ctx, src, {"formato": "mp3", "normalizar": True})
    assert packets(out["path"]) != packets(src)
    out = run(SLUG, make_ctx(SLUG, [src, audio(tmp_path / "b.wav")], {"formato": "flac"}))
    assert [o["name"] for o in out] == ["a.flac", "b.flac", "audios-flac.zip"]


def test_amr_recordings(make_ctx, tmp_path):
    src = tmp_path / "vieja.amr"
    src.write_bytes(b"#!AMR\n" + (bytes([0x3C]) + bytes(31)) * 250)
    for target in CODEC:
        assert one(make_ctx, src, {"formato": target})[1]["codec"] == CODEC[target]
