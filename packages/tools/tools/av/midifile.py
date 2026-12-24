"""El MIDI tal como lo necesitan FluidSynth y MuseScore para que salga como lo escribió su programa.

Los dos leen el archivo al pie de la letra y tropiezan con lo que hacen muchos programas: el MIDI dentro de un RIFF (.rmi),
bloques propios entre las pistas (los de Yamaha), pistas sin su final, tiempos en fotogramas, notas que nadie cierra (se
quedan sonando hasta el final) o minutos de silencio detrás de la última. Aquí se lee entero y se vuelve a escribir limpio;
si es para MuseScore, además con los textos en UTF-8 (es lo único que entiende), el título y la letra en su nota.
"""
from __future__ import annotations

import bisect
import re
import struct
from dataclasses import dataclass, field

from core.errors import ErrorCode, ToolError
from tools import textenc

MAX_TRACKS = 512
DRUMS = 9
Event = tuple[int, bytes]  # (tick, mensaje entero, con su byte de estado)
# Nombres que pone el programa, o que dicen qué suena: no son un título.
GENERIC = re.compile(r"""(?ix) ^\W* (untitled | sin\ t[ií]tulo | (new\ )?song | sequence | secuencia | seq | default | name | title | midi(\ out)? | meta(\ track)?
    | (tempo|conductor|control|master)(\ track|\ map)? | staff | pentagrama | track | pista | instrument | inst | channel | canal
    | ((acoustic|grand|electric|ac\.|el\.|solo)\ )* (piano|keyboard|teclado|organ|[oó]rgano|guitar|guitarra|bass|bajo|violin|viol[ií]n|viola|cello|flute|flauta
      |strings|cuerdas|drums|percussion|bater[ií]a|voice|voz|vocals?|melody|melod[ií]a|lead|right\ hand|left\ hand|mano\ derecha|mano\ izquierda))? [\W\d_]* $""")

# Los instrumentos que MuseScore llama igual que casi todo el mundo: con la pista «Flute» de una flauta escribía «Flute, Flute».
NAMES = {6: "harpsichord", 8: "celesta", 9: "glockenspiel", 11: "vibraphone", 12: "marimba", 13: "xylophone", 19: "church organ", 22: "harmonica", 40: "violin", 41: "viola",
         42: "cello", 43: "contrabass", 46: "harp", 47: "timpani", 56: "trumpet", 57: "trombone", 58: "tuba", 60: "french horn", 64: "soprano sax", 65: "alto sax",
         66: "tenor sax", 67: "baritone sax", 68: "oboe", 69: "english horn", 70: "bassoon", 71: "clarinet", 72: "piccolo", 73: "flute", 74: "recorder", 105: "banjo"}


def _bad() -> ToolError:
    return ToolError(ErrorCode.CORRUPT_FILE, "midi")


def _vlq(data: bytes, i: int) -> tuple[int, int]:
    value = 0
    for _ in range(4):
        if i >= len(data):
            raise _bad()
        byte = data[i]
        i += 1
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            return value, i
    raise _bad()


def _number(n: int) -> bytes:
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def meta(kind: int, data: bytes) -> bytes:
    return b"\xff" + bytes([kind]) + _number(len(data)) + data


def _payload(message: bytes) -> bytes:
    _size, i = _vlq(message, 2)
    return message[i:]


@dataclass
class Song:
    division: int
    tracks: list[list[Event]] = field(default_factory=list)
    notes: int = 0
    end: int = 0  # tick en el que se cierra la última nota (o se suelta el último pedal)

    def tempos(self) -> list[tuple[int, int]]:
        found = [(tick, int.from_bytes(_payload(m), "big") or 500_000) for track in self.tracks for tick, m in track
                 if m[:2] == b"\xff\x51" and len(_payload(m)) == 3]
        return sorted(found, key=lambda t: t[0])

    def seconds(self) -> float:
        """Lo que dura hasta que calla la última nota, con su mapa de tempo."""
        end = self.end
        seconds, last, tempo = 0.0, 0, 500_000
        for tick, new in self.tempos():
            if tick > end:
                break
            seconds += (tick - last) * tempo / self.division / 1_000_000
            last, tempo = tick, new
        return seconds + (end - last) * tempo / self.division / 1_000_000


