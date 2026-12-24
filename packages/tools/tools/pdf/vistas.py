"""A qué tamaño se ve cada imagen de un PDF (D-421).

Una foto de 4000 píxeles colocada en una columna de 6 cm no necesita los mismos que otra a toda página. Se siguen los dibujos
de cada página, también dentro de formularios, patrones y sellos, y de cada imagen se guarda el uso más grande.
"""
from __future__ import annotations

import math
from collections.abc import Iterator

import pikepdf
from pikepdf import Name

Matrix = tuple[float, float, float, float, float, float]
MAX_DRAWS = 200_000  # un PDF puede anidar formularios hasta pedir millones de dibujos
MAX_DEPTH = 12
ANYWHERE = (math.inf, math.inf)  # no se sabe dónde se ve


class _TooManyDraws(Exception):
    pass


def _mul(a: Matrix, b: Matrix) -> Matrix:
    return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3], a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
            a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5])


def _matrix(value) -> Matrix:
    if isinstance(value, pikepdf.Array) and len(value) == 6:
        return tuple(float(v) for v in value)  # type: ignore[return-value]
    return (1, 0, 0, 1, 0, 0)


def page_inches(page: pikepdf.Page) -> tuple[float, float]:
    box, unit = page.mediabox, float(page.obj.get("/UserUnit", 1))
    return abs(float(box[2]) - float(box[0])) * unit / 72, abs(float(box[3]) - float(box[1])) * unit / 72


def resources(page: pikepdf.Page):
    """Los recursos de la página, también los heredados."""
    node, hops = page.obj, 0
    while isinstance(node, pikepdf.Dictionary) and hops < 50:
        if isinstance(node.get("/Resources"), pikepdf.Dictionary):
            return node["/Resources"]
        node, hops = node.get("/Parent"), hops + 1
    return None


def appearances(page: pikepdf.Page) -> Iterator[tuple[pikepdf.Stream, pikepdf.Object]]:
    """Lo que pintan las anotaciones (sellos, firmas dibujadas, botones): cada dibujo y su recuadro."""
    annots = page.obj.get("/Annots")
    for annot in annots if isinstance(annots, pikepdf.Array) else ():
        look = annot.get("/AP") if isinstance(annot, pikepdf.Dictionary) else None
        if not isinstance(look, pikepdf.Dictionary):
            continue
        for state in look.values():
            for drawing in [state] if isinstance(state, pikepdf.Stream) else state.values() if isinstance(state, pikepdf.Dictionary) else ():
                if isinstance(drawing, pikepdf.Stream):
                    yield drawing, annot.get("/Rect")


def _inner(res, kind: str) -> list[pikepdf.Stream]:
    found = res.get(kind) if isinstance(res, pikepdf.Dictionary) else None
    return [v for v in found.values() if isinstance(v, pikepdf.Stream)] if isinstance(found, pikepdf.Dictionary) else []


def images(pdf: pikepdf.Pdf) -> list[pikepdf.Stream]:
    """Cada imagen una vez, esté en la página o dentro de un formulario, un patrón o una anotación. Sin las que hacen de
    transparencia de otra, que Ghostscript apunta también como imágenes sueltas."""
    found: list[pikepdf.Stream] = []
    masks: set[tuple[int, int]] = set()
    seen: set[tuple[int, int]] = set()
    for page in pdf.pages:
        stack = [resources(page), *(drawing.get("/Resources") for drawing, _ in appearances(page))]
        while stack:
            res = stack.pop()
            for xobj in _inner(res, "/XObject") + _inner(res, "/Pattern"):
                if xobj.objgen in seen:
                    continue
                seen.add(xobj.objgen)
                if xobj.get("/Subtype") == Name.Image:
                    found.append(xobj)
                    masks.update(mask.objgen for key in ("/SMask", "/Mask") if isinstance(mask := xobj.get(key), pikepdf.Stream))
                else:
                    stack.append(xobj.get("/Resources"))
    return [xobj for xobj in found if xobj.objgen not in masks]


