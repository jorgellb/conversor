"""MIDI de muestra para las pruebas, escritos byte a byte: los fallos están en lo que los programas hacen a su manera."""
from __future__ import annotations

import struct

PPQ = 480


def vlq(n: int) -> bytes:
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def chunk(name: bytes, body: bytes) -> bytes:
    return name + struct.pack(">I", len(body)) + body


def track(events: list[tuple[int, bytes]], rest: int = 0, end: bool = True) -> bytes:
    """(tick, mensaje) en cualquier orden. `rest`: los ticks de silencio que declara detrás; sin `end`, sin su final."""
    body, last = b"", 0
    for tick, message in sorted(events, key=lambda e: e[0]):
        body += vlq(tick - last) + message
        last = tick
    return chunk(b"MTrk", body + (vlq(rest) + b"\xff\x2f\x00" if end else b""))


def midi(*tracks: bytes, division: int = PPQ, fmt: int | None = None) -> bytes:
    return b"MThd" + struct.pack(">IHHH", 6, int(len(tracks) > 1) if fmt is None else fmt, len(tracks), division) + b"".join(tracks)


def meta(kind: int, data: bytes) -> bytes:
    return b"\xff" + bytes([kind]) + vlq(len(data)) + data


def name(text: str, encoding: str = "latin-1") -> bytes:
    return meta(3, text.encode(encoding))


def notes(pitches: list[int], beats: float = 1, start: float = 0, channel: int = 0, velocity: int = 90, closed: bool = True) -> list[tuple[int, bytes]]:
    """Una melodía de notas seguidas, de `beats` negras cada una."""
    events = []
    for i, pitch in enumerate(pitches):
        at = int((start + i * beats) * PPQ)
        events.append((at, bytes([0x90 | channel, pitch, velocity])))
        if closed:
            events.append((at + int(beats * PPQ) - 10, bytes([0x80 | channel, pitch, 0])))
    return events
