"""Un vídeo conserva todos sus idiomas, sus subtítulos y sus capítulos (D-432)."""
from __future__ import annotations

import json
import re
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from contexto import make_ctx, run  # noqa: F401 - fixture compartida
from tools.av.pistas import Cut, Tracks, _clip_ass, _clip_srt

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg no instalado")

SRT = """1
00:00:00,500 --> 00:00:01,500
Hola, <i>¿qué tal?</i>

2
00:00:03,000 --> 00:00:05,000
Segunda línea

2026 fue así

3
00:00:07,000 --> 00:00:10,000
Hasta luego
"""


def _ffmpeg(*args) -> None:
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


def _pgs(path: Path) -> Path:
    """Un subtítulo de imagen de Blu-ray: un cuadrado de 8 × 8 del segundo 1 al 2."""
    def segment(kind: int, at: float, data: bytes = b"") -> bytes:
        return b"PG" + struct.pack(">IIBH", int(at * 90000), 0, kind, len(data)) + data

    window = struct.pack(">BBHHHH", 1, 0, 10, 10, 8, 8)
    rows = b"".join(b"\x00\x88\x01\x00\x00" for _ in range(8))
    shown = segment(0x16, 1, struct.pack(">HHBHBBBB", 128, 96, 16, 0, 128, 0, 0, 1) + struct.pack(">HBBHH", 0, 0, 0, 10, 10)) + segment(0x17, 1, window) + \
        segment(0x14, 1, b"\x00\x00\x01\xeb\x80\x80\xff") + segment(0x15, 1, struct.pack(">HBB", 0, 0, 0xC0) + (len(rows) + 4).to_bytes(3, "big") +
                                                                     struct.pack(">HH", 8, 8) + rows) + segment(0x80, 1)
    gone = segment(0x16, 2, struct.pack(">HHBHBBBB", 128, 96, 16, 1, 0, 0, 0, 0)) + segment(0x17, 2, window) + segment(0x80, 2)
    path.write_bytes(shown + gone)
    return path


@pytest.fixture
def film(tmp_path) -> Path:
    """Diez segundos con dos idiomas, subtítulos SRT y ASS con su letra, unos de imagen y tres capítulos. Un fotograma completo cada 2 s."""
    (tmp_path / "es.srt").write_text(SRT, encoding="utf-8")
    (tmp_path / "en.srt").write_text(SRT.replace("Hola", "Hello").replace("Segunda línea", "Second line"), encoding="utf-8")
    (tmp_path / "caps.txt").write_text(";FFMETADATA1\n" + "".join(f"[CHAPTER]\nTIMEBASE=1/1\nSTART={a}\nEND={b}\ntitle={t}\n" for a, b, t in
                                                                   ((0, 3, "Presentación"), (3, 6, "Nudo"), (6, 10, "Desenlace"))), encoding="utf-8")
    font = next((p for p in Path("/usr/share/fonts").rglob("DejaVuSans.ttf")), None)
    out = tmp_path / "peli.mkv"
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=128x96:r=10:d=10", "-f", "lavfi", "-i", "sine=300:d=10", "-f", "lavfi", "-i", "sine=900:d=10",
            "-i", tmp_path / "es.srt", "-i", tmp_path / "en.srt", "-f", "sup", "-i", _pgs(tmp_path / "x.sup"), "-i", tmp_path / "caps.txt",
            "-map", "0:v", "-map", "1:a", "-map", "2:a", "-map", "3", "-map", "4", "-map", "5", "-map_chapters", "6", "-c:v", "mpeg4", "-g", "20",
            "-c:a:0", "aac", "-c:a:1", "ac3", "-c:s:0", "srt", "-c:s:1", "ass", "-c:s:2", "copy", "-metadata:s:a:0", "language=spa", "-metadata:s:a:1",
            "language=eng", "-metadata:s:a:1", "title=Director's commentary", "-metadata:s:s:0", "language=spa", "-metadata:s:s:1", "language=eng",
            "-metadata:s:s:1", "title=SDH", "-disposition:s:0", "0", "-disposition:s:1", "default+forced", "-metadata", "comment=privado",
            *(["-attach", font, "-metadata:s:t", "mimetype=application/x-truetype-font"] if font else []), out)
    return out