class _Walker:
    def __init__(self) -> None:
        self.best: dict[tuple[int, int], tuple[float, float]] = {}
        self.steps: dict[tuple[int, int], list] = {}
        self.draws = 0

    def _steps(self, stream) -> list:
        """Las instrucciones que mueven o dibujan; las de un formulario repetido se leen una vez."""
        key = stream.objgen if isinstance(stream, pikepdf.Stream) else (0, 0)
        if key == (0, 0) or key not in self.steps:
            found = []
            for operands, operator in pikepdf.parse_content_stream(stream, "q Q cm Do"):
                op = str(operator)
                if op == "cm" and len(operands) == 6:
                    found.append((op, tuple(float(v) for v in operands)))
                elif op == "Do" and operands:
                    found.append((op, str(operands[0])))
                elif op in "qQ":
                    found.append((op, None))
            if key == (0, 0):
                return found
            self.steps[key] = found
        return self.steps[key]

    def walk(self, stream, res, start: Matrix, depth: int = 0) -> None:
        if depth > MAX_DEPTH or not isinstance(res, pikepdf.Dictionary):
            return
        for pattern in _inner(res, "/Pattern"):
            self.walk(pattern, pattern.get("/Resources"), _mul(_matrix(pattern.get("/Matrix")), start), depth + 1)
        if not (drawings := res.get("/XObject")) or not isinstance(drawings, pikepdf.Dictionary):
            return
        now, saved = start, []
        for op, value in self._steps(stream):
            if op == "q":
                saved.append(now)
            elif op == "Q":
                now = saved.pop() if saved else now
            elif op == "cm":
                now = _mul(value, now)
            else:
                xobj = drawings.get(value)
                self.draws += 1
                if self.draws > MAX_DRAWS:
                    raise _TooManyDraws
                if not isinstance(xobj, pikepdf.Stream):
                    continue
                if xobj.get("/Subtype") == Name.Image:
                    self.note(xobj, (math.hypot(now[0], now[1]) / 72, math.hypot(now[2], now[3]) / 72))
                else:
                    self.walk(xobj, xobj.get("/Resources", res), _mul(_matrix(xobj.get("/Matrix")), now), depth + 1)

    def note(self, xobj: pikepdf.Stream, size: tuple[float, float]) -> None:
        old = self.best.get(xobj.objgen, (0.0, 0.0))
        self.best[xobj.objgen] = max(old[0], size[0]), max(old[1], size[1])


def _stamp_matrix(drawing: pikepdf.Stream, rect, unit: float) -> Matrix:
    """La apariencia de una anotación se estira hasta llenar su recuadro (ISO 32000, 12.5.5)."""
    box, m = [float(v) for v in drawing["/BBox"]], _matrix(drawing.get("/Matrix"))
    corners = [(x * m[0] + y * m[2], x * m[1] + y * m[3]) for x in (box[0], box[2]) for y in (box[1], box[3])]
    wide, high = (max(c[i] for c in corners) - min(c[i] for c in corners) for i in (0, 1))
    left, bottom, right, top = (float(v) for v in rect)
    return _mul(m, (unit * abs(right - left) / wide, 0, 0, unit * abs(top - bottom) / high, 0, 0))


def shown_inches(pdf: pikepdf.Pdf) -> dict[tuple[int, int], tuple[float, float]]:
    """Pulgadas de ancho y de alto con las que se ve cada imagen en su uso más grande. Las que no aparecen no se dibujan en
    ninguna parte conocida; si una página no se puede seguir, las suyas quedan sin límite (`ANYWHERE`)."""
    walker = _Walker()
    for page in pdf.pages:
        unit, res = float(page.obj.get("/UserUnit", 1)), resources(page)
        try:
            if _inner(res, "/XObject") or _inner(res, "/Pattern"):
                walker.walk(page, res, (unit, 0, 0, unit, 0, 0))
            for drawing, rect in appearances(page):
                if _inner(inner := drawing.get("/Resources"), "/XObject") or _inner(inner, "/Pattern"):
                    walker.walk(drawing, inner, _stamp_matrix(drawing, rect, unit))
        except _TooManyDraws:
            return {xobj.objgen: ANYWHERE for xobj in images(pdf)}
        except Exception:  # noqa: BLE001 - contenido dañado: de esta página no se sabe nada
            stack, seen = [res, *(drawing.get("/Resources") for drawing, _ in appearances(page))], set()
            while stack:
                here = stack.pop()
                for xobj in _inner(here, "/XObject") + _inner(here, "/Pattern"):
                    if xobj.objgen not in seen:
                        seen.add(xobj.objgen)
                        walker.note(xobj, ANYWHERE)
                        stack.append(xobj.get("/Resources"))
    return walker.best
