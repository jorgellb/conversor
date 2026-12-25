"""comprimir-audio (D-465) con FFmpeg real: niveles, tamaño máximo, y lo que no se gana no se vuelve a comprimir."""
from __future__ import annotations

import dataclasses
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from contexto import make_ctx, run  # noqa: F401 - fixture compartida
from core.registry import load_registry

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg no instalado")

SLUG = "comprimir-audio"


def audio(path: Path, *codec: str, seconds: float = 20, channels: int = 2, rate: int = 44100, extra: tuple[str, ...] = ()) -> Path:
    """Dos tonos con ruido, distintos en cada canal: ocupa lo que ocupa la música."""
    source = f"aevalsrc=0.2*sin(2*PI*330*t)+0.05*random(0)|0.2*sin(2*PI*495*t)+0.05*random(1):s={rate}:d={seconds}"
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", source, *extra, "-ac", str(channels), *codec, "-y", str(path)], check=True)
    return path


def info(path: str) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration,bit_rate:format_tags:stream=codec_type,codec_name,sample_rate,channels,width,height,bit_rate"
                          ":stream_disposition=attached_pic:chapter=start_time:chapter_tags=title", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    sound = next(s for s in data["streams"] if s["codec_type"] == "audio")
    return {"codec": sound["codec_name"], "rate": int(sound["sample_rate"]), "channels": sound["channels"], "seconds": float(data["format"]["duration"]),
            "kbps": round(int(data["format"]["bit_rate"]) / 1000), "tags": data["format"].get("tags", {}), "chapters": data.get("chapters", []),
            "cover": next(((s["width"], s["height"]) for s in data["streams"] if s["codec_type"] == "video"), None)}


def one(make_ctx, src: Path, options: dict, locale: str = "es") -> tuple[dict, dict, int]:
    out = run(SLUG, dataclasses.replace(make_ctx(SLUG, [src], options), locale=locale))[0]
    return out, info(out["path"]), Path(out["path"]).stat().st_size


@pytest.mark.parametrize(("fmt", "level", "codec", "kbps", "channels"), [
    ("mp3", "ligera", "mp3", 160, 2), ("mp3", "media", "mp3", 96, 2), ("mp3", "fuerte", "mp3", 32, 1),
    ("m4a", "media", "aac", 96, 2), ("m4a", "fuerte", "aac", 32, 1), ("opus", "media", "opus", 64, 2), ("opus", "fuerte", "opus", 20, 1)])
def test_levels(make_ctx, tmp_path, fmt, level, codec, kbps, channels):
    src = audio(tmp_path / "clase.wav", "-c:a", "pcm_s16le")
    out, meta, size = one(make_ctx, src, {"nivel": level, "formato": fmt})
    assert out["name"] == f"clase-comprimido.{fmt}" and meta["codec"] == codec and meta["channels"] == channels
    assert meta["kbps"] <= kbps * 1.2 and abs(meta["seconds"] - 20) < 0.2 and size < src.stat().st_size / 7
    assert out["note"].startswith("De 3,5 MB a ") and out["note"].endswith(", en mono." if channels == 1 else "% menos).")


def test_default_is_a_medium_mp3_and_notes_follow_the_language(make_ctx, tmp_path):
    src = audio(tmp_path / "song.flac", "-c:a", "flac")
    out, meta, _ = one(make_ctx, src, {}, locale="en")
    assert out["name"] == "song-compressed.mp3" and meta["kbps"] in range(94, 100)
    assert out["note"].startswith("From ") and out["note"].endswith("% less).")


@pytest.mark.parametrize("fmt", ["mp3", "m4a", "opus"])
@pytest.mark.parametrize("limit", [0.1, 0.25, 0.4])
def test_it_fits_in_the_size(make_ctx, tmp_path, fmt, limit):
    src = audio(tmp_path / "a.wav", "-c:a", "pcm_s16le")
    out, meta, size = one(make_ctx, src, {"nivel": "tamano", "tamano_mb": limit, "formato": fmt})
    assert size <= limit * 1e6 and abs(meta["seconds"] - 20) < 0.2
    # Y no se queda muy por debajo: se usa la mejor calidad que cabe (el ruido de prueba llena todos los formatos).
    assert size > limit * 1e6 * (0.7 if fmt == "mp3" else 0.75)


def test_when_it_cannot_fit_you_get_the_smallest_and_are_told(make_ctx, tmp_path):
    src = audio(tmp_path / "larga.wav", "-c:a", "pcm_s16le", seconds=90, rate=16000)
    out, meta, size = one(make_ctx, src, {"nivel": "tamano", "tamano_mb": 0.1})
    assert meta["codec"] == "mp3" and meta["kbps"] == 16 and size > 100_000
    assert out["note"].startswith("No cabe en 100 KB: con la menor calidad que aún se entiende ocupa ") and out["note"].endswith("Córtalo en partes.")


