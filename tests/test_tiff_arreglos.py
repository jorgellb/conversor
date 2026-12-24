"""TIFF con etiquetas mal escritas o con muestras que Pillow no conoce (D-418). Los mismos casos, en `client-tools/test/tiff.test.ts`."""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageSequence

from core.errors import ToolError
from core.filetype import detect
from contexto import make_ctx, run  # noqa: F401 - fixture compartida
from tools import tiff
from tools.base import open_image

FIXTURES = Path(__file__).parents[1] / "packages/client-tools/test/fixtures"
PIXELS = 10**8
RGB = np.array([[200, 50, 40], [40, 160, 70], [30, 60, 200], [128, 128, 128]], dtype=np.uint8)
TYPES = {2: "s", 3: "H", 4: "I", 5: "II", 16: "Q"}


def build(tags: dict[int, tuple[int, list[int] | bytes]], strips: list[bytes], order: str = "<", big: bool = False, sizes: list[int] | None = None) -> bytes:
    """Un TIFF (o BigTIFF) de una página, con las tiras detrás. `sizes`: los tamaños que se escriben, si no son los de verdad."""
    word, inline = ("Q", 8) if big else ("I", 4)
    kind = 16 if big else 4
    at = 16 if big else 8
    places = []
    for strip in strips:
        places.append(at)
        at += len(strip) + len(strip) % 2
    everything = {273: (kind, places), 279: (kind, sizes or [len(s) for s in strips]), **tags}
    count = struct.pack(order + ("Q" if big else "H"), len(everything))
    free = at + len(count) + len(everything) * (20 if big else 12) + inline
    entries = extra = b""
    for tag, (code, values) in sorted(everything.items()):
        raw = values if isinstance(values, bytes) else struct.pack(f"{order}{len(values)}{TYPES[code]}", *values)
        entries += struct.pack(order + "HH" + word, tag, code, len(values))
        if len(raw) > inline:
            entries += struct.pack(order + word, free + len(extra))
            extra += raw + b"\0" * (len(raw) % 2)
        else:
            entries += raw.ljust(inline, b"\0")
    head = (b"II" if order == "<" else b"MM") + (struct.pack(order + "HHHQ", 43, 8, 0, at) if big else struct.pack(order + "HI", 42, at))
    return head + b"".join(s + b"\0" * (len(s) % 2) for s in strips) + count + entries + struct.pack(order + word, 0) + extra


def page(width: int, height: int, bits: int, photometric: int, samples: int = 1, **more: tuple[int, list[int] | bytes]) -> dict:
    tags = {256: (3, [width]), 257: (3, [height]), 258: (3, [bits] * samples), 259: (3, [1]), 262: (3, [photometric]), 277: (3, [samples]), 278: (3, [height])}
    return tags | {int(k[1:]): v for k, v in more.items()}


def packed(values, bits: int) -> bytes:
    text = "".join(f"{int(v):0{bits}b}" for v in values)
    return bytes(int(text[i:i + 8].ljust(8, "0"), 2) for i in range(0, len(text), 8))


@pytest.fixture
def seen(tmp_path):
    """Lo que enseña `open_image`, la puerta de todas las herramientas, y de paso si el PDF también lo acepta."""

    def look(data: bytes, mode: str = "RGB") -> np.ndarray:
        path = tmp_path / "x.tif"
        path.write_bytes(data)
        pytest.importorskip("img2pdf")  # la imagen de modelos 3D no lo lleva, y usa el mismo lector
        from tools.pdf.imagen import image_blob

        assert image_blob(path, PIXELS)
        with open_image(path, PIXELS) as img:
            return np.asarray(img.convert(mode)).astype(int)

    return look


def printed(data: bytes, tmp_path: Path) -> np.ndarray:
    """La página del PDF, a un píxel por píxel. img2pdf copia el fax tal cual, sin pasar por Pillow."""
    path = tmp_path / "x.tif"
    path.write_bytes(data)
    pdfium = pytest.importorskip("pypdfium2")
    pytest.importorskip("img2pdf")
    from tools.pdf.imagen import image_blob, images_pdf

    pdf = pdfium.PdfDocument(images_pdf(image_blob(path, PIXELS)))
    with Image.open(path) as img:
        return np.asarray(pdf[0].render(scale=img.width / pdf[0].get_width()).to_pil().convert("RGB")).astype(int)


def near(got: np.ndarray, wanted, by: int = 1) -> bool:
    wanted = np.asarray(wanted).astype(int)
    return got.size == wanted.size and abs(got.reshape(wanted.shape) - wanted).max() <= by


