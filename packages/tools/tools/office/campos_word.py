"""Los campos de un DOCX: lo que Word calcula y lo que ha dejado escrito (dividir-word, D-486)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from tools.office.unir_word import q

PROPS = {q(n) for n in ("pPr", "rPr", "sdtPr", "sdtEndPr")}


@dataclass
class Code:
    """Un campo: `begin`, sus instrucciones, `middle`, el resultado y `end`."""
    begin: object
    said: list = field(default_factory=list)
    middle: object = None
    end: object = None
    shown: list = field(default_factory=list)
    nested: bool = False

    @property
    def words(self) -> list[str]:
        text = self.begin.get(q("instr"), "") if self.begin.tag == q("fldSimple") else "".join(e.text or "" for e in self.said)
        return [a or b for a, b in re.findall(r'"([^"]*)"|(\S+)', text)]

    def add(self, text: str) -> None:
        if self.begin.tag == q("fldSimple"):
            self.begin.set(q("instr"), f"{self.begin.get(q('instr'), '').rstrip()} {text} ")
        elif self.said:
            self.said[-1].text = f"{(self.said[-1].text or '').rstrip()} {text} "

    def freeze(self, text: str | None = None) -> None:
        """Deja lo que enseña como texto."""
        if text is not None and self.shown:
            for e in self.shown:
                e.text = ""
            self.shown[0].text = text
        if self.begin.tag == q("fldSimple"):
            open_up(self.begin)
            return
        for e in (self.begin, *self.said, self.middle, self.end):
            drop(e)


def open_up(e) -> None:
    """Quita un elemento y deja en su sitio lo de dentro."""
    for x in list(e):
        if x.tag not in PROPS:
            e.addprevious(x)
    e.getparent().remove(e)


def drop(e) -> None:
    """Quita algo de un texto, y su tramo si se queda vacío."""
    if e is None or (run := e.getparent()) is None:
        return
    run.remove(e)
    if run.tag == q("r") and all(x.tag == q("rPr") for x in run) and run.getparent() is not None:
        run.getparent().remove(run)


def codes(root) -> list[Code]:
    """Los campos de un texto. Los que han quedado a medias, porque el corte los ha partido (un índice largo), se deshacen."""
    found, stack, stray = [], [], []
    for e in root.iter(q("fldChar"), q("instrText"), q("fldSimple"), q("t")):
        kind = e.get(q("fldCharType"))
        if e.tag == q("fldSimple"):
            found.append(Code(e, shown=list(e.iter(q("t")))))
        elif kind == "begin":
            if stack and stack[-1].middle is None:
                stack[-1].nested = True
            stack.append(Code(e))
        elif e.tag == q("instrText"):
            if stack:
                stack[-1].said.append(e)
            else:
                stray.append(e)
        elif e.tag == q("t"):
            for code in stack:
                if code.middle is not None:
                    code.shown.append(e)
        elif not stack:
            stray.append(e)
        elif kind == "separate":
            stack[-1].middle = e
        else:
            stack[-1].end = e
            found.append(stack.pop())
    for e in stray:
        drop(e)
    for code in stack:
        code.freeze()
    return found
