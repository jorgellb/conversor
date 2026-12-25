"""Fotos que pasan a PDF en el servidor: perfil de color, espejo, fotos de dos imágenes y datos de la cámara (D-373)."""
from __future__ import annotations

import io
import shutil
from pathlib import Path

import numpy as np
import pikepdf
import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageOps

from contexto import make_ctx, run  # noqa: F401  (fixture)
from tools.pdf import muestras
from tools.pdf.imagen import image_blob, images_pdf

# Un sRGB con el rojo y el verde cambiados: si el perfil se pierde, se nota a la legua.
SWAPPED = (Path(__file__).parents[1] / "packages/client-tools/test/fixtures/rojo-por-verde.icc").read_bytes()
COLOURS = np.array([[(220, 40, 30), (30, 170, 60)], [(30, 60, 220), (240, 220, 30)]], np.uint8)
PHOTO = Image.fromarray(COLOURS.repeat(24, 0).repeat(48, 1))
WHOLE = {"tamano_pagina": "segun_imagen", "dpi": 72, "margen": "0"}


def as_pdf(make_ctx, src: Path) -> Path:  # noqa: F811
    return Path(run("imagenes-a-pdf", make_ctx("imagenes-a-pdf", [src], WHOLE))[0]["path"])


def looks_like(pdf: Path, want: Image.Image) -> bool:
    page = pdfium.PdfDocument(str(pdf))[0].render(scale=1).to_pil().convert("RGB")
    return page.size == want.size and np.abs(np.asarray(page).astype(int) - np.asarray(want.convert("RGB")).astype(int)).mean() < 5


@pytest.mark.parametrize("turn", range(1, 9))
def test_every_orientation_comes_out_upright(make_ctx, tmp_path, turn):
    exif = Image.Exif()
    exif[0x0112] = turn
    PHOTO.save(tmp_path / "f.jpg", exif=exif, quality=95)
    with Image.open(tmp_path / "f.jpg") as img:
        assert looks_like(as_pdf(make_ctx, tmp_path / "f.jpg"), ImageOps.exif_transpose(img))


@pytest.mark.parametrize("name", ["f.jpg", "f.png", "f.webp", "f.mpo"])
def test_the_colour_profile_reaches_the_pdf(make_ctx, tmp_path, name):
    more = {"format": "MPO", "save_all": True, "append_images": [PHOTO]} if name == "f.mpo" else {}
    PHOTO.save(tmp_path / name, icc_profile=SWAPPED, quality=95, **more)
    src = (tmp_path / name).rename(tmp_path / "f.jpg") if more else tmp_path / name  # los móviles los llaman .jpg
    r, g, b = PHOTO.split()
    assert looks_like(as_pdf(make_ctx, src), Image.merge("RGB", (g, r, b)))


def test_location_camera_and_motion_video_stay_out(make_ctx, tmp_path):
    exif = Image.Exif()
    exif[0x010F] = "SECRETO"
    exif[0x0112] = 6
    exif[0x8825] = {1: "N", 2: (40.0, 25.0, 0.0)}
    buf = io.BytesIO()
    PHOTO.save(buf, "JPEG", exif=exif, quality=95)
    src = tmp_path / "movil.jpg"
    src.write_bytes(buf.getvalue() + b"ftypVIDEO-SECRETO" * 50)
    with pikepdf.open(as_pdf(make_ctx, src)) as pdf:
        [photo] = pdf.pages[0].get_images().values()
        data = photo.read_raw_bytes()
    assert b"SECRETO" not in data and 0x8825 not in Image.open(io.BytesIO(data)).getexif()
    assert (np.asarray(Image.open(io.BytesIO(data))) == np.asarray(Image.open(buf))).all()  # ni un píxel distinto


def test_the_sheet_keeps_the_resolution_of_the_photo(tmp_path):
    exif = Image.Exif()
    exif[0x0112], exif[0x011A], exif[0x011B], exif[0x0128] = 1, 144.0, 144.0, 2
    buf = io.BytesIO()
    PHOTO.save(buf, "JPEG", exif=exif)
    data = buf.getvalue()
    size = int.from_bytes(data[4:6], "big")
    assert data[2:4] == b"\xff\xe0"
    (tmp_path / "f.jpg").write_bytes(data[:2] + data[4 + size:])  # como los móviles: sin JFIF, los ppp van en el EXIF
    with pikepdf.open(io.BytesIO(images_pdf(image_blob(tmp_path / "f.jpg", 10**8)))) as pdf:
        assert [float(v) for v in pdf.pages[0].mediabox[2:]] == pytest.approx([48, 24], abs=0.1)