def _probe(path) -> dict:
    res = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format:format_tags:stream:stream_tags:stream_disposition:chapter:chapter_tags", "-of", "json",
                          str(path)], capture_output=True, check=True)
    info = json.loads(res.stdout)
    return {**info, **{k: [s for s in info["streams"] if s.get("codec_type") == kind] for k, kind in (("v", "video"), ("a", "audio"), ("s", "subtitle"))}}


def _subs(path, n: int = 0) -> list[tuple[float, float, str]]:
    text = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", f"0:s:{n}", "-f", "srt", "-"], capture_output=True, check=True).stdout.decode()
    out = []
    for m in re.finditer(r"00:00:(\d+),(\d+) --> 00:00:(\d+),(\d+)\n(.*?)(?=\n\n\d+\n00:|\Z)", text, re.S):
        out.append((int(m[1]) + int(m[2]) / 1000, int(m[3]) + int(m[4]) / 1000, m[5].strip()))
    return out


def _chapters(info: dict) -> list[tuple[float, str]]:
    return [(round(float(c["start_time"]), 1), c["tags"]["title"]) for c in info["chapters"]]


def _lengths(info: dict) -> float:
    return float(info["format"]["duration"])


def test_mkv_to_mp4_keeps_languages_subtitles_and_chapters(make_ctx, film):
    out = run("mkv-a-mp4", make_ctx("mkv-a-mp4", [film]))[0]
    info = _probe(out["path"])
    assert [(s["codec_name"], s["tags"]["language"], s["disposition"]["default"]) for s in info["a"]] == [("aac", "spa", 1), ("aac", "eng", 0)]
    assert info["a"][1]["tags"]["handler_name"] == "Director's commentary"  # el nombre que enseña el reproductor
    assert [(s["codec_name"], s["tags"]["language"], s["disposition"]["default"]) for s in info["s"]] == [("mov_text", "spa", 0), ("mov_text", "eng", 1)]
    assert [" ".join(t.split()) for *_, t in _subs(out["path"])] == ["Hola, <i>¿qué tal?</i>", "Segunda línea 2026 fue así", "Hasta luego"]
    assert _chapters(info) == [(0, "Presentación"), (3, "Nudo"), (6, "Desenlace")]
    assert "privado" not in json.dumps(info)
    assert "2 pistas de sonido y 2 de subtítulos" in out["note"] and "son imágenes" in out["note"] and "solo se ha recodificado el sonido" in out["note"]


def test_mp4_to_webm_and_mute_keep_them_too(make_ctx, film):
    mp4 = Path(run("mkv-a-mp4", make_ctx("mkv-a-mp4", [film]))[0]["path"])
    webm = _probe(run("mp4-a-webm", make_ctx("mp4-a-webm", [mp4]))[0]["path"])
    assert [s["codec_name"] for s in webm["a"] + webm["s"]] == ["opus", "opus", "webvtt", "webvtt"] and len(webm["chapters"]) == 3
    mute = run("quitar-audio-video", make_ctx("quitar-audio-video", [mp4]))[0]
    info = _probe(mute["path"])
    assert not info["a"] and len(info["s"]) == 2 and len(info["chapters"]) == 3 and "sonido" not in mute["note"]


