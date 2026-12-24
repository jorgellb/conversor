"""Lo que pandoc no entiende de un .docx, puesto de forma que lo entienda antes de dárselo (docx-a-markdown, -html y -odt).

Pandoc deja fuera sin decirlo los números que pone Word («1.2. Fianza», «CLÁUSULA 3.-»), así que un contrato que remite «al
apartado 1.2» se quedaba sin ellos; copia en el índice los números de página de Word, que fuera de Word no significan nada;
enseña el texto oculto y no reconoce el código escrito con letra de máquina. Se retoca una copia del documento; si algo no
encaja, pandoc recibe el original, como antes.
"""
from __future__ import annotations

import posixpath
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from tools.utils.plantilla_pandoc import Page, docx_page

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MAX_XML = 40 * 1024 * 1024  # lxml ocupa varias veces el texto: por encima, el documento va tal cual
CHART = "{http://schemas.openxmlformats.org/drawingml/2006/chart}chart"
DIAGRAM = "{http://schemas.openxmlformats.org/drawingml/2006/diagram}relIds"
MONO = re.compile(r"courier|consolas|menlo|monaco|lucida console|cascadia|mono\b|monospace|fira code|source code", re.I)
CODE_STYLES = (f'<w:style xmlns:w="{W}" w:type="paragraph" w:customStyle="1" w:styleId="SourceCode"><w:name w:val="Source Code"/></w:style>',
               f'<w:style xmlns:w="{W}" w:type="character" w:customStyle="1" w:styleId="VerbatimChar"><w:name w:val="Verbatim Char"/></w:style>')


def q(name: str) -> str:
    return f"{{{W}}}{name}"


def _val(node, path: str, default=None):
    found = node.find("/".join(q(p) for p in path.split("/"))) if node is not None else None
    return default if found is None else found.get(q("val"), default)


def _on(node) -> bool:
    return node is not None and node.get(q("val"), "1") not in ("0", "false", "off")


def _parse(data: bytes):
    from lxml import etree

    # Sin entidades, DTD ni red (16.4), y sin el tope de profundidad de «huge_tree».
    return etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False))


# --- Numeración automática -------------------------------------------------------------------------------------------

ROMAN = ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"), (10, "x"), (9, "ix"),
         (5, "v"), (4, "iv"), (1, "i"))


