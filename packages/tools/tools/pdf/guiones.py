"""Palabras partidas al final de un renglón en el texto que da PDFium (D-441).

PDFium junta los dos trozos y pone en medio U+FFFE (U+0002 en otras versiones). Tal cual, «transduc□tion» no se lee ni se encuentra. El
guion puede ser de partir la palabra («infor-mación») o suyo («físico-químico»), y se decide con lo que dice el resto del documento.
"""
from __future__ import annotations

import re
from functools import reduce

MARKS = "\x02\ufffe"
_BROKEN = re.compile(rf"(?<![\w{MARKS}-])[\w-]*(?:[{MARKS}][\w-]*)+")  # desde el principio de la palabra, para no repasarla
_WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
# Con esto delante, casi siempre es una palabra partida aunque los dos trozos existan: «con-tener», «sobre-todo», «over-come».
_PREFIXES = {"ante", "auto", "bajo", "contra", "entre", "para", "sobre", "tras", "fore", "over", "some", "under", "with"}


def with_hyphens(text: str) -> str:
    """El guion tal como se ve, donde no se puede o no conviene unir la palabra."""
    return re.sub(f"[{MARKS}]", "-", text)


def join_hyphens(pages: list[str]) -> list[str]:
    """El texto de las páginas de un documento con sus palabras partidas enteras."""
    if not any(mark in page for page in pages for mark in MARKS):
        return pages
    known: set[str] = set()
    for page in pages:
        known.update(w.lower() for w in _WORD.findall(_BROKEN.sub(" ", page)))

    def glue(left: str, right: str) -> str:
        whole, compound = left + right, f"{left}-{right}"
        if whole.lower() in known or not left or not right:
            return whole if left and right else compound
        if compound.lower() in known:
            return compound
        if not left[-1].isalpha() or not (right[0].islower() or whole.isupper()):
            return compound
        before, after = left.lower().rsplit("-", 1)[-1], right.lower().split("-", 1)[0]
        both = len(before) >= 4 and len(after) >= 4 and before in known and after in known and before not in _PREFIXES
        return compound if both else whole

    return [_BROKEN.sub(lambda m: reduce(glue, re.split(f"[{MARKS}]", m[0])), page) for page in pages]
