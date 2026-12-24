"""Comprimir PDF con imágenes transparentes, en CMYK, con perfil de color, de paleta y JPEG 2000 (D-372)."""
from __future__ import annotations

import io
import zlib
from pathlib import Path

import numpy as np
import pikepdf
import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageChops, ImageCms
from pikepdf import Array, Dictionary, Name, Stream, String

from contexto import make_ctx, run  # noqa: F401  (fixture)

N = 1800  # más de lo que cabe en una hoja a 144 ppp
KEYS = {"Type": Name.XObject, "Subtype": Name.Image, "BitsPerComponent": 8}


@pytest.fixture(scope="module")
def photo() -> Image.Image:
    y, x = np.mgrid[0:N, 0:N]
    waves = np.dstack([120 + 100 * np.sin(x / 190), 120 + 100 * np.cos(y / 230), 120 + 100 * np.sin((x + y) / 310)])
    noise = np.random.default_rng(1).normal(0, 6, (N, N, 1))
    return Image.fromarray((waves + noise).clip(0, 255).astype(np.uint8))


def jpeg(img: Image.Image, **save) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=95, **save)
    return buf.getvalue()


def circle(soft: bool = False) -> bytes:
    """Transparencia: un círculo nítido o, con `soft`, una sombra con grano, que pesa de verdad."""
    y, x = np.mgrid[0:N, 0:N]
    far = np.hypot(x - N / 2, y - N / 2)
    if soft:
        shade = 255 * (1 - far / (N * .7)) + np.random.default_rng(2).normal(0, 4, (N, N))
        return zlib.compress(shade.clip(0, 255).astype(np.uint8).tobytes())
    return zlib.compress(((far < N * .45) * 255).astype(np.uint8).tobytes())


def sheet(dst: Path, data: bytes, space, filt=Name.DCTDecode, side: int = N, mask: dict | None = None, soft: bool = False, icc: bytes | None = None, **extra) -> Path:
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(595, 842))
    if icc:
        space = Array([Name.ICCBased, pdf.make_stream(icc, N=3)])
    img = Stream(pdf, data, **KEYS, Width=side, Height=side, ColorSpace=space, Filter=filt, **extra)
    if mask is not None:
        img.SMask = pdf.make_indirect(Stream(pdf, circle(soft), **KEYS, Width=N, Height=N, ColorSpace=Name.DeviceGray, Filter=Name.FlateDecode, **mask))
    pdf.pages[0].obj.Resources = Dictionary(XObject=Dictionary(Im0=pdf.make_indirect(img)))
    pdf.pages[0].obj.Contents = pdf.make_stream(b"0.2 0.4 0.9 rg 0 0 595 842 re f q 500 0 0 500 40 150 cm /Im0 Do Q")
    pdf.save(dst)
    return dst


def drawn(path) -> np.ndarray:
    return np.asarray(pdfium.PdfDocument(str(path))[0].render(scale=1).to_pil().convert("RGB")).astype(int)


def compress(make_ctx, src: Path, **options) -> tuple[Path, str]:  # noqa: F811
    out = run("comprimir-pdf", make_ctx("comprimir-pdf", [src], options))[0]
    return Path(out["path"]), out["note"]


def same_look(a, b) -> bool:
    return bool(np.abs(drawn(a) - drawn(b)).mean() < 1.5)


@pytest.mark.parametrize("soft", [False, True])
@pytest.mark.parametrize("kind", ["jpg", "png"])
def test_transparent_images_shrink_and_stay_transparent(make_ctx, tmp_path, photo, kind, soft):
    data = jpeg(photo) if kind == "jpg" else zlib.compress(photo.tobytes())
    src = sheet(tmp_path / "a.pdf", data, Name.DeviceRGB, Name.DCTDecode if kind == "jpg" else Name.FlateDecode, mask={}, soft=soft)
    out, note = compress(make_ctx, src)
    assert out.stat().st_size < src.stat().st_size / 1.5 and note != "NOT_SMALLER" and same_look(src, out)
    with pikepdf.open(out) as pdf:
        img = pdf.pages[0].obj.Resources.XObject.Im0
        # La máscara, que dibuja contornos, se queda con más puntos que la foto y solo se reduce si así ocupa menos: la de un
        # círculo nítido ya pesa casi nada a tamaño completo.
        assert int(img.Width) == round(500 / 72 * 144) and int(img.SMask.Width) == (round(500 / 72 * 216) if soft else N)


