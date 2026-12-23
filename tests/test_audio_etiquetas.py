"""Las canciones conservan su título, artista, álbum y carátula al convertirlas o editarlas (D-382); las notas de voz, nada."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from contexto import make_ctx, run  # noqa: F401 - fixture compartida

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg no instalado")

SONG = {"title": "Canción de la señal", "artist": "Ana Núñez", "album": "Año nuevo", "track": "3/12", "date": "2024", "genre": "Folk"}
PRIVATE = {"comment": "comprado por ana@ejemplo.test", "location": "+40.4168-003.7038/"}
CODEC = {"flac": ["-c:a", "flac"], "m4a": ["-c:a", "aac"], "mp3": ["-c:a", "libmp3lame"], "ogg": ["-c:a", "libvorbis"], "wma": ["-c:a", "wmav2"],
         "opus": ["-c:a", "libopus"], "aiff": ["-c:a", "pcm_s16be", "-write_id3v2", "1"]}


def _song(path: Path, tags: dict, cover: Path | None = None) -> Path:
    ext = path.suffix[1:]
    args = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=440:d=2", *(["-i", str(cover)] if cover else []), "-map", "0:a",
            *(["-map", "1:v", "-c:v", "copy", "-disposition:v", "attached_pic"] if cover else []), *CODEC[ext]]
    for k, v in tags.items():
        args += ["-metadata", f"{k}={v}"]
    subprocess.run([*args, "-y", str(path)], check=True)
    return path


@pytest.fixture()
def cover(tmp_path) -> Path:
    from PIL import Image

    path = tmp_path / "caratula.jpg"
    Image.new("RGB", (300, 300), (200, 40, 40)).save(path)
    return path


def _info(path: str) -> tuple[dict, list[dict]]:
    out = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format_tags:stream=codec_type,codec_name,width:stream_tags"
                                     ":stream_disposition=attached_pic", "-of", "json", path], capture_output=True, check=True).stdout)
    audio = next(s for s in out["streams"] if s["codec_type"] == "audio")
    tags = {**audio.get("tags", {}), **out["format"].get("tags", {})}
    return {k.lower(): v for k, v in tags.items()}, [s for s in out["streams"] if s["codec_type"] == "video"]


@pytest.mark.parametrize(("tool", "ext"), [("flac-a-mp3", "flac"), ("m4a-a-mp3", "m4a"), ("ogg-a-mp3", "ogg"), ("wma-a-mp3", "wma"),
                                           ("opus-a-mp3", "opus"), ("aiff-a-mp3", "aiff")])
def test_a_song_keeps_its_tags_and_cover(make_ctx, tmp_path, cover, tool, ext):
    with_cover = ext in ("flac", "m4a", "aiff")
    src = _song(tmp_path / f"cancion.{ext}", {**SONG, **PRIVATE}, cover if with_cover else None)
    tags, pictures = _info(run(tool, make_ctx(tool, [src]))[0]["path"])
    assert {k: tags.get(k) for k in ("title", "artist", "album", "genre")} == {k: SONG[k] for k in ("title", "artist", "album", "genre")}
    assert tags["track"].split("/")[0] == "3" and tags["date"] == "2024"
    assert not {"comment", "location"} & tags.keys()
    assert [(p["codec_name"], p["width"], p["disposition"]["attached_pic"]) for p in pictures] == ([("mjpeg", 300, 1)] if with_cover else [])


def test_a_voice_note_keeps_nothing(make_ctx, tmp_path):
    """El iPhone titula las notas de voz con la calle donde se graban: sin artista ni álbum no es una canción."""
    src = _song(tmp_path / "nota.m4a", {"title": "Calle Mayor 5", "date": "2026-12-01"})
    tags, pictures = _info(run("m4a-a-mp3", make_ctx("m4a-a-mp3", [src]))[0]["path"])
    assert not {"title", "date", "creation_time"} & tags.keys() and not pictures


@pytest.mark.parametrize("ext", ["mp3", "flac", "m4a", "ogg", "aiff"])
@pytest.mark.parametrize(("tool", "options"), [("cortar-audio", {"inicio": "0:00", "fin": "0:01"}), ("normalizar-volumen", {}),
                                               ("cambiar-velocidad-audio", {"velocidad": 1.5})])
def test_editing_a_song_keeps_them_too(make_ctx, tmp_path, cover, tool, options, ext):
    src = _song(tmp_path / f"cancion.{ext}", SONG, cover if ext != "ogg" else None)
    out = run(tool, make_ctx(tool, [src], {**options, "salida": "mismo"}))[0]
    assert out["path"].endswith(f".{ext}")
    tags, pictures = _info(out["path"])
    assert (tags["title"], tags["artist"]) == (SONG["title"], SONG["artist"]) and len(pictures) == (ext != "ogg")


def test_a_cover_that_cannot_be_copied_does_not_stop_the_song(make_ctx, tmp_path, cover, monkeypatch):
    from core.errors import ErrorCode, ToolError
    from tools.av import audio

    original, calls = audio.run_engine, []

    def engine(args, **kw):
        calls.append("attached_pic" in args)
        if "attached_pic" in args:
            raise ToolError(ErrorCode.ENGINE_FAILED, "carátula rota")
        return original(args, **kw)

    monkeypatch.setattr(audio, "run_engine", engine)
    src = _song(tmp_path / "cancion.flac", SONG, cover)
    tags, pictures = _info(run("flac-a-mp3", make_ctx("flac-a-mp3", [src]))[0]["path"])
    assert tags["title"] == SONG["title"] and not pictures and True in calls and calls[-1] is False


@pytest.mark.parametrize(("tool", "options"), [("flac-a-mp3", {}), ("cortar-audio", {"inicio": "0:00", "fin": "0:01"}), ("normalizar-volumen", {}),
                                               ("cambiar-velocidad-audio", {"velocidad": 1.5})])
def test_ffmpeg_does_not_depend_on_the_number_of_cores(make_ctx, tmp_path, monkeypatch, tool, options):
    """D-383: con 8 núcleos o más, los hilos que FFmpeg abre para leer un FLAC no cabían en el límite de memoria virtual."""
    from tools.av import audio, edicion

    original, calls = audio.run_engine, []

    def engine(args, **kw):
        if "ffmpeg" in Path(args[0]).name:
            calls.append((args.index("-threads") < args.index("-i"), kw.get("limit_data"), bool(kw.get("stack_mb"))))
        return original(args, **kw)

    monkeypatch.setattr(audio, "run_engine", engine)
    monkeypatch.setattr(edicion, "run_engine", engine)
    run(tool, make_ctx(tool, [_song(tmp_path / "cancion.flac", SONG)], options))
    assert calls and set(calls) == {(True, True, True)}
