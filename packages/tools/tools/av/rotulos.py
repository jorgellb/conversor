"""Los subtítulos: cómo se unen las palabras de cada idioma, cuánto ocupan y dónde se cortan (D-428).

Whisper da las palabras a trozos: «C» y «'était», «rendez» y «-vous», cada carácter del chino. Un trozo que no empieza por un
espacio va pegado al anterior. En chino, japonés o tailandés no hay espacios entre palabras, y por ahí también se puede cortar.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

# Escrituras sin espacios entre palabras: tailandés, lao, birmano, jemer, kana e ideogramas (el coreano sí los lleva).
UNSPACED = re.compile("[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0003ffff]")
KATAKANA = re.compile("[\u30a1-\u30ff]")
HIRAGANA = re.compile("[\u3041-\u309f]")
NOT_FIRST = set("、。，．：；？！・）」』】〉》〕ー々ゝゞぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ,.;:!?)]}»”’…%")
NOT_LAST = set("（「『【〈《〔([{«“‘¿¡")
FULL_WIDTH_PUNCT = set("、。，．：；？！…）」』】》")
CLOSING = "\"'»”’)]」』）】"
STRONG = set(".?!…。？！")
SOFT = set(",;:—–，；：、")
# Artículos, preposiciones, conjunciones y pronombres átonos: se corta antes de ellos, nunca después.
WEAK = frozenset((
    "el la los las lo un una unos unas de del al a en con por para sin sobre entre hasta desde que y e o u ni se su sus mi mis tu tus le les me te nos "
    "como si no más muy cuando donde pero porque es ha he han "
    "the an of to in on at for with and or but that which is are was were be been has have had his her its my your our their by from as if not "
    "le les un une des du et ou à au aux dans par pour sur avec qui ne ce cet cette son sa ses leur leurs je tu il elle on nous vous mais où "
    "ai as avons avez ont est sont était étaient qu jusqu lorsqu puisqu "
    "der die das den dem des ein eine einen einem einer und oder von zu zum zur mit im am auf für dass nicht ist sich wie wenn aber "
    "il lo gli i uno di da nel nella su per tra fra non si della delle dei degli del alla al che è sono come ma "
    "os as um uma do da dos das no na nos nas em com sem não ao à é mas quando foi "
    "els amb per als dels i què és"
).split())
WORST = float("inf")


@dataclass
class Word:
    start: float
    end: float
    text: str
    glued: bool = False  # sin espacio delante


@dataclass
class Cue:
    start: float
    end: float
    lines: list[str]


def columns(text: str) -> int:
    """Lo que ocupa en pantalla: un carácter chino, japonés o coreano, el doble que una letra."""
    return sum(0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def _apart(before: str, after: str) -> bool:
    """Entre estos dos trozos sin espacio se puede cortar la línea."""
    a, b = before[-1], after[0]
    if not (UNSPACED.match(a) or UNSPACED.match(b)) or b in NOT_FIRST or a in NOT_LAST:
        return False
    return not (KATAKANA.match(a) and KATAKANA.match(b) and columns(before) < 24)  # un nombre en katakana no se parte


def units(pieces: Iterable[tuple[float, float, str]]) -> list[Word]:
    """Las palabras, a partir de los trozos de Whisper con su espacio delante, si lo llevan."""
    out: list[Word] = []
    spaced = True
    for start, end, raw in pieces:
        text = raw.strip()
        spaced = spaced or raw[:1].isspace()
        if not text:
            continue
        if spaced or not out:
            out.append(Word(start, end, text))
        elif _apart(out[-1].text, text):
            out.append(Word(start, end, text, True))
        else:
            out[-1].text += text
            out[-1].end = end
        spaced = raw[-1:].isspace()
    return out


def split(text: str) -> list[Word]:
    """Las palabras de un texto sin tiempos: por espacios y, en las escrituras que no los usan, por caracteres."""
    pieces = []
    for token in text.split():
        parts = re.findall(f"{UNSPACED.pattern}|(?:(?!{UNSPACED.pattern}).)+", token)
        pieces += [(0.0, 0.0, f" {part}" if i == 0 else part) for i, part in enumerate(parts)]
    return units(pieces)


def _space(before: Word, after: Word) -> bool:
    return not after.glued and before.text[-1] not in FULL_WIDTH_PUNCT


def join(words: list[Word]) -> str:
    return "".join(f" {w.text}" if i and _space(words[i - 1], w) else w.text for i, w in enumerate(words))


def _ends(text: str) -> str:
    """El último carácter que cuenta: en «vale».", el punto."""
    return (text.rstrip(CLOSING) or text)[-1]


def ends_sentence(text: str) -> bool:
    return _ends(text) in STRONG


def _core(text: str, side: int = -1) -> str:
    """«qu'il» acaba en «il» y empieza por «qu»: lo que cuenta para cortar después o antes."""
    return re.split("['’]", text.lower().strip("¿¡«“\"("))[side]


