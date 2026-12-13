"""WOFF2 de pantalla de las Noto del editor (editar-pdf, escribir-pdf, crear-collage y crear-tarjeta) y sus @font-face.

Las TTF completas de `apps/web/public/fonts` (240-310 KiB cada una con brotli, 580-760 KiB sin comprimir) siguen
siendo las que se incrustan al exportar (pdf-lib/fontkit, `client-tool.worker.ts`). Para pintar en pantalla basta un
subconjunto latino en WOFF2 (27-38 KiB). Este script los genera y escribe `apps/web/src/app/fuentes-editor.css`: para
cada familia, peso y estilo, la TTF con `unicode-range` = lo que lleva y el WOFF2 no (griego, cirílico, latín extendido
B, flechas en la mono…) y el WOFF2 con UNICODE_RANGE. Los rangos no se pisan: `document.fonts.load(fuente, texto)`, con
el que el lienzo del collage pide sus letras, descarga toda regla cuyo rango toque el texto, sin mirar si otra anterior
ya lo cubre (Chromium y Firefox; lo comprobamos con Playwright). Y como el rango de la TTF es solo lo que lleva, un
emoji o un carácter chino no la descargan en balde.

Rango del WOFF2 (UNICODE_RANGE): la web está en español e inglés y en estas herramientas se escriben textos cortos en
lenguas de Europa occidental y central.
- Latín básico, latín-1 y latín extendido A (U+0000-017F): español, catalán, gallego, euskera, portugués, francés,
  alemán, italiano, neerlandés, nórdicas, polaco, checo, eslovaco, húngaro, croata, turco…; ƒ (U+0192) por cp1252.
  « » · ° ª º £ ¥ ¿ ¡ × ÷ ya están en latín-1.
- Ș ș Ț ț del rumano (U+0218-021B), apóstrofos modificadores (U+02BB-02BC) y los acentos sueltos de cp1252 y Mac
  Roman (U+02C6-02C7, U+02C9, U+02D8-02DD).
- Las marcas combinantes más comunes (grave, agudo, circunflejo, tilde, macrón, breve, punto, diéresis, anillo, doble
  agudo, caron, cedilla y ogonek; ≈2 KiB): el texto en NFD pegado del Finder o de un PDF trae «a» + U+0301 en vez de
  «á», y la marca tiene que estar en la misma fuente que la letra para colocarse encima (GPOS `mark`).
- Puntuación general (U+2000-206F: espacios, rayas, comillas “ ” ‘ ’ ‹ ›, viñeta, puntos suspensivos, ‰, † ‡, ′ ″),
  monedas (U+20A0-20C0: €, ₹, ₽, ₺, ₩, ₿…), ℓ № ℗ ™ Ω ℮, fracciones (U+2150-215F), el signo menos, el círculo
  punteado (U+25CC, el que pone el motor de texto ante una marca suelta), las ligaduras ﬀ ﬁ ﬂ ﬃ ﬄ (sus glifos ya
  entran por `liga`), el BOM y �.

Se conservan el hinting (ttfautohint; unos 11 KiB por archivo, lo aprovecha Windows), las características por defecto
de pyftsubset (kern, liga, mark, mkmk, ccmp, locl, frac, numr, dnom) y todos los nombres, con el aviso de copyright y la
licencia (IDs 0 y 13-14). Las anchuras de los glifos y las métricas verticales (hhea y OS/2, de las que salen el alto
de línea y la línea base) no cambian: el script lo comprueba, y el texto mide lo mismo con el WOFF2 que con la TTF.

Licencia: SIL OFL 1.1 (`apps/web/public/fonts/OFL.txt`), sin «Reserved Font Name», así que el subconjunto puede
conservar el nombre de la familia; el OFL.txt está en la misma carpeta.

Uso (con el venv del proyecto, que trae fontTools y brotli):
    .venv/bin/python scripts/subset_fonts.py             # regenera los WOFF2 y fuentes-editor.css
    .venv/bin/python scripts/subset_fonts.py --comprobar # falla si no salen iguales de las TTF actuales

Si cambia el rango o las TTF, sube VERSION: las fuentes se sirven con caché inmutable de un año (next.config.ts y el
service worker), así que un archivo nuevo necesita un nombre nuevo (y borra los WOFF2 de la versión anterior).
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[1]
FONTS = ROOT / "apps" / "web" / "public" / "fonts"
CSS = ROOT / "apps" / "web" / "src" / "app" / "fuentes-editor.css"
VERSION = 1

UNICODE_RANGE = (
    "U+0000-017F, U+0192, U+0218-021B, U+02BB-02BC, U+02C6-02C7, U+02C9, U+02D8-02DD, "
    "U+0300-0304, U+0306-0308, U+030A-030C, U+0327-0328, U+2000-206F, U+20A0-20C0, U+2113, U+2116-2117, U+2122, "
    "U+2126, U+212E, U+2150-215F, U+2212, U+25CC, U+FB00-FB04, U+FEFF, U+FFFD"
)

# (familia CSS, archivo sin extensión, peso, estilo); el orden es el de fuentes-editor.css.
FACES = [
    ("NotoSansEditor", "NotoSans-Regular", 400, "normal"),
    ("NotoSansEditor", "NotoSans-Bold", 700, "normal"),
    ("NotoSansEditor", "NotoSans-Italic", 400, "italic"),
    ("NotoSansEditor", "NotoSans-BoldItalic", 700, "italic"),
    ("NotoSerifEditor", "NotoSerif-Regular", 400, "normal"),
    ("NotoSerifEditor", "NotoSerif-Bold", 700, "normal"),
    ("NotoSerifEditor", "NotoSerif-Italic", 400, "italic"),
    ("NotoSerifEditor", "NotoSerif-BoldItalic", 700, "italic"),
    ("NotoMonoEditor", "NotoSansMono-Regular", 400, "normal"),
    ("NotoMonoEditor", "NotoSansMono-Bold", 700, "normal"),
]

# Huecos de hasta 16 códigos sin glifo dentro del rango de la TTF: la regla queda corta y lo que cae en ellos es tan raro
# que da igual que descargue la TTF para acabar en la letra del sistema.
TTF_RANGE_GAP = 16

CSS_HEADER = """/*
 * Generado por scripts/subset_fonts.py: no lo edites a mano (el rango y el porqué están allí).
 *
 * Fuentes del editor (editar-pdf, escribir-pdf, crear-collage y crear-tarjeta): las mismas Noto que se incrustan en el
 * archivo (A.0). En pantalla, un WOFF2 latino de unos 30 KiB; la TTF completa, la que lee la exportación, queda de
 * respaldo solo para lo que el WOFF2 no tiene (los dos `unicode-range` no se pisan), así que no se descarga mientras
 * el texto no lleve, por ejemplo, griego o cirílico.
 */
