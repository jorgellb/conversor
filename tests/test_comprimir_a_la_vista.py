"""Comprimir PDF mira a qué tamaño se ve cada imagen, protege los gráficos, pasa el blanco y negro a JBIG2 y une lo repetido (D-421)."""
from __future__ import annotations

import io
import shutil
import time
import zlib
from pathlib import Path

import numpy as np
import pikepdf
import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageDraw
from pikepdf import Array, Dictionary, Name, Stream

from contexto import make_ctx, run  # noqa: F401  (fixture)
from tools.base import SAFE_PATH
from tools.pdf import bitonal, vistas

KEYS = {"Type": Name.XObject, "Subtype": Name.Image}


def grain(width: int, height: int) -> Image.Image:
    y, x = np.mgrid[0:height, 0:width]
    waves = np.dstack([120 + 100 * np.sin(x / 90), 120 + 100 * np.cos(y / 70), 120 + 100 * np.sin((x + y) / 110)])
    return Image.fromarray((waves + np.random.default_rng(3).normal(0, 6, (height, width, 1))).clip(0, 255).astype(np.uint8))


def screenshot(width: int = 1500, height: int = 1000) -> Image.Image:
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    words = np.random.default_rng(4)
    for n, top in enumerate(range(20, height - 30, 36)):
        line = " ".join("".join(chr(c) for c in words.integers(97, 123, words.integers(2, 11))) for _ in range(words.integers(4, 15)))
        draw.text((30, top), f"{n:03} {line}", fill=(200, 0, 0) if n % 3 else (0, 0, 180), font_size=22)
    return img


def picture(pdf: pikepdf.Pdf, img: Image.Image, how: str = "jpg", **extra) -> pikepdf.Object:
    space = {"L": Name.DeviceGray, "RGB": Name.DeviceRGB, "CMYK": Name.DeviceCMYK}[img.mode]
    if how == "flate":
        data, filt = zlib.compress(img.tobytes()), Name.FlateDecode
    else:
        buf = io.BytesIO()
        img.save(buf, "JPEG" if how == "jpg" else "JPEG2000", **({"quality": 95} if how == "jpg" else {"quality_mode": "rates", "quality_layers": [4]}))
        data, filt = buf.getvalue(), Name.DCTDecode if how == "jpg" else Name.JPXDecode
    keys = {**KEYS, "BitsPerComponent": 8, "ColorSpace": space, "Width": img.width, "Height": img.height, "Filter": filt, **extra}
    return pdf.make_indirect(Stream(pdf, data, **keys))


def page(pdf: pikepdf.Pdf, content: bytes, **resources) -> pikepdf.Page:
    pdf.add_blank_page(page_size=(595, 842))
    new = pdf.pages[-1]
    new.obj.Resources = Dictionary(**{k: Dictionary(**v) for k, v in resources.items()})
    new.obj.Contents = pdf.make_stream(content)
    return new


def compress(make_ctx, src: Path, **options) -> Path:  # noqa: F811
    return Path(run("comprimir-pdf", make_ctx("comprimir-pdf", [src], options))[0]["path"])


def drawn(path: Path, scale: float = 1, number: int = 0) -> np.ndarray:
    return np.asarray(pdfium.PdfDocument(str(path))[number].render(scale=scale).to_pil().convert("RGB")).astype(int)


def widths(path: Path) -> list[int]:
    with pikepdf.open(path) as pdf:
        return sorted(int(image.Width) for image in vistas.images(pdf))


def test_each_image_keeps_the_resolution_it_is_seen_at(make_ctx, tmp_path):
    """Una foto en una columna de 5 cm se quedaba con los píxeles de una a toda página."""
    src = tmp_path / "a.pdf"
    with pikepdf.new() as pdf:
        photo, twice = picture(pdf, grain(1600, 1200)), picture(pdf, grain(1601, 1200))
        # La segunda se ve dos veces, y una de ellas girada: manda el uso más grande.
        page(pdf, b"q 144 0 0 108 40 600 cm /A Do Q q 72 0 0 54 40 400 cm /B Do Q q 0 288 -216 0 400 100 cm /B Do Q", XObject={"A": photo, "B": twice})
        pdf.save(src)
    out = compress(make_ctx, src)
    assert widths(out) == [288, 576]
    assert np.abs(drawn(src) - drawn(out)).mean() < 1.5
    assert widths(compress(make_ctx, src, nivel="fuerte")) == [192, 384]


