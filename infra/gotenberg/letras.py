"""Prepara las tipografías de la imagen de Gotenberg (solo al construirla; infra/gotenberg/Dockerfile).

    python3 letras.py <letras.sha256> <salida>

1. Descarga de google/fonts, en commits fijos, las que piden los documentos, y comprueba su suma. Son las versiones fijas (un
   archivo por grosor): Chromium incrusta las variables en el PDF como trazos sueltos («Type 3»), que se ven peor en pantalla.
2. Pasa a TrueType las que solo están en CFF (Inter y URW), por lo mismo.
3. Hace las sustitutas con «Documento» en el nombre: los trazos de una letra libre que ocupa a lo ancho lo mismo que la de
   Office, con el alto de línea de la de Office, para que las líneas y las páginas se corten por el mismo sitio.
"""
from __future__ import annotations

import hashlib
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont, newTable
from fontTools.varLib.instancer import instantiateVariableFont

DEBIAN = Path("/usr/share/fonts")
WEIGHTS = {"Regular": 400, "Bold": 700}


class Derived(NamedTuple):
    folder: str  # donde se guarda, con su licencia
    ascent: float  # de la letra a la que sustituye, en partes del tamaño de letra
    descent: float
    sources: dict[str, str]  # estilo → archivo, en /usr/share/fonts o en la salida
    width: float | None = None  # anchura del eje «wdth», si la de partida es variable


def _four(pattern: str, *names: str) -> dict[str, str]:
    return {style: pattern.format(name) for style, name in zip(("Regular", "Italic", "Bold", "Bold Italic"), names, strict=True)}


DISPLAY = _four("truetype/noto/NotoSansDisplay-{}.ttf", "Regular", "Italic", "Bold", "BoldItalic")
INCONSOLATA = dict.fromkeys(WEIGHTS, "inconsolata/Inconsolata[wdth,wght].ttf")
DERIVED = {
    # Aptos 1.09
    "Inter Documento": Derived("inter", 1.009, 0.274, _four("opentype/inter/InterDisplay-{}.otf", "Regular", "Italic", "Bold", "BoldItalic")),
    # Segoe UI y Trebuchet MS
    "Noto Sans Documento": Derived("noto", 1.079, 0.251, DISPLAY),
    "Noto Sans Documento Baja": Derived("noto", 0.939, 0.222, DISPLAY),
    # Verdana y Tahoma
    "DejaVu Sans Documento": Derived("dejavu", 1.005, 0.210, _four("truetype/dejavu/DejaVuSans{}.ttf", "", "-Oblique", "-Bold", "-BoldOblique")),
    "DejaVu Sans Documento Estrecha": Derived("dejavu", 1.0005, 0.2065, _four("truetype/dejavu/DejaVuSansCondensed{}.ttf", "", "-Oblique", "-Bold", "-BoldOblique")),
    # Georgia
    "Gelasio Documento": Derived("gelasio", 0.917, 0.219, _four("gelasio/Gelasio-{}.ttf", "Regular", "Italic", "Bold", "BoldItalic")),
    # Consolas: al 112,5 % de anchura cada letra ocupa 0,55, como en Consolas
    "Inconsolata Documento": Derived("inconsolata", 0.920, 0.251, INCONSOLATA, 112.5),
    # Impact y Arial Rounded MT Bold (esta, con el alto de Arial): letras de rótulo, de un solo grosor
    "Oswald Documento": Derived("oswald", 1.009, 0.211, {"Regular": "oswald/Oswald-SemiBold.ttf", "Bold": "oswald/Oswald-Bold.ttf"}),
    "Nunito Documento": Derived("nunito", 0.905, 0.245, {"Regular": "nunito/Nunito-ExtraBold.ttf", "Italic": "nunito/Nunito-ExtraBoldItalic.ttf"}),
    # La de siempre, para quien la pide por su nombre
    "Inconsolata": Derived("inconsolata", 0.859, 0.190, INCONSOLATA, 100),
}
INTER = ("Light", "LightItalic", "Regular", "Italic", "Medium", "MediumItalic", "SemiBold", "SemiBoldItalic", "Bold", "BoldItalic")
URW = ("URWGothic-", "URWBookman-", "P052-", "C059-", "Z003-")


def wanted(sums: str) -> list[tuple[str, str, str]]:
    """(commit, suma, ruta) de cada archivo: la línea «# commit …» vale para las que la siguen."""
    commit, found = "", []
    for line in sums.splitlines():
        if line.startswith("# commit "):
            commit = line.split()[2]
        elif line.strip():
            sha256, path = line.split(maxsplit=1)
            found.append((commit, sha256, path))
    return found


