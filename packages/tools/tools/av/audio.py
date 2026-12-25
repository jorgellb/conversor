"""Conversión de audio con FFmpeg (7.8): a MP3 (128, 192 o 320 kbps o VBR) y a WAV (PCM de 16 bits a 44,1 o 48 kHz).

Seguridad (12.3): `-nostdin`, `-protocol_whitelist file,pipe`, demultiplexor fijado por el tipo real
(nunca listas HLS, concat ni playlists), `ffprobe` previo y límites de duración y de tiempo.

La música conserva su título, artista, álbum y carátula (D-382); las grabaciones y las notas de voz salen sin datos.
"""
from __future__ import annotations

import json
import logging
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from core.errors import ErrorCode, ToolError
from tools.base import InputFile, ToolContext, derived_name, reading_input, run_engine
from tools.pdf.common import with_batch_zip

log = logging.getLogger(__name__)

DEMUXER = {"ogg": "ogg", "opus": "ogg", "m4a": "mov", "mp4": "mov", "mov": "mov", "mp3": "mp3", "wav": "wav",
           "flac": "flac", "aiff": "aiff", "amr": "amr", "wma": "asf", "webm": "matroska", "mkv": "matroska", "aac": "aac", "avi": "avi"}
BITRATE = {"128": ["-b:a", "128k"], "192": ["-b:a", "192k"], "320": ["-b:a", "320k"], "vbr": ["-q:a", "2"]}
WAV_TOOLS = {"ogg-a-wav", "mp3-a-wav"}
# Etiqueta de FFmpeg ← cómo la llaman los formatos. Solo estas: ni comentarios, ni ubicación, ni la cuenta con la que se compró.
TAGS = {"title": ("title",), "artist": ("artist",), "album": ("album",), "album_artist": ("album_artist", "albumartist", "album artist"),
        "track": ("track", "tracknumber"), "disc": ("disc", "discnumber"), "genre": ("genre",), "date": ("date", "year"),
        "composer": ("composer",)}
TAGGED = {"mp3", "flac", "m4a", "ogg", "opus", "wma", "aiff"}  # salidas donde se escriben
WITH_COVER = {"mp3", "flac", "m4a", "aiff"}
# Pila de FFmpeg y de cada uno de sus hilos: con las 8 MB de serie, SVT-AV1 1.7 (Ubuntu 24.04) no cabe en 1400 MB de
# datos al crear sus hilos (D-269). 2 MB es la pila de hilo habitual y sobra para FFmpeg.
FFMPEG_STACK_MB = 2
# Memoria de datos y no virtual: FFmpeg abre un hilo por núcleo y, con 8 o más, solo el espacio de direcciones de sus pilas ya no
# cabía en 1 GB. Normalizar un FLAC fallaba siempre (D-383).
LIMITS = {"mem_mb": 1024, "limit_data": True, "stack_mb": FFMPEG_STACK_MB}
BASE = ["-nostdin", "-hide_banner", "-loglevel", "error", "-protocol_whitelist", "file,pipe"]


def ffmpeg() -> str:
    return shutil.which("ffmpeg") or "ffmpeg"


def probe(path, demuxer: str, cwd) -> dict:
    ffprobe = shutil.which("ffprobe") or "ffprobe"
    with reading_input(1):
        res = run_engine([ffprobe, "-v", "error", "-protocol_whitelist", "file,pipe", "-f", demuxer, "-show_entries",
                          "format=duration:format_tags:stream=index,codec_type,codec_name,channels,sample_rate,width,height:stream_tags"
                          ":stream_disposition=attached_pic", "-of", "json", str(path)],
                         cwd=cwd, timeout=60, mem_mb=512)
    try:
        return json.loads(res.stdout or b"{}")
    except json.JSONDecodeError as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE) from exc


def checked_input(ctx: ToolContext, inp: InputFile) -> tuple[str, float, dict]:
    """Demultiplexor por el tipo real, pista de audio presente y duración dentro del plan."""
    demuxer = DEMUXER.get(inp.ext)
    if not demuxer:
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT)
    info = probe(inp.path, demuxer, ctx.work)
    streams = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
    if not streams:
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "Sin pista de audio")
    duration = float(info.get("format", {}).get("duration") or 0)
    if duration > ctx.plan.audio_minutes * 60:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"audio_length:{-int(-duration // 60)}>{ctx.plan.audio_minutes}")
    return demuxer, duration, {**streams[0], "music": _music(info, streams[0])}


