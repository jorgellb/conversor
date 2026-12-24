"""LaTeX a PDF con documentos escritos para pdfLaTeX, que son casi todos: compilan y dicen lo que tienen que decir."""
from __future__ import annotations

import zipfile
from pathlib import Path

import pypdfium2 as pdfium
import pytest
from contexto import make_ctx, run  # noqa: F401

from core.settings import get_settings


def _full_cache() -> bool:
    """La caché de Tectonic con los documentos de infra/tectonic/documentos.sh (la imagen y la CI la llenan con fetch.sh)."""
    data = Path(get_settings().TECTONIC_CACHE) / "bundles/data"
    return Path(get_settings().TECTONIC_BIN).is_file() and any(data.glob("*/texgyretermes-regular.otf"))


tectonic = pytest.mark.skipif(not _full_cache(), reason="caché de Tectonic sin los paquetes habituales: sh infra/tectonic/precarga.sh <tectonic> <caché>")


def _write(path: Path, data: str | bytes) -> Path:
    path.write_bytes(data.encode() if isinstance(data, str) else data)
    return path


def _compile(make_ctx, src: Path) -> tuple[str, set[str], str]:
    """(texto del PDF, letras usadas, nota)."""
    out = run("latex-a-pdf", make_ctx("latex-a-pdf", [src]))[0]
    assert out["name"].endswith(".pdf"), out["note"]
    import pikepdf

    with pikepdf.open(out["path"]) as pdf:
        fonts = {str(f.BaseFont).split("+")[-1] for page in pdf.pages for f in page.Resources.get("/Font", {}).values()}
    doc = pdfium.PdfDocument(out["path"])
    try:
        return "\n".join(page.get_textpage().get_text_range() for page in doc), fonts, out["note"]
    finally:
        doc.close()


TEXT = "¿Qué «tal»? ¡Año! “comillas” — 10 €"


@tectonic
@pytest.mark.parametrize("preamble", ["[T1]{fontenc}", "[T1]{fontenc}\\usepackage{lmodern}", "[OT1,T1]{fontenc}\\usepackage{times}", "{fourier}"])
def test_pdflatex_encodings_do_not_change_the_letters(make_ctx, tmp_path, preamble):
    tex = f"\\documentclass[12pt]{{article}}\n\\usepackage[utf8]{{inputenc}}\n\\usepackage{preamble}\n\\begin{{document}}\n{TEXT}\n\\end{{document}}\n"
    text, _, note = _compile(make_ctx, _write(tmp_path / "carta.tex", tex))
    assert TEXT in text and "no tiene estos caracteres" not in note


@tectonic
def test_old_spanish_thesis_in_latin1(make_ctx, tmp_path):
    tex = ("\\documentclass[12pt,a4paper,twoside]{report}\n\\usepackage[spanish]{babel}\n\\usepackage[latin1]{inputenc}\n\\usepackage[T1]{fontenc}\n"
           "\\usepackage[pdftex]{graphicx}\n\\usepackage[pdftex,colorlinks=true]{hyperref}\n\\usepackage[tracking=true,expansion=true]{microtype}\n"
           "\\usepackage{eurosym,subfig,setspace,fancyhdr}\n\\begin{document}\n\\chapter{Introducción}\nLa cigüeña cuesta 10 \\euro{}.\n\\end{document}\n")
    text, _, _ = _compile(make_ctx, _write(tmp_path / "tesis.tex", tex.encode("latin-1")))
    assert "Introducción" in text and "La cigüeña cuesta 10" in text


@tectonic
def test_characters_declared_by_the_document(make_ctx, tmp_path):
    tex = ("\\documentclass{article}\n\\usepackage[utf8]{inputenc}\n\\DeclareUnicodeCharacter{2212}{\\ensuremath{-}}\n\\DeclareUnicodeCharacter{2603}{NIEVE}\n"
           "\\begin{document}\nResta 3 − 2 ☃\n\\end{document}\n")
    text, _, note = _compile(make_ctx, _write(tmp_path / "x.tex", tex))
    assert "NIEVE" in text and "−" in text and "no tiene" not in note


@tectonic
def test_classic_fonts_keep_their_look(make_ctx, tmp_path):
    tex = ("\\documentclass{article}\n\\usepackage[T1]{fontenc}\n\\usepackage{mathpazo}\n\\usepackage[scaled=.9]{helvet}\n\\usepackage{courier}\n"
           "\\begin{document}\nTexto \\textbf{negrita} \\textit{cursiva} \\textsc{Versalitas} \\textsf{sin} \\texttt{fija} $a^2$\n\\end{document}\n")
    _, fonts, _ = _compile(make_ctx, _write(tmp_path / "letras.tex", tex))
    assert {"TeXGyrePagella-Regular", "TeXGyrePagella-Bold", "TeXGyrePagella-Italic", "TeXGyreHeros-Regular", "TeXGyreCursor-Regular"} <= {
        f.removesuffix("-Identity-H") for f in fonts}


