"""El MusicXML tal como lo necesita MuseScore 3 para que la partitura salga como la escribió su programa.

MuseScore 3.2 no hace caso del tamaño de página ni de los pentagramas ocultos del archivo, escribe el título y el subtítulo uno
encima de otro y pone «Instrument change» en cada nota que cambia de sonido. Aquí se lee el archivo por partes (uno de 25 MB no
ocupa GB, D-233), se corrige eso y se devuelve además el estilo (página, márgenes) que se le pasa aparte.
"""
from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import quoteattr

from core.errors import ErrorCode, ToolError

MAX_TIMEWISE = 5 * 1024 * 1024  # girarlo pide tenerlo entero en memoria


@dataclass
class Layout:
    """Lo que se le dice a MuseScore por medio de un archivo de estilo. Medidas en pulgadas, salvo el espacio (mm)."""

    size: tuple[float, float] | None = None
    margins: dict[str, tuple[float, float, float, float]] = field(default_factory=dict)  # odd y even: izquierda, derecha, arriba, abajo
    space: float = 1.764
    hide_empty: bool = False
    pages: int = 0  # las que tenía en su programa, si el archivo dice dónde cambia de página
    tight: bool = False

    def style(self) -> str:
        values: dict[str, object] = {}
        if self.size:
            odd = self.margins.get("odd") or self.margins.get("even") or (0.6, 0.6, 0.6, 0.6)
            even = self.margins.get("even") or odd
            values = {"pageWidth": self.size[0], "pageHeight": self.size[1], "pageTwosided": int(odd != even),
                      "pagePrintableWidth": self.size[0] - max(odd[0] + odd[1], even[0] + even[1]),
                      "pageOddLeftMargin": odd[0], "pageOddTopMargin": odd[2], "pageOddBottomMargin": odd[3],
                      "pageEvenLeftMargin": even[0], "pageEvenTopMargin": even[2], "pageEvenBottomMargin": even[3]}
        if self.hide_empty:
            values["hideEmptyStaves"] = 1
        if self.tight:
            values["measureSpacing"] = 1
        rows = "".join(f"<{k}>{v:.5g}</{k}>" for k, v in values.items())
        return f'<?xml version="1.0" encoding="UTF-8"?>\n<museScore version="3.01"><Style>{rows}</Style></museScore>\n'


def _number(node: ET.Element | None, path: str) -> float:
    try:
        return float(node.findtext(path, "0")) if node is not None else 0.0
    except ValueError:
        return 0.0


def _layout(defaults: ET.Element | None) -> Layout:
    layout = Layout()
    mm, tenths = _number(defaults, "scaling/millimeters"), _number(defaults, "scaling/tenths")
    if not 0.5 < mm < 60 or not 1 <= tenths <= 1000:
        return layout
    inch = mm / tenths / 25.4
    layout.space = mm / tenths * 10
    width, height = (_number(defaults, f"page-layout/page-{k}") * inch for k in ("width", "height"))
    if not (2 <= width <= 47 and 2 <= height <= 47):  # de una tarjeta a un A0
        return layout
    layout.size = (width, height)
    for node in defaults.findall("page-layout/page-margins"):
        values = tuple(max(0.0, _number(node, f"{k}-margin") * inch) for k in ("left", "right", "top", "bottom"))
        if values[0] + values[1] < width * 0.6 and values[2] + values[3] < height * 0.6:
            layout.margins |= {k: values for k in (("odd", "even") if node.get("type", "both") == "both" else (node.get("type"),))}
    return layout


def _size(words: ET.Element, default: float) -> float:
    try:
        return min(72.0, max(4.0, float(words.get("font-size", default))))
    except ValueError:
        return default


@dataclass
class _Credit:
    kind: str
    x: float
    y: float
    side: str
    runs: list[ET.Element]

    @property
    def text(self) -> str:
        return "".join(r.text or "" for r in self.runs)


