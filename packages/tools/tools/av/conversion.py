"""convertir-audio (D-466): de cualquier audio, o del sonido de un vídeo, al formato que se pida.

Si el sonido ya viene en la codificación de ese formato se copia tal cual: un vídeo MP4 lleva dentro el AAC de un M4A. Si no, sale con
la calidad pedida, sin pasar de lo que traía, y a los formatos sin pérdida, con los bits del original.
"""
from __future__ import annotations

import shutil

from tools.av import formato
from tools.av.audio import channel_args, checked_input, run_audio
from tools.av.volumen import level
from tools.base import ToolContext, derived_name
from tools.pdf.common import with_batch_zip

NOTES = {
    "es": {"copied": "El sonido es el original, sin volver a comprimir.",
           "no_gain": "Suena igual que el original: pasar a {fmt} no recupera lo que se perdió al comprimirlo, y ocupa más."},
    "en": {"copied": "The sound is the original, not compressed again.",
           "no_gain": "It sounds the same as the original: turning it into {fmt} does not bring back what was lost when it was compressed, and it takes more space."},
}
# kbps en estéreo; en mono, algo más de la mitad.
KBPS = {"mp3": {"alta": 320, "normal": 192, "baja": 128}, "m4a": {"alta": 256, "normal": 160, "baja": 96},
        "ogg": {"alta": 256, "normal": 160, "baja": 96}, "opus": {"alta": 192, "normal": 128, "baja": 64}}
# Lo mínimo por canal para lo que venía muy comprimido, como una nota de voz.
LEAST = {"mp3": 48, "m4a": 64, "ogg": 48, "opus": 24}
SAME_CODEC = {"mp3": {"mp3"}, "m4a": {"aac"}, "ogg": {"vorbis"}, "opus": {"opus"}, "flac": {"flac"}}
MUXER = {"mp3": "mp3", "m4a": "ipod", "ogg": "ogg", "opus": "ogg", "flac": "flac"}


def _lossy(ext: str, quality: str, stream: dict, channels: int) -> list[str]:
    kbps = KBPS[ext][quality] * (0.6 if channels == 1 else 1)
    kbps = round(min(kbps, formato.rate_for(stream, LEAST[ext], 320) or kbps))
    if ext == "mp3":
        rate = int(stream.get("sample_rate") or 44100)
        kbps = min(max(s for s in formato.STEPS if s <= kbps), 64 if rate <= 12000 else 160 if rate <= 24000 else 320)
        return ["-c:a", "libmp3lame", "-b:a", f"{kbps}k"]
    if ext == "ogg":
        return ["-c:a", "libvorbis", "-q:a", str(formato.vorbis_quality(kbps, stream, channels))]
    return ["-c:a", "aac" if ext == "m4a" else "libopus", "-b:a", f"{kbps}k"]


def run(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    t = NOTES.get(ctx.locale, NOTES["es"])
    ext = o.formato
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        demuxer, duration, stream = checked_input(ctx, inp, "auto")
        source, start = ["-f", demuxer, "-i", str(inp.path), "-map", stream["map"]], 0.0
        there = int(stream.get("channels") or 2)
        channels = {"mono": 1, "estereo": 2}.get(o.canales, there)
        notes = [stream["note"]] if stream["note"] else []
        lossless = ext not in KBPS
        if stream.get("codec_name") in SAME_CODEC.get(ext, ()) and channels == there and not o.normalizar \
                and (lossless or o.calidad != "baja" or stream["kbps"] <= KBPS[ext]["baja"] * 1.15):
            codec = ["-c:a", "copy", "-f", MUXER[ext]]
            notes.append(t["copied"])
        elif lossless:
            muxer, args, _ = formato.same(ext, stream)
            codec = [*args, *channel_args(o.canales), "-f", muxer]
            if not formato.is_lossless(stream):
                notes.append(t["no_gain"].format(fmt=ext.upper()))
        else:
            # El sonido envolvente de una película, en estéreo: es lo que espera quien abre un audio.
            codec = [*_lossy(ext, o.calidad, stream, min(2, channels)), "-ac", str(min(2, channels)), "-f", MUXER[ext]]
        if o.normalizar:
            start = 0.5
            source += ["-af", level(ctx, source, int(stream.get("sample_rate") or 48000), -16, duration, (0, start))[0]]
        tmp = ctx.work / f"audio-{n}.{ext}"
        run_audio(ctx, source, codec, tmp, ext, duration, stream["music"], chapters=stream["chapters"], start=start)
        name = derived_name(inp.name, "", ext)
        dst = ctx.output(name)
        shutil.move(tmp, dst)
        outputs.append({"path": str(dst), "name": name, "note": " ".join(notes) or None})
    return with_batch_zip(ctx, outputs, f"audios-{ext}.zip")
