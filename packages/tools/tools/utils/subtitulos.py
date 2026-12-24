"""Subtítulos (7.13, F6-E, D-217): srt-a-vtt, vtt-a-srt y ass-a-srt.

pysubs2 (MIT) solo lee (tools/subs.py, la misma lectura que traducir-subtitulos); la salida se escribe aquí para que salga
ordenada por tiempo y con las etiquetas de estilo bien pasadas: negrita, cursiva, subrayado y tachado de ASS
(`{\\b1}…{\\b0}`, también los del estilo de la línea) se convierten en `<b>`, `<i>`, `<u>` y `<s>`; el resto de etiquetas
(posición, color, karaoke) se quita. Los comentarios y los dibujos vectoriales de ASS (`{\\p1}`) no son texto y no salen.
Lo que un programa repite para dar un efecto sale una sola vez: las frases de los subtítulos automáticos de YouTube, que suben
una línea, y en ASS las capas de un cartel, su movimiento fotograma a fotograma y las sílabas de un karaoke.
"""
from __future__ import annotations

import html
import re

from core.errors import ErrorCode, ToolError
from tools.base import ToolContext, derived_name
from tools.pdf.common import with_batch_zip
from tools.subs import STYLE_TAG, VTT_INLINE_TIME, parse, read, vtt_extras

TARGET = {"srt-a-vtt": ("srt", "vtt"), "vtt-a-srt": ("vtt", "srt"), "ass-a-srt": ("ass", "srt")}
OVERRIDE = re.compile(r"\{([^}]*)\}")
# En SRT y WebVTT las llaves son texto («{risas}»); solo se quitan las órdenes de ASS que algunos programas dejan ({\an8}).
ORDER = re.compile(r"\{(\\[^}]*)\}")
# Las etiquetas de un bloque en su orden: \b, \i, \u, \s y \p con su número, y \r (con o sin estilo).
TAG = re.compile(r"\\(?:([biusp])(\d+)|r([^\\}]*))")
# La posición de un SRT («{\an8}», arriba) como la escribe WebVTT.
PLACE = re.compile(r"\\an([1-9])")
PLACES = {1: " align:left", 3: " align:right", 4: " line:50% align:left", 5: " line:50%", 6: " line:50% align:right",
          7: " line:0 align:left", 8: " line:0", 9: " line:0 align:right"}
FRAME_MS = 200  # un trozo más corto es un fotograma o dos de un movimiento, no algo que se lea

NOTES = {
    "es": {"vtt": "Los ajustes de posición de WebVTT (align, position, line) y los nombres de quien habla (<v>) no existen en "
                  "SRT y no se conservan.",
           "ass": "La posición, los colores, las fuentes y los efectos de ASS no existen en SRT: se conservan el texto, los tiempos, "
                  "la negrita, la cursiva, el subrayado y el tachado.",
           "skipped": "{n} comentario(s) o dibujo(s) de ASS no se han incluido.", "count": "{n} subtítulos.",
           "rolling": "Las frases que el subtítulo automático de YouTube repite al subir la línea salen una sola vez.",
           "effects": "{n} línea(s) repetidas para dar un efecto (capas, movimiento o karaoke) se han unido."},
    "en": {"vtt": "WebVTT position settings (align, position, line) and speaker names (<v>) do not exist in SRT and are not kept.",
           "ass": "ASS position, colours, fonts and effects do not exist in SRT: text, timings, bold, italics, underline and "
                  "strikethrough are kept.",
           "skipped": "{n} ASS comment(s) or drawing(s) were not included.", "count": "{n} subtitles.",
           "rolling": "Sentences that YouTube's automatic captions repeat as the line scrolls up come out only once.",
           "effects": "{n} line(s) repeated to create an effect (layers, motion or karaoke) were merged."},
}