def test_size_is_followed_through_forms_patterns_and_stamps(make_ctx, tmp_path):
    src = tmp_path / "a.pdf"
    with pikepdf.new() as pdf:
        images = [picture(pdf, grain(1500, 1500 + n)) for n in range(4)]

        def form(content: bytes, image, **keys):
            stream = pdf.make_stream(content)
            stream.Resources = Dictionary(XObject=Dictionary(I=image))
            for key, value in keys.items():
                stream[f"/{key}"] = value
            return stream

        box = Array([0, 0, 100, 100])
        inner = form(b"q 100 0 0 100 0 0 cm /I Do Q", images[0], Type=Name.XObject, Subtype=Name.Form, BBox=box, Matrix=Array([.5, 0, 0, .5, 0, 0]))
        outer = form(b"q 2 0 0 2 0 0 cm /I Do Q", inner, Type=Name.XObject, Subtype=Name.Form, BBox=box)
        tile = form(b"q 72 0 0 72 0 0 cm /I Do Q", images[1], Type=Name.Pattern, PatternType=1, PaintType=1, TilingType=1, XStep=72, YStep=72,
                    BBox=Array([0, 0, 72, 72]), Matrix=Array([2, 0, 0, 2, 0, 0]))
        stamp = form(b"q 100 0 0 100 0 0 cm /I Do Q", images[2], Type=Name.XObject, Subtype=Name.Form, BBox=box)
        first = page(pdf, b"q 1.44 0 0 1.44 40 600 cm /F Do Q /Pattern cs /P scn 0 0 300 300 re f", XObject={"F": outer}, Pattern={"P": tile})
        first.obj.Annots = Array([pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Stamp, Rect=Array([300, 600, 516, 816]), F=4, AP=Dictionary(N=stamp)))])
        # Una hoja con otra unidad: cada punto vale por dos.
        page(pdf, b"q 72 0 0 72 40 40 cm /I Do Q", XObject={"I": images[3]}).obj.UserUnit = 2
        pdf.save(src)
    out = compress(make_ctx, src)
    # 144 puntos son 2 pulgadas y 216, 3: a 144 ppp, 288 y 432 píxeles.
    assert widths(out) == [288, 288, 288, 432]
    assert np.abs(drawn(src) - drawn(out)).mean() < 2


def test_pages_that_cannot_be_followed_keep_the_page_limit(make_ctx, tmp_path, monkeypatch):
    src = tmp_path / "a.pdf"
    with pikepdf.new() as pdf:
        page(pdf, b"q 72 0 0 24 40 40 cm /I Do Q", XObject={"I": picture(pdf, grain(3000, 1000))})
        pdf.save(src)
    assert widths(compress(make_ctx, src)) == [144]

    def broken(*_):
        raise pikepdf.PdfError("contenido dañado")

    monkeypatch.setattr(vistas._Walker, "_steps", broken)
    assert widths(compress(make_ctx, src)) == [1684]  # los 842 puntos de alto de la hoja a 144 ppp


def test_a_form_that_draws_itself_millions_of_times_does_not_hang(tmp_path):
    with pikepdf.new() as pdf:
        inside = picture(pdf, grain(50, 50))
        for _ in range(11):
            stream = pdf.make_stream(b"/I Do " * 10)
            stream.Type, stream.Subtype, stream.BBox = Name.XObject, Name.Form, Array([0, 0, 1, 1])
            stream.Resources = Dictionary(XObject=Dictionary(I=inside))
            inside = stream
        page(pdf, b"/I Do", XObject={"I": inside})
        start = time.monotonic()
        assert list(vistas.shown_inches(pdf).values()) == [vistas.ANYWHERE]
        assert time.monotonic() - start < 20


