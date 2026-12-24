"""Tipografías de la imagen de Gotenberg (D-388). La imagen entera la comprueba scripts/test_gotenberg.sh en images.yml."""
from __future__ import annotations

import importlib.util
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "infra" / "gotenberg"
# Las que trae la imagen oficial y se usan como sustitutas, y las que vienen de un paquete o salen de URW en letras.py.
PACKAGED = {"Carlito": "FROM", "Liberation Sans": "FROM", "Liberation Mono": "FROM", "DejaVu Sans Mono": "FROM",
            "Liberation Sans Narrow": "fonts-liberation-sans-narrow", "Inter": "fonts-inter", "Lato": "fonts-lato",
            "Open Sans Condensed": "fonts-open-sans", "Liberation Serif": "FROM", "Caladea": "FROM", "DejaVu Serif": "FROM",
            "DejaVu Serif Condensed": "FROM"}
WEIGHT = re.compile(r" (SemiBold|Black)$")
URW = {"URW Gothic": "URWGothic-", "URW Bookman": "URWBookman-", "P052": "P052-", "C059": "C059-", "Z003": "Z003-"}


def _letras():
    pytest.importorskip("fontTools")
    spec = importlib.util.spec_from_file_location("letras_gotenberg", FOLDER / "letras.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _pairs() -> dict[str, str]:
    found: dict[str, str] = {}
    for alias in ET.parse(FOLDER / "letras.conf").getroot().findall("alias"):
        asked, wanted = alias.findtext("family"), alias.findtext("prefer/family")
        assert alias.get("binding") == "same" and asked and wanted, asked
        assert asked not in found, f"{asked} está dos veces"
        found[asked] = wanted
    return found


def test_office_fonts_have_a_substitute():
    pairs = _pairs()
    for name in ("Aptos", "Aptos Display", "Calibri Light", "Segoe UI", "Verdana", "Tahoma", "Georgia", "Helvetica", "Century Gothic",
                 "Gill Sans MT", "Franklin Gothic Book", "Tw Cen MT", "Rockwell", "Corbel", "Candara", "Constantia", "Impact", "Monotype Corsiva"):
        assert name in pairs, name


def test_every_substitute_is_in_the_image():
    letras = _letras()
    dockerfile = (FOLDER / "Dockerfile").read_text(encoding="utf-8")
    google = {path.split("/")[1] for _, _, path in letras.wanted((FOLDER / "letras.sha256").read_text(encoding="utf-8"))}
    for asked, wanted in _pairs().items():
        assert wanted in letras.DERIVED or URW.get(wanted) in letras.URW or PACKAGED.get(wanted, "\0") in dockerfile \
            or re.sub(r"[^a-z0-9]", "", WEIGHT.sub("", wanted).lower()) in google, f"{asked}: falta {wanted}"
    used = set(_pairs().values())
    assert all(family in used or family == "Inconsolata" for family in letras.DERIVED)


def test_downloads_are_pinned_and_carry_their_licence():
    files = _letras().wanted((FOLDER / "letras.sha256").read_text(encoding="utf-8"))
    for commit, sha256, path in files:
        assert re.fullmatch(r"[0-9a-f]{40}", commit) and re.fullmatch(r"[0-9a-f]{64}", sha256), path
        assert re.fullmatch(r"ofl/[a-z0-9]+/(static/)?[\w\[\],.-]+", path), path
        # Las variables salen en el PDF de Chromium como trazos sueltos: solo se admite una de la que se saquen las fijas.
        assert "[" not in path or path == "ofl/inconsolata/Inconsolata[wdth,wght].ttf", path
    paths = {path for _, _, path in files}
    assert len(paths) == len(files) > 100
    assert all(f"ofl/{path.split('/')[1]}/OFL.txt" in paths for path in paths)


def _font(path: Path, *, cff: bool) -> None:
    """Una letra de prueba, un cuadrado con un lado curvo, en TrueType o en CFF."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.t2CharStringPen import T2CharStringPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    pen = T2CharStringPen(1000, None) if cff else TTGlyphPen(None)
    pen.moveTo((0, 0))
    pen.lineTo((0, 1400))
    pen.curveTo((300, 1500), (600, 1500), (900, 1400)) if cff else pen.lineTo((900, 1400))
    pen.lineTo((900, 0))
    pen.closePath()
    glyph = pen.getCharString() if cff else pen.glyph()
    font = FontBuilder(2048, isTTF=not cff)
    font.setupGlyphOrder([".notdef", "a"])
    font.setupCharacterMap({97: "a"})
    if cff:
        font.setupCFF("Prueba-Bold", {"FullName": "Prueba"}, {".notdef": glyph, "a": glyph}, {})
    else:
        font.setupGlyf({".notdef": glyph, "a": glyph})
    font.setupHorizontalMetrics({".notdef": (1000, 0), "a": (1000, 0)})
    font.setupHorizontalHeader(ascent=1984, descent=-494)
    font.setupNameTable({"copyright": "Copyright de prueba", "familyName": "Inter Display", "styleName": "Bold", "licenseDescription": "OFL"})
    font.setupOS2(sTypoAscender=1984, sTypoDescender=-494, usWinAscent=1984, usWinDescent=494)
    font.setupPost()
    font.save(path)


@pytest.mark.parametrize("cff", [False, True])
def test_a_substitute_keeps_the_widths_and_takes_the_line_height(tmp_path, cff):
    letras = _letras()
    from fontTools.pens.boundsPen import BoundsPen
    from fontTools.ttLib import TTFont

    _font(tmp_path / "inter", cff=cff)
    letras.derive(tmp_path / "inter", tmp_path, "Inter Documento", "Bold Italic", letras.DERIVED["Inter Documento"])
    out = TTFont(tmp_path / "InterDocumento-BoldItalic.ttf")
    assert "glyf" in out and "CFF " not in out and out.sfntVersion == "\0\1\0\0"
    assert out["hmtx"]["a"] == (1000, 0) and out["glyf"]["a"].numberOfContours == 1
    bounds = BoundsPen(None)
    out.getGlyphSet()["a"].draw(bounds)
    assert bounds.bounds == pytest.approx((0, 0, 900, 1475 if cff else 1400), abs=3)
    height = (out["hhea"].ascent - out["hhea"].descent + out["hhea"].lineGap) / 2048
    assert height == pytest.approx(1.283, abs=0.002)
    assert (out["OS/2"].usWinAscent + out["OS/2"].usWinDescent) / 2048 == pytest.approx(height, abs=0.002)
    assert out["name"].getDebugName(1) == "Inter Documento" and out["name"].getDebugName(2) == "Bold Italic"
    assert out["name"].getDebugName(0) == "Copyright de prueba" and out["name"].getDebugName(13) == "OFL"
    assert out["OS/2"].usWeightClass == 700 and out["OS/2"].fsSelection & 0b1100001 == 0b0100001 and out["head"].macStyle == 3


def test_a_changed_download_stops_the_build(tmp_path, monkeypatch):
    letras = _letras()

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return b"otra cosa"

    monkeypatch.setattr(letras.urllib.request, "urlopen", lambda *_, **__: Answer())
    with pytest.raises(SystemExit, match="la suma no coincide"):
        letras.download("https://ejemplo.com/a.ttf", "0" * 64, tmp_path / "a.ttf")
    assert not (tmp_path / "a.ttf").exists()


def test_both_composes_use_the_own_image():
    local = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert local.count("dockerfile: infra/gotenberg/Dockerfile") == 2
    assert "image: gotenberg/gotenberg" not in local
    production = (ROOT / "docker-compose.coolify.yml").read_text(encoding="utf-8")
    assert production.count("/conversor-gotenberg:") == 2 and "image: gotenberg/gotenberg" not in production
    workflow = (ROOT / ".github/workflows/images.yml").read_text(encoding="utf-8")
    assert workflow.index("scripts/test_gotenberg.sh conversor/gotenberg:dev") < workflow.index("scope=gotenberg\n          sbom: true")
