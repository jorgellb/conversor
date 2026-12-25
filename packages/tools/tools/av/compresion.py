"""comprimir-audio (D-465): el mismo audio con menos kbps, o los que hagan falta para que quepa en un tamaño.

Nunca sube la tasa de lo que ya venía comprimido: volver a comprimirlo a la misma solo le quita calidad. La carátula de una
canción pesa a veces tanto como la canción, así que también se reduce.
"""
from __future__ import annotations

import dataclasses
import shutil
from pathlib import Path

from tools.av import formato
from tools.av.audio import Music, checked_input, run_audio
from tools.av.edicion import real_duration
from tools.base import InputFile, ToolContext, derived_name
from tools.pdf.common import with_batch_zip

NOTES = {
    "es": {"done": "De {before} a {after} ({pct} % menos){mono}.", "mono": ", en mono",
           "cover": "De {before} a {after} ({pct} % menos): el sonido ya ocupaba poco y se ha reducido la carátula.",
           "same": "Ya venía así de comprimido, así que se devuelve el original. Si necesitas que ocupe menos, elige una compresión más fuerte.",
           "same_strong": "Ya ocupaba muy poco: comprimirlo más lo dejaría difícil de entender, así que se devuelve el original.",
           "fits": "Ya cabe en {limit}: se devuelve sin tocar el sonido.",
           "too_long": "No cabe en {limit}: con la menor calidad que aún se entiende ocupa {after}. Córtalo en partes."},
    "en": {"done": "From {before} to {after} ({pct}% less){mono}.", "mono": ", in mono",
           "cover": "From {before} to {after} ({pct}% less): the sound was already small, so the cover picture was reduced.",
           "same": "It was already this compressed, so the original is returned. If you need it to be smaller, choose a stronger compression.",
           "same_strong": "It was already very small: compressing it further would make it hard to understand, so the original is returned.",
           "fits": "It already fits in {limit}: the sound is returned untouched.",
           "too_long": "It does not fit in {limit}: at the lowest quality that can still be understood it takes {after}. Cut it into parts."},
}
# kbps de cada nivel, en estéreo y en mono. A igual sonido, Opus necesita menos que MP3 y que AAC.
RATES = {"mp3": {"ligera": (160, 96), "media": (96, 56), "fuerte": (32, 32)},
         "m4a": {"ligera": (160, 96), "media": (96, 56), "fuerte": (32, 32)},
         "opus": {"ligera": (112, 64), "media": (64, 40), "fuerte": (20, 20)}}
LOWEST = {"mp3": 16, "m4a": 16, "opus": 8}
HIGHEST = {"mp3": 320, "m4a": 256, "opus": 192}
# Por debajo de esto, dos canales suenan peor que uno solo con todos los bits.
STEREO_FROM = {"mp3": 64, "m4a": 56, "opus": 32}
MP3_STEPS = (16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)
COVER_SIDE = 600
LEAST_SAVING = 0.95


@dataclasses.dataclass(frozen=True)
class Target:
    ext: str
    kbps: int
    channels: int


def _size(n: float, locale: str) -> str:
    text = f"{n / 1e6:.1f}".removesuffix(".0") + " MB" if n >= 1e6 else f"{max(1, round(n / 1e3))} KB"
    return text if locale == "en" else text.replace(".", ",")


def _codec(t: Target, stream: dict) -> list[str]:
    """La codificación, con la frecuencia que esa tasa puede llenar: con pocos kbps, repartirlos en agudos que no caben suena peor."""
    channels = ["-ac", str(t.channels)]
    if t.ext == "opus":
        return ["-c:a", "libopus", "-b:a", f"{t.kbps}k", *(["-application", "voip"] if t.kbps <= 24 else []), *channels, "-f", "ogg"]
    each = t.kbps / t.channels
    top = 16000 if each < 32 else 24000 if each < 40 else 32000 if each < 48 else 48000
    rate = min(top, int(stream.get("sample_rate") or 44100))
    usual = next((r for r in (8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000) if r >= rate), 48000)
    codec = ["-c:a", "libmp3lame", "-b:a", f"{t.kbps}k"] if t.ext == "mp3" else ["-c:a", "aac", "-b:a", f"{t.kbps}k"]
    return [*codec, "-ar", str(usual), *channels, "-f", "mp3" if t.ext == "mp3" else "ipod"]