def _credits(root: ET.Element, width: float, height: float) -> list[_Credit]:
    """Los textos de la cabecera de la primera página: a qué lado van, por su tipo, su alineación o su posición."""
    found = []
    for node in root.findall("credit"):
        runs = [w for w in node.findall("credit-words") if (w.text or "").strip()]
        if node.get("page", "1") != "1" or not runs:
            continue
        kind = (node.findtext("credit-type") or "").strip().lower()
        x, y = (float(v) if re.fullmatch(r"-?\d+(\.\d+)?", v or "") else 0.0 for v in (runs[0].get("default-x"), runs[0].get("default-y")))
        if width > 1 and runs[0].get("default-x"):
            side = "left" if x < width / 3 else "right" if x > width * 2 / 3 else "center"
        else:
            side = {"composer": "right", "arranger": "right", "lyricist": "left"}.get(kind) or runs[0].get("justify") or runs[0].get("halign") or "center"
        found.append(_Credit(kind, x, y, side, runs))
    return found


def _head(root: ET.Element, space: float) -> None:
    """Reescribe los textos de cabecera: uno por columna, con sus líneas una debajo de otra. MuseScore pone cada uno en la misma
    altura (el subtítulo encima del título), pero dentro de un mismo texto respeta los saltos de línea y los tamaños."""
    defaults = root.find("defaults")
    width, height = (_number(defaults, f"page-layout/page-{k}") for k in ("width", "height"))
    credits = _credits(root, width, height)
    at = next((i for i, n in enumerate(root) if n.tag == "credit"), len(root))
    top = [c for c in credits if c.kind not in ("page number", "rights") and not re.fullmatch(r"\W*\d{1,3}\W*", c.text)
           and (height <= 1 or c.y > height / 2 or not c.runs[0].get("default-y"))]
    foot = [c for c in credits if c.kind == "rights" or (height > 1 and c.runs[0].get("default-y") and c.y <= height / 2)]
    for node in root.findall("credit"):
        root.remove(node)
    who = root.find("identification")
    if foot and (who is None or not (who.findtext("rights") or "").strip()):
        # Al pie, MuseScore solo escribe los derechos de los datos de la obra.
        if who is None:
            who = ET.Element("identification")
            before = [i for i, n in enumerate(root) if n.tag in ("work", "movement-number", "movement-title")]
            root.insert(max(before, default=-1) + 1, who)
            at += 1
        for empty in who.findall("rights"):
            who.remove(empty)
        rights = ET.Element("rights")
        rights.text = "\n".join(c.text.strip() for c in foot)
        who.insert(sum(n.tag == "creator" for n in who), rights)
    if not top:
        return
    columns: dict[str, list[_Credit]] = {"center": [], "left": [], "right": []}
    for c in sorted(top, key=lambda c: (c.kind != "title", -c.y)):
        columns[c.side if c.side in columns else "center"].append(c)
    line = 25.4 / 72 * 1.45 / space  # lo que ocupa una línea por punto de letra, en espacios de pentagrama
    tall = {k: sum(_size(c.runs[0], 12) * line * (c.text.strip("\n").count("\n") + 1) for c in v) for k, v in columns.items()}
    wide = {k: max((_size(c.runs[0], 12) * max(map(len, c.text.split("\n"))) * 0.5 / 72 * 25.4 / space * 10 for c in v), default=0) for k, v in columns.items()}
    sides = max(tall["left"], tall["right"])
    room = (width or 1200) * 0.86
    apart = wide["center"] / 2 + max(wide["left"], wide["right"]) < room / 2 and wide["left"] + wide["right"] < room
    title = _size(columns["center"][0].runs[0], 12) * line if columns["center"] else 0
    need = max(tall["center"], title + sides) if apart else tall["center"] + sides
    # MuseScore da a la cabecera la diferencia de altura entre el primero y el último, más 2,5 espacios.
    if height <= 1 or width <= 1:
        width, height = 1200.0, 1700.0
        if defaults is None:
            defaults = ET.Element("defaults")
            root.insert(at, defaults)
            at += 1
        for old in defaults.findall("page-layout"):
            defaults.remove(old)
        page = ET.SubElement(defaults, "page-layout")
        ET.SubElement(page, "page-height").text, ET.SubElement(page, "page-width").text = str(int(height)), str(int(width))
    high = height - 10
    low = high - min(height / 2 - 20, max(10.0, need * 10 - 25))
    if not columns["center"]:
        columns["center"] = [_Credit("", 0, 0, "center", [ET.Element("credit-words")])]
        columns["center"][0].runs[0].text = " "
    if not columns["left"] and not columns["right"]:
        columns["left"] = [_Credit("", 0, 0, "left", [ET.Element("credit-words")])]
        columns["left"][0].runs[0].text = " "
    for side, x, y in (("center", width / 2, high), ("left", 10.0, low), ("right", width - 10, low)):
        if not columns[side]:
            continue
        node = ET.Element("credit", page="1")
        for i, c in enumerate(columns[side]):
            for j, run in enumerate(c.runs):
                words = ET.SubElement(node, "credit-words", {k: v for k, v in run.attrib.items() if k.startswith("font-") or k == "underline"})
                # El tamaño pasa de un trozo al siguiente si no se dice.
                words.set("font-size", f"{_size(run, 22 if side == 'center' and not i and not run.get('font-size') else 12):g}")
                words.set("default-x", f"{x:.0f}")
                words.set("default-y", f"{y:.0f}")
                last = j == len(c.runs) - 1
                words.text = ((run.text or "").rstrip("\n") if last else run.text or "") + ("\n" if last and i < len(columns[side]) - 1 else "")
        root.insert(at, node)
        at += 1