def test_screenshots_keep_their_letters(make_ctx, tmp_path):
    """El texto de una captura salía con manchas de JPEG; ahora sigue sin pérdida si apenas ocupa más, y con más puntos que una foto."""
    src = tmp_path / "a.pdf"
    shot = screenshot()
    with pikepdf.new() as pdf:
        page(pdf, b"q 500 0 0 333.33 40 400 cm /I Do Q", XObject={"I": picture(pdf, shot, "flate")})
        page(pdf, b"q 250 0 0 166.67 40 400 cm /I Do Q", XObject={"I": picture(pdf, screenshot(1501))})
        pdf.save(src)
    out = compress(make_ctx, src)
    with pikepdf.open(out) as pdf:
        whole, half = (p.obj.Resources.XObject.I for p in pdf.pages)
        # A 216 ppp la primera cabe entera: ni un punto cambia.
        assert int(whole.Width) == 1500 and whole.Filter == Name.FlateDecode
        assert np.array_equal(np.asarray(pikepdf.PdfImage(whole).as_pil_image().convert("RGB")), np.asarray(shot))
        assert int(half.Width) in (750, 751)
    # La resolución que se escribe a mano se respeta también en los gráficos.
    assert widths(compress(make_ctx, src, nivel="personalizado", dpi=100)) == [round(250 / 72 * 100), round(500 / 72 * 100)]


def test_masks_listed_as_images_stay_lossless(make_ctx, tmp_path):
    """Ghostscript apunta la transparencia también como imagen suelta, y se guardaba como un JPEG."""
    src = tmp_path / "a.pdf"
    with pikepdf.new() as pdf:
        soft = picture(pdf, grain(900, 900).convert("L"), "flate")
        photo = picture(pdf, grain(900, 900), SMask=soft)
        page(pdf, b"q 500 0 0 500 40 200 cm /I Do Q", XObject={"I": photo, "M": soft})
        pdf.save(src)
    with pikepdf.open(compress(make_ctx, src)) as pdf:
        assert pdf.pages[0].obj.Resources.XObject.I.SMask.Filter == Name.FlateDecode


@pytest.mark.parametrize("engine", ["jbig2", "G4"])
@pytest.mark.parametrize("level", ["equilibrado", "sin_perdida"])
@pytest.mark.parametrize("kind", ["Flate", "fax", "fax al revés", "máscara", "máscara al revés", "paleta"])
def test_black_and_white_scans_shrink_without_losing_a_dot(make_ctx, tmp_path, monkeypatch, kind, level, engine):
    if engine == "jbig2" and not shutil.which("jbig2", path=SAFE_PATH):
        pytest.skip("sin jbig2")
    if engine == "G4":
        monkeypatch.setattr(bitonal.shutil, "which", lambda *a, **k: None)
    dots = screenshot(1600, 2000).convert("1", dither=Image.Dither.NONE)
    dots = Image.fromarray(np.asarray(dots) & ~(np.random.default_rng(5).random((2000, 1600)) < .00005))  # unas motas del escáner
    src = tmp_path / "a.pdf"
    with pikepdf.new() as pdf:
        keys = {**KEYS, "BitsPerComponent": 1, "ColorSpace": Name.DeviceGray, "Width": 1600, "Height": 2000, "Filter": Name.FlateDecode}
        data = zlib.compress(dots.tobytes(), 1)
        if kind.startswith("fax"):  # el G4 de un escáner por tiras: la misma codificación, sin comprimir del todo (K = 0)
            buf = io.BytesIO()
            dots.save(buf, "TIFF", compression="group3", tiffinfo={278: 2000})
            with Image.open(io.BytesIO(buf.getvalue())) as tiff:
                data = buf.getvalue()[tiff.tag_v2[273][0]:tiff.tag_v2[273][0] + tiff.tag_v2[279][0]]
            keys |= {"Filter": Name.CCITTFaxDecode, "DecodeParms": Dictionary(K=0, Columns=1600, Rows=2000, BlackIs1=kind.endswith("revés"))}
        elif kind.startswith("máscara"):
            del keys["ColorSpace"]
            keys |= {"ImageMask": True, "Decode": Array([1, 0] if kind.endswith("revés") else [0, 1])}
        elif kind == "paleta":
            keys["ColorSpace"] = Array([Name.Indexed, Name.DeviceRGB, 1, pikepdf.String(b"\xc0\x10\x10\xff\xff\xf0")])
        page(pdf, b"0.1 0.3 0.8 rg q 500 0 0 625 40 100 cm /I Do Q", XObject={"I": pdf.make_indirect(Stream(pdf, data, **keys))})
        pdf.save(src)
    out = compress(make_ctx, src, nivel=level)
    with pikepdf.open(out) as pdf:
        image = pdf.pages[0].obj.Resources.XObject.I
        assert image.Filter == (Name.JBIG2Decode if engine == "jbig2" else Name.CCITTFaxDecode)
    assert out.stat().st_size < src.stat().st_size * (.7 if engine == "jbig2" else .9)
    assert np.array_equal(drawn(src, 3), drawn(out, 3)) and drawn(out, 3).min() < 100