@pytest.mark.parametrize("order", "<>")
def test_bigtiff_is_recognised_and_read_in_both_byte_orders(seen, tmp_path, order):
    data = build(page(4, 1, 8, 2, 3), [RGB.tobytes()], order, big=True)
    (tmp_path / "grande.tif").write_bytes(data)
    assert detect(tmp_path / "grande.tif", "tif").ext == "tiff"
    assert near(seen(data), RGB, 0)


def test_strips_with_size_zero_end_where_the_next_one_starts(seen):
    # Pillow no mira el tamaño de las tiras sin comprimir: esto guarda que siga siendo así tras el arreglo.
    rows = [bytes([10, 20, 30, 40]), bytes([50, 60, 70, 80])]
    data = build(page(4, 2, 8, 1) | {278: (3, [1])}, rows, sizes=[0, 0])
    assert near(seen(data, "L"), list(b"".join(rows)), 0)


def test_zero_sized_fax_strip_is_not_a_blank_page(seen, tmp_path):
    # Como los escáneres que comprimen en G4 y no apuntan el tamaño: salía la hoja en blanco.
    art = Image.new("1", (64, 32), 1)
    art.paste(0, (8, 8, 40, 24))
    art.save(tmp_path / "g4.tif", compression="group4")
    with Image.open(tmp_path / "g4.tif") as img:
        at, size, colour = (img.tag_v2[tag] for tag in (273, 279, 262))
    strip = (tmp_path / "g4.tif").read_bytes()[at[0]:at[0] + size[0]]
    data = build(page(64, 32, 1, colour) | {259: (3, [4])}, [strip], sizes=[0])
    assert near(seen(data, "L"), np.asarray(art.convert("L")), 0)
    assert near(printed(data, tmp_path), np.asarray(art.convert("RGB")), 0)


def test_palette_written_from_0_to_255_is_not_black(seen):
    table = np.zeros((3, 256), dtype=int)
    table[:, :4] = RGB.T
    data = build(page(4, 1, 8, 3, t320=(3, table.ravel().tolist())), [bytes(range(4))])
    assert near(seen(data), RGB)


def test_a_correct_palette_is_left_alone():
    table = np.zeros((3, 256), dtype=int)
    table[:, :4] = RGB.T.astype(int) * 257
    assert tiff.mended(build(page(4, 1, 8, 3, t320=(3, table.ravel().tolist())), [bytes(range(4))]), PIXELS) is None


@pytest.mark.parametrize("bits", [10, 12, 14])
@pytest.mark.parametrize("planar", [False, True])
def test_10_12_and_14_bits_per_channel(seen, bits, planar):
    values = np.rint(RGB * ((2**bits - 1) / 255)).astype(int)
    strips = [packed(values[:, k], bits) for k in range(3)] if planar else [packed(values.ravel(), bits)]
    assert near(seen(build(page(4, 1, bits, 2, 3, t284=(3, [2 if planar else 1])), strips)), RGB)


@pytest.mark.parametrize("order", "<>")
def test_16_bit_planes_without_compression_are_not_noise(seen, order):
    planes = [(RGB[:, k].astype(np.uint16) * 257).astype(order + "u2").tobytes() for k in range(3)]
    assert near(seen(build(page(4, 1, 16, 2, 3, t284=(3, [2])), planes, order)), RGB)


@pytest.mark.parametrize("order", "<>")
@pytest.mark.parametrize("planar", [False, True])
@pytest.mark.parametrize("tiled", [False, True])
def test_compressed_10_bit_strips_and_tiles(seen, order, planar, tiled):
    art = np.zeros((40, 50, 3), dtype=int)
    art[:20], art[20:, :25] = (1023, 200, 0), (0, 500, 1023)
    wide, rows = (16, 16) if tiled else (50, 15)
    padded = np.pad(art, ((0, 8), (0, 14 if tiled else 0), (0, 0)))
    strips = []
    for some in [padded[..., [k]] for k in range(3)] if planar else [padded]:
        for top in range(0, 40, rows):
            for left in range(0, 50, wide):
                block = some[top:top + rows if tiled else min(top + rows, 40), left:left + wide]
                strips.append(zlib.compress(b"".join(packed(line.ravel(), 10) for line in block)))
    tags = page(50, 40, 10, 2, 3, t284=(3, [2 if planar else 1])) | {259: (3, [8]), 278: (3, [15])}
    if not tiled:
        assert near(seen(build(tags, strips, order)), np.rint(art * (255 / 1023)))
        return
    del tags[278]
    whole = build(tags | {322: (3, [16]), 323: (3, [16])}, strips, order)  # las teselas, apuntadas como tiras
    assert near(seen(whole), np.rint(art * (255 / 1023)))