def _cut_cost(word: Word, following: Word) -> float:
    """Lo mal que queda cortar entre estas dos palabras."""
    last = _ends(word.text)
    if last in STRONG:
        return 0
    if last in SOFT:
        return 1
    if following.glued:  # en japonés, mejor tras una partícula y nunca entre un ideograma y su terminación
        return 8 if HIRAGANA.match(following.text) else 3 if HIRAGANA.match(last) else 6
    if UNSPACED.match(last):
        return 1  # aquí el modelo ha puesto un espacio: es una pausa
    if _core(word.text) in WEAK:
        return 9
    return 3 if _core(following.text, 0) in WEAK else 5


class _Line:
    """Unas palabras seguidas, con su ancho acumulado para no volver a medirlas en cada reparto."""

    def __init__(self, words: list[Word], width: int):
        self.words, self.width = words, width
        self.space = [bool(i) and _space(words[i - 1], w) for i, w in enumerate(words)]
        self.upto = [0]
        for w, space in zip(words, self.space, strict=True):
            self.upto.append(self.upto[-1] + columns(w.text) + space)
        self.cut = [_cut_cost(a, b) for a, b in zip(words, words[1:])]

    def wide(self, a: int, b: int) -> int:
        return self.upto[b] - self.upto[a] - self.space[a]

    def layout(self, a: int, b: int) -> tuple[float, int] | None:
        """Una línea o dos que no pasan del ancho: lo mal que queda y dónde empieza la segunda. None si no caben."""
        if b - a == 1 or self.wide(a, b) <= self.width:
            return 0, b
        best = None
        for i in range(a + 1, b):
            first, second = self.wide(a, i), self.wide(i, b)
            if first > self.width:
                break
            if second <= self.width:
                cost = 0.5 * self.cut[i - 1] + 3 * abs(first - second) / self.width
                if best is None or cost < best[0]:
                    best = (cost, i)
        return best

    def lines(self, a: int, i: int, b: int) -> list[str]:
        return [join(self.words[x:y]) for x, y in ((a, i), (i, b)) if y > x]


def wrap(text: str, width: int) -> list[str]:
    """Una línea si cabe; si no, dos; un texto que no cabe en dos ocupa las menos que pueda, cortadas donde menos molesta."""
    words = split(text)
    if not words:
        return []
    line, n = _Line(words, width), len(words)
    fit = line.layout(0, n)
    if fit:
        return line.lines(0, fit[1], n)
    best: list[tuple[float, int]] = [(0, 0)] + [(WORST, 0)] * n
    for i in range(1, n + 1):
        for j in range(i - 1, -1, -1):
            wide = line.wide(j, i)
            if wide > width and i - j > 1:
                break
            cost = best[j][0] + 100 + (0.5 * line.cut[i - 1] if i < n else 0) + 3 * max(0.0, 1 - wide / width) ** 2
            if cost < best[i][0]:
                best[i] = (cost, j)
    out, i = [], n
    while i:
        j = best[i][1]
        out.append(join(words[j:i]))
        i = j
    return out[::-1]


def _runs(words: list[Word], pause: float) -> list[list[Word]]:
    """Lo que va seguido: hasta un silencio o el final de una frase (una de menos de segundo y medio va con la siguiente)."""
    runs: list[list[Word]] = []
    for w in words:
        last = runs[-1] if runs else None
        if last and w.start - last[-1].end < pause and not (ends_sentence(last[-1].text) and w.start - last[0].start > 1.5):
            last.append(w)
        else:
            runs.append([w])
    return runs


def _cut(run: list[Word], width: int, max_duration: float) -> list[tuple[int, int, list[str]]]:
    """Reparte lo que va seguido en subtítulos, eligiendo todos los cortes a la vez: los que menos molestan en conjunto."""
    n, line = len(run), _Line(run, width)
    best: list[tuple[float, int, int]] = [(0, 0, 0)] + [(WORST, 0, 0)] * n
    for i in range(1, n + 1):
        after = line.cut[i - 1] if i < n else 0
        for j in range(i - 1, -1, -1):
            fit = line.layout(j, i) if i - j == 1 or run[i - 1].end - run[j].start <= max_duration else None
            if fit is None:
                break  # con más palabras tampoco cabe
            alone = 20 * max(0.0, 0.3 - line.wide(j, i) / (2 * width)) if i - j < n else 0  # una o dos palabras sueltas
            cost = best[j][0] + after + fit[0] + alone + 4
            if cost < best[i][0]:
                best[i] = (cost, j, fit[1])
    out, i = [], n
    while i:
        _, j, second = best[i]
        out.append((j, i, line.lines(j, second, i)))
        i = j
    return out[::-1]


READING = 17  # letras por segundo que se leen sin correr


def cues(words: list[Word], width: int = 42, max_duration: float = 7.0, min_duration: float = 1.0, pause: float = 1.0) -> list[Cue]:
    """Subtítulos de una o dos líneas de `width` columnas y hasta `max_duration` segundos. Cada uno se queda lo que se tarda en
    leerlo si cabe antes del siguiente."""
    out = []
    for run in _runs(words, pause):
        out += [Cue(run[a].start, run[b - 1].end, lines) for a, b, lines in _cut(run, width, max_duration)]
    for i, cue in enumerate(out):
        reading = min(max_duration, max(min_duration, columns("".join(cue.lines)) / READING))
        want = max(cue.end, cue.start + reading)
        following = out[i + 1].start - 0.05 if i + 1 < len(out) else None
        cue.end = min(want, following) if following is not None and following > cue.start else want
    return out
