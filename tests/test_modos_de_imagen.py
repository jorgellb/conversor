"""Imágenes de 16 bits, decimales, CMYK, Lab y con perfil en las herramientas del servidor (D-375)."""
from __future__ import annotations

import io
import struct
from pathlib import Path

import numpy as np
import pikepdf
import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageCms, ImageOps

from core.errors import ErrorCode, ToolError
from contexto import make_ctx, run  # noqa: F401  (fixture)
from tools.base import open_image
from tools.modos import screen, upright
from tools.pdf.imagen import image_blob, images_pdf

ROOT = Path(__file__).parents[1]
FOGRA = str(ROOT / "infra/icc/FOGRA39L_coated.icc")
SWAPPED = (ROOT / "packages/client-tools/test/fixtures/rojo-por-verde.icc").read_bytes()
COLOURS = np.array([[(220, 40, 30), (30, 170, 60)], [(30, 60, 220), (240, 220, 30)]], np.uint8).repeat(24, 0).repeat(36, 1)
PHOTO = Image.fromarray(COLOURS)
GRAY = np.asarray(PHOTO.convert("L"))
INKS = np.array([[(0, 0, 0, 0), (255, 0, 0, 0)], [(0, 255, 0, 0), (0, 0, 255, 0)]], np.uint8).repeat(24, 0).repeat(36, 1)
INKS_SEEN = np.array([[(255, 255, 255), (0, 159, 227)], [(230, 0, 126), (255, 237, 0)]], np.uint8).repeat(24, 0).repeat(36, 1)


def tiff(path: Path, samples: np.ndarray, photometric: int, *, kind: int = 1, extra: tuple[int, ...] = (), order: str = "<", turn: int = 1) -> Path:
    """Un TIFF sin comprimir escrito a mano: Pillow no sabe crear los de 16 bits en color ni los de cero blanco."""
    h, w, n = samples.reshape(samples.shape[0], samples.shape[1], -1).shape
    data = samples.astype(samples.dtype.newbyteorder(order)).tobytes()
    bits = samples.dtype.itemsize * 8
    tags = [(256, 4, [w]), (257, 4, [h]), (258, 3, [bits] * n), (259, 3, [1]), (262, 3, [photometric]), (273, 4, [0]), (274, 3, [turn]),
            (277, 3, [n]), (278, 4, [h]), (279, 4, [len(data)]), (339, 3, [kind] * n)] + ([(338, 3, list(extra))] if extra else [])
    tags.sort()
    size = {3: 2, 4: 4}
    at = 8 + 2 + 12 * len(tags) + 4
    body, more = b"", b""
    pixels = at + sum(len(v) * size[t] for _, t, v in tags if len(v) * size[t] > 4)
    for tag, t, values in tags:
        raw = b"".join(struct.pack(order + {3: "H", 4: "I"}[t], pixels if tag == 273 else v) for v in values)
        if len(raw) > 4:
            place, more = struct.pack(order + "I", at + len(more)), more + raw
        else:
            place = raw.ljust(4, b"\0")
        body += struct.pack(order + "HHI", tag, t, len(values)) + place
    head = (b"II" if order == "<" else b"MM") + struct.pack(order + "HI", 42, 8) + struct.pack(order + "H", len(tags))
    path.write_bytes(head + body + b"\0\0\0\0" + more + data)
    return path


def painted(pdf: bytes | Path, page: int = 0) -> np.ndarray:
    doc = pdfium.PdfDocument(pdf if isinstance(pdf, bytes) else str(pdf))
    [image] = [o for o in doc[page].get_objects() if o.type == 3]
    left, bottom, right, top = image.get_bounds()
    w, h = doc[page].get_size()
    shown = doc[page].render(scale=144 / (right - left), crop=(left, bottom, w - right, h - top)).to_pil().convert("RGB")
    return np.asarray(shown.resize((72, 48), Image.BOX)).astype(int)


def near(got: np.ndarray, want: np.ndarray, tolerance: float = 4) -> bool:
    want = want if want.ndim == 3 else np.dstack([want] * 3)
    return np.abs(got - want.astype(int)).mean() < tolerance


