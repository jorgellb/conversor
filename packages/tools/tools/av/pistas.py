"""Lo que acompaña a la imagen de un vídeo: todas las pistas de sonido, los subtítulos y los capítulos (D-432).

Antes solo pasaba la primera pista de sonido: una película en dos idiomas perdía uno, y todas perdían los subtítulos.

- Los subtítulos de texto (SRT, ASS, WebVTT, los de un MP4) cambian de formato si hace falta; los de imagen, de un disco,
  solo caben en un MKV.
- Al recortar, los subtítulos y los capítulos se cortan aparte. Dejándoselo a FFmpeg, uno que empezara antes del corte retrasaba la
  imagen hasta un segundo, y otro que acabara después alargaba el vídeo.
- De cada pista pasan el idioma, el nombre y si es la predeterminada; nada más.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from core.errors import ErrorCode, ToolError
from tools.av.audio import BASE, Chapter, chapter_file, chapters_of, ffmpeg, follow, moved, threads
from tools.base import InputFile, ToolContext, run_engine

log = logging.getLogger(__name__)

TEXT = {"subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text"}
SUBS_AS = {"mp4": "mov_text", "mov": "mov_text", "webm": "webvtt", "mkv": "copy"}
STYLED = {"ass", "ssa"}
MAX_SOUND, MAX_SUBS = 16, 60
TEXTS = {
    "es": {"sound": "{n} pistas de sonido", "subs": "{n} pistas de subtítulos", "more": "{n} de subtítulos", "sub": "los subtítulos", "and": " y ",
           "kept": "Van dentro {what}.",
           "players": "En MP4, los subtítulos los muestran VLC, QuickTime, el iPhone y el Mac; los navegadores, no.",
           "images": "Los subtítulos que son imágenes, como los de un DVD o un Blu-ray, no caben en este formato y no van.",
           "broken": "Los subtítulos están dañados y no van."},
    "en": {"sound": "{n} audio tracks", "subs": "{n} subtitle tracks", "more": "{n} subtitle tracks", "sub": "the subtitles", "and": " and ",
           "kept": "Included: {what}.",
           "players": "In MP4, subtitles are shown by VLC, QuickTime, iPhones and Macs, but not by browsers.",
           "images": "Subtitles that are pictures, such as those from a DVD or a Blu-ray, do not fit in this format and are not included.",
           "broken": "The subtitles are damaged and are not included."},
}


@dataclass(frozen=True)
class Cut:
    """El trozo que queda: de `start` a `end` en el original, y cuánto antes de lo pedido empieza (`early`)."""
    start: float
    end: float
    early: float = 0


@dataclass(frozen=True)
class Tracks:
    inputs: list[str] = field(default_factory=list)  # entradas de más, detrás de la del vídeo
    maps: list[str] = field(default_factory=list)
    args: list[str] = field(default_factory=list)
    sound: int = 0
    subs: int = 0
    images: int = 0  # subtítulos que no caben
    recoded: int = 0  # pistas de sonido que se vuelven a codificar
    broken: bool = False  # tenía subtítulos que no se pueden leer

    def note(self, locale: str, ext: str) -> str:
        t = TEXTS.get(locale, TEXTS["es"])
        what = ([t["sound"].format(n=self.sound)] if self.sound > 1 else []) + \
            ([t["sub"] if self.subs == 1 else t["more" if self.sound > 1 else "subs"].format(n=self.subs)] if self.subs else [])
        return " ".join(([t["kept"].format(what=t["and"].join(what))] if what else [])
                        + ([t["players"]] if self.subs and ext in ("mp4", "mov") else []) + ([t["images"]] if self.images else []) + ([t["broken"]] if self.broken else []))


def _named(kind: str, n: int, stream: dict, ext: str) -> list[str]:
    """El idioma y el nombre de una pista («Comentario del director»), que es lo que enseña el menú del reproductor."""
    tags = {k.lower(): str(v) for k, v in (stream.get("tags") or {}).items()}
    args = []
    if re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8}){0,2}", tags.get("language", "")) and tags["language"] != "und":
        args += [f"-metadata:s:{kind}:{n}", f"language={tags['language']}"]
    title = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", tags.get("title", "")).split())[:120]
    if title:
        args += [f"-metadata:s:{kind}:{n}", f"{'handler_name' if ext in ('mp4', 'mov') else 'title'}={title}"]
    return args


def _clip_srt(text: str, cut: Cut) -> str:
    def seconds(m: re.Match, at: int) -> float:
        h, mm, s, ms = (int(x or 0) for x in m.groups()[at:at + 4])
        return h * 3600 + mm * 60 + s + ms / 1000

    out = []
    for block in re.split(r"\n\s*\n(?=\d+\s*\n)", text.replace("\r\n", "\n").strip()):
        m = re.search(r"(?:(\d+):)?(\d+):(\d+)[,.](\d+)\s*-->\s*(?:(\d+):)?(\d+):(\d+)[,.](\d+)", block)
        if not m:
            continue
        start, end = max(0.0, seconds(m, 0) - cut.start), min(cut.end, seconds(m, 4)) - cut.start
        if end - start > 0.05:
            out.append(f"{len(out) + 1}\n{_time(start, ',', 3)} --> {_time(end, ',', 3)}\n{block[m.end():].strip()}\n")
    return "\n".join(out)


def _time(seconds: float, dot: str, digits: int) -> str:
    units = round(seconds * 10 ** digits)
    whole, part = divmod(units, 10 ** digits)
    return f"{whole // 3600:02d}:{whole // 60 % 60:02d}:{whole % 60:02d}{dot}{part:0{digits}d}"


def _clip_ass(text: str, cut: Cut) -> str:
    out = []
    for line in text.replace("\r\n", "\n").split("\n"):
        m = re.match(r"(Dialogue:[^,]*,)\s*(\d+):(\d+):(\d+)\.(\d+)\s*,\s*(\d+):(\d+):(\d+)\.(\d+)(,.*)", line)
        if m:
            a, b = (int(m[k]) * 3600 + int(m[k + 1]) * 60 + int(m[k + 2]) + int(m[k + 3]) / 100 for k in (2, 6))
            start, end = max(0.0, a - cut.start), min(cut.end, b) - cut.start
            if end - start <= 0.05:
                continue
            line = f"{m[1]}{_time(start, '.', 2)[1:]},{_time(end, '.', 2)[1:]}{m[10]}"
        out.append(line)
    return "\n".join(out)


def _cut_subtitles(ctx: ToolContext, source: list[str], subs: list[dict], ext: str, cut: Cut, n: int) -> list[tuple[dict, str, Path]]:
    """Cada pista de texto, en un archivo con solo lo que se ve en el trozo."""
    jobs = [(s, "ass" if s["codec_name"] in STYLED and ext == "mkv" else "srt", ctx.work / f"subtitulos-{n}-{k}") for k, s in enumerate(subs)]
    follow(ctx, [ffmpeg(), *BASE, *threads(ctx), *source,
                 *(x for s, kind, path in jobs for x in ("-map", f"0:{s['index']}", "-t", f"{cut.end:.3f}", "-c:s", kind, "-f", kind, "-y", path.name))],
           cut.end, 0, (0, 0), cwd=ctx.work, timeout=600, mem_mb=1024, limit_data=True, stack_mb=2, max_file_mb=64)
    out = []
    for s, kind, path in jobs:
        text = (_clip_ass if kind == "ass" else _clip_srt)(path.read_text("utf-8", "replace"), cut)
        if "-->" in text or "\nDialogue:" in text:
            path.write_text(text, encoding="utf-8")
            out.append((s, kind, path))
    return out


def gather(ctx: ToolContext, inp: InputFile, demuxer: str, info: dict, ext: str, sound: Callable[[dict, int], tuple[list[str], bool]] | None,
           cut: Cut | None = None, n: int = 0, subtitles: bool = True) -> Tracks:
    """Las pistas que van al resultado en `ext`. `sound(pista, número)` da los argumentos de cada una y si se recodifica; sin él, van sin
    sonido. Con `cut`, los subtítulos y los capítulos entran ya cortados."""
    streams = [s for s in info.get("streams", []) if s.get("codec_name")]
    audio = [s for s in streams if s.get("codec_type") == "audio"][:MAX_SOUND if sound else 0]
    subs = [s for s in streams if s.get("codec_type") == "subtitle"][:MAX_SUBS] if ext in SUBS_AS and subtitles else []
    text = [s for s in subs if s["codec_name"] in TEXT]
    images = [s for s in subs if s not in text]
    inputs, maps, args, recoded = [], ["-map", "0:V:0"], [], 0
    for k, s in enumerate(audio):
        codec, again = sound(s, k)
        maps += ["-map", f"0:{s['index']}"]
        first = not any((a.get("disposition") or {}).get("default") for a in audio) and k == 0
        args += [*codec, *_named("a", k, s, ext), f"-disposition:a:{k}", "default" if first or (s.get("disposition") or {}).get("default") else "0"]
        recoded += again
    chapters, source, chapter_map = chapters_of(info), "0", "-1"
    if cut:
        early = ["-itsoffset", f"{-cut.early:.3f}"] if cut.early else []
        text = [(s, f"{1 + k}:0", [*early, "-f", kind, "-i", str(path)], kind)
                for k, (s, kind, path) in enumerate(_cut_subtitles(ctx, ["-f", demuxer, "-i", str(inp.path)], text, ext, cut, n) if text else [])]
        chapters = moved(chapters, cut.start, cut.end - cut.start)
        source = str(1 + len(text))
    else:
        text = [(s, f"0:{s['index']}", [], s["codec_name"]) for s in text]
    if ext in SUBS_AS and chapters:
        chapter_map = source
    kept = []
    for s, where, extra, kind in text:
        inputs += extra
        codec = SUBS_AS[ext]
        args += [f"-c:s:{len(kept)}", codec if codec != "copy" or kind != "mov_text" else "srt"]
        kept.append((s, where))
    if ext == "mkv":
        for s in images:
            args += [f"-c:s:{len(kept)}", "copy"]
            kept.append((s, f"0:{s['index']}"))
    for k, (s, where) in enumerate(kept):
        maps += ["-map", where]
        flags = [f for f in ("default", "forced", "hearing_impaired") if (s.get("disposition") or {}).get(f)]
        args += [*_named("s", k, s, ext), f"-disposition:s:{k}", "+".join(flags) or "0"]
    if ext == "mkv" and any(s["codec_name"] in STYLED for s, _ in kept):
        fonts = [s for s in info.get("streams", []) if s.get("codec_type") == "attachment" and s.get("codec_name") in ("ttf", "otf")][:60]
        for k, s in enumerate(fonts):  # las letras con las que se dibujan
            tags = {key.lower(): str(v) for key, v in (s.get("tags") or {}).items()}
            maps += ["-map", f"0:{s['index']}"]
            args += [f"-c:t:{k}", "copy", f"-metadata:s:t:{k}", f"filename={Path(tags.get('filename') or f'{k}.ttf').name}",
                     f"-metadata:s:t:{k}", f"mimetype={'font/otf' if s['codec_name'] == 'otf' else 'font/ttf'}"]
    if cut and chapter_map != "-1":
        inputs += ["-f", "ffmetadata", "-i", str(chapter_file(ctx, chapters))]
    args += ["-map_chapters", chapter_map]
    return Tracks(inputs, maps, args, len(audio), len(kept), 0 if ext == "mkv" else len(images), recoded, not subtitles)


def attempt(gathered: Callable[[bool], Tracks], go: Callable[[Tracks], None]) -> Tracks:
    """Hace el vídeo con todas sus pistas y, si los subtítulos lo estropean, sin ellos."""
    tracks = None
    try:
        tracks = gathered(True)
        go(tracks)
    except ToolError as exc:
        if exc.transient or exc.code != ErrorCode.ENGINE_FAILED or tracks and not tracks.subs:
            raise
        log.warning("Subtítulos que no se pueden copiar: %s", exc)
        tracks = gathered(False)
        go(tracks)
    return tracks


def first_picture(ctx: ToolContext, inp: InputFile, demuxer: str, start: float, info: dict) -> float:
    """Dónde empieza de verdad un corte sin recodificar: en el fotograma completo anterior al punto pedido."""
    if start <= 0:
        return 0.0
    out = run_engine([ffmpeg(), *BASE, *threads(ctx), "-copyts", "-ss", f"{start:.3f}", "-f", demuxer, "-i", str(inp.path), "-map", "0:V:0", "-c", "copy",
                      "-frames:v", "1", "-f", "framecrc", "-"], cwd=ctx.work, timeout=300, mem_mb=1024, limit_data=True, stack_mb=2).stdout.decode("ascii", "replace")
    base, line = re.search(r"#tb 0: (\d+)/(\d+)", out), re.search(r"^0,\s*-?\d+,\s*(-?\d+),", out, re.M)
    if not base or not line:
        return start
    at = int(line[1]) * int(base[1]) / int(base[2]) - float(info.get("format", {}).get("start_time") or 0)
    return min(start, max(0.0, at))