@tectonic
def test_windows_fonts_by_name(make_ctx, tmp_path):
    tex = ("\\documentclass[12pt]{article}\n\\usepackage{fontspec}\n\\setmainfont{Times New Roman}\n\\setsansfont[Scale=0.9]{Arial}\n"
           "\\begin{document}\nHola \\textbf{negrita} \\textsf{sin}\n\\end{document}\n")
    _, fonts, _ = _compile(make_ctx, _write(tmp_path / "apa.tex", tex))
    assert {"TeXGyreTermes-Regular", "TeXGyreTermes-Bold", "TeXGyreHeros-Regular"} <= {f.removesuffix("-Identity-H") for f in fonts}


@tectonic
def test_curriculum_template_with_pdftex_commands(make_ctx, tmp_path):
    tex = ("\\pdfoutput=1\n\\documentclass[letterpaper,11pt]{article}\n\\usepackage{latexsym}\n\\usepackage[empty]{fullpage}\n\\usepackage{titlesec,marvosym,"
           "enumitem,fancyhdr,tabularx}\n\\usepackage[usenames,dvipsnames]{color}\n\\usepackage[hidelinks]{hyperref}\n\\input{glyphtounicode}\n"
           "\\pdfgentounicode=1\n\\begin{document}\n\\textbf{\\Huge \\scshape Ana} $|$ x@x.com\n\\end{document}\n")
    text, _, _ = _compile(make_ctx, _write(tmp_path / "cv.tex", tex))
    assert "x@x.com" in text


@tectonic
@pytest.mark.parametrize("tex", [
    "[conference]{IEEEtran}\\usepackage{cite,algorithmic,textcomp}|\\title{A}\\author{\\IEEEauthorblockN{Ana}}\\maketitle Texto",
    "[11pt]{article}\\usepackage{tcolorbox,ulem,soul,todonotes,cancel,bm,physics,rotating,makecell,bbm}|\\begin{tcolorbox}Texto\\end{tcolorbox}$\\mathbbm{1}\\bm{x}$",
    "{article}\\usepackage[version=4]{mhchem}\\usepackage{circuitikz,tikz-cd}\\usetikzlibrary{positioning,calc}|Texto \\ce{H2O}",
    "{beamer}\\usetheme{Warsaw}\\usecolortheme{beaver}|\\begin{frame}{T}Texto\\end{frame}",
    "{article}\\usepackage[ruled,vlined]{algorithm2e}|\\begin{algorithm}\\KwData{x}\\caption{Texto}\\end{algorithm}",
])
def test_usual_packages_are_installed(make_ctx, tmp_path, tex):
    head, body = tex.split("|")
    text, _, _ = _compile(make_ctx, _write(tmp_path / "doc.tex", f"\\documentclass{head}\n\\begin{{document}}\n{body}\n\\end{{document}}\n"))
    assert "Texto" in text


@tectonic
def test_other_scripts_are_written_or_said(make_ctx, tmp_path):
    tex = "\\documentclass{article}\n\\usepackage[T2A]{fontenc}\n\\usepackage[russian]{babel}\n\\begin{document}\nПривет, 漢字\n\\end{document}\n"
    text, _, note = _compile(make_ctx, _write(tmp_path / "ruso.tex", tex))
    assert "Привет" in text and "漢 字" in note


@tectonic
def test_missing_package_says_what_to_do(make_ctx, tmp_path):
    src = _write(tmp_path / "x.tex", "\\documentclass{article}\n\\usepackage{miplantilla}\n\\begin{document}x\\end{document}\n")
    note = run("latex-a-pdf", make_ctx("latex-a-pdf", [src]))[0]["note"]
    assert "«miplantilla» no está entre los paquetes instalados" in note and "! " not in note and "(línea" in note


