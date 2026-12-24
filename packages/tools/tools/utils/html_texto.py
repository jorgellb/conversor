"""El texto de una descripción en HTML: Google Calendar, My Maps y ArcGIS las guardan así, y ni una tabla ni un GPS lo entienden."""
from __future__ import annotations

import re
from html.parser import HTMLParser

HTML_TAG = re.compile(r"</?(?:a|b|body|br|div|em|font|h[1-6]|html|html-blob|i|img|li|ol|p|span|strong|table|td|tr|u|ul)(?:\s[^<>]{0,2000})?/?>", re.I)


class _Text(HTMLParser):
    """Un salto por párrafo, línea o fila, un guion por punto de lista y los enlaces con su dirección."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.link: tuple[str, int] | None = None
        self.hidden = 0  # dentro de <style>, <script> o <title>, que no se ven

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "title"):
            self.hidden += 1
        elif tag in ("br", "p", "div", "li", "tr", "table", "h1", "h2", "h3", "h4"):
            self.out.append("\n" + ("- " if tag == "li" else ""))
        elif tag in ("td", "th"):
            self.out.append(" ")
        elif tag == "a":
            self.link = (dict(attrs).get("href") or "", len(self.out))

    def handle_endtag(self, tag):
        if tag in ("style", "script", "title"):
            self.hidden = max(0, self.hidden - 1)
        elif tag in ("p", "div", "ul", "ol", "table", "h1", "h2", "h3", "h4"):
            self.out.append("\n")
        elif tag == "a" and self.link:
            href, start = self.link
            text = "".join(self.out[start:]).strip()
            if href and href.removeprefix("mailto:") not in text and text not in href:
                self.out.append(f" ({href})")
            self.link = None

    def handle_data(self, data):
        if not self.hidden:
            self.out.append(data)


def html_text(text: str) -> str:
    """El texto tal cual si no tiene etiquetas."""
    if not HTML_TAG.search(text):
        return text
    parser = _Text()
    parser.feed(text)
    parser.close()
    lines = [" ".join(line.split()) for line in "".join(parser.out).split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
