"""Imágenes difíciles de dentro de un PDF, hojas enormes, EXIF de las fotos y reparar lo que no tiene páginas (D-371)."""
from __future__ import annotations

import io
import zipfile
import zlib
from pathlib import Path

import numpy as np
import pikepdf
import pypdfium2 as pdfium
import pytest
from PIL import Image
from pikepdf import Array, Dictionary, Name, Stream, String

from core.errors import DETAILS, ErrorCode, ToolError
from contexto import make_ctx, run  # noqa: F401  (fixture)
from tools.entradas import check_inputs
from tools.pdf import muestras

SIDE = 64
RAMP = np.tile(np.linspace(0, 255, SIDE).astype(np.uint8), (SIDE, 1))
RGB = np.dstack([RAMP, RAMP.T, np.full_like(RAMP, 120)])
INK = np.dstack([RAMP, RAMP.T, np.full_like(RAMP, 60), np.full_like(RAMP, 20)])
ROJO = Dictionary(FunctionType=2, Domain=Array([0, 1]), C0=Array([0, 0, 0, 0]), C1=Array([0, 1, 1, 0]), N=1)


def jpeg(samples: np.ndarray) -> bytes:
    """Un JPEG con esas muestras dentro (Pillow invierte las CMYK al guardar, así que se le dan del revés)."""
    buf, mode = io.BytesIO(), {2: "L", 3: "RGB"}.get(samples.ndim) if samples.shape[-1] != 4 else "CMYK"
    data = 255 - samples if mode == "CMYK" else samples
    Image.frombytes(mode, (SIDE, SIDE), np.ascontiguousarray(data).tobytes()).save(buf, "JPEG", quality=98, subsampling=0)
    return buf.getvalue()


def image(samples: np.ndarray, space, as_jpeg: bool = False, **extra) -> dict:
    return {"data": jpeg(samples) if as_jpeg else zlib.compress(np.ascontiguousarray(samples).tobytes()), "ColorSpace": space,
            "Filter": Name.DCTDecode if as_jpeg else Name.FlateDecode, **extra}


