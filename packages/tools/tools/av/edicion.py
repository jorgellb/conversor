"""cortar-audio, unir-audios, normalizar-volumen y cambiar-velocidad-audio (7.8) con FFmpeg.

La salida puede ser MP3, WAV o el mismo formato que la entrada (si FFmpeg tiene su codificador; si no, MP3 y aviso), sin perder
bits ni bajar de tasa (`formato.py`). Un corte sin fundidos no se vuelve a comprimir: copia el sonido original (D-431).
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from core.errors import ErrorCode, ToolError
from tools.av import formato
from tools.av.audio import BASE, LIMITS, Chapter, Music, checked_input, ffmpeg, moved, probe, run_audio, threads
from tools.av.specs import parse_time
from tools.av.volumen import level
from tools.base import ToolContext, derived_name, run_engine
from tools.pdf.common import with_batch_zip

NOTES = {
    "es": {"as_mp3": "No se puede guardar en {fmt}: va en MP3.", "loudness": "Volumen: de {before} a {after} LUFS.",
           "short": "No llega a {target} porque sus picos ya están en el máximo; subirlo más los aplastaría.",
           "copied": "Cortado sin volver a comprimir: el sonido es el original."},
    "en": {"as_mp3": "It cannot be saved as {fmt}: it is in MP3.", "loudness": "Loudness: from {before} to {after} LUFS.",
           "short": "It does not reach {target} because its peaks are already at the maximum; going louder would crush them.",
           "copied": "Cut without compressing again: the sound is the original."},
}


def output_spec(ext: str, salida: str, stream: dict) -> tuple[formato.Format, bool]:
    """(contenedor, codificación, extensión) y si hubo que cambiar a MP3."""
    if salida == "wav":
        return formato.wav(stream), False
    same = formato.same(ext, stream) if salida == "mismo" else None
    return same or formato.mp3(stream), salida == "mismo" and same is None


def _labels(ctx: ToolContext) -> dict[str, str]:
    return NOTES.get(ctx.locale, NOTES["es"])


def _lufs(ctx: ToolContext, value: float) -> str:
    text = f"{value:.1f}".removesuffix(".0").replace("-", "−")
    return text if ctx.locale == "en" else text.replace(".", ",")


def _encode(ctx: ToolContext, args: list[str], spec: formato.Format, dst: Path, seconds: float, music: Music | None = None,
            share: float | None = None, chapters: list[Chapter] = (), start: float = 0) -> None:
    muxer, codec, ext = spec
    run_audio(ctx, args, [*codec, "-f", muxer], dst, ext, seconds, music, share, chapters, start)


def _deliver(ctx: ToolContext, tmp: Path, name: str, notes: list[str]) -> dict:
    dst = ctx.output(name)
    shutil.move(tmp, dst)
    return {"path": str(dst), "name": name, "note": " ".join(notes) or None}


# En estos formatos, sin cabecera con la duración, ffprobe la estima por la tasa de bits del principio (D-277).
ESTIMATED = {"mp3", "aac", "amr"}


def real_duration(ctx: ToolContext, demuxer: str, path: Path, estimated: float) -> float:
    """La duración de verdad: en los formatos que solo la estiman, decodificando el audio entero."""
    if demuxer not in ESTIMATED:
        return estimated
    res = run_engine([ffmpeg(), *BASE, *threads(ctx), "-f", demuxer,
                      "-i", str(path), "-map", "0:a:0", "-progress", "pipe:1", "-f", "null", "-"],
                     cwd=ctx.work, timeout=int(max(120, ctx.plan.audio_minutes * 60)), **LIMITS)
    found = re.findall(r"out_time_us=(\d+)", (res.stdout or b"").decode("ascii", "replace"))
    seconds = int(found[-1]) / 1_000_000 if found else estimated
    if seconds > ctx.plan.audio_minutes * 60:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"audio_length:{-int(-seconds // 60)}>{ctx.plan.audio_minutes}")
    return seconds


def _copy_cut(ctx: ToolContext, inp, demuxer: str, stream: dict, start: float, end: float, dst: Path) -> bool:
    """Corta copiando los trozos comprimidos tal cual (mp3, aac, ogg, opus y wma). El corte cae en el trozo más cercano, a unas
    centésimas de lo pedido y nunca de menos. Dice si ha salido bien; si no, se corta recodificando."""
    margin = formato.copy_margin(inp.ext, stream)
    if margin is None:
        return False
    muxer, _, ext = formato.same(inp.ext, stream)
    source = ["-f", demuxer, "-i", str(inp.path)]
    at, until = max(0.0, start - margin[0]), end + margin[1]
    sound = dst.with_name(f"sonido-{dst.name}")
    try:
        # Con `-ss` tras la entrada se cuentan los trozos uno a uno; antes, en MP3 y OGG se salta a ojo.
        run_audio(ctx, [*source, "-map", "0:a:0", "-ss", f"{at:.3f}", "-to", f"{until:.3f}"], ["-c:a", "copy", "-f", muxer], sound, ext,
                  until - at, Music(stream["music"].tags), chapters=stream["chapters"])  # FFmpeg los corre él mismo por `-ss`
        length = float(probe(sound, demuxer, ctx.work).get("format", {}).get("duration") or 0)
        if abs(real_duration(ctx, demuxer, sound, length) - (end - start)) > 0.35:
            return False
    except ToolError as exc:
        if exc.transient:
            raise
        return False
    if stream["music"].cover is None:
        shutil.move(sound, dst)
        return True
    # La carátula, aparte: en la misma orden, `-ss` se la salta.
    joined = [*BASE, "-f", demuxer, "-i", str(sound), *source, "-map", "0:a:0", "-map", f"1:{stream['music'].cover}", "-c", "copy",
              "-disposition:v:0", "attached_pic", *(["-id3v2_version", "3"] if ext == "mp3" else []), "-f", muxer, "-y", str(dst)]
    try:
        run_engine([ffmpeg(), *threads(ctx), *joined], cwd=ctx.work, timeout=120, **LIMITS)
    except ToolError as exc:
        if exc.transient:
            raise
        shutil.move(sound, dst)
    return True


def run_cut(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        demuxer, duration, stream = checked_input(ctx, inp)
        duration = real_duration(ctx, demuxer, inp.path, duration)
        start = parse_time(o.inicio) or 0.0
        end = parse_time(o.fin) if o.fin.strip() else duration
        end = min(end, duration)
        if start >= end:
            raise ToolError(ErrorCode.INVALID_OPTIONS, "audio_cut_range")
        length = end - start
        spec, as_mp3 = output_spec(inp.ext, o.salida, stream)
        tmp = ctx.work / f"corte-{n}.{spec[2]}"
        name = derived_name(inp.name, "-recortado", spec[2])
        same = o.salida == "mismo" or o.salida == inp.ext
        if same and not o.fundido_entrada and not o.fundido_salida and _copy_cut(ctx, inp, demuxer, stream, start, end, tmp):
            outputs.append(_deliver(ctx, tmp, name, [_labels(ctx)["copied"]]))
            continue
        filters = [f"atrim=start={start:.3f}:end={end:.3f}", "asetpts=PTS-STARTPTS"]
        if o.fundido_entrada > 0:
            filters.append(f"afade=t=in:st=0:d={min(o.fundido_entrada, length / 2):.3f}")
        if o.fundido_salida > 0:
            fade = min(o.fundido_salida, length / 2)
            filters.append(f"afade=t=out:st={length - fade:.3f}:d={fade:.3f}")
        _encode(ctx, ["-f", demuxer, "-i", str(inp.path), "-map", "0:a:0", "-af", ",".join(filters)], spec, tmp, length, stream["music"],
                chapters=moved(stream["chapters"], start, length))
        notes = [_labels(ctx)["as_mp3"].format(fmt=inp.ext.upper())] if as_mp3 else []
        outputs.append(_deliver(ctx, tmp, name, notes))
    return with_batch_zip(ctx, outputs, "audios-recortados.zip")


LOSSLESS = {"wav", "aiff", "flac"}


def _joined_stream(streams: list[dict]) -> dict:
    """Con qué se guarda lo unido: como la primera pista, y con la mayor calidad de todas."""
    known = all(s["kbps"] and not formato.bits_of(s) for s in streams)
    return {**streams[0], "kbps": max(s["kbps"] for s in streams) if known else 0,
            "channels": max(int(s.get("channels") or 1) for s in streams),
            "sample_rate": max(int(s.get("sample_rate") or 44100) for s in streams)}


def _joined_chapters(ctx: ToolContext, streams: list[dict], at: list[float], durations: list[float]) -> list[Chapter]:
    """Los capítulos que traía cada pista, en su sitio nuevo, y los de las pistas que no traen, si se piden (D-445). Un solo capítulo
    con el nombre del archivo no se pone sin pedirlo: el nombre puede decir más de lo que se quiere compartir."""
    out: list[Chapter] = []
    for i, (inp, stream) in enumerate(zip(ctx.inputs, streams, strict=True)):
        end = at[i + 1] if i + 1 < len(at) else at[i] + durations[i]
        if stream["chapters"]:
            out += [Chapter(at[i] + c.start, min(at[i] + c.end, end), c.title) for c in stream["chapters"] if at[i] + c.start < end]
        elif ctx.options.capitulos:
            out.append(Chapter(at[i], end, Path(inp.name).stem))
    return out


def run_join(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    if len(ctx.inputs) < 2:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "audio_join_two")
    args: list[str] = []
    streams: list[dict] = []
    demuxers: list[str] = []
    durations: list[float] = []
    for inp in ctx.inputs:
        demuxer, duration, stream = checked_input(ctx, inp)
        streams.append(stream)
        demuxers.append(demuxer)
        durations.append(duration)
        args += ["-f", demuxer, "-i", str(inp.path)]
    if o.fundido_cruzado > 0 or o.capitulos or any(s["chapters"] for s in streams):  # hay que saber dónde empieza cada pista
        durations = [real_duration(ctx, d, inp.path, seconds) for d, inp, seconds in zip(demuxers, ctx.inputs, durations, strict=True)]
    total = sum(durations)
    if total > ctx.plan.audio_minutes * 60:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"audio_length:{-int(-total // 60)}>{ctx.plan.audio_minutes}")
    n = len(ctx.inputs)
    spec, as_mp3 = output_spec(ctx.inputs[0].ext, o.salida, _joined_stream(streams))
    # La frecuencia más alta de todas, sin pasar de lo que admite el formato de salida; en mono solo si todas lo son.
    rate = min(max(int(s.get("sample_rate") or 44100) for s in streams), 192_000 if spec[2] in LOSSLESS else 48_000)
    layout = "mono" if all(s.get("channels") == 1 for s in streams) else "stereo"
    start, even = 0.0, [""] * n
    if o.normalizar:  # cada pista a su nivel, para que no se note el salto entre una grabación floja y otra fuerte
        start = 0.5
        done = 0.0
        for i, inp in enumerate(ctx.inputs):
            part = durations[i] / max(total, 0.001) * start
            try:
                even[i] = level(ctx, ["-f", demuxers[i], "-i", str(inp.path)], rate, -16, durations[i], (done, done + part), 1.0)[0] + ","
            except ToolError as exc:
                if exc.detail not in ("audio_silence", "audio_too_short"):  # esas se unen como están
                    raise
            done += part
    graph = [f"[{i}:a:0]{even[i]}aresample={rate},aformat=sample_fmts={'dblp' if spec[2] in LOSSLESS else 'fltp'}:channel_layouts={layout}[a{i}]"
             for i in range(n)]
    at = [0.0] * n  # dónde empieza cada pista en lo unido
    if o.fundido_cruzado > 0:
        last = "a0"
        for i in range(1, n):
            # Más largo que una de las dos pistas, acrossfade no saca nada: como mucho, la mitad de la más corta.
            fade = max(0.01, min(o.fundido_cruzado, durations[i - 1] / 2, durations[i] / 2))
            at[i] = at[i - 1] + durations[i - 1] - fade
            graph.append(f"[{last}][a{i}]acrossfade=d={fade:.3f}[x{i}]")
            last = f"x{i}"
        final = last
    else:
        labels = []
        for i in range(n):
            labels.append(f"[a{i}]")
            at[i] = at[i - 1] + durations[i - 1] + o.pausa if i else 0.0
            if o.pausa > 0 and i < n - 1:
                graph.append(f"anullsrc=r={rate}:cl={layout},atrim=duration={o.pausa:.3f}[s{i}]")
                labels.append(f"[s{i}]")
        graph.append(f"{''.join(labels)}concat=n={len(labels)}:v=0:a=1[j]")
        final = "j"
    tmp = ctx.work / f"unido.{spec[2]}"
    _encode(ctx, [*args, "-filter_complex", ";".join(graph), "-map", f"[{final}]"], spec, tmp, total, share=1.0, start=start,
            chapters=_joined_chapters(ctx, streams, at, durations))
    notes = [_labels(ctx)["as_mp3"].format(fmt=ctx.inputs[0].ext.upper())] if as_mp3 else []
    return [_deliver(ctx, tmp, f"{Path(ctx.inputs[0].name).stem or 'audio'}-unido.{spec[2]}", notes)]


def run_normalize(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        demuxer, duration, stream = checked_input(ctx, inp)
        source, target = ["-f", demuxer, "-i", str(inp.path)], float(o.objetivo)
        gain, before, after = level(ctx, source, int(stream.get("sample_rate") or 48000), target, duration)
        spec, as_mp3 = output_spec(inp.ext, o.salida, stream)
        tmp = ctx.work / f"normalizado-{n}.{spec[2]}"
        _encode(ctx, [*source, "-map", "0:a:0", "-af", gain], spec, tmp, duration, stream["music"], chapters=stream["chapters"], start=0.5)
        notes = [_labels(ctx)["loudness"].format(before=_lufs(ctx, before), after=_lufs(ctx, after))]
        if target - after > 1:
            notes.append(_labels(ctx)["short"].format(target=_lufs(ctx, target)))
        if as_mp3:
            notes.append(_labels(ctx)["as_mp3"].format(fmt=inp.ext.upper()))
        outputs.append(_deliver(ctx, tmp, derived_name(inp.name, "-normalizado", spec[2]), notes))
    return with_batch_zip(ctx, outputs, "audios-normalizados.zip")


def tempo_chain(factor: float) -> list[str]:
    """atempo admite 0,5–2,0 por filtro en FFmpeg antiguos: se encadena para ir más allá conservando el tono."""
    chain = []
    while factor > 2.0:
        chain.append("atempo=2.0")
        factor /= 2.0
    while factor < 0.5:
        chain.append("atempo=0.5")
        factor /= 0.5
    chain.append(f"atempo={factor:.6f}")
    return chain


def run_speed(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        demuxer, duration, stream = checked_input(ctx, inp)
        rate = int(stream.get("sample_rate") or 44100)
        filters = tempo_chain(o.velocidad) if o.conservar_tono else [f"asetrate={round(rate * o.velocidad)}", f"aresample={rate}"]
        spec, as_mp3 = output_spec(inp.ext, o.salida, stream)
        tmp = ctx.work / f"velocidad-{n}.{spec[2]}"
        _encode(ctx, ["-f", demuxer, "-i", str(inp.path), "-map", "0:a:0", "-af", ",".join(filters)], spec, tmp, duration / o.velocidad, stream["music"],
                chapters=moved(stream["chapters"], 0, duration, o.velocidad))
        notes = [_labels(ctx)["as_mp3"].format(fmt=inp.ext.upper())] if as_mp3 else []
        outputs.append(_deliver(ctx, tmp, derived_name(inp.name, f"-x{o.velocidad:g}".replace(".", ","), spec[2]), notes))
    return with_batch_zip(ctx, outputs, "audios-velocidad.zip")