def test_a_premultiplied_image_is_left_alone(make_ctx, tmp_path, photo):
    src = sheet(tmp_path / "a.pdf", jpeg(photo), Name.DeviceRGB, mask={"Matte": Array([0, 0, 0])})
    assert compress(make_ctx, src)[1] == "NOT_SMALLER"


@pytest.mark.parametrize("kind", ["imprenta", "Photoshop", "sin JPEG"])
def test_print_photos_shrink_and_stay_cmyk(make_ctx, tmp_path, photo, kind):
    ink = photo.convert("CMYK")
    if kind == "sin JPEG":
        src = sheet(tmp_path / "a.pdf", zlib.compress(ink.tobytes()), Name.DeviceCMYK, Name.FlateDecode)
    elif kind == "Photoshop":
        src = sheet(tmp_path / "a.pdf", jpeg(ink), Name.DeviceCMYK, Decode=Array([1, 0] * 4))
    else:
        src = sheet(tmp_path / "a.pdf", jpeg(ImageChops.invert(ink)), Name.DeviceCMYK)
    out, _ = compress(make_ctx, src)
    assert out.stat().st_size < src.stat().st_size / 3 and same_look(src, out)
    with pikepdf.open(out) as pdf:
        img = pdf.pages[0].obj.Resources.XObject.Im0
        assert img.ColorSpace == Name.DeviceCMYK and "/Decode" not in img
    gray, _ = compress(make_ctx, src, imagenes_gris=True)
    page = drawn(gray)[300:500, 200:400]
    assert np.abs(page[..., 0] - page[..., 2]).max() <= 2 and np.abs(page.mean() - drawn(src)[300:500, 200:400].mean()) < 25


def test_the_colour_profile_survives(make_ctx, tmp_path, photo):
    """Sin él, una foto de cámara o de iPhone (Adobe RGB, Display P3) salía apagada."""
    swap = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    # Un sRGB con el rojo y el verde cambiados: si se pierde el perfil, se nota a la legua.
    r, g = swap.find(b"rXYZ"), swap.find(b"gXYZ")
    swap = swap[:r] + b"gXYZ" + swap[r + 4:g] + b"rXYZ" + swap[g + 4:]
    src = sheet(tmp_path / "a.pdf", jpeg(photo), None, icc=swap)
    plain = sheet(tmp_path / "b.pdf", jpeg(photo), Name.DeviceRGB)
    assert not same_look(src, plain)
    out, note = compress(make_ctx, src)
    assert note != "NOT_SMALLER" and same_look(src, out)


def test_gray_images_reach_palettes_and_jpeg2000(make_ctx, tmp_path, photo):
    small = photo.resize((200, 200))
    pal = small.quantize(64)
    buf = io.BytesIO()
    small.save(buf, "JPEG2000")
    colours = String(bytes(pal.getpalette()[:64 * 3]))
    for n, src in enumerate((
            sheet(tmp_path / "p.pdf", zlib.compress(pal.tobytes()), Array([Name.Indexed, Name.DeviceRGB, 63, colours]), Name.FlateDecode, 200),
            sheet(tmp_path / "j.pdf", buf.getvalue(), Name.DeviceRGB, Name.JPXDecode, 200))):
        for level in ("equilibrado", "sin_perdida"):
            out, _ = compress(make_ctx, src, imagenes_gris=True, nivel=level)
            page = drawn(out)[300:500, 200:400]
            assert np.abs(page[..., 0] - page[..., 2]).max() <= 2, (n, level)
            assert np.abs(page.mean() - drawn(src)[300:500, 200:400].mean()) < 25, (n, level)


def test_never_says_100_percent_smaller(make_ctx, tmp_path, photo):
    src = sheet(tmp_path / "a.pdf", zlib.compress(photo.tobytes(), 0), Name.DeviceRGB, Name.FlateDecode)
    note = compress(make_ctx, src, nivel="personalizado", dpi=20, calidad=20)[1]
    assert "99 % menos" in note