def test_heights_with_no_data_go_from_minimum_to_maximum_and_leave_the_gaps_white(seen):
    raw = np.array([-9999, 500, 1000, 1500], dtype="<f4").tobytes()
    data = build(page(4, 1, 32, 1, t339=(3, [3]), t42113=(2, b"-9999\0")), [raw])
    assert near(seen(data, "L"), [255, 0, 128, 255])


@pytest.mark.parametrize("order", "<>")
def test_colour_floats_and_photoshop_predictor(seen, order):
    values = np.array([[0.2, 0.4, 0.6], [1, 0, 0.8]], dtype=">f4")
    wanted = [[51, 102, 153], [255, 0, 204]]
    tags = page(2, 1, 32, 2, 3, t339=(3, [3] * 3))
    assert near(seen(build(tags, [values.astype(order + "f4").tobytes()], order)), wanted)
    # Los bytes de cada número por planos, primero los de más peso, y cada uno como diferencia con el del canal anterior.
    planes = values.view(np.uint8).reshape(6, 4).T.reshape(-1)
    stored = planes.copy()
    stored[3:] = planes[3:] - planes[:-3]
    assert near(seen(build(tags | {317: (3, [3])}, [stored.tobytes()], order)), wanted)


def test_premultiplied_grey_with_transparency_reaches_the_pdf(seen):
    data = build(page(2, 1, 8, 1, 2, t338=(3, [1])), [bytes([100, 200, 0, 0])])
    assert near(seen(data, "LA")[0, 0], [127, 200], 1)


def test_every_page_is_kept_and_only_the_odd_one_changes(tmp_path):
    first = build(page(4, 1, 8, 2, 3), [RGB.tobytes()])
    values = np.rint(RGB * (1023 / 255)).astype(int)
    second = build(page(4, 1, 10, 2, 3), [packed(values.ravel(), 10)])
    # Se encadenan: el índice de la segunda se escribe detrás de la primera, con los sitios corridos.
    pages, _ = tiff._pages(first)
    more, _ = tiff._pages(second)
    more[0].put(273, more[0].number(273) + len(first))
    joined = tiff._written([first, second], pages + more)
    (tmp_path / "dos.tif").write_bytes(joined)
    with open_image(tmp_path / "dos.tif", PIXELS) as img:
        shown = [np.asarray(frame.convert("RGB")).astype(int) for frame in ImageSequence.Iterator(img)]
    assert len(shown) == 2 and all(near(s, RGB) for s in shown)


@pytest.mark.parametrize("name", ["rgb-jpeg.tif", "jpeg-antiguo.tif"])
def test_rgb_jpeg_and_old_windows_imaging_jpeg(seen, name):
    shown = seen((FIXTURES / name).read_bytes())
    assert near(shown[[8, 8, 24, 24], [8, 24, 8, 24]], [[200, 30, 30], [30, 160, 60], [40, 60, 200], [255, 255, 255]], 3)


def test_ordinary_files_are_not_touched(tmp_path):
    for mode, more in (("RGB", {}), ("L", {"compression": "tiff_lzw"}), ("1", {"compression": "group4"}), ("CMYK", {}), ("P", {}), ("I;16", {}), ("F", {})):
        Image.new(mode, (20, 10)).save(tmp_path / "x.tif", **more)
        assert tiff.mended((tmp_path / "x.tif").read_bytes(), PIXELS) is None, mode


@pytest.mark.filterwarnings("ignore::UserWarning")
def test_damaged_files_never_raise_anything_but_the_known_error(tmp_path):
    values = np.rint(RGB * (1023 / 255)).astype(int)
    whole = build(page(4, 1, 10, 2, 3), [packed(values.ravel(), 10)])
    rng = np.random.default_rng(418)
    path = tmp_path / "x.tif"
    for k in range(300):
        broken = bytearray(whole[: rng.integers(8, len(whole))] if k % 3 == 0 else whole)
        for at in rng.integers(4, len(broken), 3):
            broken[at] = rng.integers(256)
        path.write_bytes(broken)
        try:
            with open_image(path, 10**6) as img:
                img.load()
        except (ToolError, OSError, ValueError, SyntaxError):
            pass


def test_a_huge_measure_is_not_expanded_in_memory():
    data = build(page(60000, 60000, 10, 2, 3), [b"\0" * 8])
    assert tiff.mended(data, 10**7) is None