"""


def woff2_name(stem: str) -> str:
    return f"{stem}.latin-v{VERSION}.woff2"


def unicodes() -> list[int]:
    out: list[int] = []
    for part in UNICODE_RANGE.split(","):
        start, _, end = part.strip().removeprefix("U+").partition("-")
        out.extend(range(int(start, 16), int(end or start, 16) + 1))
    return out


def ttf_range(font: TTFont) -> str:
    """Lo que cubre la TTF y no el WOFF2, en tramos que saltan los huecos pequeños (sin pisar el rango del WOFF2)."""
    woff2 = set(unicodes())
    spans: list[list[int]] = []
    for cp in sorted(set(font.getBestCmap()) - woff2):
        last = spans[-1][1] if spans else None
        if last is not None and cp - last <= TTF_RANGE_GAP and not woff2.intersection(range(last + 1, cp)):
            spans[-1][1] = cp
        else:
            spans.append([cp, cp])
    return ", ".join(f"U+{a:04X}" if a == b else f"U+{a:04X}-{b:04X}" for a, b in spans)


def metrics(font: TTFont) -> tuple[object, ...]:
    hhea, os2 = font["hhea"], font["OS/2"]
    vertical = (
        font["head"].unitsPerEm,
        hhea.ascent,
        hhea.descent,
        hhea.lineGap,
        os2.sTypoAscender,
        os2.sTypoDescender,
        os2.sTypoLineGap,
        os2.usWinAscent,
        os2.usWinDescent,
        os2.fsSelection & 0x80,  # USE_TYPO_METRICS
    )
    return vertical, font.getBestCmap(), font["hmtx"].metrics


def build(stem: str, out: Path) -> TTFont:
    """Escribe el WOFF2 y devuelve la TTF completa (para el `unicode-range` de su regla)."""
    options = subset.Options()
    options.flavor = "woff2"
    options.name_IDs = ["*"]  # copyright (0) y licencia (13-14): el OFL pide que vayan con la fuente
    options.name_languages = ["*"]
    options.hinting = True
    options.notdef_outline = True
    full = TTFont(FONTS / f"{stem}.ttf")
    font = subset.load_font(str(FONTS / f"{stem}.ttf"), options)
    subsetter = subset.Subsetter(options)
    subsetter.populate(unicodes=unicodes())
    subsetter.subset(font)
    (vertical, cmap, hmtx), (full_vertical, full_cmap, full_hmtx) = metrics(font), metrics(full)
    if vertical != full_vertical:
        raise SystemExit(f"{stem}: el subconjunto cambia las métricas verticales")
    if any(hmtx[cmap[cp]][0] != full_hmtx[full_cmap[cp]][0] for cp in cmap):
        raise SystemExit(f"{stem}: el subconjunto cambia alguna anchura")
    subset.save_font(font, str(out), options)
    return full


def face(family: str, src: str, weight: int, style: str, unicode_range: str) -> str:
    return (
        "@font-face {\n"
        f'  font-family: "{family}";\n'
        f"  src: {src};\n"
        f"  font-weight: {weight};\n"
        f"  font-style: {style};\n"
        "  font-display: swap;\n"
        f"  unicode-range: {unicode_range};\n"
        "}\n"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--comprobar", action="store_true", help="no escribe: falla si algo está desfasado")
    args = parser.parse_args()
    stale: list[str] = []
    rules: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        for family, stem, weight, style in FACES:
            target = FONTS / woff2_name(stem)
            out = Path(tmp) / target.name if args.comprobar else target
            full = build(stem, out)
            if args.comprobar and (not target.exists() or target.read_bytes() != out.read_bytes()):
                stale.append(target.name)
            rules.append(face(family, f'url("/fonts/{stem}.ttf") format("truetype")', weight, style, ttf_range(full)))
            rules.append(face(family, f'url("/fonts/{target.name}") format("woff2")', weight, style, UNICODE_RANGE))
            ttf = (FONTS / f"{stem}.ttf").stat().st_size
            print(f"{target.name}: {out.stat().st_size / 1024:.1f} KiB (TTF {ttf / 1024:.0f} KiB)")
    css = CSS_HEADER + "".join(f"\n{rule}" for rule in rules)
    if args.comprobar:
        if not CSS.exists() or CSS.read_text(encoding="utf-8") != css:
            stale.append(CSS.name)
    else:
        CSS.write_text(css, encoding="utf-8")
    if stale:
        print("Desfasados (vuelve a ejecutar sin --comprobar):", ", ".join(stale), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