def download(url: str, sha256: str, dst: Path) -> None:
    for wait in (5, 10, 20, 40, 60, 60, None):  # un 503 del servidor de las letras puede durar minutos (D-436)
        try:
            with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 - https fijo
                data = response.read()
            break
        except OSError:
            if wait is None:
                raise
            time.sleep(wait)
    if (found := hashlib.sha256(data).hexdigest()) != sha256:
        raise SystemExit(f"{url}: la suma no coincide ({found})")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)


def to_truetype(font: TTFont) -> None:
    """Las curvas cúbicas de CFF, en cuadráticas, con un error de una milésima del tamaño de letra como mucho."""
    order, glyphs, drawn = font.getGlyphOrder(), font.getGlyphSet(), {}
    error = font["head"].unitsPerEm / 1000
    for name in order:
        pen = TTGlyphPen(None)
        glyphs[name].draw(Cu2QuPen(pen, error, reverse_direction=True))
        drawn[name] = pen.glyph()
    font["loca"], font["glyf"] = newTable("loca"), newTable("glyf")
    font["glyf"].glyphOrder, font["glyf"].glyphs = order, drawn
    maxp = font["maxp"]
    maxp.tableVersion = 0x00010000
    for field in ("maxTwilightPoints", "maxStorage", "maxFunctionDefs", "maxInstructionDefs", "maxStackElements",
                  "maxSizeOfInstructions", "maxPoints", "maxContours", "maxCompositePoints", "maxCompositeContours",
                  "maxComponentElements", "maxComponentDepth"):
        setattr(maxp, field, 0)
    maxp.maxZones = 1
    font["post"].formatType, font["post"].extraNames, font["post"].mapping = 2.0, [], {}
    for table in ("CFF ", "VORG"):
        if table in font:
            del font[table]
    font.sfntVersion = "\000\001\000\000"


def convert(src: Path, dst: Path) -> None:
    font = TTFont(src)
    to_truetype(font)
    font.save(dst)


def derive(src: Path, dst: Path, family: str, style: str, rule: Derived) -> None:
    font = TTFont(src)
    if rule.width is not None:
        font = instantiateVariableFont(font, {"wdth": rule.width, "wght": WEIGHTS[style]})
    if "CFF " in font:
        to_truetype(font)
    units = font["head"].unitsPerEm
    up, down = round(rule.ascent * units), round(rule.descent * units)
    hhea, os2 = font["hhea"], font["OS/2"]
    hhea.ascent, hhea.descent, hhea.lineGap = up, -down, 0
    os2.sTypoAscender, os2.sTypoDescender, os2.sTypoLineGap, os2.usWinAscent, os2.usWinDescent = up, -down, 0, up, down
    bold, italic = "Bold" in style, "Italic" in style
    os2.usWeightClass, os2.usWidthClass = 700 if bold else 400, 5
    os2.fsSelection = os2.fsSelection & ~0b1100001 | italic | bold << 5 | (not bold and not italic) << 6
    font["head"].macStyle = bold | italic << 1
    file = f"{family.replace(' ', '')}-{style.replace(' ', '')}"
    names = {1: family, 2: style, 3: f"{family} {style}", 4: f"{family} {style}", 6: file}
    table = font["name"]
    table.names = [n for n in table.names if n.nameID in (0, 13, 14)]  # derechos y licencia
    for number, text in names.items():
        table.setName(text, number, 3, 1, 0x409)
    font.save(dst / f"{file}.ttf")


def _source(name: str, out: Path) -> Path:
    return DEBIAN / name if name.startswith(("truetype/", "opentype/")) else out / name


def main(sums: Path, out: Path) -> None:
    for folder in {"inter", "urw", *(rule.folder for rule in DERIVED.values())}:
        (out / folder).mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(8) as pool:
        jobs = [pool.submit(download, f"https://raw.githubusercontent.com/google/fonts/{commit}/{urllib.parse.quote(path)}", sha256,
                            out / path.split("/")[1] / Path(path).name) for commit, sha256, path in wanted(sums.read_text(encoding="utf-8"))]
        for job in jobs:
            job.result()
    with ProcessPoolExecutor(4) as pool:
        jobs = [pool.submit(derive, _source(name, out), out / rule.folder, family, style, rule)
                for family, rule in DERIVED.items() for style, name in rule.sources.items()]
        jobs += [pool.submit(convert, DEBIAN / f"opentype/inter/Inter-{name}.otf", out / "inter" / f"Inter-{name}.ttf") for name in INTER]
        jobs += [pool.submit(convert, src, out / "urw" / f"{src.stem}.ttf") for src in sorted((DEBIAN / "opentype/urw-base35").glob("*.otf"))
                 if src.name.startswith(URW)]
        for job in jobs:
            job.result()
    for variable in out.glob("*/*[[]*.ttf"):  # solo hacían falta para sacar las fijas
        variable.unlink()


if __name__ == "__main__":
    main(*(Path(arg) for arg in sys.argv[1:3]))
