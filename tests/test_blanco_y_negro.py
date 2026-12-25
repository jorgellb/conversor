"""Páginas en blanco y negro puro (pdf-a-tiff y rasterizar-pdf) y TIFF de muchas páginas por tandas (D-438)."""
from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

import numpy as np
import pikepdf
import pytest
from PIL import Image, ImageDraw, ImageFont

from contexto import make_ctx, run  # noqa: F401 - fixture compartida
from core.errors import ToolError
from tools.pdf import desde_pdf
from tools.pdf.blanco_y_negro import page_bits

needs_tiff = pytest.mark.skipif(shutil.which("tiffcp") is None, reason="libtiff-tools no instalado")
W, H, DPI = 1240, 1754, 150


def _page(paper: float = 255, ink: float = 20) -> Image.Image:
    img = Image.new("L", (W, H), int(paper))
    draw, font = ImageDraw.Draw(img), ImageFont.load_default(28)
    for y in range(100, 1000, 45):
        draw.text((100, y), "El presente documento describe las condiciones del contrato", fill=int(ink), font=font)
    return img


def _black(bits: Image.Image, box=None) -> float:
    return 1 - np.asarray(bits.crop(box) if box else bits).mean()


def _photo(w: int, h: int) -> np.ndarray:
    """Como una foto: luces y sombras grandes, con su textura."""
    y, x = np.mgrid[0:h, 0:w]
    return np.clip(128 + 90 * np.sin(x / 60) * np.cos(y / 75) + np.random.default_rng(1).normal(0, 3, (h, w)), 0, 255)


def test_el_texto_sale_limpio_y_la_foto_con_puntos():
    page = _page()
    plain = page_bits(page, DPI)
    page.paste(Image.fromarray(_photo(800, 500).astype(np.uint8)), (200, 1100))
    bits = page_bits(page, DPI)
    assert np.array_equal(np.asarray(bits)[:1000], np.asarray(plain)[:1000])  # las letras, igual que sin la foto
    assert np.array_equal(np.asarray(plain), np.asarray(_page()) > 160)  # un corte: ni un punto suelto alrededor de una letra
    half = np.asarray(page, float)[1100:1600, 200:1000].reshape(10, 50, 16, 50).mean(axis=(1, 3))
    seen = np.asarray(bits, float)[1100:1600, 200:1000].reshape(10, 50, 16, 50).mean(axis=(1, 3)) * 255
    assert np.abs(half - seen).mean() < 12  # vista de lejos, la foto tiene los mismos tonos y no es una mancha


@pytest.mark.parametrize("dark,noise", [(0, 3), (0, 6), (60, 4), (110, 4)])
def test_el_papel_escaneado_o_con_sombras_pasa_a_blanco(dark, noise):
    """`dark`: cuánto más oscura es la esquina de abajo, como al fotografiar un papel con el móvil."""
    y, x = np.mgrid[0:H, 0:W]
    light = 215 - dark * (x / W) * (0.3 + 0.7 * y / H)
    scan = np.asarray(_page(), float) / 255 * (light - 30) + 30 + np.random.default_rng(1).normal(0, noise, (H, W))
    bits = page_bits(Image.fromarray(np.clip(scan, 0, 255).astype(np.uint8)), DPI)
    assert _black(bits, (0, 1050, W, H)) < 0.0005  # donde no hay letras no queda ni una mota
    assert abs(_black(bits) - _black(page_bits(_page(), DPI))) < 0.01


def test_las_letras_blancas_sobre_un_color_no_se_borran():
    slide = page_bits(_page(paper=125, ink=255), DPI)
    assert _black(slide, (0, 1050, W, H)) == 1 and 0.01 < 1 - _black(slide) < 0.2
    shaded = _page()  # un sombreado de tabla: liso, así que se queda en blanco y no se llena de puntos
    shaded.paste(200, (100, 1100, 1100, 1300))
    assert _black(page_bits(shaded, DPI), (100, 1100, 1100, 1300)) == 0


def test_una_imagen_minima_no_falla():
    assert page_bits(Image.new("RGB", (5, 3), "black"), 72).size == (5, 3)


def _pdf(path: Path, pages: int, size=(200, 280)) -> Path:
    with pikepdf.new() as pdf:
        for k in range(pages):
            pdf.add_blank_page(page_size=size)
            pdf.pages[-1].Contents = pdf.make_stream(f"0.{k % 9 + 1} g 20 {20 + k % 100} 80 80 re f".encode())
        pdf.save(path)
    return path