def test_fast_cut_puts_subtitles_and_chapters_where_the_picture_starts(make_ctx, film):
    out = run("recortar-video", make_ctx("recortar-video", [film], {"inicio": "4,5", "fin": "8,5"}))[0]
    info = _probe(out["path"])
    assert "empieza 0,5 s antes de lo pedido" in out["note"]
    # MKV: se copian tal cual, con los de imagen y la letra de los ASS.
    assert [s["codec_name"] for s in info["a"]] == ["aac", "ac3"] and {s["codec_name"] for s in info["s"]} >= {"subrip", "ass"}
    assert info["s"][1]["disposition"]["forced"] == 1 and info["s"][1]["tags"]["title"] == "SDH"
    assert any(s.get("codec_type") == "attachment" for s in info["streams"]) == any(Path("/usr/share/fonts").rglob("DejaVuSans.ttf"))
    first, second = _subs(out["path"])
    assert first[2].startswith("Segunda línea") and first[0] < 0.1 and abs(first[1] - 1) < 0.1  # empezó antes del corte: se ve lo que queda
    assert second[2] == "Hasta luego" and abs(second[0] - 3) < 0.1 and abs(second[1] - 4.5) < 0.1  # y el que acaba después, hasta el final
    assert _chapters(info) == [(0, "Nudo"), (2, "Desenlace")] and abs(_lengths(info) - 4.5) < 0.2
    assert float(info["v"][0]["start_time"]) < 0.1


def test_exact_cut_and_rotation_keep_them(make_ctx, film, monkeypatch):
    monkeypatch.delenv("VIDEO_H264_ENCODING_ENABLED", raising=False)
    out = run("recortar-video", make_ctx("recortar-video", [film], {"inicio": "4,5", "fin": "8,5", "modo": "preciso"}))[0]
    info = _probe(out["path"])
    assert len(info["a"]) == 2 and [round(a, 1) for a, *_ in _subs(out["path"])] == [0, 2.5] and _chapters(info) == [(0, "Nudo"), (1.5, "Desenlace")]
    assert abs(_lengths(info) - 4) < 0.1
    turned = _probe(run("rotar-video", make_ctx("rotar-video", [film], {"angulo": "90"}))[0]["path"])
    assert (turned["v"][0]["width"], turned["v"][0]["height"]) == (96, 128) and len(turned["a"]) == 2 and len(turned["s"]) == 2


def test_compress_keeps_every_language(make_ctx, film):
    out = run("comprimir-video", make_ctx("comprimir-video", [film], {"resolucion": "480"}))[0]
    info = _probe(out["path"])
    assert [s["tags"]["language"] for s in info["a"] + info["s"]] == ["spa", "eng", "spa", "eng"] and len(info["chapters"]) == 3


def test_broken_subtitles_do_not_stop_the_video(make_ctx, film, monkeypatch):
    from core.errors import ErrorCode, ToolError
    from tools.av import video

    real, tries = video.follow, []

    def follow(ctx, args, *rest, **kw):
        tries.append(args)
        if "mov_text" in args:
            raise ToolError(ErrorCode.ENGINE_FAILED, "Invalid data")
        return real(ctx, args, *rest, **kw)

    monkeypatch.setattr(video, "follow", follow)
    out = run("mkv-a-mp4", make_ctx("mkv-a-mp4", [film]))[0]
    info = _probe(out["path"])
    assert len(tries) == 2 and len(info["a"]) == 2 and not info["s"] and "Los subtítulos están dañados" in out["note"]


def test_cutting_subtitle_files():
    cut = Cut(4, 8.5)
    text = _clip_srt(SRT.replace("\n", "\r\n"), cut)
    assert text == "1\n00:00:00,000 --> 00:00:01,000\nSegunda línea\n\n2026 fue así\n\n2\n00:00:03,000 --> 00:00:04,500\nHasta luego\n"
    ass = "[Script Info]\nTitle: x\n\n[Events]\nFormat: a\nDialogue: 0,0:00:01.00,0:00:02.00,D,,0,0,0,,fuera\nDialogue: 0,0:00:03.00,0:00:05.00,D,,0,0,0,,Hola, tú\n"
    assert _clip_ass(ass, cut) == "[Script Info]\nTitle: x\n\n[Events]\nFormat: a\nDialogue: 0,0:00:00.00,0:00:01.00,D,,0,0,0,,Hola, tú\n"
    assert Tracks(sound=1).note("es", "mp4") == "" and Tracks(sound=1, subs=1).note("en", "webm") == "Included: the subtitles."