CASES = {
    "gris": lambda: image(RAMP, Name.DeviceGray),
    "gris jpg invertido": lambda: image(RAMP, Name.DeviceGray, True, Decode=Array([1, 0])),
    "rgb": lambda: image(RGB, Name.DeviceRGB),
    "rgb jpg invertido": lambda: image(RGB, Name.DeviceRGB, True, Decode=Array([1, 0] * 3)),
    "cmyk": lambda: image(INK, Name.DeviceCMYK),
    "cmyk jpg de imprenta": lambda: image(INK, Name.DeviceCMYK, True),
    "cmyk jpg de Photoshop": lambda: image(255 - INK, Name.DeviceCMYK, True, Decode=Array([1, 0] * 4)),
    "tinta plana": lambda: image(RAMP, Array([Name.Separation, Name.Rojo, Name.DeviceCMYK, ROJO])),
    "paleta invertida": lambda: image(RAMP // 4, Array([Name.Indexed, Name.DeviceGray, 255, String(bytes(range(256)))]), Decode=Array([255, 0])),
    "paleta cmyk": lambda: image(RAMP // 4, Array([Name.Indexed, Name.DeviceCMYK, 63, String(bytes(v for i in range(64) for v in (i * 4, 0, 0, 0)))])),
}


def with_image(dst: Path, spec: dict, mask: np.ndarray | None = None, size=(300, 300)) -> Path:
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=size)
    data = spec.pop("data")
    base = {"Type": Name.XObject, "Subtype": Name.Image, "Width": SIDE, "Height": SIDE, "BitsPerComponent": 8}
    xobj = Stream(pdf, data, **base, **spec)
    if mask is not None:
        xobj.SMask = pdf.make_indirect(Stream(pdf, zlib.compress(mask.tobytes()), **base, ColorSpace=Name.DeviceGray, Filter=Name.FlateDecode))
    pdf.pages[0].obj.Resources = Dictionary(XObject=Dictionary(Im0=pdf.make_indirect(xobj)))
    pdf.pages[0].obj.Contents = pdf.make_stream(f"q {size[0]} 0 0 {size[1]} 0 0 cm /Im0 Do Q".encode())
    pdf.save(dst)
    return dst


def photo_bytes(path) -> bytes:
    with pikepdf.open(path) as pdf:
        return pdf.pages[0].obj.Resources.XObject.Im0.read_raw_bytes()


def drawn(path, mode: str = "RGB", scale: float = SIDE / 300) -> np.ndarray:
    return np.asarray(pdfium.PdfDocument(str(path))[0].render(scale=scale).to_pil().convert(mode)).astype(int)


def differs(a, b) -> float:
    return float(np.abs(np.asarray(a).astype(int) - np.asarray(b).astype(int)).mean())


def extracted(out) -> tuple[str, Image.Image]:
    with zipfile.ZipFile(out[0]["path"]) as zf:
        [name] = zf.namelist()
        return name, Image.open(io.BytesIO(zf.read(name)))


@pytest.mark.parametrize("case", CASES)
def test_images_keep_their_colours_in_every_tool(make_ctx, tmp_path, case):
    src = with_image(tmp_path / "a.pdf", CASES[case]())
    real = drawn(src)
    gray = run("pdf-escala-de-grises", make_ctx("pdf-escala-de-grises", [src]))[0]["path"]
    assert differs(drawn(gray, "L"), drawn(src, "L")) < 4
    dark = run("pdf-modo-oscuro", make_ctx("pdf-modo-oscuro", [src], {"modo": "negativo", "saltar_oscuras": False}))[0]["path"]
    assert differs(drawn(dark), 255 - real) < 6
    for fmt in ("png", "jpg"):
        name, img = extracted(run("extraer-imagenes-pdf", make_ctx("extraer-imagenes-pdf", [src], {"formato": fmt})))
        assert name.endswith(fmt) and differs(img.convert("RGB"), real) < 4


@pytest.mark.parametrize("case", ["cmyk jpg de imprenta", "cmyk jpg de Photoshop"])
def test_a_print_photo_is_not_a_negative_outside_the_pdf(make_ctx, tmp_path, case):
    src = with_image(tmp_path / "a.pdf", CASES[case]())
    name, img = extracted(run("extraer-imagenes-pdf", make_ctx("extraer-imagenes-pdf", [src])))
    assert (name[-3:], img.mode) == ("jpg", "CMYK")
    # Pillow, como cualquier visor, da por invertido un JPEG en CMYK suelto: así tiene que leer las tintas de verdad.
    assert differs(img, INK) < 3
    raw = photo_bytes(src)
    with zipfile.ZipFile(run("extraer-imagenes-pdf", make_ctx("extraer-imagenes-pdf", [src]))[0]["path"]) as zf:
        assert (zf.read(name) == raw) is (case == "cmyk jpg de Photoshop")  # si ya vale, byte a byte


def test_transparency_is_kept_in_png_and_white_in_jpg(make_ctx, tmp_path):
    mask = np.zeros((SIDE, SIDE), np.uint8)
    mask[16:48, 16:48] = 255
    for n, spec in enumerate((image(np.zeros_like(RGB), Name.DeviceRGB), image(INK, Name.DeviceCMYK, True))):
        src = with_image(tmp_path / f"{n}.pdf", spec, mask)
        png = extracted(run("extraer-imagenes-pdf", make_ctx("extraer-imagenes-pdf", [src], {"formato": "png"})))[1]
        assert png.mode == "RGBA" and (png.getpixel((2, 2))[3], png.getpixel((32, 32))[3]) == (0, 255)
        jpg = extracted(run("extraer-imagenes-pdf", make_ctx("extraer-imagenes-pdf", [src], {"formato": "jpg"})))[1]
        assert min(jpg.convert("RGB").getpixel((2, 2))) > 250


def test_a_transparent_colour_stays_transparent_in_dark_mode(make_ctx, tmp_path):
    black = RGB.copy()
    black[:16] = 0
    src = with_image(tmp_path / "a.pdf", image(black, Name.DeviceRGB, Mask=Array([0, 0] * 3)))
    for tool, options in (("pdf-modo-oscuro", {"modo": "negativo", "saltar_oscuras": False}), ("pdf-escala-de-grises", {})):
        out = run(tool, make_ctx(tool, [src], options))[0]["path"]
        page = drawn(out)
        paper = (31, 31, 33) if tool == "pdf-modo-oscuro" else (255, 255, 255)
        assert differs(page[4, 30], paper) < 3, tool


def test_what_is_already_gray_is_not_saved_again(make_ctx, tmp_path):
    src = with_image(tmp_path / "a.pdf", image(RAMP, Name.DeviceGray, True))
    out = run("pdf-escala-de-grises", make_ctx("pdf-escala-de-grises", [src]))[0]["path"]
    assert photo_bytes(src) == photo_bytes(out)


def test_huge_sheets_are_rasterised_at_what_fits(make_ctx, tmp_path):
    src = tmp_path / "plano.pdf"
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(2384, 3370))  # A0
    pdf.add_blank_page(page_size=(612, 792))
    pdf.save(src)
    out = run("rasterizar-pdf", make_ctx("rasterizar-pdf", [src], {"dpi": 300, "color": "gris"}))[0]["path"]
    with pikepdf.open(out) as result:
        sizes = [[float(v) for v in p.mediabox[2:]] for p in result.pages]
        assert sizes == [pytest.approx([2384, 3370], abs=0.1), pytest.approx([612, 792], abs=0.1)]
        big, small = (next(iter(p.images.values())) for p in result.pages)
        assert 45_000_000 < int(big.Width) * int(big.Height) <= 50_100_000 and int(small.Width) == 2550
    gray = run("pdf-escala-de-grises", make_ctx("pdf-escala-de-grises", [_blank(tmp_path / "enorme.pdf", 14_400)], {"metodo": "rasterizar"}))
    with pikepdf.open(gray[0]["path"]) as result:
        assert result.pages[0].mediabox[2] == 14_400 and len(result.pages[0].images) == 1


