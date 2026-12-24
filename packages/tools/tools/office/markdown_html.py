"""El Markdown que se escribe de verdad (README de GitHub, notas de Obsidian y Notion, respuestas de una IA) a HTML para
imprimir: además de lo de siempre, notas al pie, fórmulas, avisos, desplegables abiertos, enlaces internos e imágenes."""
from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Callable
from typing import Any

from tools.office import gotenberg
from tools.office.formulas import Unknown, mathml
from tools.utils.plantilla_pandoc import guess_language

SANS = gotenberg.SANS
SERIF = '"Noto Serif", "DejaVu Serif", "Liberation Serif", "Times New Roman", serif'
MONO = '"Noto Sans Mono", "DejaVu Sans Mono", "Liberation Mono", "Courier New", monospace'

THEMES = {
    "claro": (
        f"body{{font-family:{SANS};font-size:11pt;line-height:1.55;color:#1f2328}}"
        "h1,h2{border-bottom:1px solid #d1d9e0;padding-bottom:.25em}"
        "a[href]{color:#0969da}"
        f"code,pre,kbd{{font-family:{MONO};font-size:9.5pt}}"
        "code{background:#eff1f3;padding:.1em .3em;border-radius:4px}"
        "kbd{border:1px solid #d1d9e0;border-bottom-width:2px;padding:0 .35em;border-radius:4px;background:#f6f8fa}"
        "pre{background:#f6f8fa;padding:12px;border-radius:6px;white-space:pre-wrap;overflow-wrap:anywhere}"
        "pre code{background:none;padding:0}"
        "blockquote{margin:0;padding:0 1em;color:#59636e;border-left:.25em solid #d1d9e0}"
        "table{border-collapse:collapse}th,td{border:1px solid #d1d9e0;padding:6px 12px}tr:nth-child(2n){background:#f6f8fa}",
        "default",
    ),
    "sobrio": (
        f"body{{font-family:{SERIF};font-size:11.5pt;line-height:1.5;color:#000}}"
        "h1,h2,h3{font-weight:600}a[href]{color:#000}"
        f"code,pre,kbd{{font-family:{MONO};font-size:9.5pt}}"
        "pre{border-left:2px solid #999;padding:4px 10px;white-space:pre-wrap;overflow-wrap:anywhere}"
        "blockquote{margin:0 1.5em;font-style:italic}"
        "table{border-collapse:collapse}th,td{border-bottom:1px solid #999;padding:4px 10px}mark{background:#ddd}"
        ".aviso{--aviso:#666!important}",
        "bw",
    ),
}
COMMON_CSS = (
    "img{max-width:100%}ul.contains-task-list{list-style:none;padding-left:1.2em}"
    "li.task-list-item input{margin:0 .4em 0 -1.2em}h1,h2,h3{break-after:avoid}pre,table,img{break-inside:avoid}"
    # Una tabla ancha se ajusta al papel; una celda con una ruta o una dirección larga la parte en vez de salirse.
    "td,th{overflow-wrap:anywhere}"
    # DejaVu Math es la única de la imagen de Gotenberg con paréntesis, llaves y raíces que crecen con la fórmula.
    'math{font-family:"DejaVu Math TeX Gyre","Noto Sans Math",math;font-size:1.05em}'
    ".formula{display:block;margin:.8em 0;text-align:center;overflow-wrap:anywhere}.formula,.aviso-titulo{break-inside:avoid}"
    ".aviso{margin:1em 0;padding:.1em 1em;border-left:.25em solid var(--aviso)}.aviso-titulo{font-weight:600;color:var(--aviso)}"
    "summary{font-weight:600;list-style:none}.portada{margin:-.5em 0 1.5em;opacity:.75}"
    ".footnotes{font-size:.9em}.footnotes-sep{margin:2em 0 1em;border:0;border-top:1px solid #d1d9e0}"
    ".footnote-ref a{text-decoration:none}.footnote-backref{display:none}"
)
ALERTS = {
    "note": ("Nota", "Note", "#0969da"), "tip": ("Consejo", "Tip", "#1a7f37"), "important": ("Importante", "Important", "#8250df"),
    "warning": ("Advertencia", "Warning", "#9a6700"), "caution": ("Precaución", "Caution", "#cf222e"), "info": ("Información", "Info", "#0969da"),
    "danger": ("Peligro", "Danger", "#cf222e"), "error": ("Error", "Error", "#cf222e"), "example": ("Ejemplo", "Example", "#8250df"),
    "quote": ("Cita", "Quote", "#59636e"), "question": ("Pregunta", "Question", "#9a6700"), "success": ("Hecho", "Success", "#1a7f37"),
    "todo": ("Por hacer", "To do", "#0969da"), "abstract": ("Resumen", "Summary", "#0969da"), "bug": ("Fallo", "Bug", "#cf222e"),
}
# Los más usados de GitHub; los demás se quedan como están escritos.
EMOJI = dict(pair.split() for pair in """rocket 🚀,tada 🎉,sparkles ✨,fire 🔥,bug 🐛,memo 📝,pencil 📝,pencil2 ✏️,book 📖,books 📚,bulb 💡,
warning ⚠️,zap ⚡,star ⭐,star2 🌟,heart ❤️,white_check_mark ✅,heavy_check_mark ✔️,x ❌,no_entry ⛔,construction 🚧,wrench 🔧,hammer 🔨,
hammer_and_wrench 🛠️,gear ⚙️,package 📦,lock 🔒,unlock 🔓,key 🔑,mag 🔍,link 🔗,computer 💻,iphone 📱,art 🎨,rotating_light 🚨,recycle ♻️,
+1 👍,thumbsup 👍,-1 👎,clap 👏,pray 🙏,wave 👋,eyes 👀,point_right 👉,point_down 👇,muscle 💪,smile 😄,smiley 😃,grin 😁,wink 😉,
thinking 🤔,sob 😭,rainbow 🌈,coffee ☕,beer 🍺,globe_with_meridians 🌐,calendar 📅,clock1 🕐,hourglass ⌛,chart_with_upwards_trend 📈,bar_chart 📊,
file_folder 📁,open_file_folder 📂,clipboard 📋,pushpin 📌,paperclip 📎,question ❓,exclamation ❗,information_source ℹ️,100 💯,email 📧,
phone ☎️,robot 🤖,checkered_flag 🏁,trophy 🏆,snake 🐍,whale 🐳,penguin 🐧,apple 🍎,arrow_right ➡️,arrow_up ⬆️,arrow_down ⬇️,arrow_left ⬅️,back 🔙,
heavy_plus_sign ➕,heavy_minus_sign ➖,speech_balloon 💬,house 🏠,money_with_wings 💸,moneybag 💰,seedling 🌱,copyright ©️,dart 🎯""".replace("\n", "").split(","))