def _track(data: bytes, cut: bool) -> list[Event]:
    """Los eventos de una pista. `cut`: el archivo se acaba antes de lo que dice la pista, así que tiene que traer su final."""
    events: list[Event] = []
    i = tick = status = 0
    while i < len(data):
        delta, i = _vlq(data, i)
        tick += delta
        if i >= len(data):
            break
        byte = data[i]
        if byte == 0xFF:
            if data[i + 1:i + 2] == b"\x2f":
                return events
            size, j = _vlq(data, i + 2)
            events.append((tick, data[i:j + size]))
            i = j + size
        elif byte in (0xF0, 0xF7):
            size, j = _vlq(data, i + 1)
            events.append((tick, data[i:j + size]))
            i = j + size
        else:
            if byte & 0x80:
                status, i = byte, i + 1
            if not status:
                raise _bad()
            size = 1 if status & 0xF0 in (0xC0, 0xD0) else 2
            events.append((tick, bytes([status]) + data[i:i + size]))
            i += size
    if cut or i > len(data):  # la música no está entera: mejor decirlo que dar media canción
        raise _bad()
    return events


def _close_notes(song: Song) -> None:
    """Cada nota con su final: las que nadie cierra, donde empieza la siguiente de su canal (como las escribe MuseScore) o, si
    es la última, una negra después. Sin esto un órgano se queda sonando hasta el final de la pieza."""
    for track in song.tracks:
        open_notes: dict[tuple[int, int], list[int]] = {}  # las que empiezan después del último final de esa tecla
        sounding: dict[tuple[int, int], int] = {}
        starts: dict[int, list[int]] = {}
        for tick, m in track:
            kind = m[0] & 0xF0
            if kind == 0x90 and m[2]:
                key = (m[0] & 0x0F, m[1])
                song.notes += 1
                sounding[key] = sounding.get(key, 0) + 1
                open_notes.setdefault(key, []).append(tick)
                channel = starts.setdefault(m[0] & 0x0F, [])
                if not channel or channel[-1] != tick:
                    channel.append(tick)
            elif kind == 0x80 or kind == 0x90:
                key = (m[0] & 0x0F, m[1])
                open_notes.pop(key, None)
                if sounding.get(key):  # un final de más no cuenta: hay teclados que mandan los de todas las teclas al acabar
                    sounding[key] -= 1
                    song.end = max(song.end, tick)
        extra: list[Event] = []
        for (channel, pitch), pending in open_notes.items():
            for tick in pending:
                later = starts[channel]
                k = bisect.bisect_right(later, tick)
                stop = later[k] if k < len(later) else tick + song.division
                extra.append((stop, bytes([0x80 | channel, pitch, 0])))
                song.end = max(song.end, stop)
        if extra:
            # Antes que lo demás de su instante: si la siguiente es la misma nota, primero se cierra y luego vuelve a sonar.
            track[:] = sorted(extra + track, key=lambda e: e[0])
    if not song.notes:
        return
    # El pedal que se suelta después de la última nota alarga su sonido; lo que venga detrás no se oye.
    down: set[int] = set()
    pedals = sorted(((tick, m) for track in song.tracks for tick, m in track if m[0] & 0xF0 == 0xB0 and m[1] == 64), key=lambda e: e[0])
    last = song.end
    for tick, m in pedals:
        channel = m[0] & 0x0F
        if m[2] >= 64 and tick <= last:
            down.add(channel)
        elif m[2] < 64 and channel in down:
            down.discard(channel)
            if tick > last:
                song.end = max(song.end, min(tick, last + 8 * song.division))


def read(data: bytes) -> Song:
    """Lee un MIDI. El formato 2 (varias piezas sueltas en un archivo) no se puede tocar ni escribir como una sola."""
    if data[:4] == b"RIFF" and data[8:12] == b"RMID":  # .rmi: el MIDI va en su bloque «data»
        start = data.find(b"MThd", 12, 4096)
        data = data[start:] if start > 0 else b""
    if data[:4] != b"MThd" or len(data) < 14:
        raise _bad()
    length, fmt, count, division = struct.unpack(">IHHH", data[4:14])
    if division == 0:
        raise _bad()
    if fmt == 2 and count > 1:
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "midi_unsupported")
    smpte = None
    if division & 0x8000:
        # Fotogramas por segundo y ticks por fotograma: se pasa a negras de un segundo (29 son 29,97, el de la televisión).
        fps, sub = 256 - (division >> 8), division & 0xFF
        if fps not in (24, 25, 29, 30) or not sub:
            raise _bad()
        division, smpte = (30 if fps == 29 else fps) * sub, 1_001_000 if fps == 29 else 1_000_000
    song = Song(division)
    pos, chunks = 8 + length, 0
    while pos + 8 <= len(data):
        name, chunks = data[pos:pos + 4], chunks + 1
        size = int.from_bytes(data[pos + 4:pos + 8], "big")
        body, pos = data[pos + 8:pos + 8 + size], pos + 8 + size
        if name != b"MTrk":  # los demás bloques se saltan, como dice la norma
            continue
        song.tracks.append(_track(body, pos > len(data)))
        if len(song.tracks) > MAX_TRACKS:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "MIDI con demasiadas pistas")
    if not song.tracks or chunks < count:  # faltan pistas: el archivo está cortado
        raise _bad()
    if smpte is not None:
        song.tracks = [[e for e in track if e[1][:2] != b"\xff\x51"] for track in song.tracks]
        song.tracks[0].insert(0, (0, meta(0x51, smpte.to_bytes(3, "big"))))
    _close_notes(song)
    if song.end > 0x0FFFFFFF:  # lo más que cabe en un MIDI
        raise _bad()
    return song