def test_a_progressive_jpeg_is_not_cut_short():
    buf = io.BytesIO()
    noise = np.random.default_rng(3).integers(0, 255, (200, 200, 3), np.uint8)
    Image.fromarray(noise).save(buf, "JPEG", progressive=True, quality=90)
    whole = buf.getvalue()
    assert muestras.strip_jpeg(whole) is None
    assert muestras.strip_jpeg(whole + b"MPF\xff\xd8segunda") == whole


def size_of(pdf: Path, page: int = 0) -> tuple[float, float]:
    with pikepdf.open(pdf) as doc:
        box = [float(v) for v in doc.pages[page].mediabox]
    return round(box[2] - box[0], 1), round(box[3] - box[1], 1)


@pytest.mark.parametrize(("dpi", "options", "want"), [
    ((300, 300), {}, (23.0, 11.5)),  # la que dice la imagen
    ((300, 300), {"dpi": 72}, (96, 48)),  # la que se escriba
    ((72, 72), {}, (46.1, 23.0)),  # la que ponen los programas cuando no la saben: 150
    ((200, 100), {}, (34.6, 34.6)),  # un fax
    ((300, 300), {"margen": "personalizado", "margen_personalizado": 25.4}, (167.0, 155.5)),
])
def test_a_page_as_big_as_its_image(make_ctx, tmp_path, dpi, options, want):
    PHOTO.save(tmp_path / "f.jpg", dpi=dpi)
    out = run("imagenes-a-pdf", make_ctx("imagenes-a-pdf", [tmp_path / "f.jpg"], {"tamano_pagina": "segun_imagen", **options}))
    assert size_of(Path(out[0]["path"])) == pytest.approx(want, abs=0.2)


def test_a_fax_is_neither_squashed_nor_sideways(make_ctx, tmp_path):
    Image.new("1", (1728, 1100), 1).save(tmp_path / "f.tiff", compression="group4", dpi=(204, 98))
    pdf = Path(run("tiff-a-pdf", make_ctx("tiff-a-pdf", [tmp_path / "f.tiff"]))[0]["path"])
    width, height = size_of(pdf)
    assert height > width
    with pdfium.PdfDocument(str(pdf)) as doc:
        left, bottom, right, top = next(iter(doc[0].get_objects())).get_bounds()
    assert (right - left) / (top - bottom) == pytest.approx((1728 / 204) / (1100 / 98), rel=0.01)


def test_actual_size_trusts_only_a_real_resolution(make_ctx, tmp_path):
    for dpi, want in ((300, 96 / 300 * 72), (72, 72), (96, 72)):
        PHOTO.save(tmp_path / "f.jpg", dpi=(dpi, dpi))
        out = run("imagenes-a-pdf", make_ctx("imagenes-a-pdf", [tmp_path / "f.jpg"], {"ajuste": "tamano_real"}))
        with pdfium.PdfDocument(out[0]["path"]) as doc:
            left, _, right, _ = next(iter(doc[0].get_objects())).get_bounds()
        assert right - left == pytest.approx(want, abs=0.1)


def test_a_photo_that_already_lost_quality_goes_in_as_jpg(make_ctx, tmp_path):
    noise = Image.fromarray(np.random.default_rng(1).normal(128, 20, (300, 400, 3)).clip(0, 255).astype(np.uint8))
    filters = {}
    for name, image, extra in (("foto.webp", noise, {"quality": 80}), ("dibujo.webp", noise, {"lossless": True}),
                               ("hueco.webp", noise.convert("RGBA"), {"quality": 80})):
        if image.mode == "RGBA":
            image.putpixel((0, 0), (0, 0, 0, 0))
        image.save(tmp_path / name, **extra)
        with pikepdf.open(as_pdf(make_ctx, tmp_path / name)) as pdf:
            filters[name] = str(next(iter(pdf.pages[0].images.values())).get("/Filter"))
    assert "DCT" in filters["foto.webp"] and "Flate" in filters["dibujo.webp"] and "Flate" in filters["hueco.webp"]


@pytest.mark.skipif(not (shutil.which("heif-dec") or shutil.which("heif-convert")), reason="libheif no instalado")
def test_una_foto_heic_entra_como_jpg_y_no_como_png(make_ctx):
    """En PNG, un PDF de fotos del iPhone pesaba varias veces lo que las fotos (D-434)."""
    out = run("heic-a-pdf", make_ctx("heic-a-pdf", [Path(__file__).parent / "fixtures" / "movil.heic"]))
    with pikepdf.open(out[0]["path"]) as pdf:
        (image,) = [x for x in pdf.objects if isinstance(x, pikepdf.Stream) and x.get("/Subtype") == "/Image"]
        assert image["/Filter"] == "/DCTDecode"