@needs_tiff
def test_las_paginas_no_se_acumulan_sin_comprimir(make_ctx, tmp_path, monkeypatch):
    waiting, real = [], desde_pdf._tiffcp

    def spy(sources, dst, compression, cwd):
        waiting.append(sum(1 for _ in cwd.glob("p0*.tif")))
        real(sources, dst, compression, cwd)

    monkeypatch.setattr(desde_pdf, "_tiffcp", spy)
    out = run("pdf-a-tiff", make_ctx("pdf-a-tiff", [_pdf(tmp_path / "largo.pdf", 60)], {"color": "gris", "dpi": 72}))
    assert max(waiting) <= desde_pdf.BATCH + 1
    with Image.open(out[0]["path"]) as img:
        assert img.n_frames == 60
        for k in (0, 17, 59):  # en su orden
            img.seek(k)
            assert abs(img.convert("L").getpixel((60, 280 - 60 - k % 100)) - 25.5 * (k % 9 + 1)) < 3


@needs_tiff
def test_un_tiff_demasiado_grande_va_en_partes(make_ctx, tmp_path, monkeypatch):
    monkeypatch.setattr(desde_pdf, "PART_BYTES", 1000)
    out = run("pdf-a-tiff", make_ctx("pdf-a-tiff", [_pdf(tmp_path / "largo.pdf", 40)], {"color": "gris", "dpi": 72}))
    parts = [o for o in out if o["name"].endswith(".tif")]
    assert [o["name"] for o in parts] == ["largo-1.tif", "largo-2.tif", "largo-3.tif"] and "3 partes" in parts[0]["note"]
    frames = []
    for o in parts:
        with Image.open(o["path"]) as img:
            frames.append(img.n_frames)
    assert frames == [16, 16, 8]


@needs_tiff
def test_una_sola_imagen_que_no_cabe_se_dice_sin_dibujar_nada(make_ctx, tmp_path, monkeypatch):
    monkeypatch.setattr(desde_pdf, "convert_color", lambda *a: pytest.fail("no debía dibujar"))
    with pytest.raises(ToolError) as err:
        run("pdf-a-tiff", make_ctx("pdf-a-tiff", [_pdf(tmp_path / "a.pdf", 80, (600, 800))], {"salida": "una_sola"}))
    assert err.value.detail == "stack_pixels:154>100"


@needs_tiff
def test_una_sola_imagen_en_blanco_y_negro_baja_la_resolucion_si_hace_falta(make_ctx, tmp_path):
    for pages, dpi in ((2, 300), (40, 144)):  # 40 páginas a 300 ppp serían 117 megapíxeles
        src = _pdf(tmp_path / f"{pages}.pdf", pages, (240, 700) if pages > 2 else (200, 280))
        with Image.open(run("pdf-a-tiff", make_ctx("pdf-a-tiff", [src], {"salida": "una_sola", "color": "bn"}))[0]["path"]) as img:
            assert round(img.info["dpi"][0]) == dpi and img.n_frames == 1


