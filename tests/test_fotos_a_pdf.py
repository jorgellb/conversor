"""Fotos que pasan a PDF en el servidor: perfil de color, espejo, fotos de dos imágenes y datos de la cámara (D-373)."""
from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pikepdf
import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageOps

from test_tools import make_ctx, run  # noqa: F401  (fixture)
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