def number_text(n: int, fmt: str) -> str:
    """El contador de una lista escrito como lo escribe Word."""
    if fmt in ("lowerLetter", "upperLetter"):
        text = chr(ord("a") + (n - 1) % 26) * ((n - 1) // 26 + 1) if n > 0 else str(n)
        return text.upper() if fmt == "upperLetter" else text
    if fmt in ("lowerRoman", "upperRoman") and 0 < n < 4000:
        out = ""
        for value, letters in ROMAN:
            out += letters * (n // value)
            n %= value
        return out.upper() if fmt == "upperRoman" else out
    if fmt == "decimalZero":
        return f"{n:02d}"
    if fmt == "none":
        return ""
    return str(n)


class Numbering:
    """Los números que Word calcula al abrir el documento, a partir de numbering.xml y de los estilos."""

    def __init__(self, numbering, styles):
        self.levels: dict[str, dict[int, dict]] = {}
        self.nums: dict[str, tuple[str, dict[int, int]]] = {}
        self.counters: dict[str, dict[int, int]] = {}
        self.started: set[str] = set()
        for a in numbering.findall(q("abstractNum")):
            levels = {}
            for lvl in a.findall(q("lvl")):
                start = _val(lvl, "start", "1")
                levels[int(lvl.get(q("ilvl"), "0"))] = {
                    "start": int(start) if start.isdigit() else 1, "fmt": _val(lvl, "numFmt", "decimal"),
                    "text": _val(lvl, "lvlText", "") or "", "style": _val(lvl, "pStyle"), "legal": _on(lvl.find(q("isLgl")))}
            self.levels[a.get(q("abstractNumId"))] = levels
        for n in numbering.findall(q("num")):
            starts = {}
            for o in n.findall(q("lvlOverride")):
                value = _val(o, "startOverride")
                if value and value.isdigit():
                    starts[int(o.get(q("ilvl"), "0"))] = int(value)
            self.nums[n.get(q("numId"))] = (_val(n, "abstractNumId", ""), starts)
        self.styles = {}
        for s in styles.findall(q("style")) if styles is not None else ():
            if s.get(q("type")) == "paragraph":
                name = (_val(s, "name", "") or "").lower()
                outline = _val(s, "pPr/outlineLvl")
                self.styles[s.get(q("styleId"))] = {
                    "based": _val(s, "basedOn"), "num": _val(s, "pPr/numPr/numId"), "ilvl": _val(s, "pPr/numPr/ilvl"),
                    "heading": bool(re.match(r"heading [1-9]", name)) or (outline or "").isdigit() and int(outline) < 9}
        # Desde qué nivel hay que escribir los números de cada lista: el primero que pandoc no sabe decir («1.1», «Artículo 1»).
        self.cut = {a: next((i for i in sorted(levels) if self._special(levels[i])), 99) for a, levels in self.levels.items()}

    @staticmethod
    def _special(level: dict) -> bool:
        if level["fmt"] in ("bullet", "none"):
            return False
        return level["text"].count("%") > 1 or bool(re.search(r"[^\W\d_]{2,}", re.sub(r"%\d", "", level["text"])))

    def _style(self, style_id: str | None, key: str):
        seen = set()
        while style_id in self.styles and style_id not in seen:
            seen.add(style_id)
            if self.styles[style_id][key]:
                return self.styles[style_id][key], style_id
            style_id = self.styles[style_id]["based"]
        return None, None

    def label(self, p) -> str | None:
        """Avanza los contadores con el párrafo y devuelve su número si pandoc no lo va a escribir."""
        style = _val(p, "pPr/pStyle")
        num, ilvl = _val(p, "pPr/numPr/numId"), _val(p, "pPr/numPr/ilvl")
        if num is None:
            num, owner = self._style(style, "num")
            if num in self.nums and ilvl is None:
                levels = self.levels.get(self.nums[num][0], {})
                ilvl = next((str(i) for i, lvl in levels.items() if lvl["style"] and lvl["style"] in (style, owner)), None) or self._style(style, "ilvl")[0]
        if num not in self.nums:
            return None  # sin número, o quitado a mano con numId 0
        abstract, starts = self.nums[num]
        levels = self.levels.get(abstract, {})
        i = int(ilvl) if (ilvl or "").isdigit() else 0
        if i not in levels:
            return None
        counters = self.counters.setdefault(abstract, {})
        if num not in self.started:
            self.started.add(num)
            for level, start in starts.items():
                counters[level] = start - 1
        for level in range(i):
            counters.setdefault(level, levels.get(level, {"start": 1})["start"])
        counters[i] = counters.get(i, levels[i]["start"] - 1) + 1
        for deeper in [k for k in counters if k > i]:
            del counters[deeper]
        level = levels[i]
        if level["fmt"] == "bullet" or not (i >= self.cut[abstract] or self._style(style, "heading")[0]):
            return None

        def one(m: re.Match) -> str:
            k = int(m.group(1)) - 1
            return number_text(counters.get(k, 1), "decimal" if level["legal"] and k != i else levels.get(k, level)["fmt"])

        return re.sub(r"%(\d)", one, level["text"]).strip()


def write_numbers(body, numbering, styles) -> int:
    from lxml import etree

    engine, written = Numbering(numbering, styles), 0
    for p in body.iter(q("p")):
        label = engine.label(p)
        if not label:
            continue
        ppr = p.find(q("pPr"))
        if ppr is None:
            ppr = etree.Element(q("pPr"))
            p.insert(0, ppr)
        for tag in ("numPr", "ind"):
            for old in ppr.findall(q(tag)):
                ppr.remove(old)
        # Sin número propio (el del estilo se anula con numId 0) y sin la sangría de la lista, que pandoc tomaría por una cita.
        style = ppr.find(q("pStyle"))
        if engine._style(style.get(q("val")) if style is not None else None, "num")[0]:
            num = etree.Element(q("numPr"))
            etree.SubElement(num, q("numId")).set(q("val"), "0")
            ppr.insert(1, num)
        ind = etree.SubElement(ppr, q("ind"))
        ind.set(q("left"), "0")
        ind.set(q("firstLine"), "0")
        run = etree.Element(q("r"))
        text = etree.SubElement(run, q("t"))
        text.text = f"{label} "
        text.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        p.insert(1, run)
        written += 1
    return written


# --- Índice, texto oculto y código -----------------------------------------------------------------------------------


def drop_page_numbers(body) -> int:
    """Quita del índice de Word el número de página de cada línea (el campo PAGEREF) y el tabulador de delante."""
    dropped = 0
    for p in list(body.iter(q("p"))):
        runs = list(p.iter(q("r")))
        if not any("PAGEREF" in (i.text or "") for r in runs for i in r.findall(q("instrText"))):
            continue
        depth, field = 0, []
        for n, r in enumerate(runs):
            char = r.find(q("fldChar"))
            kind = char.get(q("fldCharType")) if char is not None else None
            if kind == "begin":
                follow = "".join(i.text or "" for x in runs[n:n + 3] for i in x.findall(q("instrText")))
                if depth or "PAGEREF" in follow:
                    depth += 1
                    if depth == 1 and n and runs[n - 1].find(q("tab")) is not None and not runs[n - 1].findall(q("t")):
                        field.append(runs[n - 1])
            if depth:
                field.append(r)
            if kind == "end" and depth:
                depth -= 1
        for r in field:
            if r.getparent() is not None:
                r.getparent().remove(r)
        dropped += 1
    return dropped


def drop_hidden(body) -> int:
    hidden = [r for r in body.iter(q("r")) if _on(r.find(f"{q('rPr')}/{q('vanish')}"))]
    for r in hidden:
        r.getparent().remove(r)
    return len(hidden)


def _text(node) -> str:
    return "".join(t.text or "" for t in node.iter(q("t")))


def mark_code(body, styles) -> int:
    """El código pegado en Word solo se distingue por la letra de máquina: los párrafos enteros pasan a bloque de código y
    los trozos, a código en línea. Un documento escrito todo con esa letra (guiones, escritos antiguos) se deja como está."""
    from lxml import etree

    if styles is None:
        return 0
    mono = []
    for r in body.iter(q("r")):
        fonts = r.find(f"{q('rPr')}/{q('rFonts')}")
        if fonts is not None and MONO.search(fonts.get(q("ascii")) or "") and _text(r).strip():
            mono.append(r)
    if not mono or 2 * sum(len(_text(r)) for r in mono) > len(_text(body)):
        return 0
    chosen = set(mono)
    for p in {r.getparent(): None for r in mono}:
        if p.tag != q("p"):
            continue
        runs = [r for r in p.iter(q("r")) if _text(r).strip()]
        in_table = any(True for _ in p.iterancestors(q("tc")))
        if all(r in chosen for r in runs) and p.find(f"{q('pPr')}/{q('numPr')}") is None and not in_table:
            ppr = p.find(q("pPr"))
            if ppr is None:
                ppr = etree.Element(q("pPr"))
                p.insert(0, ppr)
            style = ppr.find(q("pStyle"))
            if style is None:
                style = etree.Element(q("pStyle"))
                ppr.insert(0, style)
            style.set(q("val"), "SourceCode")
            for r in runs:
                r.remove(r.find(q("rPr")))
            continue
        for r in runs:
            if r in chosen:
                rpr = r.find(q("rPr"))
                for old in rpr.findall(q("rStyle")):
                    rpr.remove(old)
                style = etree.Element(q("rStyle"))
                style.set(q("val"), "VerbatimChar")
                rpr.insert(0, style)
    known = {s.get(q("styleId")) for s in styles.findall(q("style"))}
    for xml in CODE_STYLES:
        style = etree.fromstring(xml)
        if style.get(q("styleId")) not in known:
            styles.append(style)
    return len(mono)


# --- El documento ----------------------------------------------------------------------------------------------------


def _main_part(zf: zipfile.ZipFile) -> str:
    rels = zf.read("_rels/.rels").decode("utf-8", "replace")
    for rel in re.findall(r"<Relationship\b[^>]*>", rels):
        if "/officeDocument\"" in rel and (m := re.search(r'Target="/?([^"]+)"', rel)):
            return m.group(1)
    return "word/document.xml"


@dataclass(frozen=True)
class Previo:
    """Lo que hay que saber del documento además de lo que lee pandoc."""

    page: Page = field(default_factory=Page)
    lang: str = ""  # «es-ES», o vacío si no lo dice
    charts: int = 0  # gráficos y diagramas de Word, que pandoc deja fuera


def _language(body, styles) -> str:
    """El idioma en que está escrita la mayor parte del texto: el de cada trozo o, si no lo dice, el de los estilos."""
    default = ""
    if styles is not None:
        lang = styles.find("/".join(map(q, ("docDefaults", "rPrDefault", "rPr", "lang"))))
        default = lang.get(q("val"), "") if lang is not None else ""
    chars: Counter[str] = Counter()
    for r in body.iter(q("r")):
        chars[_val(r, "rPr/lang") or default] += len(_text(r))
    lang = max(chars, key=chars.get) if chars else default
    return lang if re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*", lang or "") else ""


def prepare(src: Path) -> Previo:
    """Retoca el .docx en su sitio y devuelve su papel, su idioma y cuántos gráficos lleva."""
    from lxml import etree

    try:
        with zipfile.ZipFile(src) as zf:
            names = set(zf.namelist())
            main = _main_part(zf)
            base = posixpath.dirname(main)
            wanted = {k: posixpath.join(base, f"{k}.xml") for k in ("styles", "numbering")}
            if main not in names or sum(zf.getinfo(n).file_size for n in {main, *wanted.values()} & names) > MAX_XML:
                return Previo()
            document = _parse(zf.read(main))
            styles = _parse(zf.read(wanted["styles"])) if wanted["styles"] in names else None
            numbering = _parse(zf.read(wanted["numbering"])) if wanted["numbering"] in names else None
        body = document.find(q("body"))
        if body is None:
            return Previo()
        info = Previo(docx_page(document), _language(body, styles), sum(1 for _ in body.iter(CHART, DIAGRAM)))
        changed = drop_page_numbers(body) + drop_hidden(body)
        if numbering is not None:
            changed += write_numbers(body, numbering, styles)
        coded = mark_code(body, styles)
        if not changed + coded:
            return info
        new = {main: document} | ({wanted["styles"]: styles} if coded else {})
        parts = {name: etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True) for name, root in new.items()}
        tmp = src.with_suffix(".previo")
        with zipfile.ZipFile(src) as zf, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as out:
            for item in zf.infolist():
                out.writestr(item.filename, parts.get(item.filename) or zf.read(item))
        tmp.replace(src)
        return info
    except (etree.XMLSyntaxError, zipfile.BadZipFile, KeyError, ValueError, OSError, RecursionError):
        return Previo()  # pandoc dirá qué le pasa al documento