def write(song: Song, merge: bool = False) -> bytes:
    """El MIDI limpio: con el final de cada pista y sin nada detrás de la última nota. `merge`: todo en una pista, que suena
    igual (FluidSynth no pasa de 128)."""
    tracks = [sorted((e for track in song.tracks for e in track), key=lambda e: e[0])] if merge else song.tracks
    out = [b"MThd" + struct.pack(">IHHH", 6, int(len(tracks) > 1), len(tracks), song.division)]
    for n, track in enumerate(tracks):
        body, last = [], 0
        for tick, message in track:
            if tick > song.end:
                break
            body += (_number(tick - last), message)
            last = tick
        body += (_number(song.end - last if n == 0 else 0), b"\xff\x2f\x00")
        raw = b"".join(body)
        out.append(b"MTrk" + struct.pack(">I", len(raw)) + raw)
    return b"".join(out)


# ---------- Para MuseScore: textos, título y letra


LATIN = ("cp1252", "cp850", "mac_roman")


def _codec(raw: bytes) -> str:
    """La tabla de los nombres y la letra: el MIDI no la dice, y muchos son de los noventa."""
    try:
        raw.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        pass
    other = textenc.detect(raw)
    if other:
        return other

    def fit(codec: str) -> float:
        text = [c for c in raw.decode(codec, errors="replace") if c > "\x7f"]
        good = sum(c in "áéíóúñüàèòçãõâêîôûäöëïßåæøÁÉÍÓÚÑÜÀÈÒÇÖÄÅØ¿¡ºª«»©’" for c in text)
        return 2 * good - len(text) + (codec == "cp1252")  # a igualdad, la de Windows

    return max(LATIN, key=fit)


def _onsets(song: Song) -> list[list[int]]:
    """Cuándo empieza cada nota de cada instrumento (pista y canal), sin la batería."""
    found: dict[tuple[int, int], list[int]] = {}
    for n, track in enumerate(song.tracks):
        for tick, m in track:
            if m[0] & 0xF0 == 0x90 and m[2] and m[0] & 0x0F != DRUMS:
                ticks = found.setdefault((n, m[0] & 0x0F), [])
                if not ticks or ticks[-1] != tick:
                    ticks.append(tick)
    return list(found.values())


def _syllables(texts: list[tuple[int, str]]) -> list[tuple[int, str, bool]]:
    """(tick, sílaba, si acaba la palabra). En los karaokes la palabra acaba en un espacio, y «/» y «\\» empiezan línea y estrofa."""
    out: list[tuple[int, str, bool]] = []
    spaced = any(t[:1] == " " or t[-1:] == " " for _tick, t in texts)
    for tick, text in texts:
        if out and text[:1] in " /\\\r\n":
            out[-1] = (*out[-1][:2], True)
        clean = re.sub(r"[\s/\\]+", " ", text).strip()
        if clean:
            out.append((tick, clean, not spaced or text[-1] in " \r\n" or not clean[-1].isalpha() or clean[-1] >= "\u2e80"))
    if out:
        out[-1] = (*out[-1][:2], True)
    return out


