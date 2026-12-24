"""El cuerpo HTML de un correo, saneado y con su aspecto (D-416): lo usan eml-a-pdf, msg-a-pdf, mbox-a-pdf y pst-a-pdf.

- nh3 deja solo etiquetas y atributos de presentación; los `<style>` se leen aparte con tinycss2 y se vuelven a escribir
  dentro de `@scope`, sin `@import`, `@page` ni direcciones de fuera. Sin ellos, un boletín perdía sus columnas y colores,
  y un mensaje de Outlook el interlineado.
- Un PDF de un correo puede servir de prueba: nada del cuerpo puede salir de su caja y tapar o imitar la cabecera.
- Se compone como en un ordenador, no como en un móvil: las consultas de medios se resuelven aquí.
"""
from __future__ import annotations

import html
import re
from collections.abc import Callable
from functools import lru_cache
from html.parser import HTMLParser

import nh3
import tinycss2
from tinycss2.serializer import serialize_string_value

TAGS = {
    "a", "abbr", "acronym", "address", "article", "aside", "b", "big", "blockquote", "br", "button", "caption", "center", "cite", "code",
    "col", "colgroup", "dd", "del", "dfn", "div", "dl", "dt", "em", "figcaption", "figure", "font", "footer", "h1", "h2", "h3", "h4", "h5",
    "h6", "header", "hr", "i", "img", "ins", "kbd", "label", "li", "main", "mark", "nav", "ol", "p", "pre", "q", "s", "samp", "section",
    "small", "span", "strike", "strong", "sub", "sup", "table", "tbody", "td", "tfoot", "th", "thead", "time", "tr", "tt", "u", "ul", "var",
}
ATTRS = {
    "*": {"style", "class", "id", "align", "valign", "width", "height", "bgcolor", "background", "color", "colspan", "rowspan", "dir", "lang"},
    "a": {"href", "title", "name"}, "img": {"src", "alt", "border", "hspace", "vspace"}, "font": {"face", "size"},
    "table": {"border", "cellpadding", "cellspacing", "bordercolor", "frame", "rules"}, "td": {"nowrap"}, "th": {"nowrap"},
    "br": {"clear"}, "hr": {"size", "noshade"}, "ol": {"start", "type"}, "ul": {"type"}, "li": {"value", "type"},
}
# Una dirección del mensaje (cid:, Content-Location, data:) → el archivo que la sirve, o None si no viene en el mensaje.
Resolve = Callable[[str], str | None]

DESKTOP = 1000  # ancho de ventana, en px, con el que se resuelven las consultas de medios
MAX_NESTED_RULES = 5
REMOTE = "conversor-remota"  # marca provisional en el `src` de una imagen de internet
PIXEL = 3  # una imagen de este tamaño o menos solo sirve para saber si se ha abierto el correo
STYLE_OR_COMMENT = re.compile(r"<style\b([^>]*)>(.*?)(?:</style\s*>|\Z)|<!--.*?(?:-->|\Z)", re.I | re.S)
BODY_TAG = re.compile(r"<body\b(?:\"[^\"]*\"|'[^']*'|[^>\"'])*>", re.I)
IMG = re.compile(r'<img\b((?:\s+[\w:-]+="[^"]*")*)\s*/?>')
ATTR = re.compile(r'([\w:-]+)="([^"]*)"')
# Lo que obliga a leer un `style=""` con calma; los demás se dejan como están.
SUSPICIOUS = re.compile(r"\\|/\*|url|image|page|position|vh\b|vw\b", re.I)
WIDTH = re.compile(r"\(\s*(min|max)-(?:device-)?width\s*:\s*([\d.]+)\s*(px|em|rem|pt)?\s*\)", re.I)
WIDTH_RANGE = re.compile(r"\(\s*(?:device-)?width\s*(<=?|>=?)\s*([\d.]+)\s*(px|em|rem|pt)?\s*\)", re.I)
UNITS = {"em": 16, "rem": 16, "pt": 4 / 3}
KNOWN_TAG = re.compile(r"</?(?:html|head|body|meta|div|p|br|table|tr|td|span|font|a|b|i|u|strong|em|img|ul|ol|li|h[1-6]|pre|center|hr|blockquote)\b[^>]*>", re.I)


def quoted(text: str) -> str:
    return f'"{serialize_string_value(text)}"'


def _px(number: str, unit: str | None) -> float:
    try:
        return float(number) * UNITS.get((unit or "px").lower(), 1)
    except ValueError:
        return 0