@dataclass
class Music:
    """Lo que identifica una canción: sus etiquetas y la pista que lleva la carátula."""
    tags: dict[str, str] = field(default_factory=dict)
    cover: int | None = None


def _music(info: dict, stream: dict) -> Music:
    """Las etiquetas de una canción. Una grabación de voz también puede llevar título (el iPhone pone la calle donde se
    grabó): solo se conservan si hay artista o álbum. En OGG y Opus van en la pista y no en el archivo."""
    found = {k.lower(): str(v).strip() for tags in (stream.get("tags"), info.get("format", {}).get("tags")) for k, v in (tags or {}).items()}
    tags = {}
    for tag, names in TAGS.items():
        value = next((found[n] for n in names if found.get(n)), "").replace("\0", "")
        if value:
            tags[tag] = value[:500]
    if not {"artist", "album", "album_artist"} & tags.keys():
        return Music()
    cover = next((s["index"] for s in info.get("streams", []) if (s.get("disposition") or {}).get("attached_pic") == 1
                  and s.get("codec_name") in ("mjpeg", "png") and s.get("width") and s.get("height")), None)
    return Music(tags, cover)


def follow(ctx: ToolContext, args: list[str], seconds: float, share: float | None = None, **limits):
    """FFmpeg diciendo cuánto lleva escrito de los `seconds` que va a durar el resultado (D-427)."""
    def heard(chunk: bytes) -> None:
        found = re.findall(rb"out_time_us=(\d+)", chunk)
        if found and seconds > 0:
            ctx.inside(0.95 * int(found[-1]) / 1_000_000 / seconds, share)

    return run_engine([args[0], "-progress", "pipe:1", "-stats_period", "2", *args[1:]], on_stdout=heard, **limits)


def run_audio(ctx: ToolContext, args: list[str], codec: list[str], dst: Path, ext: str, seconds: float, music: Music | None = None,
              share: float | None = None) -> None:
    """Ejecuta FFmpeg con esa salida y, si es una canción, con sus etiquetas y su carátula."""
    tags = [x for k, v in music.tags.items() for x in ("-metadata", f"{k}={v}")] if music and ext in TAGGED else []
    if tags and ext in ("mp3", "aiff"):
        tags += ["-id3v2_version", "3", *(["-write_id3v2", "1"] if ext == "aiff" else [])]  # la 2.3, que entiende también Windows
    cover = music.cover if music and ext in WITH_COVER else None
    end = [*threads(ctx), "-y", str(dst)]
    limits = {"cwd": ctx.work, "timeout": int(max(120, seconds * 3 + 60)), **LIMITS}
    base = [ffmpeg(), *BASE, *threads(ctx), *args, "-sn", "-dn", "-map_metadata", "-1"]
    if cover is not None:
        try:
            follow(ctx, [*base, "-map", f"0:{cover}", "-c:v", "copy", "-disposition:v:0", "attached_pic", *codec, *tags, *end], seconds, share, **limits)
            return
        except ToolError as exc:
            if exc.transient:
                raise
            log.warning("Carátula que no se puede copiar: %s", exc)  # la canción importa más que su imagen
    follow(ctx, [*base, "-vn", *codec, *tags, *end], seconds, share, **limits)


def threads(ctx: ToolContext) -> list[str]:
    """Antes de `-i`, los hilos que leen; sin esto son tantos como núcleos tenga la máquina."""
    return ["-threads", str(max(1, ctx.threads))]


def channel_args(canales: str) -> list[str]:
    return ["-ac", "1"] if canales == "mono" else ["-ac", "2"] if canales == "estereo" else []


def run(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    wav = ctx.tool in WAV_TOOLS
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        demuxer, duration, stream = checked_input(ctx, inp)
        ext = "wav" if wav else "mp3"
        name = derived_name(inp.name, "", ext)
        tmp = ctx.work / f"audio-{n}.{ext}"
        codec = (["-c:a", "pcm_s16le", "-ar", o.frecuencia] if wav else ["-c:a", "libmp3lame", *BITRATE[o.calidad]]) + channel_args(o.canales)
        filters = ["loudnorm=I=-16:TP=-1.5:LRA=11"] if o.normalizar else []
        source = ["-f", demuxer, "-i", str(inp.path), "-map", "0:a:0", *(["-af", ",".join(filters)] if filters else [])]
        run_audio(ctx, source, codec, tmp, ext, duration, stream["music"])
        dst = ctx.output(name)
        shutil.move(tmp, dst)
        outputs.append({"path": str(dst), "name": name})
    return with_batch_zip(ctx, outputs, f"audios-{'wav' if wav else 'mp3'}.zip")
