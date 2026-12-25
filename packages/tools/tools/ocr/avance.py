"""OCRmyPDF diciendo por qué página va (D-427).

Es un complemento de OCRmyPDF: su barra de progreso, en vez de pintarse en una terminal, avisa a la herramienta. Solo cuenta
la fase del OCR, que es casi todo el tiempo; las demás (mirar el PDF, optimizar imágenes) van y vienen en un momento.
"""
from __future__ import annotations

from collections.abc import Callable

from ocrmypdf import hookimpl

READING = {"OCR", "Image processing"}
SHARE = 0.9  # lo que queda, para escribir y repasar el PDF
_tell: Callable[[float], None] | None = None


class PageProgress:
    def __init__(self, *, total=None, desc=None, **_kwargs):
        self.total = total if desc in READING else None
        self.done = 0.0

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def update(self, n=1, *, completed=None):
        self.done = completed if completed is not None else self.done + n
        if self.total and _tell is not None:
            _tell(SHARE * self.done / self.total)


@hookimpl
def get_progressbar_class():
    return PageProgress


def ocr(src: str, dst: str, tell: Callable[[float], None], plugins: tuple[str, ...] = (), **options) -> None:
    """`ocrmypdf.ocr`, con `tell` recibiendo de 0 a 1 lo que lleva. Un worker hace un trabajo cada vez."""
    global _tell
    import ocrmypdf

    _tell = tell
    try:
        ocrmypdf.ocr(src, dst, plugins=[__name__, *plugins], progress_bar=False, **options)
    finally:
        _tell = None