def _media(query: str) -> str:
    """La consulta con los anchos ya resueltos para una pantalla de ordenador: al imprimir, `screen` no valdría nada."""
    yes, no = "(min-width:0)", "(max-width:0)"
    query = WIDTH.sub(lambda m: yes if (DESKTOP >= _px(m[2], m[3])) == (m[1].lower() == "min") else no, query)
    query = WIDTH_RANGE.sub(lambda m: yes if (DESKTOP >= _px(m[2], m[3])) == (m[1][0] == ">") else no, query)
    return re.sub(r"(?<![\w-])screen(?![\w-])", "all", query, flags=re.I)


def _value(tokens: list, resolve: Resolve) -> bool:
    """Cambia cada `url()` por el archivo del mensaje, o por `none` si es de fuera: así se queda el color de «background: #222
    url(foto)», y no un texto blanco sobre blanco. False si el valor está roto y la declaración sobra."""
    for n, t in enumerate(tokens):
        if t.type == "url" or (t.type == "function" and t.lower_name in ("url", "src")):
            ref = t.value if t.type == "url" else next((a.value for a in t.arguments if a.type == "string"), "")
            local = resolve(ref)
            css = f"url({quoted(local)})" if local else "none"
            tokens[n] = tinycss2.parse_component_value_list(css)[0]
        elif t.type == "function" and t.lower_name in ("image", "image-set", "-webkit-image-set", "cross-fade", "-webkit-cross-fade", "expression"):
            tokens[n] = tinycss2.parse_component_value_list("none")[0]
        elif t.type == "error" or not _value(t.arguments if t.type == "function" else getattr(t, "content", None) or [], resolve):
            return False
    return True


def _declarations(content, resolve: Resolve) -> str:
    out = []
    for d in tinycss2.parse_blocks_contents(content, skip_comments=True, skip_whitespace=True):
        # `page` cambiaría el papel (Word lo pone en todos sus mensajes) y lo fijo a la ventana se repetiría en cada hoja.
        if d.type != "declaration" or d.lower_name in ("page", "behavior", "-moz-binding") or d.lower_name.startswith("mso-"):
            continue
        value = tinycss2.serialize(d.value).strip().lower()
        if d.lower_name == "position" and value in ("fixed", "sticky", "-webkit-sticky"):
            continue
        if re.search(r"\d(?:[sld]?v(?:h|w|min|max|b|i))\b", value) or not _value(d.value, resolve):
            continue
        out.append(f"{d.name}:{tinycss2.serialize(d.value)}{' !important' if d.important else ''}")
    return ";".join(out)


def _selector(prelude: list) -> str | None:
    """El selector dentro del mensaje: `body`, `html` y `:root` pasan a ser las cajas que hacen de ellos."""
    out, before = [], None
    for t in prelude:
        if t.type == "error":
            return None
        plain = t.type == "ident" and not (before is not None and before.type == "literal" and before.value in (".", ":"))
        if plain and t.lower_value == "body":
            out.append(".conversor-body")
        elif plain and t.lower_value == "html":
            out.append(".conversor-html")
        elif t.type == "ident" and t.lower_value in ("root", "scope", "host") and out and out[-1] == ":":
            out[-1] = ".conversor-html"
        else:
            out.append(t.serialize())
        before = t
    text = "".join(out).strip()
    return text or None


def _rules(source, resolve: Resolve, depth: int = 0) -> str:
    out = []
    for rule in tinycss2.parse_stylesheet(source, skip_comments=True, skip_whitespace=True):
        if rule.type == "qualified-rule":
            selector = _selector(rule.prelude)
            declarations = _declarations(rule.content, resolve) if selector else ""
            if declarations:
                out.append(f"{selector}{{{declarations}}}")
        elif rule.type == "at-rule" and rule.content is not None and rule.lower_at_keyword in ("media", "supports") and depth < MAX_NESTED_RULES:
            query = tinycss2.serialize(rule.prelude).strip()
            inner = _rules(rule.content, resolve, depth + 1)
            if inner and not any(t.type == "error" for t in rule.prelude):
                out.append(f"@{rule.lower_at_keyword} {_media(query) if rule.lower_at_keyword == 'media' else query}{{{inner}}}")
    return "\n".join(out)


def _attributes(tag: str) -> dict[str, str]:
    found: dict[str, str] = {}

    class Reader(HTMLParser):
        def handle_starttag(self, _tag, attrs):
            for k, v in attrs:
                found.setdefault(k, v or "")

    Reader(convert_charrefs=True).feed(tag)
    return found