def _place(song: Song, texts: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """La letra en el instante de su nota: MuseScore pierde la sílaba que no cae justo donde empieza una, y la segunda si caen dos."""
    syllables = _syllables(texts)
    near = song.division // 4

    def closest(ticks: list[int], tick: int) -> int:
        k = bisect.bisect_left(ticks, tick)
        return min(ticks[max(0, k - 1):k + 1], key=lambda t: abs(t - tick))

    best, hits = None, 0.0
    for ticks in _onsets(song):
        found = sum(abs(closest(ticks, tick) - tick) <= near for tick, *_ in syllables)
        # A igualdad, el que tenga menos notas sueltas sin letra: la melodía y no el acompañamiento.
        score = found + found / len(ticks) / 2
        if score > hits:
            best, hits = ticks, score
    placed: dict[int, str] = {}
    glue = ""
    for tick, text, ends in syllables:
        if best is not None and hits >= len(syllables) / 2:
            note = closest(best, tick)
            if abs(note - tick) > near:  # sobre una nota ya empezada
                note = best[max(0, bisect.bisect_right(best, tick) - 1)]
            tick = note
        if tick in placed:
            placed[tick] = placed[tick].removesuffix("-") + glue + text
        else:
            placed[tick] = text
        glue = " " if ends else ""
        placed[tick] += "" if ends else "-"
    return sorted(placed.items())


def for_score(song: Song) -> Song:
    """La misma música con los textos como los entiende MuseScore: UTF-8, el título y el autor arriba y la letra en sus notas."""
    texts = [m for track in song.tracks for _tick, m in track if m[0] == 0xFF and 1 <= m[1] <= 9]
    codec = _codec(b"".join(_payload(m) for m in texts))

    def text(message: bytes) -> str:
        return _payload(message).decode(codec, errors="replace").replace("\0", "")

    def has_notes(track: list[Event]) -> bool:
        return any(m[0] & 0xF0 == 0x90 for _tick, m in track)

    karaoke = any(m[1] == 1 and _payload(m)[:2] == b"@K" for m in texts)
    # La letra va en los eventos de letra o, en los karaokes, en los de texto. Un texto suelto («hecho con…») no es letra.
    ticks = {kind: {tick for track in song.tracks for tick, m in track if m[:2] == bytes((0xFF, kind)) and _payload(m)[:1] != b"@"} for kind in (1, 5)}
    lyric = 5 if len(ticks[5]) >= len(ticks[1]) else 1
    credits = [text(m)[2:].strip() for m in texts if m[1] in (1, 5) and _payload(m)[:2] == b"@T"]
    first = song.tracks[0]
    titled = False
    if not credits and (len(song.tracks) == 1 or not has_notes(first)):
        # El nombre de la primera pista es el de la pieza; el de las demás, el de su instrumento.
        name = next((text(m).strip() for _tick, m in first if m[:2] == b"\xff\x03"), "")
        if not GENERIC.match(name):
            credits, titled = [name], True
    out = Song(song.division, [], song.notes, song.end)
    pending = [meta(kind, line.encode()) for kind, line in ((0x10, credits[0] if credits else ""), (0x12, "\n".join(credits[1:]))) if line]
    # La armadura suele ir en la pista de los compases y el tempo, y MuseScore solo mira las que tienen notas: salía sin ella.
    # Una de do mayor no se copia: muchos programas la ponen siempre, y MuseScore adivina la buena por las notas.
    keys = [(tick, m) for track in song.tracks if not has_notes(track) for tick, m in track if m[:2] == b"\xff\x59"]
    if all(_payload(m)[:1] == b"\0" for _tick, m in keys) or any(m[:2] == b"\xff\x59" for track in song.tracks if has_notes(track) for _tick, m in track):
        keys = []
    for n, track in enumerate(song.tracks):
        events: list[Event] = []
        words = [(tick, text(m)) for tick, m in track if m[:2] == bytes((0xFF, lyric)) and _payload(m)[:1] != b"@"]
        played = {NAMES.get(m[1]) for _tick, m in track if m[0] & 0xF0 == 0xC0}
        if pending and has_notes(track):
            events, pending = [(0, m) for m in pending], []
        if keys and any(m[0] & 0xF0 == 0x90 and m[0] & 0x0F != DRUMS for _tick, m in track):
            events, keys = events + keys, []
        for tick, m in track:
            if m[0] != 0xFF or m[1] > 9:
                events.append((tick, m))
            elif m[1] not in (1, 5) and not (m[1] == 3 and (titled and n == 0 or text(m).strip().casefold() in played)):
                events.append((tick, meta(m[1], text(m).strip().encode())))
        events.sort(key=lambda e: e[0])
        if len({tick for tick, _ in words}) >= (1 if lyric == 5 or karaoke else 4):
            events = sorted(events + [(tick, meta(5, line.encode())) for tick, line in _place(song, words)], key=lambda e: e[0])
        out.tracks.append(events)
    return out