@pytest.mark.parametrize("kind", ["JPEG 2000", "JPEG 2000 en CMYK", "una tinta", "/Decode de más"])
def test_photos_that_used_to_be_left_alone(make_ctx, tmp_path, kind):
    src = tmp_path / "a.pdf"
    photo = grain(1800, 1200)
    with pikepdf.new() as pdf:
        if kind == "JPEG 2000":
            image = picture(pdf, photo, "jpx")
        elif kind == "JPEG 2000 en CMYK":
            buf = io.BytesIO()
            photo.convert("CMYK").save(buf, "JPEG2000", quality_mode="rates", quality_layers=[4])
            image = pdf.make_indirect(Stream(pdf, buf.getvalue(), **KEYS, BitsPerComponent=8, ColorSpace=Name.DeviceCMYK, Width=1800, Height=1200, Filter=Name.JPXDecode))
        elif kind == "una tinta":
            blue = pdf.make_stream(b"{dup 0.9 mul exch 0.5 mul 0 0}", FunctionType=4, Domain=Array([0, 1]), Range=Array([0, 1] * 4))
            image = picture(pdf, photo.convert("L"), ColorSpace=Array([Name.Separation, Name("/Azul"), Name.DeviceCMYK, blue]))
        else:
            image = picture(pdf, photo, Decode=Array([0, 1] * 3))
        page(pdf, b"q 432 0 0 288 40 400 cm /I Do Q", XObject={"I": image})
        pdf.save(src)
    out = compress(make_ctx, src)
    assert widths(out) == [864] and out.stat().st_size < src.stat().st_size / 3
    assert np.abs(drawn(src) - drawn(out)).mean() < 2


def test_repeated_objects_are_stored_once(make_ctx, tmp_path):
    """Dos copias de una foto, cada una con su copia del perfil de color; los dibujos de las casillas siguen siendo dos."""
    src = tmp_path / "a.pdf"
    with pikepdf.new() as pdf:
        profile = np.random.default_rng(1).bytes(3000)
        for _ in range(2):
            icc = pdf.make_stream(profile, N=3, Alternate=Name.DeviceRGB)
            image = picture(pdf, grain(200, 200), ColorSpace=Array([Name.ICCBased, icc]))
            box = pdf.make_stream(b"0 0 9 9 re f", Type=Name.XObject, Subtype=Name.Form, BBox=Array([0, 0, 9, 9]))
            page(pdf, b"q 200 0 0 200 40 400 cm /I Do Q /F Do", XObject={"I": image, "F": box})
        pdf.save(src)
    out = compress(make_ctx, src, nivel="sin_perdida")
    with pikepdf.open(out) as pdf:
        first, second = (p.obj.Resources.XObject for p in pdf.pages)
        assert first.I.objgen == second.I.objgen and first.F.objgen != second.F.objgen
    with pikepdf.open(compress(make_ctx, src, nivel="sin_perdida", deduplicar=False)) as pdf:
        assert pdf.pages[0].obj.Resources.XObject.I.objgen != pdf.pages[1].obj.Resources.XObject.I.objgen


def test_private_data_of_drawing_programs_goes_away(make_ctx, tmp_path):
    src = tmp_path / "a.pdf"
    with pikepdf.new() as pdf:
        sheet = page(pdf, b"0 0 100 100 re f")
        private = pdf.make_stream(np.random.default_rng(2).bytes(50_000))
        sheet.obj.PieceInfo = Dictionary(Illustrator=Dictionary(LastModified=pikepdf.String("D:2026"), Private=private),
                                         ADBE_CompoundType=Dictionary(Private=Name.Watermark))
        pdf.save(src)
    out = compress(make_ctx, src)
    with pikepdf.open(out) as pdf:
        assert list(pdf.pages[0].obj.PieceInfo.keys()) == ["/ADBE_CompoundType"]
    assert out.stat().st_size < 5000
    # «Sin pérdida» lo deja: Illustrator lo necesita para volver a abrir el dibujo.
    with pikepdf.open(compress(make_ctx, src, nivel="sin_perdida")) as pdf:
        assert "/Illustrator" in pdf.pages[0].obj.PieceInfo
