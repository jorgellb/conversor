"""mp4-a-webm, webm-a-mp4, mov-a-mp4, mkv-a-mp4, avi-a-mp4, video-a-gif y gif-a-mp4 (7.9, F5-V1, D-241) con FFmpeg LGPL.

- Solo con vídeo en el plan (9.3: Pro, hasta 1 h y 1 GB) y dentro de sus minutos.
- Si los códecs de entrada caben en el contenedor de salida (H.264, HEVC o AV1 con AAC, MP3, Opus o FLAC en MP4; VP8,
  VP9 o AV1 con Opus o Vorbis en WebM), se remultiplexa con `-c copy`: tarda segundos y no se codifica nada.
- Si no, se recodifica: a WebM con VP9 y Opus; a MP4 con H.264 solo si `VIDEO_H264_ENCODING_ENABLED` está encendido (y el
  FFmpeg tiene codificador de H.264: la compilación LGPL no trae x264) y, si no, con AV1 (SVT-AV1) y AAC, y se avisa.
- Recodificar un vídeo HEVC (iPhone) es decodificar HEVC: necesita `HEVC_DECODE_ENABLED` (11); remultiplexarlo, no.
- El sonido AC-3, E-AC-3 o ALAC cabe en un MP4, pero Chrome, Firefox y muchos Android no lo reproducen y el vídeo sale mudo:
  se pasa a AAC, que tarda segundos (D-381).
- Al recodificar, un vídeo HDR se adapta a pantallas normales; sin eso sale lavado (D-381).
- Van todas las pistas de sonido, los subtítulos de texto y los capítulos (`pistas.py`, D-432).
- Se quitan los metadatos globales (fecha, GPS, aplicación) y se conservan el giro y el resto de la pista.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from core.errors import ErrorCode, ToolError
from core.flags import thematic_enabled
from tools.av.audio import BASE, FFMPEG_STACK_MB, ffmpeg, follow, threads
from tools.base import InputFile, ToolContext, derived_name, reading_input, run_engine
from tools.pdf.common import with_batch_zip

DEMUXER = {"mp4": "mov", "mov": "mov", "m4v": "mov", "mkv": "matroska", "webm": "matroska", "avi": "avi", "gif": "gif"}
COPY_OK = {
    "mp4": ({"h264", "hevc", "av1", "mpeg4"}, {"aac", "mp3", "opus", "flac"}),
    "webm": ({"vp8", "vp9", "av1"}, {"opus", "vorbis"}),
}
TARGET = {"mp4-a-webm": "webm", "webm-a-mp4": "mp4", "mov-a-mp4": "mp4", "mkv-a-mp4": "mp4", "avi-a-mp4": "mp4"}
# Fuera la fecha, la ubicación y el programa, del archivo y de cada pista; los títulos de los capítulos se quedan.
NO_METADATA = ["-map_metadata:g", "-1", "-map_metadata:s", "-1"]
MAX_GIF_SECONDS = 30
MAX_GIF_BYTES = 80 * 1024 * 1024

TEXTS = {
    "es": {"copy": "Remultiplexado sin recodificar: la imagen y el sonido son los mismos del original.",
           "av1": "Recodificado a AV1: el MP4 con H.264 no está disponible. Se reproduce en los navegadores, en Windows 10 y 11, en "
                  "Android y en los Mac y iPhone recientes.",
           "h264": "Recodificado a H.264 y AAC.", "vp9": "Recodificado a VP9 y Opus.",
           "audio": "La imagen va sin recodificar; solo se ha recodificado el sonido, para que se oiga en los navegadores y los móviles.",
           "divx": "La imagen está en MPEG-4 (DivX o Xvid), que los navegadores y algunos móviles no reproducen: si no se ve, pásalo por "
                   "Comprimir vídeo, que la recodifica.",
           "hdr": "El vídeo era HDR: los colores se han adaptado a una pantalla normal.",
           "noaudio": "El vídeo no tiene sonido.", "cut": "El vídeo se acaba antes: el GIF dura {s} s desde el inicio elegido."},
    "en": {"copy": "Remuxed without re-encoding: picture and sound are the same as the original.",
           "av1": "Re-encoded to AV1: MP4 with H.264 is not available. It plays in browsers, on Windows 10 and 11, Android and recent "
                  "Macs and iPhones.",
           "h264": "Re-encoded to H.264 and AAC.", "vp9": "Re-encoded to VP9 and Opus.",
           "audio": "The picture is not re-encoded; only the sound was, so that it plays in browsers and on phones.",
           "divx": "The picture is MPEG-4 (DivX or Xvid), which browsers and some phones do not play: if you cannot see it, run it "
                   "through Compress video, which re-encodes it.",
           "hdr": "The video was HDR: its colours have been adapted to a normal screen.",
           "noaudio": "The video has no sound.", "cut": "The video ends sooner: the GIF lasts {s} s from the chosen start."},
}


def _t(ctx: ToolContext) -> dict:
    return TEXTS.get(ctx.locale, TEXTS["es"])


def probe(path: Path, demuxer: str, cwd: Path) -> dict:
    ffprobe = shutil.which("ffprobe") or "ffprobe"
    with reading_input(1):
        res = run_engine([ffprobe, "-v", "error", "-protocol_whitelist", "file,pipe", "-f", demuxer, "-show_entries",
                          "format=duration:stream=index,codec_type,codec_name,width,height,duration,channels,color_transfer:stream_disposition=attached_pic,default,forced"
                          ",hearing_impaired:stream_tags=language,title,filename:stream_side_data=rotation,displaymatrix:format=start_time"
                          ":chapter=start_time,end_time:chapter_tags=title", "-of", "json", str(path)],
                         cwd=cwd, timeout=120, mem_mb=512)
    try:
        return json.loads(res.stdout or b"{}")
    except json.JSONDecodeError as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE) from exc


@lru_cache(maxsize=1)
def encoders() -> frozenset[str]:
    try:
        out = subprocess.run([ffmpeg(), "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return frozenset()
    return frozenset(line.split()[1] for line in out.splitlines() if line.startswith(" V") or line.startswith(" A"))


# SVT-AV1 no acepta lados de menos de 64 px: se rellena con negro hasta 64 (un GIF de 48 × 48, por ejemplo).
AV1_PAD = "pad=w='max(iw,64)':h='max(ih,64)':x='(ow-iw)/2':y='(oh-ih)/2'"
EVEN = "scale=trunc(iw/2)*2:trunc(ih/2)*2"
# De RGB (un GIF, unas diapositivas) a vídeo, con los colores en BT.709 y dicho en el archivo: sin eso FFmpeg usa BT.601 sin
# marcarlo y, en los reproductores que suponen BT.709, un rojo puro sale anaranjado (D-381).
FROM_RGB = ("scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
            "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709")
HDR = {"arib-std-b67", "smpte2084"}  # HLG (móviles y televisión) y PQ (HDR10)
# El blanco de referencia (203 nits) queda en el blanco normal y los tonos medios no cambian; solo se suavizan las luces altas.
TO_SDR = ("zscale=tin={transfer}:pin=bt2020:min=bt2020nc:t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,tonemap=mobius:param=0.8:desat=0,"
          "zscale=t=bt709:m=bt709:r=tv,format=yuv420p")


def av1(crf: int, video: dict | None = None) -> list[str]:
    """SVT-AV1 con el paralelismo acotado: sin `lp` dimensiona sus búferes por los núcleos de la máquina y a 1080p no cabe
    en 1400 MB de datos (D-242; `-threads` no lo limita). Por encima de 1080p, `lp=1`: con 2 un 4K no cabe ni en 2600 MB y
    con 1 y mirando 16 fotogramas por delante se queda en unos 2 GB, también si es HDR (D-245, D-381)."""
    pixels = int((video or {}).get("width") or 0) * int((video or {}).get("height") or 0)
    return ["-c:v", "libsvtav1", "-crf", str(crf), "-preset", "8", "-svtav1-params", "lp=1:lookahead=16" if pixels > 2_400_000 else "lp=2"]


@lru_cache(maxsize=1)
def _has_zscale() -> bool:
    try:
        out = subprocess.run([ffmpeg(), "-hide_banner", "-filters"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return " zscale " in out


def sdr(video: dict) -> str:
    """El filtro que pasa un vídeo HDR a colores normales, o nada si no lo es."""
    transfer = video.get("color_transfer")
    return TO_SDR.format(transfer=transfer) if transfer in HDR and _has_zscale() else ""


def surround(audio: dict | None) -> bool:
    return int((audio or {}).get("channels") or 0) > 2


def audio_args(codec: str, kbps: int, audio: dict | None, stereo: bool = False, n: int = 0) -> list[str]:
    """AAC u Opus a `kbps` por pareja de canales. Con más de dos canales, `stereo` los mezcla en dos; si no, se pasan a una
    disposición de las corrientes: el «5.1(side)» del AC-3 hacía fallar a Opus y daba un AAC fuera de lo normal (D-381)."""
    args = [f"-c:a:{n}", "libopus" if codec == "opus" else "aac"]
    if not surround(audio):
        return [*args, f"-b:a:{n}", f"{kbps}k"]
    if stereo:
        return [*args, f"-ac:a:{n}", "2", f"-b:a:{n}", f"{kbps}k"]
    return [*args, f"-filter:a:{n}", "aformat=channel_layouts=5.1|7.1|3.0|quad" if codec == "opus" else "aformat=channel_layouts=5.1|3.0|4.0",
            f"-b:a:{n}", f"{min(448, kbps * -(-int(audio['channels']) // 2))}k"]


def h264_encoder() -> str | None:
    """El codificador de H.264, solo con VIDEO_H264_ENCODING_ENABLED y si el FFmpeg lo trae (11)."""
    if not thematic_enabled("VIDEO_H264_ENCODING_ENABLED"):
        return None
    return next((e for e in ("libx264", "libopenh264") if e in encoders()), None)


def _seconds(value) -> float | None:
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    return seconds if 0 < seconds < 10**7 else None


def is_cover(stream: dict) -> bool:
    """La carátula de un MP4 o un MKV (`attached_pic`) también es una pista de vídeo: nunca es «el vídeo» (D-245)."""
    return (stream.get("disposition") or {}).get("attached_pic") == 1


def checked(ctx: ToolContext, inp: InputFile) -> tuple[str, dict, float, dict | None, dict | None]:
    """Demultiplexor por el tipo real, pista de vídeo (sin carátulas), duración y minutos del plan. Los minutos cuentan
    para todos los archivos de la tarea, y una duración que el archivo no dice (un MKV grabado en directo) se toma como
    el máximo del plan: todas las órdenes de FFmpeg llevan además `-t` con ese máximo (D-245)."""
    if not ctx.plan.video:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, "video_plan")
    ext = (inp.ext or Path(inp.name).suffix.lstrip(".")).lower()
    demuxer = DEMUXER.get(ext)
    if not demuxer:
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT)
    info = probe(inp.path, demuxer, ctx.work)
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video" and not is_cover(s)), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "video_sin_imagen")
    limit = ctx.plan.video_minutes * 60
    duration = _seconds(info.get("format", {}).get("duration")) or _seconds(video.get("duration"))
    info["_unknown_duration"] = duration is None
    if duration is None:
        duration = float(limit)
    used = getattr(ctx, "_video_seconds", 0.0) + duration
    if duration > limit or (used > limit and not info["_unknown_duration"]):
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"video_minutes:{-int(-used // 60)}>{ctx.plan.video_minutes}")
    ctx._video_seconds = used
    return demuxer, info, duration, video, audio


def cap(ctx: ToolContext) -> list[str]:
    """Tope de salida: nunca más que los minutos del plan, diga el archivo lo que diga."""
    return ["-t", str(ctx.plan.video_minutes * 60)]


def memory_mb(video: dict) -> int:
    """Memoria de datos de FFmpeg: SVT-AV1 y libvpx necesitan unos 2 GB a 4K (D-245); el contenedor av.heavy tiene 3."""
    pixels = int(video.get("width") or 0) * int(video.get("height") or 0)
    return 1400 if pixels <= 2_400_000 else 2600


def ensure_time(ctx: ToolContext, duration: float, video: dict, recode: bool, sounds: int = 0) -> None:
    """Estimación del trabajo de toda la tarea frente a su límite de tiempo: recodificar 1080p con 2 núcleos va a unas 3
    veces la duración (AV1 2,1 y VP9 2,7, D-245), proporcional a los píxeles y una vez más si es HDR; copiar, casi nada, y cada pista de sonido que se recodifica
    (`sounds`), un poco. Si no cabe, se dice antes de empezar en lugar de cortarlo a medias."""
    from core.registry import load_registry

    pixels = int(video.get("width") or 0) * int(video.get("height") or 0)
    factor = (4.0 if sdr(video) else 3.0) * max(0.25, pixels / (1920 * 1080)) * 2 / max(1, ctx.threads) if recode else 0.05
    factor += 0.02 * sounds
    work = getattr(ctx, "_video_work", 0.0) + duration * factor
    budget = load_registry().require(ctx.tool).time_limit * 0.85
    if work > budget:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, "video_too_long")
    ctx._video_work = work


def sound_for(target: str, kbps: int | None = None, stereo: bool = False, copy: bool = True):
    """Los argumentos de cada pista de sonido y si se recodifica: se copia si cabe en el contenedor; si no, a Opus o a AAC."""
    def args(audio: dict, n: int) -> tuple[list[str], bool]:
        if copy and audio.get("codec_name") in COPY_OK["webm" if target == "webm" else "mp4"][1]:
            return [f"-c:a:{n}", "copy"], False
        return (audio_args("opus", kbps or 128, audio, stereo, n) if target == "webm" else audio_args("aac", kbps or 160, audio, stereo, n)), True

    return args


def _encode_args(target: str, video: dict) -> tuple[list[str], str]:
    """Argumentos de la imagen y la nota: copia si cabe en el contenedor; si no, VP9, H.264 o AV1."""
    copy_video = video.get("codec_name") in COPY_OK[target][0]
    if video.get("codec_name") == "hevc" and not copy_video and not thematic_enabled("HEVC_DECODE_ENABLED"):
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "video_hevc")
    chain = ",".join(filter(None, [sdr(video), EVEN]))
    even = ["-vf", chain, "-pix_fmt", "yuv420p"]
    if copy_video:
        vargs, note = ["-c:v", "copy", *(["-tag:v", "hvc1"] if target == "mp4" and video.get("codec_name") == "hevc" else [])], "copy"
    elif target == "webm":
        vargs, note = ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "32", "-row-mt", "1", "-deadline", "good", "-cpu-used", "4", *even], "vp9"
    elif (enc := h264_encoder()) is not None:
        vargs, note = ["-c:v", enc, *(["-crf", "23", "-preset", "medium"] if enc == "libx264" else ["-b:v", "4M"]), *even], "h264"
    else:
        vargs, note = [*av1(32, video), "-vf", f"{chain},{AV1_PAD}", "-pix_fmt", "yuv420p"], "av1"
    return vargs, note


def run(ctx: ToolContext) -> list[dict]:
    from tools.av.pistas import attempt, gather

    t = _t(ctx)
    target = TARGET[ctx.tool]
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        demuxer, info, duration, video, audio = checked(ctx, inp)
        codec, note = _encode_args(target, video)
        ensure_time(ctx, duration, video, note != "copy", sum(s.get("codec_type") == "audio" for s in info.get("streams", [])))
        tmp = ctx.work / f"video-{n}.{target}"

        def make(tracks, inp=inp, demuxer=demuxer, codec=codec, note=note, duration=duration, video=video, tmp=tmp) -> None:
            args = [ffmpeg(), *BASE, *threads(ctx), "-f", demuxer, "-i", str(inp.path), *tracks.inputs, *tracks.maps, *codec, *tracks.args, "-dn",
                    *NO_METADATA, *cap(ctx), *(["-movflags", "+faststart"] if target == "mp4" else []), *threads(ctx), "-y", tmp.name]
            # Memoria de datos y no virtual (SVT-AV1 y libvpx reservan mucho espacio de direcciones, D-237).
            follow(ctx, args, duration, cwd=ctx.work, timeout=int(max(300, duration * (8 if note != "copy" or tracks.recoded else 2) + 120)),
                   mem_mb=memory_mb(video), limit_data=True, stack_mb=FFMPEG_STACK_MB, max_file_mb=4096)

        tracks = attempt(lambda subs, inp=inp, demuxer=demuxer, info=info: gather(ctx, inp, demuxer, info, target, sound_for(target), subtitles=subs), make)
        if not tmp.exists() or not tmp.stat().st_size:
            raise ToolError(ErrorCode.ENGINE_FAILED, "FFmpeg no generó el vídeo")
        name = derived_name(inp.name, "", target)
        dst = ctx.output(name)
        shutil.move(tmp, dst)
        notes = [t["audio" if note == "copy" and tracks.recoded else note]]
        if note == "copy" and video.get("codec_name") == "mpeg4":
            notes.append(t["divx"])
        elif note != "copy" and sdr(video):
            notes.append(t["hdr"])
        notes += [t["noaudio"]] if audio is None else []
        outputs.append({"path": str(dst), "name": name, "note": " ".join([*notes, tracks.note(ctx.locale, target)]).strip()})
    return with_batch_zip(ctx, outputs, f"videos-{target}.zip")


def run_gif(ctx: ToolContext) -> list[dict]:
    """video-a-gif: paleta propia en dos pasadas (palettegen y paletteuse), con los fotogramas por segundo y el ancho."""
    o = ctx.options
    t = _t(ctx)
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        demuxer, _info, duration, video, _audio = checked(ctx, inp)
        if video.get("codec_name") == "hevc" and not thematic_enabled("HEVC_DECODE_ENABLED"):
            raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "video_hevc")
        if o.inicio >= duration - 0.1:
            raise ToolError(ErrorCode.INVALID_OPTIONS, "video_cut_range")
        start = o.inicio
        length = min(o.duracion, MAX_GIF_SECONDS, duration - start)
        dither = "bayer:bayer_scale=3" if o.calidad == "ligera" else "sierra2_4a"
        # Nunca se amplía: un vídeo de 320 px a «800» se queda en 320.
        graph = (f"[0:V:0]fps={o.fps},{sdr(video) + ',' if sdr(video) else ''}scale='min(iw,{o.ancho})':-2:flags=lanczos,split[a][b];[a]palettegen=max_colors={128 if o.calidad == 'ligera' else 256}"
                 f":stats_mode=diff[p];[b][p]paletteuse=dither={dither}:diff_mode=rectangle")
        tmp = ctx.work / f"video-{n}.gif"
        args = [ffmpeg(), *BASE, *threads(ctx), "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-f", demuxer, "-i", str(inp.path),
                "-filter_complex", graph, "-loop", "0" if o.bucle else "-1", "-map_metadata", "-1", "-y", tmp.name]
        follow(ctx, args, length, cwd=ctx.work, timeout=600, mem_mb=memory_mb(video), limit_data=True, stack_mb=FFMPEG_STACK_MB,
                   max_file_mb=MAX_GIF_BYTES // (1024 * 1024))
        if not tmp.exists() or not tmp.stat().st_size:
            raise ToolError(ErrorCode.ENGINE_FAILED, "FFmpeg no generó el GIF")
        name = derived_name(inp.name, "", "gif")
        dst = ctx.output(name)
        shutil.move(tmp, dst)
        notes = [t["cut"].format(s=f"{length:.1f}".rstrip("0").rstrip("."))] if length < o.duracion - 0.05 else []
        if sdr(video):
            notes.append(t["hdr"])
        outputs.append({"path": str(dst), "name": name, "note": " ".join(notes) or None})
    return with_batch_zip(ctx, outputs, "gifs.zip")


def run_gif_mp4(ctx: ToolContext) -> list[dict]:
    """gif-a-mp4: H.264 con su interruptor o AV1, en yuv420p, con lados pares y con +faststart."""
    t = _t(ctx)
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        _demuxer, _info, duration, video, _audio = checked(ctx, inp)
        enc = h264_encoder()
        ensure_time(ctx, duration, video, True)
        codec = (["-c:v", enc, *(["-crf", "20"] if enc == "libx264" else ["-b:v", "3M"])] if enc
                 else av1(30, video))
        tmp = ctx.work / f"gif-{n}.mp4"
        args = [ffmpeg(), *BASE, *threads(ctx), "-f", "gif", "-i", str(inp.path), *cap(ctx), "-vf", f"{EVEN},{'' if enc else AV1_PAD + ','}{FROM_RGB}",
                "-an", "-map_metadata", "-1", *codec, "-movflags", "+faststart", "-y", tmp.name]
        follow(ctx, args, duration, cwd=ctx.work, timeout=int(max(300, duration * 8 + 120)), mem_mb=memory_mb(video), limit_data=True, stack_mb=FFMPEG_STACK_MB,
                   max_file_mb=2048)
        if not tmp.exists() or not tmp.stat().st_size:
            raise ToolError(ErrorCode.ENGINE_FAILED, "FFmpeg no generó el vídeo")
        name = derived_name(inp.name, "", "mp4")
        dst = ctx.output(name)
        shutil.move(tmp, dst)
        outputs.append({"path": str(dst), "name": name, "note": t["h264" if enc else "av1"]})
    return with_batch_zip(ctx, outputs, "gifs-mp4.zip")