def test_many_pages_pointing_to_the_same_data_do_not_fill_the_memory():
    data = build(page(1000, 1000, 10, 2, 3), [b"\0" * 8])
    pages, _ = tiff._pages(data)
    joined = tiff._written([data], pages * 500)
    assert len(tiff.mended(joined, 10**7)) < 50 * 10**6  # sin límite, 1,5 GB


@pytest.mark.parametrize(("wide", "rows"), [(0, 16), (16, 0), (1, 1)])
def test_impossible_tiles_are_left_to_pillow(wide, rows):
    tags = page(2000, 2000, 10, 2, 3) | {322: (4, [wide]), 323: (4, [rows]), 324: (4, [8] * 4), 325: (4, [8] * 4)}
    assert tiff.mended(build(tags, [b"\0" * 8]), 10**7) is None
    if wide == rows:  # cuatro millones de teselas de un píxel
        tags |= {256: (4, [2000]), 257: (4, [2000]), 324: (4, [8] * 4_000_000), 325: (4, [8] * 4_000_000)}
        assert tiff.mended(build(tags, [b"\0" * 8]), 10**7) is None


def test_a_large_compressed_12_bit_photo_fits(tmp_path):
    # 48 megapíxeles son 216 MB de datos: más que el límite que Pillow pone por su cuenta, y dentro del nuestro.
    line = packed([4095, 0, 2048] * 2, 12)
    strips = [zlib.compress(line * 4000 * 100, 1)] * 60
    tags = page(8000, 6000, 12, 2, 3) | {259: (3, [8]), 278: (3, [100])}
    fixed = tiff.mended(build(tags, strips), PIXELS)
    (tmp_path / "grande.tif").write_bytes(fixed)
    with open_image(tmp_path / "grande.tif", PIXELS) as img:
        assert img.size == (8000, 6000) and img.getpixel((7999, 5999)) == (255, 0, 128)


def test_photoshop_layers_are_not_copied():
    values = np.rint(RGB * (1023 / 255)).astype(int)
    data = build(page(4, 1, 10, 2, 3) | {37724: (2, b"8BIM" * 500_000)}, [packed(values.ravel(), 10)])
    assert len(tiff.mended(data, PIXELS)) < len(data) + 1000


@pytest.mark.parametrize("tool", ["tiff-a-pdf", "convertir-a-pdf", "imagen-a-texto", "imagen-a-stl"])
def test_every_worker_that_opens_a_tiff_can_mend_it(make_ctx, tmp_path, tool):  # noqa: F811
    """Dentro de cada imagen (scripts/test_en_imagen.sh): a la de PDF, la de Office y la de OCR les faltaba numpy."""
    art = Image.new("L", (600, 200), 255)
    ImageDraw.Draw(art).text((40, 60), "FACTURA 1234", fill=0, font_size=60)
    values = np.repeat(np.asarray(art).astype(int)[..., None], 3, 2) * 1023 // 255
    (tmp_path / "diez.tiff").write_bytes(build(page(600, 200, 10, 2, 3), [b"".join(packed(line.ravel(), 10) for line in values)]))
    assert run(tool, make_ctx(tool, [tmp_path / "diez.tiff"]))


@pytest.mark.parametrize("gap", [-9999, np.nan])
def test_gaps_in_a_height_map_do_not_flatten_the_relief(make_ctx, tmp_path, gap):  # noqa: F811
    trimesh = pytest.importorskip("trimesh")
    y, x = np.mgrid[0:40, 0:60]
    heights = (800 + 300 * np.sin(x / 9) * np.cos(y / 7)).astype("<f4")
    tops = []
    for name, some in (("sin.tif", heights), ("con.tif", np.where((x < 8) & (y < 8), np.float32(gap), heights))):
        tags = page(60, 40, 32, 1, t339=(3, [3])) | ({42113: (2, f"{gap}\0".encode())} if name == "con.tif" else {})
        (tmp_path / name).write_bytes(build(tags, [some.astype("<f4").tobytes()]))
        ctx = make_ctx("mapa-de-alturas-a-stl", [tmp_path / name])
        run("mapa-de-alturas-a-stl", ctx)
        points = np.asarray(trimesh.load(next(ctx.out.glob("*.stl"))).vertices)
        tops.append(np.percentile(points[points[:, 0] > points[:, 0].max() * 0.25, 2], [60, 75, 90, 100]))
    assert np.ptp(tops[0]) > 1 and np.allclose(tops[0], tops[1], atol=0.03 * tops[0].max())
