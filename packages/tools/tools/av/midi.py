"""midi-a-mp3 y midi-a-wav (7.13, F6-L, D-228): FluidSynth (LGPL, programa externo) con el banco FluidR3_GM (MIT) y
FFmpeg LGPL para el MP3.

El MIDI se lee entero y se vuelve a escribir limpio (midifile). Su duración se calcula antes de sintetizar, con el límite
de minutos de audio del plan (9.3): un MIDI de pocos bytes con notas larguísimas o un tempo lentísimo daría horas de WAV.
"""
from __future__ import annotations

import math
import shutil
import signal
import wave
from pathlib import Path

from core.errors import ErrorCode, ToolError
from tools.av import midifile
from tools.av.audio import BITRATE, run_audio
from tools.base import ToolContext, derived_name, run_engine
from tools.pdf.common import with_batch_zip

MAX_MIDI_BYTES = 5 * 1024 * 1024
TAIL_SECONDS = 3  # la cola de la reverberación de la última nota
MIN_FILE_MB = 128
GAIN = 0.7
TOP = 10 ** (-1 / 20)  # -1 dB: el MP3 se pasa un poco de lo que marca el WAV
LOUDNESS = -16  # dB, como al normalizar en las demás herramientas de audio


def load(data: bytes) -> midifile.Song:
    if len(data) > MAX_MIDI_BYTES:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, "file_mb:>5")
    song = midifile.read(data)
    if not song.notes:  # solo datos o ajustes: saldría un audio mudo o una hoja en blanco
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "midi_no_notes")
    return song


def synth(ctx: ToolContext, src: Path, rate: str, dst: Path, seconds: float, gain: float = GAIN) -> None:
    """WAV estéreo de 16 bits. Su tamaño queda limitado por lo que dura según el lector (más la cola y un margen), aunque
    FluidSynth y el lector no coincidan; y un WAV casi vacío de un MIDI con notas es un MIDI que FluidSynth no ha
    entendido, no un resultado (D-233)."""
    exe = Path(ctx.settings.FLUIDSYNTH_BIN)
    font = Path(ctx.settings.SOUNDFONT)
    if not exe.is_file() or not font.is_file():
        raise ToolError(ErrorCode.ENGINE_FAILED, "fluidsynth no está instalado")
    env = {"LD_LIBRARY_PATH": ctx.settings.ENGINES_LIBRARY_PATH} if ctx.settings.ENGINES_LIBRARY_PATH else None
    # Con menos de unos 64 MB, FluidSynth muere al arrancar (SIGXFSZ antes de crear el WAV): el tope nunca baja de 128 MB.
    budget_mb = max(MIN_FILE_MB, int((seconds * 1.25 + TAIL_SECONDS + 30) * int(rate) * 4 / 1024 / 1024) + 2)
    result = run_engine([str(exe), "-n", "-i", "-q", "-g", f"{gain:.4f}", "-r", rate, "-T", "wav", "-F", str(dst.name), str(font), str(src.name)],
                        cwd=ctx.work, timeout=int(max(120, seconds * 2 + 60)), mem_mb=1536, extra_env=env, max_file_mb=budget_mb,
                        ok_codes=(0, -signal.SIGXFSZ))
    if result.returncode == -signal.SIGXFSZ:  # el WAV llegó al tope: el MIDI suena más de lo que dice
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, "El MIDI suena más de lo que dice")
    frames = (dst.stat().st_size - 44) // 4 if dst.exists() else 0
    if frames < int(rate) * min(seconds, 0.5) * 0.5 or b"error:" in result.stderr.lower():
        raise ToolError(ErrorCode.CORRUPT_FILE, "midi_unsupported")


def _measure(wav: Path, rate: int) -> tuple[float, float]:
    """La muestra más alta (de 0 a 1) y el volumen medio de lo que suena, en dB."""
    import numpy as np

    top, powers, window = 0, [], rate * 4 // 10 * 2  # ventanas de 0,4 s en estéreo
    with wave.open(str(wav)) as w:
        while block := w.readframes(window * 50):
            samples = np.frombuffer(block, "<i2")
            top = max(top, int(samples.max()), -int(samples.min()))
            size = min(len(samples), window)
            parts = samples[:len(samples) // size * size].reshape(-1, size).astype(np.float32) / 32768
            powers.append(np.square(parts).mean(axis=1) * 2)  # la suma de los dos canales
    power = np.concatenate(powers) if powers else np.zeros(1)
    sounding = power[power > power.mean() / 10]  # sin los silencios, que no cuentan para el oído
    return top / 32768, 10 * math.log10(sounding.mean()) if len(sounding) else -120.0


def play(ctx: ToolContext, src: Path, rate: str, dst: Path, seconds: float) -> list[str]:
    """Toca el MIDI en un WAV y devuelve los filtros que lo dejan a su volumen: el pico a -1 dB. Con una ganancia fija, una
    orquesta a todo volumen salía recortada (distorsionada) y un piano suave casi no se oía: cada MIDI trae su volumen."""
    synth(ctx, src, rate, dst, seconds)
    gain, (peak, level) = GAIN, _measure(dst, int(rate))
    if peak >= 0.999:  # recortado: no se sabe cuánto se pasaba, así que se repite bajo
        gain = GAIN / 10
        synth(ctx, src, rate, dst, seconds, gain)
        peak, level = _measure(dst, int(rate))
    if not peak:  # todos los volúmenes a cero
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "midi_no_notes")
    if peak < TOP / 10:  # amplificar tanto un audio de 16 bits se oiría como soplido: se toca más fuerte
        synth(ctx, src, rate, dst, seconds, min(10.0, gain * TOP / peak * 0.9))
        peak, level = _measure(dst, int(rate))
    up = 20 * math.log10(TOP / peak)
    # Unos pocos golpes muy altos dejarían bajito todo lo demás: se frenan ellos, como mucho 6 dB.
    more = min(6.0, max(0.0, LOUDNESS - level - up))
    return ["-af", f"volume={up + more:.2f}dB:precision=float" + (f",alimiter=limit={TOP:.4f}:level=false:latency=true" if more else "")]


def run(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    wav = ctx.tool == "midi-a-wav"
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        song = load(inp.path.read_bytes())
        seconds = song.seconds()
        if seconds + TAIL_SECONDS > ctx.plan.audio_minutes * 60:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"audio_length:{-int(-(seconds + TAIL_SECONDS) // 60)}>{ctx.plan.audio_minutes}")
        ctx.work.mkdir(parents=True, exist_ok=True)
        src = ctx.work / f"midi-{n}.mid"
        src.write_bytes(midifile.write(song, merge=True))
        raw = ctx.work / f"midi-{n}.wav"
        volume = play(ctx, src, o.frecuencia if wav else "44100", raw, seconds)
        ext = "wav" if wav else "mp3"
        name = derived_name(inp.name, "", ext)
        out = ctx.work / f"midi-{n}-final.{ext}"
        codec = ["-c:a", "pcm_s16le", "-ar", o.frecuencia] if wav else ["-c:a", "libmp3lame", *BITRATE[o.calidad]]
        run_audio(ctx, ["-f", "wav", "-i", str(raw), "-map", "0:a:0"], [*volume, *codec], out, ext, seconds + TAIL_SECONDS)
        raw.unlink()
        dst = ctx.output(name)
        shutil.move(out, dst)
        outputs.append({"path": str(dst), "name": name, "note": None})
    return with_batch_zip(ctx, outputs, f"{ctx.tool}.zip")
