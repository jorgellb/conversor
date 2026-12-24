"""Texto de los sellos y de la página de firmas, en cualquier alfabeto (D-419).

La Noto Sans del paquete tiene las letras latinas, griegas y cirílicas. Un nombre en árabe, chino o hebreo, o un emoji en el motivo, los
escribe el Chromium de Gotenberg, que lleva todas las letras y sabe unirlas y ponerlas de derecha a izquierda; solo entonces se le llama.
"""
from __future__ import annotations

import html
import io
import textwrap
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import pikepdf
from pyhanko.pdf_utils.content import ResourceType
from pyhanko.pdf_utils.font.opentype import GlyphAccumulatorFactory
from pyhanko.pdf_utils.generic import pdf_name
from pyhanko.pdf_utils.layout import AxisAlignment, InnerScaling, Margins, SimpleBoxLayoutRule
from pyhanko.pdf_utils.reader import PdfFileReader
from pyhanko.pdf_utils.text import TextBoxStyle
from pyhanko.stamp import TextStamp, TextStampStyle

from core.errors import ErrorCode, ToolError

FONT = str(Path(__file__).with_name("fonts") / "NotoSans-Regular.ttf")
PAPER = (40.0, 11.0)  # pulgadas: caben 320 letras de un correo en un renglón


@lru_cache(maxsize=1)
def _letters() -> frozenset[int]:
    from fontTools.ttLib import TTFont

    with TTFont(FONT, lazy=True) as font:
        return frozenset(font.getBestCmap())


def leading(size: float) -> int:
    """Lo que baja cada renglón (pyHanko solo admite enteros)."""
    return round(size * 1.2)


def covered(text: str) -> bool:
    """¿Lo escribe entero la Noto Sans del paquete?"""
    return all(ord(c) in _letters() for c in text if c != "\n")


def tidy(text: str) -> str:
    """Sin caracteres de control ni marcas de dirección sueltas, que darían un cuadro o darían la vuelta al resto del renglón."""
    text = unicodedata.normalize("NFC", text)
    return "".join(c for c in text if c == "\n" or unicodedata.category(c) != "Cc" and c not in "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\ufeff")


def wrap(text: str, width: int, max_lines: int) -> list[str]:
    """En renglones de `width` letras, o la mitad si son chinas, japonesas o coreanas, que ocupan el doble. Lo que no cabe, «…»."""
    cells = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)
    width = max(8, width * len(text) // max(cells, 1))
    lines = textwrap.wrap(text, width)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1][: width - 1].rstrip() + "…"
    return lines


def _printed(url: str, text: str, size: float) -> tuple[bytes, tuple[float, float, float, float]]:
    """Una página de PDF con el texto y el recuadro que ocupa. Va dentro de un enlace: Chromium apunta su sitio exacto en la página."""
    from tools.office import gotenberg

    lines = "\n".join(f"<bdi>{html.escape(line)}</bdi>" for line in text.split("\n"))
    page = (f'<!doctype html><html><head><meta charset="utf-8"><style>@page{{margin:0}}html,body{{margin:0}}'
            f"a{{display:inline-block;white-space:pre;text-align:left;color:#000;text-decoration:none;font:{size}pt/{leading(size)}pt {gotenberg.SANS}}}"
            f'</style></head><body><a href="https://texto.invalid/">{lines}</a></body></html>')
    fields = {"paperWidth": str(PAPER[0]), "paperHeight": str(PAPER[1]), "marginTop": "0", "marginBottom": "0", "marginLeft": "0", "marginRight": "0",
              "printBackground": "false"}
    data = gotenberg.chromium_html_files(url, [("index.html", page.encode("utf-8"), "text/html")], fields, 60)
    try:
        with pikepdf.open(io.BytesIO(data)) as pdf:
            first = pdf.pages[0]
            x0, y0, x1, y1 = (float(v) for v in first.Annots[0].Rect)
            if x1 - x0 <= 0 or y1 - y0 <= 0:
                raise ValueError("vacío")
            first.obj.MediaBox = pikepdf.Array([x0, y0, x1, y1])
            for key in ("/CropBox", "/Annots", "/StructParents"):
                if key in first.obj:
                    del first.obj[key]
            out = io.BytesIO()
            pdf.save(out)
    except (pikepdf.PdfError, AttributeError, IndexError, ValueError, TypeError) as exc:
        raise ToolError(ErrorCode.ENGINE_FAILED, "Gotenberg no ha escrito el texto del sello", transient=True) from exc
    return out.getvalue(), (x0, y0, x1, y1)


@dataclass(frozen=True)
class LetterStampStyle(TextStampStyle):
    """Como `TextStampStyle`, pero lo que la Noto Sans no puede escribir lo pone Chromium, en el mismo sitio y al mismo tamaño."""

    gotenberg: str = ""

    def create_stamp(self, writer, box, text_params) -> TextStamp:
        return _LetterStamp(writer=writer, style=self, box=box, text_params=text_params)


class _LetterStamp(TextStamp):
    def _inner_layout_natural_size(self):
        text = self.style.stamp_text % {**self.get_default_text_params(), **(self.text_params or {})}
        if covered(text) or not self.style.gotenberg:
            return super()._inner_layout_natural_size()
        data, (x0, y0, x1, y1) = _printed(self.style.gotenberg, text, self.style.text_box_style.font_size)
        self.set_resource(ResourceType.XOBJECT, pdf_name("/Texto"), self.writer.import_page_as_xobject(PdfFileReader(io.BytesIO(data))))
        return [b"1 0 0 1 %.3f %.3f cm /Texto Do" % (-x0, -y0)], (x1 - x0, y1 - y0)


def text_style(size: float) -> TextBoxStyle:
    """Sin los 10 puntos de margen que pone pyHanko, que encogían la letra: solo el sitio de la g y la p del último renglón."""
    rule = SimpleBoxLayoutRule(x_align=AxisAlignment.ALIGN_MIN, y_align=AxisAlignment.ALIGN_MIN, margins=Margins(bottom=round(size * 0.3)))
    return TextBoxStyle(font=GlyphAccumulatorFactory(FONT), font_size=size, leading=leading(size), box_layout_rule=rule)


def write_text(writer, url: str, page: int, text: str, size: float, x: float, top: float, width: float, room: float = 30) -> None:
    """Escribe `text` (uno o varios renglones) en la página, desde su esquina de arriba a la izquierda y sin pasar de `width` por `room`."""
    from pyhanko.pdf_utils.layout import BoxConstraints

    height = min(room, (text.count("\n") + 1) * leading(size) + 3)
    rule = SimpleBoxLayoutRule(x_align=AxisAlignment.ALIGN_MIN, y_align=AxisAlignment.ALIGN_MAX, margins=Margins(), inner_content_scaling=InnerScaling.SHRINK_TO_FIT)
    style = LetterStampStyle(stamp_text=tidy(text).replace("%", "%%"), border_width=0, text_box_style=text_style(size), inner_content_layout=rule, gotenberg=url)
    style.create_stamp(writer, BoxConstraints(width=width, height=height), {}).apply(page, x, top - height)
