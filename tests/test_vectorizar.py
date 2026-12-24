"""png-a-svg y jpg-a-svg (7.11, D-99): lo que se ve en el SVG es lo que había en la imagen. Las pruebas pintan el SVG con Pillow
(solo lo que escribe la herramienta: trazados rellenos, grupos con opacidad y escala) y lo comparan con el original."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

pytest.importorskip("vtracer")
np = pytest.importorskip("numpy")

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from contexto import make_ctx, run  # noqa: F401  (fixture)

BLUE, ORANGE, INK, RED = (20, 90, 200), (240, 150, 20), (30, 30, 30), (200, 30, 40)


def _polygons(d: str) -> list[list[tuple[float, float]]]:
    out, x, y, i, command = [], 0.0, 0.0, 0, ""
    tokens = re.findall(r"[A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)", d)
    while i < len(tokens):
        if tokens[i].isalpha():
            command, i = tokens[i], i + 1
            if command in "Zz":
                x, y = out[-1][0]
                continue
        size = {"M": 2, "L": 2, "C": 6, "H": 1, "V": 1}[command.upper()]
        values, i = [float(t) for t in tokens[i:i + size]], i + size
        rel = command.islower()
        if command.upper() == "H":
            values = [values[0], 0.0 if rel else y]
        elif command.upper() == "V":
            values = [0.0 if rel else x, values[0]]
        pts = [(a + x * rel, b + y * rel) for a, b in zip(values[::2], values[1::2])]
        if command.upper() == "M":
            out.append([pts[0]])
            command = "l" if rel else "L"
        elif command.upper() == "C":
            for n in range(1, 13):
                t = n / 12
                w = ((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3)
                out[-1].append(tuple(sum(k * p[axis] for k, p in zip(w, [(x, y), *pts])) for axis in (0, 1)))
        else:
            out[-1].append(pts[0])
        x, y = pts[-1]
    return out


def paint(svg: Path, ground=(255, 255, 255)) -> Image.Image:
    """El SVG a su tamaño, sobre un color de fondo."""
    root = ET.fromstring(svg.read_text(encoding="utf-8"))
    width, height = float(root.get("width")), float(root.get("height"))
    # Sin viewBox, las unidades son píxeles (como lo pinta un navegador).
    left, top, w, h = [float(v) for v in root.get("viewBox", f"0 0 {width} {height}").split()]
    zoom = 3
    size = (round(width * zoom), round(height * zoom))
    canvas = Image.new("RGB", size, ground)

    def walk(node, mx, my, k, opacity):
        for child in node:
            move = re.search(r"translate\(([-\d.]+)[ ,]+([-\d.]+)\)", child.get("transform", ""))
            grow = re.search(r"scale\(([-\d.]+)\)", child.get("transform", ""))
            cx, cy = (mx + k * float(move[1]), my + k * float(move[2])) if move else (mx, my)
            ck = k * float(grow[1]) if grow else k
            shade = opacity * float(child.get("opacity", 1))
            if child.tag.endswith("}g"):
                walk(child, cx, cy, ck, shade)
                continue
            edges = []
            for points in _polygons(child.get("d")):
                pts = (np.array(points) * ck + (cx - left, cy - top)) * (size[0] / w, size[1] / h)
                edges.append(np.hstack([pts, np.roll(pts, -1, axis=0)]))
            x0, y0, x1, y1 = np.vstack(edges).T
            box = [max(0, int(x0.min()) - 1), max(0, int(y0.min()) - 1), min(size[0], int(x0.max()) + 2), min(size[1], int(y0.max()) + 2)]
            if box[0] >= box[2] or box[1] >= box[3]:
                continue
            # Par-impar con el centro de cada píxel: cada lado cambia lo que queda a su derecha en las filas que cruza.
            start, end = (np.ceil(f(y0, y1) - 0.5).astype(int).clip(box[1], box[3]) for f in (np.minimum, np.maximum))
            edge = np.repeat(np.arange(len(x0)), end - start)
            rows = np.arange(len(edge)) - np.repeat(np.cumsum(end - start) - (end - start), end - start) + start[edge]
            cols = np.ceil(x0[edge] + (rows + 0.5 - y0[edge]) * (x1 - x0)[edge] / (y1 - y0)[edge] - 0.5).clip(box[0], box[2]).astype(int)
            crossings = np.zeros((box[3] - box[1], box[2] - box[0] + 1), np.int32)
            np.add.at(crossings, (rows - box[1], cols - box[0]), 1)
            mask = Image.fromarray((np.cumsum(crossings, axis=1)[:, :-1] % 2 * round(255 * shade)).astype(np.uint8))
            canvas.paste(child.get("fill"), tuple(box), mask)

    walk(root, 0.0, 0.0, 1.0, 1.0)
    return canvas.resize((round(width), round(height)), Image.Resampling.BOX)


def wrong(a: Image.Image, b: Image.Image) -> float:
    """Parte de los píxeles que se ven claramente de otro color."""
    diff = np.abs(np.asarray(a.convert("RGB")).astype(int) - np.asarray(b.convert("RGB")).astype(int)).max(axis=2)
    return float((diff > 90).mean())


def on(img: Image.Image, ground=(255, 255, 255)) -> Image.Image:
    base = Image.new("RGBA", img.size, (*ground, 255))
    base.alpha_composite(img.convert("RGBA"))
    return base.convert("RGB")


def logo(width: int, ground=(0, 0, 0, 0)) -> Image.Image:
    """Un logotipo suavizado: un anillo, un triángulo encima, un nombre y una línea de letra pequeña."""
    big = Image.new("RGBA", (1600, 640), ground)
    d = ImageDraw.Draw(big)
    d.ellipse((40, 80, 520, 560), fill=BLUE)
    d.ellipse((160, 200, 400, 440), fill=ground)
    d.polygon([(280, 20), (180, 240), (380, 240)], fill=ORANGE)
    d.text((580, 150), "Acme", font=ImageFont.load_default(300), fill=INK)
    d.text((590, 470), "TALLERES Y REPUESTOS", font=ImageFont.load_default(76), fill=RED)
    return big.resize((width, width * 640 // 1600), Image.Resampling.LANCZOS)


def trace(make_ctx, tmp_path, img: Image.Image, name: str, options: dict | None = None, **save) -> tuple[Path, str | None]:
    src = tmp_path / name
    img.save(src, **save)
    tool = "png-a-svg" if name.endswith(".png") else "jpg-a-svg"
    out = run(tool, make_ctx(tool, [src], options))
    return Path(out[0]["path"]), out[0].get("note")


def fills(svg: Path) -> set[str]:
    return {f.upper() for f in re.findall(r'fill="(#[0-9A-Fa-f]{6})"', svg.read_text(encoding="utf-8"))}


def test_transparent_logo_keeps_its_shapes_colours_and_background(make_ctx, tmp_path):
    img = logo(400)
    svg, note = trace(make_ctx, tmp_path, img, "logo.png")
    assert note is None
    # Sobre dos fondos: lo transparente sigue transparente y las letras pequeñas no se rompen.
    assert wrong(paint(svg), on(img)) < 0.006
    assert wrong(paint(svg, (60, 160, 90)), on(img, (60, 160, 90))) < 0.006
    # Cuatro tintas, y no las decenas de tonos intermedios del suavizado.
    assert len(fills(svg)) == 4
    assert min(np.abs(np.array(BLUE) - [int(f[i:i + 2], 16) for i in (1, 3, 5)]).max() for f in fills(svg)) <= 3


def test_dirty_jpeg_logo_comes_out_clean_on_pure_white(make_ctx, tmp_path):
    img = on(logo(400, (255, 255, 255, 255)))
    svg, _ = trace(make_ctx, tmp_path, img, "logo.jpg", quality=60)
    assert "#FFFFFF" in fills(svg) and len(fills(svg)) <= 6
    assert wrong(paint(svg), img) < 0.012
    assert svg.stat().st_size < 20_000


def test_the_svg_has_the_size_of_the_image_and_scales(make_ctx, tmp_path):
    root = ET.fromstring(trace(make_ctx, tmp_path, logo(300), "logo.png")[0].read_text(encoding="utf-8"))
    assert (root.get("width"), root.get("height")) == ("300", "120")
    left, top, w, h = [float(v) for v in root.get("viewBox").split()]
    assert w / h == pytest.approx(300 / 120)


def test_small_transparent_areas_are_not_filled_with_black(make_ctx, tmp_path):
    img = Image.new("RGBA", (300, 200), (*ORANGE, 255))
    img.paste((0, 0, 0, 0), (130, 80, 170, 120))  # un agujero
    svg, _ = trace(make_ctx, tmp_path, img, "placa.png")
    assert paint(svg, (0, 255, 0)).getpixel((150, 100)) == (0, 255, 0)


def test_soft_shadow_and_translucent_shapes_stay_translucent(make_ctx, tmp_path):
    shadow = Image.new("RGBA", (300, 200), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((70, 60, 240, 150), 12, fill=(0, 0, 0, 130))
    shadow = shadow.filter(ImageFilter.GaussianBlur(9))
    card = Image.new("RGBA", (300, 200), (0, 0, 0, 0))
    ImageDraw.Draw(card).rounded_rectangle((60, 50, 230, 140), 12, fill=(*BLUE, 255))
    shadow.alpha_composite(card)
    svg, _ = trace(make_ctx, tmp_path, shadow, "tarjeta.png")
    assert wrong(paint(svg), on(shadow)) < 0.01
    diff = np.abs(np.asarray(paint(svg)).astype(int) - np.asarray(on(shadow)).astype(int)).max(axis=2)
    assert np.percentile(diff, 98) < 45  # la sombra, gris como estaba, no una mancha negra
    glass = Image.new("RGBA", (300, 200), (0, 0, 0, 0))
    ImageDraw.Draw(glass).ellipse((60, 20, 220, 180), fill=(230, 40, 40, 128))
    svg, _ = trace(make_ctx, tmp_path, glass, "cristal.png")
    r, g, b = paint(svg).getpixel((140, 100))
    assert abs(r - 242) < 8 and abs(g - 147) < 8 and abs(b - 147) < 8


def test_one_pixel_lines_do_not_vanish(make_ctx, tmp_path):
    plan = Image.new("RGB", (800, 500), "white")
    d = ImageDraw.Draw(plan)
    d.rectangle((60, 50, 700, 430), outline="black")
    d.line((60, 240, 700, 240), fill="black")
    d.line((60, 50, 700, 430), fill="black")
    svg, _ = trace(make_ctx, tmp_path, plan, "plano.png")
    dark = np.asarray(paint(svg).convert("L")) < 170
    assert dark[239:242, 100:690].any(axis=0).mean() > 0.97
    assert dark[80:400, 58:63].any(axis=1).mean() > 0.97
    diagonal = [dark[50 + round(380 * t) - 2:50 + round(380 * t) + 3, 60 + round(640 * t)].any() for t in np.linspace(0.05, 0.95, 200)]
    assert np.mean(diagonal) > 0.95


def test_pixel_art_keeps_every_pixel(make_ctx, tmp_path):
    rng = np.random.default_rng(3)
    palette = np.array([(90, 50, 20), (250, 200, 160), (40, 80, 200), (0, 0, 0), (255, 255, 255)], np.uint8)
    img = Image.fromarray(palette[rng.integers(0, 5, (16, 16))])
    svg, _ = trace(make_ctx, tmp_path, img, "sprite.png", {"trazado": "pixeles"})
    assert wrong(paint(svg), img) == 0


def test_black_and_white_finds_the_ink_whatever_its_tone(make_ctx, tmp_path):
    def black(img, name, **save):
        svg, note = trace(make_ctx, tmp_path, img, name, {"colores": "blanco_y_negro"}, **save)
        assert fills(svg) <= {"#000000"}
        return np.asarray(paint(svg).convert("L")) < 128, note

    # Un logotipo naranja y azul: todo es tinta, también lo claro.
    dark, _ = black(on(logo(400)), "color.png")
    assert dark[40, 70] and dark[90, 20]
    # Una firma a lápiz floja, fotografiada.
    pencil = Image.new("RGB", (500, 200), (242, 240, 236))
    ImageDraw.Draw(pencil).line([(40, 150), (120, 40), (180, 160), (260, 50), (330, 150), (460, 90)], fill=(168, 168, 172), width=5)
    dark, _ = black(pencil, "firma.jpg", quality=80)
    assert 0.02 < dark.mean() < 0.12
    # Una hoja con la sombra de quien la fotografía: el papel sigue blanco.
    light = np.linspace(1.0, 0.42, 600)[None, :, None] * np.linspace(1.0, 0.85, 400)[:, None, None]
    page = Image.new("RGB", (600, 400), "white")
    for row in range(9):
        ImageDraw.Draw(page).text((40, 30 + row * 40), "Entregado en mano al destinatario", font=ImageFont.load_default(26), fill=(25, 25, 25))
    shaded = Image.fromarray((np.asarray(page) * light).round().astype(np.uint8))
    dark, _ = black(shaded, "hoja.jpg", quality=85)
    assert (dark != (np.asarray(page.convert("L")) < 128)).mean() < 0.03


def test_white_logo_on_transparent_is_not_an_empty_svg(make_ctx, tmp_path):
    img = Image.new("RGBA", (300, 120), (0, 0, 0, 0))
    ImageDraw.Draw(img).ellipse((20, 10, 120, 110), fill=(255, 255, 255, 255))
    svg, note = trace(make_ctx, tmp_path, img, "blanco.png", {"colores": "blanco_y_negro"})
    assert paint(svg).getpixel((70, 60)) == (0, 0, 0) and "silueta" in note
    svg, note = trace(make_ctx, tmp_path, img, "blanco2.png")
    assert paint(svg, (0, 90, 0)).getpixel((70, 60)) == (255, 255, 255) and note is None


def test_nothing_to_draw_is_said(make_ctx, tmp_path):
    empty = Image.new("RGBA", (80, 60), (0, 0, 0, 0))  # vtracer se cae aquí con un pánico que ni siquiera es una Exception
    for options in ({}, {"colores": "blanco_y_negro"}, {"trazado": "pixeles"}):
        svg, note = trace(make_ctx, tmp_path, empty, "vacia.png", options)
        assert "<path" not in svg.read_text(encoding="utf-8") and "no hay nada que dibujar" in note
    svg, note = trace(make_ctx, tmp_path, Image.new("RGB", (1, 1), BLUE), "punto.png")
    assert note is None and fills(svg) == {"#145AC8"}


def test_photo_says_it_is_an_illustration_and_stays_small(make_ctx, tmp_path, monkeypatch):
    from tools.media import vectorizar

    rng = np.random.default_rng(5)
    field = Image.fromarray(rng.integers(0, 256, (20, 30, 3), np.uint8)).resize((1800, 1200), Image.Resampling.BICUBIC)
    photo = Image.fromarray(np.clip(np.asarray(field).astype(int) + rng.integers(-6, 7, (1200, 1800, 1)), 0, 255).astype(np.uint8))
    svg, note = trace(make_ctx, tmp_path, photo, "foto.jpg", quality=90)
    root = ET.fromstring(svg.read_text(encoding="utf-8"))
    assert (root.get("width"), root.get("height")) == ("1800", "1200") and "1200×800" in note and "ilustración de" in note
    diff = np.abs(np.asarray(paint(svg)).astype(int) - np.asarray(photo).astype(int)).mean()
    assert diff < 18
    # Con tanta textura pasaría de 4 MB: se ha repetido con menos matices.
    assert svg.stat().st_size < 3_000_000
    monkeypatch.setitem(vectorizar.HEAVY, "medio", 10**9)
    assert trace(make_ctx, tmp_path, photo, "foto2.jpg", quality=90)[0].stat().st_size > 3_500_000


def test_low_detail_removes_specks_without_inventing_colours(make_ctx, tmp_path):
    img = Image.new("RGB", (900, 600), "white")
    d = ImageDraw.Draw(img)
    d.ellipse((200, 100, 600, 500), fill=BLUE)
    d.rectangle((640, 200, 820, 400), fill=ORANGE)
    rng = np.random.default_rng(9)
    for x, y in rng.integers((10, 10), (190, 590), (60, 2)):
        d.rectangle((x, y, x + 1, y + 1), fill=INK)
    svg, _ = trace(make_ctx, tmp_path, img, "motas.png", {"detalle": "bajo"})
    assert fills(svg) == {"#FFFFFF", "#145AC8", "#F09614"}
    svg, _ = trace(make_ctx, tmp_path, img, "motas2.png", {"detalle": "alto"})
    assert "#1E1E1E" in fills(svg)
