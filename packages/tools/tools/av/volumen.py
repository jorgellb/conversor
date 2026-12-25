"""Llevar un audio a un volumen (LUFS, EBU R128) sin deformarlo (D-431).

Se mide con `ebur128` y se aplica una sola ganancia a todo el archivo. Si algún pico se saldría, un limitador rebaja solo ese pico.
`loudnorm`, que se usaba antes, pasa a comprimir la dinámica en cuanto un pico no cabe o hay mucho contraste entre lo flojo y lo
fuerte: la ganancia subía y bajaba hasta 6 dB dentro de una frase, el resultado se quedaba lejos del objetivo sin decirlo y, a 28 veces
el tiempo real, un audio de 4 horas no acababa en su plazo.
"""
from __future__ import annotations

import re

import numpy as np

from core.errors import ErrorCode, ToolError
from tools.av.audio import LIMITS, ffmpeg, follow, threads
from tools.base import ToolContext

PEAK = -1.5  # dBTP: lo que piden las plataformas para que su propia compresión no sature
CLOSE = 0.3  # LU de diferencia que nadie oye
TRIES = 3  # veces que se sube un poco más para compensar lo que ha quitado el limitador


def _knocks(m: np.ndarray) -> np.ndarray:
    """Los golpes sueltos: menos de una décima de segundo (cinco bloques, que se solapan) y 10 LU por encima de lo que los rodea."""
    around = np.lib.stride_tricks.sliding_window_view(np.pad(m, 15, mode="reflect"), 31) if len(m) > 31 else None
    if around is None:
        return np.zeros(len(m), bool)
    loud = m > np.median(around, axis=1) + 10
    edges = np.flatnonzero(np.diff(np.concatenate([[0], loud.astype(np.int8), [0]])))
    for start, end in edges.reshape(-1, 2):
        if end - start > 6:
            loud[start:end] = False
    return loud if loud.mean() < 0.15 else np.zeros(len(m), bool)  # si son muchos, son el propio sonido: una percusión


def integrated(m: np.ndarray) -> float:
    """El volumen integrado de EBU R128 a partir de sus bloques, sin contar los golpes sueltos.

    La norma descarta lo que está 10 LU por debajo de la media: bastan tres golpes en la mesa para que en una reunión grabada de
    lejos no cuente ninguna voz, y el audio parezca fuerte."""
    m = m[~_knocks(m)]
    m = m[m > -70]
    if not len(m):
        return -np.inf
    power = 10 ** (m / 10)
    return float(10 * np.log10(power[m > 10 * np.log10(power.mean()) - 10].mean()))


def measure(ctx: ToolContext, source: list[str], chain: str, seconds: float, span: tuple[float, float], share: float | None) -> tuple[float, float]:
    """Volumen integrado (LUFS) de la fuente tras pasar por `chain`, y su pico real (dBTP) si no pasa por nada."""
    blocks = ctx.work / "volumen.txt"
    ear = f"ebur128=metadata=1:framelog=quiet{'' if chain else ':peak=true'},ametadata=mode=print:key=lavfi.r128.M:file={blocks.name}"
    res = follow(ctx, [ffmpeg(), "-nostdin", "-hide_banner", "-protocol_whitelist", "file,pipe", *threads(ctx), *source, *([] if "-map" in source else ["-map", "0:a:0"]),
                       "-af", f"{chain},{ear}" if chain else ear, "-f", "null", "-"],
                 seconds, share, span, cwd=ctx.work, timeout=int(max(120, seconds * 2 + 60)), **LIMITS)
    m = np.array([float(x) for x in re.findall(r"lavfi\.r128\.M=(-?[\d.]+)", blocks.read_text("ascii", "replace"))])
    blocks.unlink()
    peak = re.search(r"\bPeak:\s+(-?[\d.]+|-inf) dBFS", (res.stderr or b"").decode("utf-8", "replace"))
    if not peak and not chain:
        raise ToolError(ErrorCode.ENGINE_FAILED, "ebur128 sin medida")
    return integrated(m[3:]), float(peak[1]) if peak else PEAK  # los tres primeros bloques aún no tienen sus 400 ms


def level(ctx: ToolContext, source: list[str], rate: int, target: float, seconds: float, span: tuple[float, float] = (0, 0.5),
          share: float | None = None) -> tuple[str, float, float]:
    """El filtro que deja la fuente en `target` LUFS, lo que medía y lo que medirá."""
    start, end = span
    step = (end - start) / (TRIES + 2)
    before, peak = measure(ctx, source, "", seconds, (start, start + step), share)
    if before == -np.inf:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "audio_silence" if peak < -60 or seconds >= 0.5 else "audio_too_short")
    gain = target - before
    if peak + gain <= PEAK:
        return f"volume={gain:.2f}dB", before, target

    def limited(db: float) -> str:
        return f"volume={db:.2f}dB,alimiter=limit={PEAK}dB:attack=5:release=50:level=false:latency=true"

    after, _ = measure(ctx, source, limited(gain), seconds, (start + step, start + 2 * step), share)
    for n in range(2, TRIES + 2):
        missing = target - after
        if missing <= CLOSE:
            break
        louder, _ = measure(ctx, source, limited(gain + missing), seconds, (start + n * step, start + (n + 1) * step), share)
        if louder - after < missing / 2:  # se lo come el limitador: ya no son golpes sueltos sino el sonido entero, y se aplastaría
            break
        gain, after = gain + missing, louder
    # A 192 kHz, para que el limitador vea también los picos que caen entre dos muestras.
    return f"aresample=192000,{limited(gain)},aresample={rate}", before, after