wide = COLOURS.astype(np.uint16) * 257
CASES = {
    "rgb16": (wide, 2, {}, COLOURS),
    "rgb16-motorola": (wide, 2, {"order": ">"}, COLOURS),
    "gris16": (GRAY.astype(np.uint16) * 257, 1, {}, GRAY),
    "gris16-cero-blanco": (65535 - GRAY.astype(np.uint16) * 257, 0, {}, GRAY),
    "decimales": ((GRAY / 255).astype(np.float32), 1, {"kind": 3}, GRAY),
    "cmyk16": (INKS.astype(np.uint16) * 257, 5, {}, None),
    "cmyk-con-alfa": (np.dstack([INKS, np.full(INKS.shape[:2], 255, np.uint8)]), 5, {"extra": (2,)}, None),
}


@pytest.mark.parametrize("name", CASES)
def test_scanner_and_photoshop_tiffs_become_a_pdf(make_ctx, tmp_path, name):  # noqa: F811
    samples, photometric, more, want = CASES[name]
    src = tiff(tmp_path / "a.tif", samples, photometric, **more)
    out = Path(run("tiff-a-pdf", make_ctx("tiff-a-pdf", [src]))[0]["path"])
    if want is None:
        assert near(painted(out), INKS_SEEN, 12)
        with pikepdf.open(out) as pdf:  # sigue en tintas, para imprenta
            [image] = pdf.pages[0].get_images().values()
            assert "CMYK" in str(image.ColorSpace) or int(image.ColorSpace[1].N) == 4
    else:
        assert near(painted(out), want)


def test_a_lab_tiff_keeps_its_colours(tmp_path):
    lab = ImageCms.profileToProfile(PHOTO, ImageCms.createProfile("sRGB"), ImageCms.createProfile("LAB"), outputMode="LAB")
    lab.save(tmp_path / "a.tif")
    assert near(painted(images_pdf(image_blob(tmp_path / "a.tif", 10**8))), COLOURS)


@pytest.mark.parametrize("turn", range(1, 9))
def test_every_orientation_of_a_tiff(tmp_path, turn):
    want = Image.fromarray(COLOURS)
    undo = {1: None, 2: 0, 3: 3, 4: 1, 5: 5, 6: 2, 7: 6, 8: 4}[turn]  # el giro contrario al que pide la etiqueta
    stored = want if undo is None else want.transpose(Image.Transpose(undo))
    src = tiff(tmp_path / "a.tif", np.asarray(stored), 2, turn=turn)
    with Image.open(src) as img:
        assert (np.asarray(ImageOps.exif_transpose(img)) == COLOURS).all()
    pdf = images_pdf(image_blob(src, 10**8))
    assert near(np.asarray(pdfium.PdfDocument(pdf)[0].render(scale=1).to_pil().convert("RGB").resize((72, 48))).astype(int), COLOURS, 6)


def test_pages_that_need_nothing_keep_their_place_and_resolution(tmp_path):
    first = tmp_path / "a.tif"
    PHOTO.save(first, dpi=(144, 144), save_all=True, append_images=[Image.fromarray(GRAY.astype(np.uint16) * 257), PHOTO.rotate(180)])
    pdf = images_pdf(image_blob(first, 10**8))
    assert len(pdfium.PdfDocument(pdf)) == 3
    for page, want in enumerate((COLOURS, GRAY, COLOURS[::-1, ::-1])):
        assert near(painted(pdf, page), want)
    with pikepdf.open(io.BytesIO(pdf)) as doc:
        assert float(doc.pages[0].mediabox[2]) == pytest.approx(36, abs=0.1)


def test_a_plain_tiff_goes_in_as_it_is(tmp_path):
    PHOTO.save(tmp_path / "a.tif", compression="tiff_lzw")
    assert image_blob(tmp_path / "a.tif", 10**8) == (tmp_path / "a.tif").read_bytes()