@needs_tiff
def test_resolucion_por_defecto_y_la_que_de_verdad_tiene(make_ctx, tmp_path):
    src = _pdf(tmp_path / "a.pdf", 1)
    for options, dpi in (({}, 144), ({"color": "bn"}, 300), ({"color": "bn", "dpi": 100}, 100)):
        with Image.open(run("pdf-a-tiff", make_ctx("pdf-a-tiff", [src], options))[0]["path"]) as img:
            assert round(img.info["dpi"][0]) == dpi and abs(img.width - 200 * dpi / 72) <= 1
            tones = img.convert("L")  # el papel, blanco y el recuadro, oscuro
            assert tones.getpixel((3, 3)) == 255 and tones.getpixel((60 * dpi // 72, 220 * dpi // 72)) < 30
    # Un cartel que no cabe a 600 ppp sale con los que caben, y el archivo dice esos: si no, se imprimiría a otro tamaño.
    poster = _pdf(tmp_path / "cartel.pdf", 1, (1700, 2400))
    with Image.open(run("pdf-a-tiff", make_ctx("pdf-a-tiff", [poster], {"color": "gris", "dpi": 600}))[0]["path"]) as img:
        assert abs(img.width / img.info["dpi"][0] * 72 - 1700) < 2


@needs_tiff
def test_cada_pagina_con_el_lzw_que_menos_ocupa(make_ctx, tmp_path):
    photo = Image.fromarray(_photo(900, 900).astype(np.uint8))
    assert desde_pdf._lzw(photo) == "lzw:2" and desde_pdf._lzw(_page()) == "lzw" and desde_pdf._lzw(photo.convert("1")) == "lzw"
    out = run("pdf-a-tiff", make_ctx("pdf-a-tiff", [_pdf(tmp_path / "a.pdf", 3)], {"multipagina": False}))
    with zipfile.ZipFile(out[0]["path"]) as zf:
        assert zf.namelist() == ["a-1.tif", "a-2.tif", "a-3.tif"]


def test_rasterizar_en_blanco_y_negro_va_en_g4(make_ctx, tmp_path):
    out = run("rasterizar-pdf", make_ctx("rasterizar-pdf", [_pdf(tmp_path / "a.pdf", 2)], {"color": "bn"}))
    with pikepdf.open(out[0]["path"]) as pdf:
        assert [round(float(v)) for v in pdf.pages[0].mediabox] == [0, 0, 200, 280]
        image = next(iter(pdf.pages[0].images.values()))
        assert image["/Filter"] in (pikepdf.Name.CCITTFaxDecode, pikepdf.Array([pikepdf.Name.CCITTFaxDecode])) and image["/Width"] == 834


# --- pdf-a-png, pdf-a-imagenes y convertir-desde-pdf (D-439) ---------------------------------------------------------


@pytest.mark.parametrize("tool,options,dpi,mode", [("pdf-a-png", {"color": "bn"}, 300, "1"), ("pdf-a-png", {}, 144, "RGB"),
                                                   ("pdf-a-imagenes", {"color": "bn", "formato": "jpg"}, 300, "1"),
                                                   ("pdf-a-imagenes", {"color": "bn", "dpi": 100}, 100, "1"), ("pdf-a-jpg", {}, 144, "RGB")])
def test_imagenes_de_paginas_con_la_resolucion_que_toca(make_ctx, tmp_path, tool, options, dpi, mode):
    with Image.open(run(tool, make_ctx(tool, [_pdf(tmp_path / "a.pdf", 1)], options))[0]["path"]) as img:
        assert (round(img.info["dpi"][0]), img.mode) == (dpi, mode) and abs(img.width - 200 * dpi / 72) <= 1


def test_la_pagina_en_blanco_y_negro_lleva_la_conversion_comun(make_ctx, tmp_path):
    src = tmp_path / "escaneo.pdf"
    _page(paper=205, ink=40).save(src, resolution=DPI)
    with Image.open(run("pdf-a-png", make_ctx("pdf-a-png", [src], {"color": "bn", "dpi": DPI}))[0]["path"]) as img:
        assert 0.01 < _black(img) < 0.2 and _black(img, (0, 1050, W, H)) == 0


def test_una_sola_imagen_centrada_y_del_tamano_que_cabe(make_ctx, tmp_path):
    with pikepdf.new() as pdf:
        for width in (100, 200):
            pdf.add_blank_page(page_size=(width, 100))
            pdf.pages[-1].Contents = pdf.make_stream(b"0 g 0 0 200 100 re f")
        pdf.save(tmp_path / "a.pdf")
    options = {"salida": "una_sola", "dpi": 72}
    with Image.open(run("pdf-a-png", make_ctx("pdf-a-png", [tmp_path / "a.pdf"], options))[0]["path"]) as img:
        assert img.size == (200, 200) and [img.getpixel((x, 50))[0] for x in (10, 60, 140, 190)] == [255, 0, 0, 255]
    long = _pdf(tmp_path / "b.pdf", 40, (240, 700))
    with Image.open(run("pdf-a-png", make_ctx("pdf-a-png", [long], {"salida": "una_sola", "color": "bn"}))[0]["path"]) as img:
        assert round(img.info["dpi"][0]) == 144
    for tool, dpi, detail in (("pdf-a-png", 600, "stack_pixels:467>100"), ("pdf-a-webp", 72, "stack_side:28000>16383")):
        with pytest.raises(ToolError) as err:
            run(tool, make_ctx(tool, [long], {"salida": "una_sola", "dpi": dpi}))
        assert err.value.detail == detail


def test_convertir_desde_pdf_deja_a_cada_formato_su_resolucion(make_ctx, tmp_path):
    src = _pdf(tmp_path / "a.pdf", 1)
    for options, dpi in (({"formato": "jpg"}, 144), ({"formato": "png", "color": "bn"}, 300)):
        with Image.open(run("convertir-desde-pdf", make_ctx("convertir-desde-pdf", [src], options))[0]["path"]) as img:
            assert round(img.info["dpi"][0]) == dpi