class _Part:
    """Los cambios de sonido dentro de una parte. MuseScore los escribe como «Instrument change»: se quitan los que no son un
    cambio de instrumento (el piano con un sonido por pentagrama) y a los de verdad se les pone el nombre del instrumento."""

    def __init__(self, declared: ET.Element | None):
        self.names = {}
        for node in declared.findall("score-instrument") if declared is not None else []:
            self.names[node.get("id")] = (node.findtext("instrument-name") or "").strip()
        self.current = self.voice = None
        self.staves = 1

    def _key(self, ident: str | None) -> str:
        return re.sub(r"[\s\d.]+$", "", self.names.get(ident, "")).lower()

    def fix(self, measure: ET.Element) -> None:
        self.staves = max([self.staves, *(int(n.text) for n in measure.iter("staves") if (n.text or "").strip().isdigit())])
        if len(self.names) < 2:
            return
        same = len({self._key(i) for i in self.names}) == 1
        for at, note in reversed(list(enumerate(measure))):
            if note.tag != "note" or note.find("unpitched") is not None:
                continue
            for sound in note.findall("instrument"):
                if same or self.staves > 1:
                    note.remove(sound)
        if same or self.staves > 1:
            return
        at = 0
        while at < len(measure):
            note = measure[at]
            sound = note.find("instrument") if note.tag == "note" else None
            if sound is not None and note.find("unpitched") is None:
                voice = note.findtext("voice", "1")
                self.voice = self.voice or voice
                ident = sound.get("id")
                if voice != self.voice or note.find("chord") is not None:
                    note.remove(sound)  # dos instrumentos a la vez en el mismo pentagrama
                elif ident != self.current:
                    said = at and measure[at - 1].tag == "direction" and measure[at - 1].find("direction-type/words") is not None
                    if self.current is not None and self._key(ident) != self._key(self.current) and self.names.get(ident) and not said:
                        text = ET.Element("direction", placement="above")
                        ET.SubElement(ET.SubElement(text, "direction-type"), "words").text = self.names[ident]
                        measure.insert(at, text)
                        at += 1
                    self.current = ident
            at += 1


def _partwise(root: ET.Element) -> None:
    """Un `score-timewise` (los compases por fuera y las partes por dentro) girado, que es lo único que lee MuseScore."""
    parts: dict[str, ET.Element] = {}
    for measure in root.findall("measure"):
        root.remove(measure)
        for part in measure.findall("part"):
            target = parts.setdefault(part.get("id", ""), ET.Element("part", id=part.get("id", "")))
            copy = ET.SubElement(target, "measure", dict(measure.attrib))
            copy.extend(list(part))
    root.extend(parts.values())
    root.tag = "score-partwise"