def _target(ext: str, kbps: float, channels: int) -> Target:
    """El destino con esos kbps, o los más cercanos por debajo que admita el formato."""
    kbps = max(LOWEST[ext], min(HIGHEST[ext], int(kbps)))
    if ext == "mp3":
        kbps = max(s for s in MP3_STEPS if s <= kbps)
    return Target(ext, kbps, 1 if kbps < STEREO_FROM[ext] else min(2, channels))


def _smaller_cover(music: Music) -> list[str]:
    if music.cover_side <= COVER_SIDE:
        return ["-c:v", "copy"]
    return ["-c:v", "mjpeg", "-q:v", "4", "-vf", f"scale='min({COVER_SIDE},iw)':-2,format=yuvj420p"]


def _keep(ctx: ToolContext, inp: InputFile, source: list[str], stream: dict, n: int, duration: float, music: Music) -> tuple[Path, str]:
    """El sonido original tal cual, sin sus datos y con la carátula a su tamaño."""
    muxer, _codec_args, ext = formato.same(inp.ext, stream) or ("amr", [], inp.ext)
    tmp = ctx.work / f"original-{n}.{ext}"
    run_audio(ctx, source, ["-c:a", "copy", "-f", muxer], tmp, ext, duration, music, chapters=stream["chapters"], cover=_smaller_cover(music))
    return tmp, ext


def run(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    t = NOTES.get(ctx.locale, NOTES["es"])
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        demuxer, duration, stream = checked_input(ctx, inp)
        source, music = ["-f", demuxer, "-i", str(inp.path), "-map", "0:a:0"], stream["music"]
        before, channels = inp.path.stat().st_size, int(stream.get("channels") or 2)
        kbps = 0 if formato.is_lossless(stream) else float(stream["kbps"])
        limit = round(o.tamano_mb * 1e6) if o.nivel == "tamano" else None
        if limit:
            duration = real_duration(ctx, demuxer, inp.path, duration)
            room = max(0, limit * 0.985 - 3000) * 8 / 1000 / max(duration, 0.1)
            # Más kbps de los que traía no le devuelven nada.
            goal = _target(o.formato, min(room, kbps * 1.15) if kbps else room, channels)
        else:
            goal = _target(o.formato, RATES[o.formato][o.nivel][channels == 1], channels)
        note, tmp, ext = "", None, goal.ext
        if limit and before <= limit:
            tmp, ext = _keep(ctx, inp, source, stream, n, duration, music)
            note = t["fits"].format(limit=_size(limit, ctx.locale))
        elif limit or not kbps or goal.kbps < kbps * LEAST_SAVING:
            tmp = ctx.work / f"comprimido-{n}.{ext}"
            while True:
                run_audio(ctx, source, _codec(goal, stream), tmp, ext, duration, music, chapters=stream["chapters"], cover=_smaller_cover(music))
                after = tmp.stat().st_size
                if not limit or after <= limit:
                    break
                if music.cover is not None:  # lo primero que sobra
                    music = dataclasses.replace(music, cover=None)
                elif goal.kbps <= LOWEST[ext]:
                    note = t["too_long"].format(limit=_size(limit, ctx.locale), after=_size(after, ctx.locale))
                    break
                else:
                    goal = _target(ext, min(goal.kbps - 1, goal.kbps * limit / after * 0.98), channels)
            if not limit and after >= before * LEAST_SAVING:
                tmp = None
            elif not note:
                note = t["done"].format(before=_size(before, ctx.locale), after=_size(after, ctx.locale), pct=min(99, round(100 * (1 - after / before))),
                                        mono=t["mono"] if goal.channels == 1 < channels else "")
        if tmp is None:
            tmp, ext = _keep(ctx, inp, source, stream, n, duration, music)
            after = tmp.stat().st_size
            note = t["same_strong" if o.nivel == "fuerte" else "same"] if after >= before * LEAST_SAVING else t["cover"].format(
                before=_size(before, ctx.locale), after=_size(after, ctx.locale), pct=min(99, round(100 * (1 - after / before))))
        name = derived_name(inp.name, "-compressed" if ctx.locale == "en" else "-comprimido", ext)
        dst = ctx.output(name)
        shutil.move(tmp, dst)
        outputs.append({"path": str(dst), "name": name, "note": note})
    return with_batch_zip(ctx, outputs, "audios-comprimidos.zip")