def _split_styles(source: str) -> tuple[str, list[str]]:
    """El HTML sin comentarios ni hojas de estilo, y las hojas; las de `<!--[if mso]>` van dentro de un comentario y sobran."""
    sheets: list[str] = []

    def take(m: re.Match) -> str:
        if m[2] is not None:
            media = _attributes(f"<style{m[1]}>").get("media", "").strip()
            sheets.append(f"@media {media}{{{m[2]}}}" if media and re.fullmatch(r"[\w\s():.,<>=-]+", media) else m[2])
        return ""

    return STYLE_OR_COMMENT.sub(take, source), sheets


def looks_like_text(source: str) -> bool:
    """Un «HTML» sin una sola etiqueta: hay programas que declaran así el texto, y salía todo seguido."""
    return not KNOWN_TAG.search(source)


def clean(source: str, scope: str, resolve: Resolve, missing: str = "") -> tuple[str, str, int]:
    """(HTML saneado, CSS que solo vale dentro de `#scope`, imágenes de internet que no están). `missing`: el rótulo de una
    imagen sin descripción que falta."""
    source, sheets = _split_styles(source)

    @lru_cache(maxsize=4096)
    def inline(value: str) -> str:
        return _declarations(value, resolve) if SUSPICIOUS.search(value) else value

    remote = 0

    def attribute(tag: str, name: str, value: str) -> str | None:
        if name in ("src", "background"):
            local = resolve(value)
            return REMOTE if local is None and name == "src" and re.match(r"\s*(?:https?:)?//", value, re.I) else local
        if name == "style":
            return inline(value) or None
        if name == "id" and value.startswith("conversor-"):
            return None
        return value

    def scrub(fragment: str) -> str:
        return nh3.clean(fragment, tags=TAGS, clean_content_tags={"script", "style", "title", "noscript", "template"}, attributes=ATTRS,
                         url_schemes={"http", "https", "mailto", "tel", "cid", "data", "file"}, strip_comments=True,
                         link_rel="noopener noreferrer", attribute_filter=attribute)

    def picture(m: re.Match) -> str:
        nonlocal remote
        attrs = dict(ATTR.findall(m[1]))
        if attrs.get("src") and attrs["src"] != REMOTE:
            return m[0]
        sizes = [int(attrs[k]) for k in ("width", "height") if attrs.get(k, "").isdigit()]
        if sizes and min(sizes) <= PIXEL:
            return ""
        remote += "src" in attrs
        alt = attrs.get("alt", "").strip()
        return f'<span class="conversor-falta">{alt or missing}</span>' if alt or missing else ""

    m = BODY_TAG.search(source, 0, 500_000)
    body = _attributes(m[0]) if m else {}
    style = ";".join(x for x in (f"background-color:{body['bgcolor']}" if body.get("bgcolor") else "",
                                 f"color:{body['text']}" if body.get("text") else "", body.get("style", "")) if x)
    names = " ".join(["conversor-body", *re.findall(r"[\w-]+", body.get("class", ""))])
    ident = f' id="{html.escape(body["id"])}"' if body.get("id") else ""
    box = scrub(f'<div class="{names}"{ident} style="{html.escape(style)}"></div>').removesuffix("</div>")
    content = IMG.sub(picture, scrub(source))
    # Un `<` dentro del CSS solo puede estar en un texto: escrito así no cierra la hoja de estilo.
    css = "\n".join(_rules(sheet, resolve) for sheet in sheets).replace("<", "\\3c ")
    return (f'<div class="conversor-html">{box}{content}</div></div>',
            f"@scope (#{scope} > .conversor-html) {{\n{css}\n}}" if css.strip() else "", remote)


# Reglas de la página que rodea al mensaje. `:where` no pesa nada: manda lo que diga el correo.
BASE_CSS = (
    ".conversor-cuerpo{position:relative;overflow-y:clip;display:flow-root}"
    ".conversor-html{orphans:1;widows:1;display:flow-root;min-height:0!important;height:auto!important}"
    ".conversor-body{display:flow-root;min-height:0!important;height:auto!important;max-height:none!important}"
    ":where(.conversor-html) :where(img){max-width:100%;height:auto}"
    ".conversor-falta{display:inline-block;max-width:100%;box-sizing:border-box;border:1px dotted;padding:1px 5px;font-size:11px;line-height:1.4;opacity:.7}"
)