def _open(root: ET.Element, write) -> Layout:
    """Lo que va antes de la música: el tamaño de la página, la cabecera y la lista de partes."""
    layout = _layout(root.find("defaults"))
    _head(root, layout.space)
    for node in root:
        write(node)
        if node.tag == "part-list":  # el lector va por delante: detrás puede haber ya un trozo de la primera parte
            break
    return layout


def rewrite(source, dst: Path, size: int, breaks: bool = True) -> Layout:
    """Comprueba el MusicXML de `source` (sin entidades ni nada externo) y lo escribe corregido en `dst`. Sin `breaks`, sin los
    saltos de línea y de página del programa en que se escribió."""
    import defusedxml.ElementTree as DET
    from defusedxml import DefusedXmlException

    safe = {"forbid_dtd": False, "forbid_entities": True, "forbid_external": True}

    def write(node: ET.Element) -> None:
        node.tail = "\n"
        out.write(ET.tostring(node, encoding="unicode"))

    layout, root, part, leader, ids, spare, depth, bars = Layout(), None, None, None, None, [], 0, 0
    try:
        with open(dst, "w", encoding="utf-8") as out:
            first = next(DET.iterparse(source, events=("start",), **safe))[1]
            source.seek(0)
            if first.tag not in ("score-partwise", "score-timewise"):
                raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "musicxml_not_score")
            if first.tag == "score-timewise":
                if size > MAX_TIMEWISE:
                    raise ToolError(ErrorCode.LIMIT_EXCEEDED, "file_mb:>5")
                whole = DET.parse(source, **safe).getroot()
                _partwise(whole)
                source = io.BytesIO(ET.tostring(whole))
            out.write(f'<?xml version="1.0" encoding="UTF-8"?>\n<score-partwise version={quoteattr(first.get("version", "3.1"))}>\n')
            for event, node in DET.iterparse(source, events=("start", "end"), **safe):
                depth += 1 if event == "start" else -1
                if root is None:
                    root = node
                elif event == "start" and depth == 2 and node.tag == "part" and ids is not None:
                    # Una parte que no está en la lista tumba a MuseScore; no tiene ni nombre ni instrumento.
                    if node.get("id") is None and spare:  # sin su nombre: la siguiente de la lista
                        node.set("id", spare[0])
                    if node.get("id") in spare:
                        spare.remove(node.get("id"))
                    part = _Part(ids[node.get("id")]) if node.get("id") in ids else None
                    leader = leader or part
                    if part:
                        out.write(f"<part id={quoteattr(node.get('id'))}>\n")
                elif event == "start":
                    continue
                elif depth == 1 and node.tag == "part-list":
                    layout, ids = _open(root, write), {n.get("id"): n for n in node.findall("score-part") if n.get("id")}
                    spare = list(ids)
                elif depth == 2 and node.tag == "measure":
                    if part:
                        layout.hide_empty |= any(n.get("print-object") == "no" for n in node.iter("staff-details"))
                        for jump in node.findall("print"):
                            layout.pages += jump.get("new-page") == "yes" and part is leader
                            if not breaks:
                                jump.attrib.pop("new-page", None), jump.attrib.pop("new-system", None)
                        part.fix(node)
                        write(node)
                        bars += 1
                    node.clear()
                elif depth == 1 and node.tag == "part":
                    if part:
                        out.write("</part>\n")
                    part = None
                    node.clear()
            out.write("</score-partwise>\n")
        if not bars:  # sin música, MuseScore se cae
            raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "musicxml_empty")
        layout.pages += layout.pages > 0
        layout.tight = not breaks
    except (DefusedXmlException, ValueError) as exc:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "xml_entities") from exc
    except SyntaxError as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "MusicXML no válido") from exc
    return layout
