"""La cuenta de las listas y los títulos numerados de un DOCX (dividir-word, D-486).

Un DOCX no guarda los números: se cuentan al abrirlo. Si el capítulo 3 va solo en un archivo diría «1», así que se cuenta el
documento entero como lo hacen Word y LibreOffice y cada archivo sigue donde iba.
"""
from __future__ import annotations

import copy
import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from lxml import etree

from tools.office.unir_word import PPR, _sorted, _val, q

MARKS = ("bullet", "none")
SIDES = {"left", "start", "right", "end", "leftChars", "startChars", "rightChars", "endChars"}
Counts = dict[str, list[int | None]]


@dataclass
class State:
    """Por dónde va la cuenta: el último número de cada nivel de cada lista, y las listas que ya se han usado y en qué nivel."""
    counts: Counts = field(default_factory=dict)
    started: frozenset[tuple[str, int]] = frozenset()


def _roman(n: int) -> str:
    out = ""
    for value, letters in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"),
                           (5, "V"), (4, "IV"), (1, "I")):
        out, n = out + letters * (n // value), n % value
    return out


def shown(n: int, kind: str) -> str:
    """Un número como lo escribe ese formato; los que no se conocen, con cifras."""
    if kind == "decimalZero":
        return f"{n:02}"
    if n > 0 and kind in ("upperRoman", "lowerRoman"):
        return _roman(n) if kind == "upperRoman" else _roman(n).lower()
    if n > 0 and kind in ("upperLetter", "lowerLetter"):  # A… Z, AA, BB…
        letters = chr(65 + (n - 1) % 26) * ((n - 1) // 26 + 1)
        return letters if kind == "upperLetter" else letters.lower()
    return str(n)


def _ilvl(e) -> int:
    value = e.get(q("ilvl")) or "0"
    return int(value) if value.isdigit() else 0


def _number(node, tag: str, usual: int) -> int:
    value = _val(node, tag) or ""
    return int(value) if value.lstrip("-").isdigit() else usual


class Lists:
    def __init__(self, numbering, styles: dict, normal: str | None):
        self.root, self.styles, self.normal = numbering, styles, normal
        self.nums = {e.get(q("numId")): e for e in numbering.findall(q("num"))} if numbering is not None else {}
        self.abstracts = {e.get(q("abstractNumId")): e for e in numbering.findall(q("abstractNum"))} if numbering is not None else {}
        self.kinds = {i: k for i in self.nums if (k := self._kind(i))}
        # Las que solo llevan viñetas no se cuentan.
        self.plain = {k for k, e in self.abstracts.items() if all(_val(lvl, "numFmt") in MARKS for lvl in e.findall(q("lvl")))}
        self.known: dict[str | None, tuple[str | None, int | None, str | None]] = {}
        self.counts: Counts = {}
        self.started: set[tuple[str, int]] = set()

    def _kind(self, num: str) -> str | None:
        """La definición de una lista; puede estar en otra a la que se llega por un estilo."""
        for _ in range(5):
            kind = _val(self.nums.get(num), "abstractNumId")
            link = _val(self.abstracts.get(kind), "numStyleLink")
            if not link:
                return kind if kind in self.abstracts else None
            num = _val(self.styles.get(link), "pPr/numPr/numId") or ""
        return None

    def level(self, num: str, n: int):
        """Cómo es un nivel de una lista: lo que cambia ella o lo que dice su definición."""
        own = next((e.find(q("lvl")) for e in self.nums[num].findall(q("lvlOverride")) if _ilvl(e) == n), None)
        return own if own is not None else next((e for e in self.abstracts[self.kinds[num]].findall(q("lvl")) if _ilvl(e) == n), None)

    def _of_style(self, i: str | None) -> tuple[str | None, int | None, str | None]:
        """La lista de un estilo, su nivel y el estilo que la dice: puede ser uno del que hereda."""
        if i not in self.known:
            num = level = holder = None
            at, seen = i, set()
            while at in self.styles and at not in seen:
                seen.add(at)
                if (pr := self.styles[at].find(f"{q('pPr')}/{q('numPr')}")) is not None:
                    level = level if level is not None or pr.find(q("ilvl")) is None else _number(pr, "ilvl", 0)
                    if num is None and (num := _val(pr, "numId")) is not None:
                        holder = at
                at = _val(self.styles[at], "basedOn")
            if num in self.kinds and level is None:
                linked = [_ilvl(e) for e in self.abstracts[self.kinds[num]].findall(q("lvl")) if _val(e, "pStyle") in (i, holder)]
                level = linked[0] if linked else 0
            self.known[i] = num, level, holder
        return self.known[i]

    def place(self, p) -> tuple[str, int, str | None] | None:
        """La lista y el nivel de un párrafo, y el estilo que se la pone si no es suya."""
        pr = p.find(q("pPr"))
        own = pr.find(q("numPr")) if pr is not None else None
        num, level, holder = self._of_style(_val(pr, "pStyle") or self.normal)
        if own is not None:
            if (mine := _val(own, "numId")) is not None:
                num, level, holder = mine, None, None
            level = _number(own, "ilvl", level or 0)
        return (num, min(level or 0, 8), holder) if num in self.kinds else None

    def restarts(self, num: str) -> dict[int, int]:
        """Los niveles que una lista empieza de nuevo la primera vez que se usan, y en qué número."""
        return {_ilvl(e): _number(e, "startOverride", 1) for e in self.nums[num].findall(q("lvlOverride")) if e.find(q("startOverride")) is not None}

    def margins(self, p, num: str, level: int, holder: str | None) -> dict[str, str]:
        """Los márgenes que un párrafo toma de su lista. Los de un estilo que está por encima del que la pone mandan más."""
        if (lvl := self.level(num, level)) is None or (own := lvl.find(f"{q('pPr')}/{q('ind')}")) is None:
            return {}
        found = {k: v for k, v in own.attrib.items() if k.rsplit("}", 1)[-1] in SIDES}
        at, chain = _val(p, "pPr/pStyle") or self.normal, []
        while holder is not None and at in self.styles and at not in chain:
            chain.append(at)
            at = None if at == holder else _val(self.styles[at], "basedOn")
        for i in reversed(chain):
            if (mine := self.styles[i].find(f"{q('pPr')}/{q('ind')}")) is not None:
                found |= {k: v for k, v in mine.attrib.items() if k.rsplit("}", 1)[-1] in SIDES}
        return found

    def start(self, num: str, n: int) -> int:
        return _number(self.level(num, n), "start", 0 if self.level(num, n) is None else 1)

    def count(self, p) -> None:
        """Un párrafo más."""
        if (at := self.place(p)) is None or self.kinds[at[0]] in self.plain:
            return
        num, level, _ = at
        counts = self.counts.setdefault(self.kinds[num], [None] * 9)
        if (num, level) not in self.started:
            self.started.add((num, level))
            if (again := self.restarts(num).get(level)) is not None:
                counts[level] = again - 1
        for n in range(level):
            if counts[n] is None:  # un nivel que se ha saltado se da por puesto
                counts[n] = self.start(num, n)
        counts[level] = self.start(num, level) if counts[level] is None else counts[level] + 1
        for n in range(level + 1, 9):
            again = _number(self.level(num, n), "lvlRestart", n)
            if again and level < again:
                counts[n] = None

    def state(self) -> State:
        return State({k: list(v) for k, v in self.counts.items()}, frozenset(self.started))

    # --- Un trozo del documento ---

    def carry_on(self, before: State, paragraphs: Iterable):
        """Hace que las listas de un trozo sigan donde iban, y devuelve sus definiciones si ha habido que cambiarlas.

        El primer nivel sigue cambiando por dónde empieza la lista. Los párrafos de más adentro que van antes («3.4», si el 3 se ha
        quedado en otro archivo) no pueden tomarlo de nadie: van en una lista igual con el número de arriba escrito.
        """
        root = None
        floor: dict[str, int] = {}
        copies: dict[str, Copy | None] = {}
        for p in paragraphs:
            if (at := self.place(p)) is None:
                continue
            num, level, holder = at
            kind = self.kinds[num]
            was = before.counts.get(kind)
            if was is None:
                continue
            if level < floor.get(kind, 9):
                floor[kind] = level
                root = copy.deepcopy(self.root) if root is None else root
                copies[kind] = Copy(self, root, kind, level, was, before.started) if level else self._follow(root, kind, was, before.started)
            if new := copies.get(kind):
                new.adopt(p, num, level, holder)
        return root

    def _follow(self, root, kind: str, was: list[int | None], started: frozenset[tuple[str, int]]) -> None:
        """La misma lista, empezando en el número que tocaba."""
        def moved(e) -> None:
            n = _ilvl(e)
            if n < 9 and was[n] is not None and (n == 0 or _val(e, "lvlRestart") == "0"):
                _begin(e, was[n] + 1)

        for e in root.findall(q("abstractNum")):
            for lvl in e.findall(q("lvl")) if e.get(q("abstractNumId")) == kind else ():
                moved(lvl)
        for e in root.findall(q("num")):
            if self.kinds.get(e.get(q("numId"))) != kind:
                continue
            _restarted(e, e.get(q("numId")), started)
            for lvl in e.iterfind(f"{q('lvlOverride')}/{q('lvl')}"):
                moved(lvl)


def _begin(lvl, n: int) -> None:
    e = lvl.find(q("start"))
    if e is None:
        e = etree.Element(q("start"))
        lvl.insert(0, e)
    e.set(q("val"), str(n))


def _restarted(num, i: str, started: frozenset[tuple[str, int]]) -> None:
    """Quita de una lista los reinicios que ya se hicieron antes de este archivo."""
    for over in num.findall(q("lvlOverride")):
        for e in over.findall(q("startOverride")) if (i, _ilvl(over)) in started else ():
            over.remove(e)
        if not len(over):
            num.remove(over)


class Copy:
    """Una lista igual que otra que ya va por la mitad: con los niveles de encima escritos, porque en este archivo no están."""

    def __init__(self, lists: Lists, root, kind: str, level: int, was: list[int | None], started: frozenset[tuple[str, int]]):
        self.lists, self.root, self.level, self.was, self.started = lists, root, level, was, started
        self.nums: dict[str, str] = {}
        ids = [int(e.get(q("abstractNumId"))) for e in root.findall(q("abstractNum")) if (e.get(q("abstractNumId")) or "").isdigit()]
        self.id = str(max(ids, default=0) + 1)
        own = copy.deepcopy(lists.abstracts[kind])
        own.set(q("abstractNumId"), self.id)
        for name in [n for n in own.attrib if n.endswith("}restartNumberingAfterBreak")]:
            del own.attrib[name]
        # Con la misma marca, Word toma dos listas por una.
        if (nsid := own.find(q("nsid"))) is not None:
            nsid.set(q("val"), hashlib.sha256(f"{nsid.get(q('val'))} {self.id}".encode()).hexdigest()[:8].upper())
        for e in list(own.iter(q("pStyle"), q("styleLink"), q("numStyleLink"), q("name"))):
            e.getparent().remove(e)
        for lvl in own.findall(q("lvl")):
            self._level(lvl, kind)
        root.insert(next((i for i, e in enumerate(root) if e.tag in (q("num"), q("numIdMacAtCleanup"))), len(root)), own)

    def _level(self, lvl, kind: str) -> None:
        n, text = _ilvl(lvl), lvl.find(q("lvlText"))
        if n < 9 and self.was[n] is not None and (n == self.level or (n > self.level and _val(lvl, "lvlRestart") == "0")):
            _begin(lvl, self.was[n] + 1)
        if n < self.level or text is None:
            return
        legal = lvl.find(q("isLgl")) is not None

        def written(m: re.Match) -> str:
            upper = int(m[1]) - 1
            if upper >= self.level:
                return m[0]
            other = next((e for e in self.lists.abstracts[kind].findall(q("lvl")) if _ilvl(e) == upper), None)
            value = self.was[upper] if self.was[upper] is not None else _number(other, "start", 1)
            form = _val(other, "numFmt") or "decimal"
            return "" if form in MARKS else shown(value, "decimal" if legal else form)

        text.set(q("val"), re.sub(r"%([1-9])", written, text.get(q("val"), "")))

    def _num(self, num: str) -> str:
        if num not in self.nums:
            new = copy.deepcopy(self.lists.nums[num])
            ids = [int(e.get(q("numId"))) for e in self.root.findall(q("num")) if (e.get(q("numId")) or "").isdigit()]
            self.nums[num] = str(max(ids, default=0) + 1)
            new.set(q("numId"), self.nums[num])
            new.find(q("abstractNumId")).set(q("val"), self.id)
            _restarted(new, num, self.started)
            for lvl in new.iterfind(f"{q('lvlOverride')}/{q('lvl')}"):
                for e in lvl.findall(q("pStyle")):
                    lvl.remove(e)
                self._level(lvl, self.lists.kinds[num])
            self.root.insert(next((i for i, e in enumerate(self.root) if e.tag == q("numIdMacAtCleanup")), len(self.root)), new)
        return self.nums[num]

    def adopt(self, p, num: str, level: int, holder: str | None) -> None:
        """Pone el párrafo en esta lista. Si la suya venía del estilo, la sangría del estilo se escribe: la de una lista propia la taparía."""
        pr = p.find(q("pPr"))
        if pr is None:
            pr = etree.Element(q("pPr"))
            p.insert(0, pr)
        if holder is not None:
            at = _val(pr, "pStyle") or self.lists.normal
            chain = []
            while at in self.lists.styles and at not in chain:
                chain.append(at)
                at = None if at == holder else _val(self.lists.styles[at], "basedOn")
            for tag in ("tabs", "ind"):
                said = next((e for i in chain if (e := self.lists.styles[i].find(f"{q('pPr')}/{q(tag)}")) is not None), None)
                if said is not None and pr.find(q(tag)) is None:
                    pr.append(copy.deepcopy(said))
        for e in pr.findall(q("numPr")):
            pr.remove(e)
        own = etree.SubElement(pr, q("numPr"))
        for tag, value in (("ilvl", str(level)), ("numId", self._num(num))):
            etree.SubElement(own, q(tag)).set(q("val"), value)
        _sorted(pr, PPR)