@pytest.mark.parametrize("rows", [8, 16, 48])
@pytest.mark.parametrize("mode", ["RGB", "L"])
def test_the_jpegs_inside_a_scan_are_not_recompressed(make_ctx, tmp_path, mode, rows):  # noqa: F811
    noise = np.random.default_rng(1).integers(0, 40, (*COLOURS.shape[:2], 3), np.uint8)
    pages = [Image.fromarray((COLOURS // 2 + noise)[::step]).convert(mode) for step in (1, -1)]
    src = tmp_path / "a.tif"
    pages[0].save(src, save_all=True, append_images=pages[1:], compression="jpeg", quality=80, tiffinfo={278: rows}, icc_profile=SWAPPED if mode == "RGB" else None)
    out = Path(run("tiff-a-pdf", make_ctx("tiff-a-pdf", [src], {"marcadores": True}))[0]["path"])
    with pikepdf.open(out) as pdf, Image.open(src) as img:
        assert len(pdf.pages) == 2
        for k, page in enumerate(pdf.pages):
            [image] = page.get_images().values()
            assert image.Filter == "/DCTDecode"
            img.seek(k)
            assert len(img.tag_v2[273]) == 48 // rows
            assert (np.asarray(Image.open(io.BytesIO(image.read_raw_bytes())).convert(mode)) == np.asarray(img.convert(mode))).all()
    shown = np.asarray(pages[1])
    assert near(painted(out, 1), shown[..., (1, 0, 2)] if mode == "RGB" else shown, 8)  # con su perfil, que cambia rojo y verde


def test_a_colour_mode_nobody_reads_is_not_called_damaged(make_ctx, tmp_path):  # noqa: F811
    src = tiff(tmp_path / "a.tif", np.zeros((4, 4), np.uint16), 32844)  # LogL: el logaritmo de la luz
    with pytest.raises(ToolError) as err:
        run("tiff-a-pdf", make_ctx("tiff-a-pdf", [src]))
    assert (err.value.code, err.value.detail) == (ErrorCode.UNSUPPORTED_FORMAT, "image_samples")
    src.write_bytes(src.read_bytes()[:40])
    with pytest.raises(ToolError) as err:
        run("tiff-a-pdf", make_ctx("tiff-a-pdf", [src]))
    assert err.value.code == ErrorCode.CORRUPT_FILE


def png16(path: Path, array: np.ndarray, colour: int, interlaced: bool = False) -> Path:
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    h, w = array.shape[:2]
    passes = [(0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)] if interlaced else [(0, 0, 1, 1)]
    rows = b"".join(b"\0" + row.astype(">u2").tobytes() for x, y, dx, dy in passes for row in array[y::dy, x::dx] if row.size)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 16, colour, 0, 0, interlaced))
                     + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
    return path


def test_16_bit_png_with_transparency_or_interlaced(tmp_path):
    half = np.full((*COLOURS.shape[:2], 1), 32768, np.uint16)
    src = png16(tmp_path / "a.png", np.dstack([wide, half]), 6)
    assert near(painted(images_pdf(image_blob(src, 10**8))), (COLOURS.astype(int) + 255) // 2)
    src = png16(tmp_path / "b.png", GRAY.astype(np.uint16) * 257, 0, interlaced=True)
    assert near(painted(images_pdf(image_blob(src, 10**8))), GRAY)


def test_screen_gives_srgb_with_its_transparency():
    r, g, b = PHOTO.split()
    swapped = np.asarray(Image.merge("RGB", (g, r, b)))
    img = PHOTO.copy()
    img.putalpha(77)
    img.info["icc_profile"] = SWAPPED
    out = screen(img)
    assert out.mode == "RGBA" and "icc_profile" not in out.info and img.info["icc_profile"] == SWAPPED
    assert near(np.asarray(out.convert("RGB")).astype(int), swapped) and out.getchannel("A").getextrema() == (77, 77)
    inks = Image.fromarray(INKS, "CMYK")
    assert near(np.asarray(screen(inks, FOGRA)).astype(int), INKS_SEEN, 2)
    assert screen(inks).mode == "RGB"  # sin el perfil instalado, al menos sale
    assert screen(PHOTO).tobytes() == PHOTO.tobytes()


def test_text_recognition_does_not_see_a_negative(tmp_path):
    src = tiff(tmp_path / "a.tif", 65535 - GRAY.astype(np.uint16) * 257, 0)
    with open_image(src, 10**8) as img:
        assert np.abs(np.asarray(upright(img)).astype(int) - GRAY).max() <= 1


def test_cmyk_psd_without_a_profile_looks_like_print(make_ctx, tmp_path):  # noqa: F811
    pytest.importorskip("psd_tools")
    data = b"8BPS" + struct.pack(">H6xHIIHH", 1, 4, *INKS.shape[:2], 8, 4) + struct.pack(">III", 0, 0, 0)
    (tmp_path / "a.psd").write_bytes(data + b"\0\0" + b"".join((255 - INKS[..., k]).tobytes() for k in range(4)))
    ctx = make_ctx("psd-a-png", [tmp_path / "a.psd"])
    ctx.settings.CMYK_ICC_PROFILE = FOGRA
    with Image.open(run("psd-a-png", ctx)[0]["path"]) as img:
        assert near(np.asarray(img.convert("RGB")).astype(int), INKS_SEEN, 2)
