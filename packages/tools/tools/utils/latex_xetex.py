"""Los .tex están casi todos escritos para pdfLaTeX y Tectonic compila con XeTeX: esto los adapta antes (latex-a-pdf).

Sin mover ninguna línea, porque los errores dicen su número. Lo más grave era lo que no fallaba: con
`\\usepackage[T1]{fontenc}`, que llevan casi todos, XeTeX compilaba y escribía «£Qué ńtalż?» por «¿Qué «tal»?», porque las
letras T1 no van en Unicode.
"""
from __future__ import annotations

import re
from pathlib import Path

SOURCES = (".tex", ".ltx", ".sty", ".cls")
TEXTS = (*SOURCES, ".bib", ".bst", ".bbx", ".cbx", ".def", ".cfg", ".txt", ".csv", ".dat")
# La codificación que declara inputenc, en Python.
CODECS = {"latin1": "cp1252", "ansinew": "cp1252", "cp1252": "cp1252", "latin9": "iso8859_15", "latin2": "iso8859_2", "cp1250": "cp1250",
          "applemac": "mac_roman", "cp850": "cp850", "cp437": "cp437", "cp1251": "cp1251", "koi8-r": "koi8_r", "utf8": "utf-8"}
INPUTENC = re.compile(rb"^[^%\n]{0,200}\\(?:usepackage|RequirePackage)[ \t]{0,9}\[[ \t]{0,9}([\w-]{1,20})[ \t]{0,9}\][ \t]{0,9}\{inputenc\}", re.M)
OPTIONS = re.compile(r"(\\(?:usepackage|RequirePackage|documentclass)\s{0,9}\[)([^\]]{1,2000})(\]\s{0,9}\{)([^{}]{1,500})(?=\})")
OLD_ENCODINGS = re.compile(r"(?<![\w-])(?:O?T1|LY1|QX|OT4|L7x|T5|T2[ABC]|X2|LGR)(?![\w-])")
DRIVERS = re.compile(r"(?<![\w=-])(?:pdftex|dvips|ps2pdf|dvipdfm)(?![\w=-])")
# Órdenes que solo tiene pdfTeX; «glyphtounicode» va en casi todas las plantillas de currículo.
PDFTEX_ONLY = re.compile(r"^([ \t]*)(?:(?:\\pdf(?:output|minorversion|compresslevel|objcompresslevel|gentounicode|suppresswarning\w{1,40})"
                         r"\s{0,9}=?\s{0,9}-?\d{1,9}|\\input[ \t]{0,9}\{?glyphtounicode(?:\.tex)?\}?)(?![\w=])[ \t]*)+", re.M)
MAIN = re.compile(r"^[^%\n]{0,500}?(?=\\documentclass)", re.M)
# Órdenes de inputenc que XeTeX se salta y el documento usa después: la primera vuelve activo ese carácter, como en pdfLaTeX.
PREAMBLE = ("\\providecommand\\inputencoding[1]{}\\providecommand\\DeclareUnicodeCharacter[2]{\\begingroup\\toks0{#2}\\lccode`\\~=\"#1 "
            "\\lowercase{\\edef\\x{\\endgroup\\def\\noexpand~{\\the\\toks0}}}\\x\\catcode\"#1=13 }")
NOT_LATIN = re.compile("[\u0370-\u03ff\u0400-\u052f\u1f00-\u1fff]")

# Las letras de los paquetes de siempre (times, helvet, mathpazo…) solo existen en T1 y OT1. Con su equivalente OpenType en
# un .fd, que LaTeX busca él solo en la carpeta del documento, el paquete sigue haciendo lo mismo en Unicode.
GYRE = {"termes": ("ptm", "qtm", "ptmx", "ntxtlf"), "heros": ("phv", "qhv"), "cursor": ("pcr", "qcr"), "pagella": ("ppl", "pplx", "pplj", "qpl", "zpltlf"),
        "bonum": ("pbk", "qbk"), "adventor": ("pag", "qag"), "schola": ("pnc", "qcs")}