def test_already_small_audio_is_not_compressed_again(make_ctx, tmp_path):
    """Un MP3 de 96 kbps a nivel medio: el sonido sale idéntico, sin otra pasada."""
    src = audio(tmp_path / "nota.mp3", "-c:a", "libmp3lame", "-b:a", "96k", "-metadata", "title=Calle Mayor 3")

    def packets(path):
        return subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(path), "-map", "0:a", "-c", "copy", "-f", "md5", "-"],
                              capture_output=True, check=True).stdout

    out, meta, _ = one(make_ctx, src, {})
    assert packets(out["path"]) == packets(src) and "elige una compresión más fuerte" in out["note"]
    assert "Calle Mayor 3" not in str(meta["tags"])  # sin artista ni álbum es una grabación: sale sin sus datos
    out, _, _ = one(make_ctx, src, {"nivel": "tamano", "tamano_mb": 5, "formato": "opus"})
    assert packets(out["path"]) == packets(src) and out["note"] == "Ya cabe en 5 MB: se devuelve sin tocar el sonido."
    small = audio(tmp_path / "voz.opus", "-c:a", "libopus", "-b:a", "16k", channels=1)
    out, meta, _ = one(make_ctx, small, {"nivel": "fuerte"})
    assert out["name"] == "voz-comprimido.opus" and meta["codec"] == "opus" and "difícil de entender" in out["note"]


@pytest.mark.parametrize(("ext", "codec"), [("mp3", ["-c:a", "libmp3lame", "-b:a", "64k"]), ("m4a", ["-c:a", "aac", "-b:a", "64k"]),
                                            ("aac", ["-c:a", "aac", "-b:a", "64k", "-f", "adts"]), ("ogg", ["-c:a", "libvorbis", "-q:a", "0"]),
                                            ("opus", ["-c:a", "libopus", "-b:a", "48k"]), ("wma", ["-c:a", "wmav2", "-b:a", "64k", "-f", "asf"]),
                                            ("wav", ["-c:a", "pcm_s16le"]), ("flac", ["-c:a", "flac"]), ("aiff", ["-c:a", "pcm_s16be", "-f", "aiff"])])
def test_every_format_can_come_back_untouched(make_ctx, tmp_path, ext, codec):
    src = audio(tmp_path / f"a.{ext}", *codec, seconds=3)
    out, meta, _ = one(make_ctx, src, {"nivel": "tamano", "tamano_mb": 100})
    assert out["name"] == f"a-comprimido.{ext}" and abs(meta["seconds"] - 3) < 0.3 and out["note"].startswith("Ya cabe en 100 MB")


def test_amr_can_come_back_untouched(make_ctx, tmp_path):
    src = tmp_path / "vieja.amr"
    src.write_bytes(b"#!AMR\n" + (bytes([0x3C]) + bytes(31)) * 250)
    out = run(SLUG, make_ctx(SLUG, [src], {}))[0]
    assert out["name"] == "vieja-comprimido.amr" and Path(out["path"]).read_bytes() == src.read_bytes()


def song(tmp_path: Path, kbps: str, side: int) -> Path:
    """Una canción con su carátula, que es lo que más ocupa."""
    from PIL import Image

    cover = tmp_path / "caratula.png"
    Image.effect_noise((side, side), 90).convert("RGB").save(cover)
    return audio(tmp_path / "cancion.mp3", "-map", "0:a", "-map", "1:v", "-c:v", "copy", "-disposition:v:0", "attached_pic", "-c:a", "libmp3lame", "-b:a", kbps,
                 "-metadata", "artist=Trío", "-metadata", "title=Uno", extra=("-i", str(cover)))


def test_a_huge_cover_is_reduced_and_the_song_keeps_its_tags(make_ctx, tmp_path):
    out, meta, size = one(make_ctx, song(tmp_path, "320k", 1200), {})
    assert meta["cover"] == (600, 600) and meta["tags"]["artist"] == "Trío" and meta["tags"]["title"] == "Uno" and size < 500_000
    # Con el sonido ya comprimido, solo se reduce la carátula y se dice.
    out, meta, size = one(make_ctx, song(tmp_path, "96k", 1200), {})
    assert meta["cover"] == (600, 600) and "se ha reducido la carátula" in out["note"] and size < 500_000


def test_the_cover_goes_first_when_it_must_fit(make_ctx, tmp_path):
    out, meta, size = one(make_ctx, song(tmp_path, "320k", 1200), {"nivel": "tamano", "tamano_mb": 0.2})
    assert size <= 200_000 and meta["cover"] is None and meta["kbps"] >= 60 and meta["tags"]["artist"] == "Trío"


def test_podcast_chapters_stay(make_ctx, tmp_path):
    chapters = tmp_path / "c.txt"
    chapters.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1\nSTART=0\nEND=8\ntitle=Saludo\n[CHAPTER]\nTIMEBASE=1/1\nSTART=8\nEND=20\ntitle=Tema\n")
    src = audio(tmp_path / "podcast.mp3", "-map_chapters", "1", "-c:a", "libmp3lame", "-b:a", "256k", extra=("-i", str(chapters)))
    for fmt in ("mp3", "m4a", "opus"):
        _, meta, _ = one(make_ctx, src, {"formato": fmt})
        assert [(round(float(c["start_time"])), c["tags"]["title"]) for c in meta["chapters"]] == [(0, "Saludo"), (8, "Tema")]


def test_several_files_come_in_a_zip(make_ctx, tmp_path):
    files = [audio(tmp_path / f"{n}.wav", "-c:a", "pcm_s16le", seconds=2) for n in ("a", "b")]
    out = run(SLUG, make_ctx(SLUG, files, {}))
    assert [o["name"] for o in out] == ["a-comprimido.mp3", "b-comprimido.mp3", "audios-comprimidos.zip"]


def test_options_are_validated():
    options = load_registry().require(SLUG).options
    for bad in ({"nivel": "maxima"}, {"tamano_mb": 0}, {"tamano_mb": 5000}, {"formato": "wav"}):
        with pytest.raises(ValidationError):
            options(**bad)