_FRONT = re.compile(r"\A---[ \t]*\r?\n(.*?\r?\n)??(?:---|\.\.\.)[ \t]*(?:\r?\n|\Z)", re.S)
_ALERT = re.compile(r"\[!([\w-]{1,30})\][+-]?[ \t]*(.*)", re.S)
_INLINE = re.compile(r"==(?=[^\s=])([^=\n]{1,500}?)(?<=\S)==|(!?)\[\[([^\[\]|\n]{1,300})(?:\|([^\[\]\n]{0,300}))?\]\]|(?<![\w:]):([a-z0-9_+-]{1,40}):(?![\w:])")
IMG = re.compile(r"<img\b[^<>]*>", re.I)
SRC = re.compile(r"""\ssrc\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""", re.I)
_ALT = re.compile(r"""\salt\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.I)
# Un enlace a otro archivo («docs/guia.md») acababa siendo un enlace a una carpeta del servidor que ya no existe.
_LOCAL_LINK = re.compile(r"""(<a\b[^<>]*?)\shref\s*=\s*"(?!#|[a-z][a-z0-9+.-]*:|//)[^"]*\"""", re.I)
LOOKS_MATH = re.compile(r"[\\^_=+<>|]|^\s*[A-Za-z]\s*$")


def front_matter(text: str) -> tuple[dict[str, Any], str]:
    """El bloque YAML del principio (Obsidian, Hugo, Jekyll, Notion) y el resto. Salía impreso como un título enorme."""
    m = _FRONT.match(text)
    if m is None or len(m.group(0)) > 20_000 or re.search(r"\n[ \t]*\r?\n", m.group(1) or ""):
        return {}, text
    import yaml

    try:
        data = yaml.safe_load(m.group(1) or "")
    except (yaml.YAMLError, ValueError, RecursionError):
        return {}, text
    if data is None:
        return {}, text[m.end():]
    if not isinstance(data, dict) or not all(isinstance(k, str) and re.fullmatch(r"[\w.-]+", k) for k in data):
        return {}, text  # texto normal entre dos rayas
    return data, text[m.end():]


def _plain(value: Any) -> str:
    """Un dato del YAML como texto: «Ana», una fecha o una lista de autores."""
    if isinstance(value, list):
        return ", ".join(filter(None, (_plain(v) for v in value[:20] if not isinstance(v, list))))
    if isinstance(value, dict):
        return _plain(value.get("name")) if not isinstance(value.get("name"), (dict, list)) else ""
    return "" if value is None else str(value).strip()[:300]


def _slug(text: str) -> str:
    """El ancla que GitHub da a un título, a la que apuntan los índices hechos a mano."""
    text = unicodedata.normalize("NFC", text).strip().lower()
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def _formula(tex: str, display: bool) -> str:
    try:
        return mathml(tex, display)
    except Unknown:
        mark = "$$" if display else "$"
        return f'<code class="tex">{html.escape(mark + tex.strip() + mark)}</code>'


def _bracket_math(md) -> None:
    r"""«\(…\)» y «\[…\]», como escriben las fórmulas los chats de IA. Un «\(paréntesis\)» sin nada matemático sigue siendo texto."""

    def inline(state, silent: bool) -> bool:
        opening = state.src[state.pos: state.pos + 2]
        if opening not in ("\\(", "\\["):
            return False
        end = state.src.find("\\)" if opening == "\\(" else "\\]", state.pos + 2, min(state.posMax, state.pos + 5000))
        if end < 0 or not LOOKS_MATH.search(state.src[state.pos + 2: end]):
            return False
        if not silent:
            token = state.push("math_brackets", "math", 0)
            token.content, token.meta = state.src[state.pos + 2: end], {"display": opening == "\\["}
        state.pos = end + 2
        return True

    def block(state, start: int, end: int, silent: bool) -> bool:
        pos = state.bMarks[start] + state.tShift[start]
        if state.src[pos: pos + 2] != "\\[":
            return False
        for line in range(start, min(end, start + 200)):
            text = state.src[state.bMarks[line] + state.tShift[line]: state.eMarks[line]].rstrip()
            if line > start and not text:
                return False
            if text.endswith("\\]"):
                if silent:
                    return True
                token = state.push("math_brackets", "math", 0)
                token.content = state.getLines(start, line + 1, state.blkIndent, False).strip()[2:-2]
                token.meta, token.block, token.map = {"display": True}, True, [start, line + 1]
                state.line = line + 1
                return True
        return False

    def render(tokens, idx, _options, _env) -> str:
        token = tokens[idx]
        out = _formula(token.content, token.meta["display"])
        return f'<div class="formula">{out}</div>\n' if token.block else out

    md.inline.ruler.before("escape", "math_brackets", inline)
    md.block.ruler.before("fence", "math_brackets", block, {"alt": ["paragraph", "blockquote", "list"]})
    md.add_render_rule("math_brackets", lambda self, tokens, idx, options, env: render(tokens, idx, options, env))


def _tidy(state) -> None:
    """Anclas en los títulos, avisos («> [!NOTE]») y lo que hay dentro del texto: ==marcado==, [[notas]] y :emoji:."""
    from markdown_it.token import Token

    used: dict[str, int] = {}
    alerts: list[int] = []  # niveles de las citas convertidas en aviso
    out = []
    for i, token in enumerate(state.tokens):
        follow = state.tokens[i + 2] if i + 2 < len(state.tokens) else None
        if token.type == "heading_open" and state.tokens[i + 1].children is not None:
            slug = _slug("".join(c.content for c in state.tokens[i + 1].children if c.type in ("text", "code_inline")))
            n = used[slug] = used.get(slug, -1) + 1
            token.attrSet("id", f"{slug}-{n}" if n else slug)
        elif token.type == "blockquote_open" and follow is not None and follow.type == "inline" and follow.children:
            m = _ALERT.match(follow.children[0].content) if follow.children[0].type == "text" else None
            if m:
                kind = m.group(1).lower()
                es, en, color = ALERTS.get(kind, (m.group(1).capitalize(), m.group(1).capitalize(), "#0969da"))
                token.tag, token.attrs = "div", {"class": "aviso", "style": f"--aviso:{color}"}
                alerts.append(token.level)
                children = follow.children
                cut = next((n for n, c in enumerate(children) if c.type in ("softbreak", "hardbreak")), len(children))
                children[0].content = m.group(2)
                title = Token("inline", "", 0, content="", children=[c for c in children[:cut] if c.type != "text" or c.content])
                if not title.children:
                    title.children = [Token("text", "", 0, content=en if state.env.get("locale") == "en" else es)]
                follow.children = children[cut + 1:]
                _decorate(title)
                out += [token, Token("paragraph_open", "p", 1, attrs={"class": "aviso-titulo"}, block=True), title,
                        Token("paragraph_close", "p", -1, block=True)]
                continue
        elif token.type == "blockquote_close" and alerts and token.level == alerts[-1]:
            token.tag = "div"
            alerts.pop()
        elif token.type == "inline" and token.children:
            _decorate(token)
        out.append(token)
    state.tokens = out


def _decorate(token) -> None:
    from markdown_it.token import Token

    def replace(m: re.Match) -> str:
        if m.group(1) is not None:
            return f"<mark>{html.escape(m.group(1))}</mark>"
        if m.group(3) is not None:
            target, label = m.group(3).strip(), (m.group(4) or "").strip()
            if m.group(2) and re.search(r"\.(png|jpe?g|gif|webp|svg|bmp|avif)$", target, re.I):
                width = f' width="{int(label.split("x")[0])}"' if re.fullmatch(r"\d{1,4}(x\d{1,4})?", label) else ""
                return f'<img src="{html.escape(target)}" alt=""{width}>'
            return html.escape(label or target.replace("#", " › "))
        return EMOJI.get(m.group(5), m.group(0))

    children = []
    for child in token.children:
        if child.type != "text" or not _INLINE.search(child.content):
            children.append(child)
            continue
        last = 0
        for m in _INLINE.finditer(child.content):
            children.append(Token("text", "", 0, content=child.content[last:m.start()]))
            children.append(Token("html_inline", "", 0, content=replace(m)))
            last = m.end()
        children.append(Token("text", "", 0, content=child.content[last:]))
    token.children = children


def render(text: str, tema: str = "claro", title: str = "documento", locale: str = "es",
           image: Callable[[str], str | None] = lambda _src: None) -> tuple[bytes, int]:
    """(página HTML, imágenes que faltan). `image` da el nombre con que se envía una imagen del ZIP, o None si no está."""
    from markdown_it import MarkdownIt
    from mdit_py_plugins.dollarmath import dollarmath_plugin
    from mdit_py_plugins.footnote import footnote_plugin
    from mdit_py_plugins.gfm_autolink import gfm_autolink_plugin
    from mdit_py_plugins.tasklists import tasklists_plugin
    from pygments import highlight
    from pygments.formatters import HtmlFormatter
    from pygments.lexers import get_lexer_by_name
    from pygments.util import ClassNotFound

    css, style = THEMES.get(tema, THEMES["claro"])
    formatter = HtmlFormatter(nowrap=True)

    def highlight_code(code: str, lang: str, _attrs) -> str:
        try:
            lexer = get_lexer_by_name(lang.strip().split()[0]) if lang.strip() else None
        except ClassNotFound:
            lexer = None
        if lexer is None:
            return ""
        return f'<pre class="highlight"><code>{highlight(code, lexer, formatter)}</code></pre>'

    meta, text = front_matter(text)
    md = MarkdownIt("commonmark", {"html": True, "highlight": highlight_code}).enable(["table", "strikethrough"])
    md.use(tasklists_plugin).use(gfm_autolink_plugin).use(footnote_plugin, inline=False)
    md.use(dollarmath_plugin, allow_labels=False, allow_space=False, allow_digits=False, allow_blank_lines=False, double_inline=True,
           renderer=lambda tex, how: _formula(tex, how["display_mode"]))
    # El complemento pone las $$…$$ en un <div>, que dentro de un párrafo lo cierra y deja suelto el texto de detrás.
    for rule, tag in (("math_block", "div"), ("math_inline_double", "span")):
        md.add_render_rule(rule, lambda self, tokens, idx, options, env, tag=tag: (
            f'<{tag} class="formula">{_formula(tokens[idx].content, True)}</{tag}>' + "\n" * (tag == "div")))
    md.use(_bracket_math)
    fence = md.renderer.rules["fence"]
    md.add_render_rule("fence", lambda self, tokens, idx, options, env: (
        f'<div class="formula">{_formula(tokens[idx].content, True)}</div>\n' if tokens[idx].info.strip() == "math" else fence(tokens, idx, options, env)))
    md.core.ruler.push("tidy", _tidy)
    body = md.render(text, {"locale": locale})

    missing = 0

    def picture(m: re.Match) -> str:
        nonlocal missing
        tag = m.group(0)
        found = SRC.search(tag)
        src = html.unescape(next((g for g in found.groups() if g is not None), "")) if found else ""
        if src.startswith("data:"):
            return tag
        name = image(src)
        if name is not None:
            return f'{tag[:found.start()]} src="{html.escape(name)}"{tag[found.end():]}'
        missing += 1
        alt = _ALT.search(tag)
        return next((g for g in alt.groups() if g is not None), "") if alt else ""

    body = IMG.sub(picture, re.sub(r"</?(?:picture|source)\b[^<>]*>", "", body, flags=re.I))
    body = _LOCAL_LINK.sub(r"\1", body)
    body = re.sub(r"<details\b(?![^<>]*\sopen\b)", "<details open", body, flags=re.I)  # en papel no se puede desplegar
    heading = _plain(meta.get("title"))
    if heading and not re.search(r"<h1\b", body, re.I):
        line = " · ".join(filter(None, (_plain(meta.get(k)) for k in ("author", "date"))))
        body = f"<h1>{html.escape(heading)}</h1>" + (f'<p class="portada">{html.escape(line)}</p>' if line else "") + body
    lang = _plain(meta.get("lang")) if re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})?", _plain(meta.get("lang"))) else guess_language(text, locale)
    css += COMMON_CSS + HtmlFormatter(style=style).get_style_defs(".highlight")
    return (f'<!doctype html>\n<html lang="{lang}"><head><meta charset="utf-8"><title>{html.escape(heading or title)}</title>'
            f"<style>{css}</style></head><body>{body}</body></html>").encode("utf-8"), missing