SHAPES = {("m", "n"): 0, ("m", "it"): 1, ("m", "sl"): 1, ("b", "n"): 2, ("bx", "n"): 2, ("b", "it"): 3, ("bx", "it"): 3, ("bx", "sl"): 3}
FONTS = {family: tuple(f"texgyre{name}-{style}" for style in ("regular", "italic", "bold", "bolditalic"))
         for name, families in GYRE.items() for family in families}
FONTS |= {"bch": ("XCharter-Roman", "XCharter-Italic", "XCharter-Bold", "XCharter-BoldItalic"),
          **{f: ("Erewhon-Regular", "Erewhon-Italic", "Erewhon-Bold", "Erewhon-BoldItalic") for f in ("futs", "put")},
          "cmur": ("cmunrm", "cmunti", "cmunbx", "cmunbi"), "cmuss": ("cmunss", "cmunsi", "cmunsx", "cmunso"),
          "cmutt": ("cmuntt", "cmunit", "cmuntb", "cmuntx")}

# Letras de Windows y del Mac que piden los documentos con fontspec y que no tenemos: la libre que mide lo mismo.
BY_NAME = {"Times New Roman": "ptm", "Times": "ptm", "TeX Gyre Termes": "ptm", "Arial": "phv", "Helvetica": "phv", "Helvetica Neue": "phv",
           "TeX Gyre Heros": "phv", "Courier New": "pcr", "Courier": "pcr", "TeX Gyre Cursor": "pcr", "Palatino Linotype": "ppl", "Palatino": "ppl",
           "Book Antiqua": "ppl", "TeX Gyre Pagella": "ppl", "Bookman Old Style": "pbk", "TeX Gyre Bonum": "pbk", "Century Gothic": "pag",
           "TeX Gyre Adventor": "pag", "Century Schoolbook": "pnc", "TeX Gyre Schola": "pnc", "Charter": "bch", "CMU Serif": "cmur",
           "CMU Sans Serif": "cmuss", "CMU Typewriter Text": "cmutt"}
# Las letras de bbm solo existen como METAFONT y no salen en un PDF de XeTeX: \mathbbm{1} se dibuja con las de dsfont.
BBM = ("\\ProvidesPackage{bbm}\\RequirePackage{dsfont}\\providecommand\\mathbbm[1]{\\mathds{#1}}"
       "\\let\\mathbbmss\\mathbbm\\let\\mathbbmtt\\mathbbm\\endinput\n")


def _fontspec(name: str) -> str:
    """fontspec lee «<nombre sin espacios>.fontspec» antes de buscar una letra por su nombre."""
    styles = ",".join(f"{key}={file}" for key, file in zip(("UprightFont", "ItalicFont", "BoldFont", "BoldItalicFont"), FONTS[BY_NAME[name]]))
    return f"\\defaultfontfeatures[{name}]{{Extension=.otf,{styles}}}\n"


def _fd(family: str, files: tuple[str, ...]) -> str:
    """El .fd de una familia en Unicode; «helvet» puede pedir otra escala, y las versalitas las llevan las propias letras."""
    lines = [f"\\ProvidesFile{{tu{family}.fd}}", "\\makeatletter\\def\\escala{}"]
    if family == "phv":
        lines.append("\\expandafter\\ifx\\csname Hv@scale\\endcsname\\relax\\else\\edef\\escala{s*[\\csname Hv@scale\\endcsname]}\\fi")
    lines.append(f"\\DeclareFontFamily{{TU}}{{{family}}}{{}}")
    shapes = [(key, files[i], "") for key, i in SHAPES.items()]
    shapes += [(("m", "sc"), files[0], "+smcp;"), (("b", "sc"), files[2], "+smcp;"), (("bx", "sc"), files[2], "+smcp;")]
    for (series, shape), name, feature in shapes:
        lines.append(f"\\DeclareFontShape{{TU}}{{{family}}}{{{series}}}{{{shape}}}{{<->\\escala"
                     f"\\UnicodeFontFile{{{name}.otf}}{{\\UnicodeFontTeXLigatures {feature}}}}}{{}}")
    return "\n".join([*lines, "\\endinput", ""])