def _blank(dst: Path, side: int) -> Path:
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(side, side))
    pdf.save(dst)
    return dst


def test_photo_metadata_goes_and_the_photo_stays(make_ctx, tmp_path):
    exif = Image.Exif()
    exif[0x010F] = "MARCADECAMARA"
    exif[0x8825] = {1: "N", 2: (40.0, 25.0, 0.0)}
    buf = io.BytesIO()
    Image.fromarray(RGB).save(buf, "JPEG", exif=exif, comment=b"COMENTARIO", quality=90)
    src = with_image(tmp_path / "a.pdf", {"data": buf.getvalue(), "ColorSpace": Name.DeviceRGB, "Filter": Name.DCTDecode})
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        photo = pdf.pages[0].obj.Resources.XObject.Im0
        photo.Metadata = pdf.make_stream(b"<x:xmpmeta/>", Type=Name.Metadata, Subtype=Name.XML)
        pdf.save(src)
    before = drawn(src)
    out = run("eliminar-metadatos-pdf", make_ctx("eliminar-metadatos-pdf", [src]))[0]
    with pikepdf.open(out["path"]) as pdf:
        photo = pdf.pages[0].obj.Resources.XObject.Im0
        data = photo.read_raw_bytes()
        assert "/Metadata" not in photo and b"MARCADECAMARA" not in data and b"COMENTARIO" not in data
    assert "XMP" in out["note"] and "datos de las fotos" in out["note"]
    assert (drawn(out["path"]) == before).all()  # ni un píxel distinto
    assert Image.open(io.BytesIO(data)).info.get("jfif") and muestras.strip_jpeg(data) is None


def _jp2(*extra: bytes) -> bytes:
    """Un JPEG 2000 con cajas añadidas entre la cabecera y la imagen, como las de una cámara o de Photoshop."""
    buf = io.BytesIO()
    Image.fromarray(RGB).save(buf, "JPEG2000")
    data = buf.getvalue()
    at = data.index(b"jp2c") - 4
    return data[:at] + b"".join(extra) + data[at:]


def test_photo_metadata_goes_from_jpeg_2000_and_from_photos_compressed_twice(make_ctx, tmp_path):
    xmp = b"xml <x:xmpmeta>AUTORSECRETO</x:xmpmeta>"
    jp2 = _jp2(len(xmp + b"1234").to_bytes(4, "big") + xmp)
    jpeg = io.BytesIO()
    Image.fromarray(RGB).save(jpeg, "JPEG", comment=b"AUTORSECRETO", quality=90)
    for name, data, filters in (("jp2", jp2, Name.JPXDecode), ("doble", zlib.compress(jpeg.getvalue()), [Name.FlateDecode, Name.DCTDecode])):
        src = with_image(tmp_path / f"{name}.pdf", {"data": data, "ColorSpace": Name.DeviceRGB,
                                                    "Filter": pikepdf.Array(filters) if isinstance(filters, list) else filters})
        before = drawn(src)
        out = run("eliminar-metadatos-pdf", make_ctx("eliminar-metadatos-pdf", [src]))[0]
        with pikepdf.open(out["path"]) as pdf:
            photo = pdf.pages[0].obj.Resources.XObject.Im0
            assert b"AUTORSECRETO" not in photo.read_raw_bytes() and muestras.filters_of(photo)[-1] == muestras.filters_of(photo)[0]
        assert "datos de las fotos" in out["note"]
        assert (drawn(out["path"]) == before).all()
    assert muestras.strip_jp2(_jp2()) is None and muestras.strip_jp2(jp2[:-40]) is None  # nada que quitar, o cortado: no se toca


def test_repair_takes_a_pdf_without_pages_and_never_sends_you_to_itself(make_ctx, tmp_path):
    empty = tmp_path / "vacio.pdf"
    pikepdf.new().save(empty)
    ctx = make_ctx("reparar-pdf", [empty])
    check_inputs(ctx)  # las demás lo rechazan y proponen repararlo; aquí ya está
    with pytest.raises(ToolError) as err:
        run("reparar-pdf", ctx)
    assert (err.value.code, err.value.detail) == (ErrorCode.CORRUPT_FILE, "repair_failed")
    assert "Reparar" not in DETAILS["repair_failed"]["es"]
    with pytest.raises(ToolError):
        check_inputs(make_ctx("comprimir-pdf", [empty]))