def _stamp(ms: int, sep: str) -> str:
    ms = max(0, int(ms))
    h, rest = divmod(ms, 3_600_000)
    m, rest = divmod(rest, 60_000)
    s, ms = divmod(rest, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def cue_text(event, style, keep_tags: bool, escape: bool = False, styles: dict | None = None, unescape: bool = False,
             braces: bool = False) -> str:
    """El texto de un evento de pysubs2 con las etiquetas de estilo pasadas a HTML (o quitadas) y sus saltos de línea."""
    def base(st) -> dict:
        return {k: bool(getattr(st, attr, False)) for k, attr in (("b", "bold"), ("i", "italic"), ("u", "underline"), ("s", "strikeout"))}

    state = base(style)
    drawing = False
    opened: list[str] = []
    out: list[str] = []

    def sync(target: dict) -> None:
        # Cierra lo que deja de valer (y lo que se abrió después, para que el HTML quede bien anidado) y abre lo nuevo.
        while opened and not all(target[t] for t in opened):
            out.append(f"</{opened.pop()}>")
        for tag in "bius":
            if target[tag] and tag not in opened:
                out.append(f"<{tag}>")
                opened.append(tag)

    if keep_tags:
        sync(state)
    styles = styles or {}
    pos = 0
    text = html.unescape(event.text) if unescape else event.text  # las entidades de WebVTT («&amp;») vuelven a ser su carácter
    for m in (ORDER if braces else OVERRIDE).finditer(text, 0, text.rfind("}") + 1):
        if not drawing:
            out.append(_plain(text[pos:m.start()], escape))
        pos = m.end()
        for name, value, reset in TAG.findall(m.group(1)):
            if name == "p":
                drawing = int(value) > 0  # el texto de un dibujo vectorial no es texto
            elif name == "b":
                state["b"] = int(value) == 1 or int(value) >= 700  # \b400 es el peso normal
            elif name:
                state[name] = int(value) > 0
            else:
                # \r vuelve al estilo de la línea, o al del nombre que lleve.
                state = base(styles.get(reset.strip(), style) if reset.strip() else style)
        if keep_tags:
            sync(state)
    if not drawing:
        out.append(_plain(text[pos:], escape))
    while keep_tags and opened:
        out.append(f"</{opened.pop()}>")
    result = "".join(out)
    previous = None
    while previous != result:  # etiquetas que solo envuelven espacios o un salto de línea
        previous = result
        result = re.sub(r"<(\w)>(\s*)</\1>", r"\2", result)
    lines = [line.strip(" \t") for line in result.split("\n")]  # el espacio duro (\h) de los bordes se queda
    return "\n".join(line for line in lines if line)


def _plain(fragment: str, escape: bool) -> str:
    """Saltos de línea de ASS a reales; en WebVTT, «&», «<» y «>» como entidades (lo exige el formato; en SRT, no: muchos
    reproductores enseñarían «&amp;» tal cual)."""
    text = fragment.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", "\u00a0")
    return html.escape(text, quote=False) if escape else text


def _without_scroll(blocks: list[list]) -> list[list]:
    """Cada frase una vez: en los subtítulos automáticos de YouTube, cada uno repite arriba la línea del anterior y, entre los dos,
    va otro de 10 ms solo con esa línea."""
    out: list[list] = []
    shown, end = [], 0
    for start, stop, text, place in blocks:
        lines = text.split("\n")
        repeated = 0
        if start - end <= 20:
            repeated = next((n for n in range(min(len(shown), len(lines)), 0, -1) if shown[-n:] == lines[:n]), 0)
        shown, end = lines, stop
        if repeated < len(lines):
            out.append([start, stop, "\n".join(lines[repeated:]), place])
        elif out:
            out[-1][1] = max(out[-1][1], stop)
    return out


def _without_effects(blocks: list[list]) -> list[list]:
    """Un cartel de Aegisub son varias capas con el mismo texto a la vez (borde, sombra, relleno) o, si se mueve, un trozo por
    fotograma: se unen los que coinciden en el tiempo y los trozos seguidos que no da tiempo a leer."""
    out: list[list] = []
    last: dict[str, tuple[list, int]] = {}
    for block in blocks:
        start, stop, text, _place = block
        key = STYLE_TAG.sub("", text)  # una capa puede ir en negrita y otra no
        previous, piece = last.get(key, (None, 0))
        if previous and (start < previous[1] or (start - previous[1] <= 10 and min(piece, stop - start) < FRAME_MS)):
            previous[1] = max(previous[1], stop)
        else:
            previous = block
            out.append(block)
        last[key] = (previous, stop - start)
    return out


def write(subs, target: str, keep_tags: bool, source: str = "", rolling: bool = False) -> tuple[str, int, int, int]:
    """(texto, subtítulos, comentarios y dibujos fuera, repeticiones unidas)."""
    # El karaoke de Aegisub deja la línea original como comentario («karaoke») y genera una por sílaba («fx»).
    sung = source == "ass" and any(e.is_comment and e.effect.lower().startswith("karaoke") for e in subs.events)
    syllables = sum(1 for e in subs.events if sung and not e.is_comment and e.effect.lower() == "fx")
    if syllables:
        events = [e for e in subs.events if (e.effect.lower().startswith("karaoke") if e.is_comment else e.effect.lower() != "fx")]
    else:
        events = [e for e in subs.events if not e.is_comment]
    skipped = len(subs.events) - len(events) - syllables
    events.sort(key=lambda e: (e.start, e.end))
    blocks = []
    sep = "," if target == "srt" else "."
    for event in events:
        text = cue_text(event, subs.styles.get(event.style), keep_tags, escape=target == "vtt", styles=subs.styles,
                        unescape=source == "vtt", braces=source in ("srt", "vtt"))
        if not text:
            skipped += bool(re.search(r"\\p[1-9]", event.text))  # un dibujo sin texto
            continue
        place = PLACE.search(event.text) if target == "vtt" else None
        blocks.append([event.start, max(event.end, event.start + 1), text, PLACES.get(int(place.group(1)), "") if place else ""])
    before = len(blocks)
    if source == "ass":
        blocks = _without_effects(blocks)
    elif rolling:
        blocks = _without_scroll(blocks)
    body = "\n".join(f"{n}\n{_stamp(a, sep)} --> {_stamp(b, sep)}{place}\n{t}\n" for n, (a, b, t, place) in enumerate(blocks, 1))
    return body if target == "srt" else "WEBVTT\n\n" + body, len(blocks), skipped, syllables + before - len(blocks)


def run(ctx: ToolContext) -> list[dict]:
    t = NOTES.get(ctx.locale, NOTES["es"])
    source, target = TARGET[ctx.tool]
    keep = ctx.options.etiquetas == "conservar"
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        text = read(inp.path)
        subs = parse(inp.path, source)
        body, count, skipped, merged = write(subs, target, keep, source, rolling=source == "vtt" and bool(VTT_INLINE_TIME.search(text)))
        if not count:
            raise ToolError(ErrorCode.CORRUPT_FILE, "subtítulos no válidos")
        notes = [t["count"].format(n=count)]
        if source == "vtt" and vtt_extras(text):
            notes.append(t["vtt"])
        if source == "vtt" and merged:
            notes.append(t["rolling"])
        if source == "ass":
            notes.append(t["ass"])
            if merged:
                notes.append(t["effects"].format(n=merged))
            if skipped:
                notes.append(t["skipped"].format(n=skipped))
        name = derived_name(inp.name, "", target)
        dst = ctx.output(name)
        dst.write_text(body, encoding="utf-8", newline="\r\n" if target == "srt" else "\n")
        outputs.append({"path": str(dst), "name": name, "note": " ".join(notes)})
    return with_batch_zip(ctx, outputs, f"{ctx.tool}.zip")