def _options(m: re.Match) -> str:
    before, options, middle, names = m.groups()
    packages = {p.strip() for p in names.split(",")}
    lines = "\n" * options.count("\n")
    if packages == {"inputenc"}:
        options = "utf8" + lines
    elif packages == {"microtype"}:
        options = "protrusion=true" + lines  # la expansión y el espaciado de letras son de pdfTeX, y pedirlos es un error
    elif packages == {"fontenc"}:
        options = OLD_ENCODINGS.sub("TU", options)
    elif packages == {"biblatex"}:
        options = "backend=bibtex," + re.sub(r"(?<!\w)backend\s{0,9}=\s{0,9}\w{1,20}\s{0,9},?", "", options)
    else:
        options = DRIVERS.sub("", options)
    return before + options + middle + names


def _source(text: str) -> str:
    text = re.sub(r"(\\(?:usepackage|RequirePackage))(\{biblatex\})", r"\1[backend=bibtex]\2", text)  # no hay biber, que es el de serie
    return PDFTEX_ONLY.sub(r"\1\\relax ", OPTIONS.sub(_options, text))


def to_xetex(folder: Path, main: str, max_bytes: int) -> None:
    from tools.utils.datos import decode

    files = [p for p in folder.rglob("*") if p.suffix.lower() in TEXTS and p.is_file() and p.stat().st_size <= max_bytes]
    raws = {p: p.read_bytes() for p in files}
    declared = next((CODECS.get(m[1].decode("ascii", "replace")) for p, raw in raws.items() if p.suffix.lower() in SOURCES
                     and (m := INPUTENC.search(raw))), None)
    other_script = False
    for path, raw in raws.items():
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode(declared, "replace") if declared not in (None, "utf-8") else decode(raw)[0]
        if path.suffix.lower() in SOURCES:
            text = _source(text)
            other_script = other_script or bool(NOT_LATIN.search(text))
        if (data := text.encode()) != raw:
            path.write_bytes(data)
    # Un paquete también puede pedir T1 por su cuenta: al empezar el texto se vuelve a Unicode. Latin Modern no tiene
    # cirílico ni griego; Computer Modern Unicode, el mismo dibujo, sí.
    start = PREAMBLE + "\\AtBeginDocument{\\def\\encodingdefault{TU}"
    if other_script:
        for default, old, new in (("rm", "lmr", "cmur"), ("sf", "lmss", "cmuss"), ("tt", "lmtt", "cmutt")):
            # En un grupo, para no pisar una orden del documento que se llame igual.
            start += (f"\\begingroup\\edef\\x{{\\{default}default}}\\def\\y{{{old}}}\\ifx\\x\\y\\endgroup\\def\\{default}default{{{new}}}"
                      "\\else\\endgroup\\fi")
    start += "\\normalfont\\normalsize}"
    path = folder / main
    text = path.read_text(encoding="utf-8")
    path.write_text(MAIN.sub(lambda m: m[0] + start, text, count=1), encoding="utf-8")
    extra = {f"tu{family}.fd": _fd(family, names) for family, names in FONTS.items()}
    extra |= {f"{name.replace(' ', '')}.fontspec": _fontspec(name) for name in BY_NAME}
    for name, content in ({"bbm.sty": BBM} | extra).items():
        if not (path.parent / name).exists():  # lo del proyecto manda
            (path.parent / name).write_text(content, encoding="utf-8")


def missing_characters(log: str) -> str:
    """Los caracteres que el registro dice que no están en la letra («Missing character: There is no 漢 in font …»). Beamer
    y TikZ miden a propósito con «nullfont», que no tiene ninguno: eso no se cuenta."""
    found = dict.fromkeys(re.findall(r"Missing character: There is no (\S)(?:\s\([^)\n]{1,20}\))?\s+in\s+font\s+(?!nullfont)", log))
    return " ".join(list(found)[:20]) + ("…" if len(found) > 20 else "")