@tectonic
@pytest.mark.parametrize("load", ["{biblatex}", "[style=authoryear,backend=biber]{biblatex}"])
def test_biblatex_without_biber(make_ctx, tmp_path, load):
    packed = tmp_path / "tesis.zip"
    with zipfile.ZipFile(packed, "w") as zf:
        zf.writestr("main.tex", f"\\documentclass{{article}}\n\\usepackage[spanish]{{babel}}\n\\usepackage{load}\n\\addbibresource{{refs.bib}}\n"
                                "\\begin{document}\nSegún \\cite{nunez}.\n\\printbibliography\n\\end{document}\n")
        zf.writestr("refs.bib", "@book{nunez, author = {Núñez, Íñigo}, title = {La cigüeña}, publisher = {Ñu}, year = {2020}}\n")
    text, _, note = _compile(make_ctx, packed)
    assert "La cigüeña" in text and "Núñez" in text and "sin resolver" not in note


@pytest.mark.parametrize(("error", "said"), [
    ("«LaTeX Error: File `foo.cls' not found.» (línea 1)", "«foo» no está entre los paquetes instalados"),
    ("«LaTeX Error: File `figuras/logo' not found.» (línea 4)", "Falta «figuras/logo»: sube un ZIP"),
    ('«Package fontspec Error: The font "Calibri" cannot be found.» (línea 3)', "No tenemos la letra «Calibri»"),
    ('«pdf: image inclusion failed for "fig.eps" (page=1).»', "Las imágenes EPS no se admiten"),
])
def test_errors_with_a_remedy_say_it(error, said):
    from tools.utils.latex import NOTES, advice

    assert said in advice(error, NOTES["es"]) and advice(error, NOTES["en"]) and not advice("«Undefined control sequence.»", NOTES["es"])


def test_characters_measured_without_a_font_are_not_missing():
    from tools.utils.latex_xetex import missing_characters

    log = ('Missing character: There is no 5 ("35) in font nullfont!\nMissing character: There is no 漢 ("6F22) in font [lmroman10-regular]:mapping!\n'
           "Missing character: There is no 字 in font cmr10!\n")
    assert missing_characters(log) == "漢 字"


def _adapt(tmp_path: Path, files: dict[str, bytes | str], main: str = "main.tex") -> Path:
    from tools.utils.latex_xetex import to_xetex

    folder = tmp_path / "proyecto"
    for name, data in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        _write(folder / name, data)
    to_xetex(folder, main, 5 << 20)
    return folder


def test_adapting_keeps_every_line_in_its_place(tmp_path):
    source = ("% !TeX root = main\n\\pdfoutput=1\n\\documentclass[pdftex,\n  12pt]{article}\n\\usepackage[activate={true,nocompatibility},\n  tracking=true]{microtype}\n"
              "\\usepackage[utf8x]{inputenc}\n\\usepackage[dvipsnames,dvips]{xcolor}\n\\begin{document}\n\\ifnum\\pdfoutput=1 a\\fi\n\\end{document}\n")
    text = (_adapt(tmp_path, {"main.tex": source}) / "main.tex").read_text()
    lines = text.split("\n")
    assert len(lines) == len(source.split("\n")) and lines[1].startswith("\\relax") and "\\documentclass[,\n  12pt]" in text
    assert "[utf8]{inputenc}" in text and "[dvipsnames,]{xcolor}" in text and "tracking" not in text and "\\ifnum\\pdfoutput=1" in text


def test_every_file_is_read_with_the_declared_encoding(tmp_path):
    folder = _adapt(tmp_path, {"main.tex": "\\documentclass{book}\n\\usepackage[applemac]{inputenc}\n\\input{cap/uno}\n".encode("mac_roman"),
                               "cap/uno.tex": "La cigüeña y el ñu".encode("mac_roman"), "refs.bib": "author = {Núñez}".encode("mac_roman")})
    assert (folder / "cap/uno.tex").read_text() == "La cigüeña y el ñu" and "Núñez" in (folder / "refs.bib").read_text()


def test_files_of_the_project_win(tmp_path):
    folder = _adapt(tmp_path, {"main.tex": "\\documentclass{article}\n", "bbm.sty": "% el suyo\n"})
    assert (folder / "bbm.sty").read_text() == "% el suyo\n" and (folder / "tuptm.fd").exists()


@tectonic
def test_zip_from_windows_with_accents_in_the_names(make_ctx, tmp_path):
    raw = "Órdenes.tex".encode("cp850")
    packed = tmp_path / "tesis.zip"
    with zipfile.ZipFile(packed, "w") as zf:
        zf.writestr("main.tex", "\\documentclass{article}\n\\begin{document}\n\\input{Órdenes}\n\\end{document}\n")
        zf.writestr("X" * len(raw), "Hola")
    packed.write_bytes(packed.read_bytes().replace(b"X" * len(raw), raw))
    text, _, _ = _compile(make_ctx, packed)
    assert "Hola" in text
