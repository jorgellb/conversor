"""quitar-fondo (D-422): el borde lo deciden los colores de la foto, y una foto de móvil cabe en la memoria del worker.

El modelo de verdad se prueba en `test_imagenes_servidor.py` (hay que descargarlo). Aquí contesta uno de mentira con lo que
daría: la figura en 320 × 320 puntos, sin pelos ni detalle.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

from contexto import make_ctx, run  # noqa: F401 - fixture compartida
from tools.media import fondo, recorte

SKIN, SKY = (150, 60, 30), (90, 150, 220)


class Pretend:
    side = 320

    def __init__(self, truth: Image.Image):
        self.truth, self.asked = truth, []

    def __call__(self, img):
        self.asked.append(img.size)
        # Solo sabe contestar por la foto entera: por su zona, según las proporciones, contesta el recorte de la figura.
        seen = self.truth if len(self.asked) == 1 else self.truth.crop(self.zone)
        body = seen.filter(ImageFilter.MinFilter(9)).filter(ImageFilter.MaxFilter(9))  # sin pelos
        return np.asarray(body.resize((320, 320), Image.LANCZOS), np.float32) / 255


def hairy(size=(900, 700), centre=(450, 380), radius=190, hairs=70) -> tuple[Image.Image, Image.Image]:
    """Una cabeza con pelos de dos puntos sobre un cielo con nubes, y su recorte exacto."""
    rng = np.random.default_rng(3)
    k = 3
    truth = Image.new("L", (size[0] * k, size[1] * k), 0)
    draw = ImageDraw.Draw(truth)
    cx, cy, r = centre[0] * k, centre[1] * k, radius * k
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
    for angle in rng.uniform(np.pi * 1.1, np.pi * 1.9, hairs):
        reach = r * rng.uniform(1.03, 1.06)
        draw.line((cx + np.cos(angle) * r * 0.9, cy + np.sin(angle) * r * 0.9, cx + np.cos(angle) * reach, cy + np.sin(angle) * reach),
                  fill=255, width=2 * k)
    truth = truth.resize(size, Image.LANCZOS)
    clouds = Image.fromarray(rng.integers(0, 255, (7, 9), np.uint8).astype(np.uint8), "L").resize(size, Image.BICUBIC)
    sky = Image.composite(Image.new("RGB", size, (150, 190, 235)), Image.new("RGB", size, SKY), clouds)
    return Image.composite(Image.new("RGB", size, SKIN), sky, truth), truth


def errors(cut: Image.Image, truth: Image.Image) -> tuple[float, float]:
    """Cuánto falla en el borde la opacidad, y cuánto el color sobre negro (lo que se cuela del fondo), en tantos por uno."""
    real, got = np.asarray(truth, np.float32) / 255, np.asarray(cut, np.float32) / 255
    near = np.asarray(truth.filter(ImageFilter.MaxFilter(15)), np.int16) - np.asarray(truth.filter(ImageFilter.MinFilter(15)), np.int16) > 20
    colour = np.abs(got[..., 3:] * got[..., :3] - real[..., None] * np.array(SKIN, np.float32) / 255).mean(-1)
    return float(np.abs(got[..., 3] - real)[near].mean()), float(colour[near].mean())


def test_hair_is_kept_and_does_not_bring_the_sky_with_it():
    photo, truth = hairy()
    opacity, colour = errors(recorte.cut_out(Pretend(truth), photo), truth)
    assert opacity < 0.03 and colour < 0.013
    plain, tinted = errors(recorte.cut_out(Pretend(truth), photo, fine=False), truth)
    assert opacity < plain * 0.6 and colour < tinted * 0.7
    hard = photo.convert("RGBA")  # el recorte de tijera que salía antes
    hard.putalpha(Image.fromarray((Pretend(truth)(photo) > 0.5).astype(np.uint8) * 255, "L").resize(photo.size))
    assert opacity < errors(hard, truth)[0] / 2 and colour < errors(hard, truth)[1] / 2


def test_where_colours_do_not_decide_the_model_does():
    """Un neumático negro sobre su sombra: figura y fondo iguales, sin un borde que seguir."""
    truth = Image.new("L", (600, 600), 0)
    ImageDraw.Draw(truth).rectangle((150, 150, 450, 450), fill=255)
    photo = Image.new("RGB", (600, 600), (30, 30, 30))
    alpha = np.asarray(recorte.cut_out(Pretend(truth), photo).getchannel("A"), np.int16)
    assert np.abs(alpha - np.asarray(truth, np.int16))[140:460, 140:460].mean() < 12
    assert alpha[:120].max() == 0 and alpha[200:400, 200:400].min() == 255


def test_the_strips_of_a_big_photo_do_not_show(monkeypatch):
    photo, truth = hairy((2400, 1800), (1200, 1000), 600)
    monkeypatch.setattr(recorte, "WORK_PIXELS", 200_000)
    whole = np.asarray(recorte.cut_out(Pretend(truth), photo), np.int16)
    monkeypatch.setattr(recorte, "STRIP_PIXELS", 60_000)
    assert np.abs(np.asarray(recorte.cut_out(Pretend(truth), photo), np.int16) - whole).max() <= 1
    assert errors(Image.fromarray(whole.astype(np.uint8), "RGBA"), truth)[0] < 0.04


def small_figure() -> tuple[Image.Image, Pretend]:
    photo, truth = hairy((1600, 1200), (400, 500), 150)
    model = Pretend(truth)
    box = recorte._pixels(recorte._around(model(photo), 0.5, 0.12), recorte._reduced(photo, recorte.LOOK_PIXELS).size)
    k = photo.width / recorte._reduced(photo, recorte.LOOK_PIXELS).width
    model.zone, model.asked = tuple(round(v * k) for v in box), []
    return photo, model


def test_a_small_figure_is_looked_at_twice():
    photo, model = small_figure()
    alpha = np.asarray(recorte.cut_out(model, photo).getchannel("A"), np.int16)
    assert len(model.asked) == 2 and model.asked[1][0] < 900
    assert np.abs(alpha - np.asarray(model.truth, np.int16)).mean() < 1


def test_a_second_look_that_sees_something_else_is_ignored():
    photo, model = small_figure()
    model.zone = (900, 100, 1300, 500)  # solo cielo
    alpha = np.asarray(recorte.cut_out(model, photo).getchannel("A"), np.int16)
    assert len(model.asked) == 2
    assert np.abs(alpha - np.asarray(model.truth, np.int16)).mean() < 2


@pytest.fixture
def tool(make_ctx, tmp_path, monkeypatch):
    def use(photo: Image.Image, truth: Image.Image, options: dict, name="foto.png", **save) -> tuple[dict, Image.Image]:
        monkeypatch.setattr(fondo, "loaded_model", lambda settings: Pretend(truth))
        photo.save(tmp_path / name, **save)
        entry = run("quitar-fondo", make_ctx("quitar-fondo", [tmp_path / name], options))[0]
        return entry, Image.open(entry["path"])

    return use


def test_crop_and_colour(tool):
    photo, truth = hairy()
    box = truth.point(lambda v: 255 if v > 20 else 0).getbbox()
    _, cropped = tool(photo, truth, {"recortar": True})
    assert cropped.mode == "RGBA"
    for side, real in zip(cropped.size, (box[2] - box[0], box[3] - box[1])):
        assert real < side < real * 1.09
    _, green = tool(photo, truth, {"fondo": "color", "color": "#00FF00"})
    assert green.mode == "RGB" and green.size == photo.size and green.getpixel((5, 5)) == (0, 255, 0)
    entry, white = tool(photo, truth, {"formato": "jpg", "recortar": True})
    assert "#FFFFFF" in entry["note"] and min(white.getpixel((1, 1))) > 250
    # Sin el azul del cielo alrededor de la cabeza: sobre blanco, nada es más azul que rojo.
    dots = np.asarray(white, np.int16)
    assert (dots[..., 2] - dots[..., 0]).max() < 25


def test_a_webp_that_does_not_fit_is_a_png(tool, monkeypatch):
    photo, truth = hairy()
    assert tool(photo, truth, {"formato": "webp"})[1].format == "WEBP"
    monkeypatch.setattr(fondo, "WEBP_SIDE", 800)
    entry, cut = tool(photo, truth, {"formato": "webp"})
    assert cut.format == "PNG" and entry["name"].endswith(".png") and "PNG" in entry["note"] and cut.getpixel((5, 5))[3] == 0


def test_what_was_already_transparent_stays_so(tool):
    """Un logotipo blanco sobre transparente: el modelo lo tiene que poder ver, y no sale un recuadro."""
    truth = Image.new("L", (400, 300), 0)
    ImageDraw.Draw(truth).ellipse((100, 50, 300, 250), fill=255)
    logo = Image.new("RGBA", (400, 300), (255, 255, 255, 0))
    logo.paste((255, 255, 255, 255), mask=truth)
    seen = fondo._backed(logo)[0]
    assert seen.getpixel((5, 5)) == (0, 0, 0) and seen.getpixel((200, 150)) == (255, 255, 255)
    everything = Image.new("L", (400, 300), 255)  # un modelo que se queda con todo no destapa lo que no estaba
    _, cut = tool(logo, everything, {})
    assert cut.getpixel((5, 5))[3] == 0 and cut.getpixel((200, 150)) == (255, 255, 255, 255)


def other_profile() -> bytes:
    """Un perfil que no es sRGB: el de Pillow con el rojo un poco más vivo y otro nombre."""
    from PIL import ImageCms

    data = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    for n in range(int.from_bytes(data[128:132])):
        tag = data[132 + 12 * n:144 + 12 * n]
        start, size = int.from_bytes(tag[4:8]), int.from_bytes(tag[8:12])
        if tag[:4] == b"desc":
            data[start:start + size] = data[start:start + size].replace("sRGB".encode("utf-16-be"), "Otro".encode("utf-16-be"))
        elif tag[:4] == b"rXYZ":
            data[start + 8:start + 12] = int(int.from_bytes(data[start + 8:start + 12]) * 1.15).to_bytes(4)
    return bytes(data)


def test_colours_of_another_profile_are_converted_without_a_copy():
    """Las fotos de iPhone llevan Display P3: se pasan a sRGB sobre la propia imagen, sin duplicarla."""
    from tools.modos import screen

    photo, _ = hairy((300, 240), (150, 130), 60)
    before = np.asarray(photo, np.int16)
    photo.info["icc_profile"] = other_profile()
    copied = screen(photo)
    assert copied is not photo and np.array_equal(np.asarray(photo), before)
    assert np.abs(np.asarray(copied, np.int16) - before).max() > 5
    assert screen(photo, in_place=True) is photo and "icc_profile" not in photo.info
    assert np.array_equal(np.asarray(photo), np.asarray(copied))


def test_a_phone_photo_lying_on_its_side(tool):
    photo, truth = hairy()
    exif = Image.Exif()
    exif[0x0112] = 6
    entry, cut = tool(photo.rotate(90, expand=True), truth, {}, "movil.jpg", exif=exif, quality=95)
    assert cut.size == photo.size and errors(cut, truth)[0] < 0.055
    assert not cut.getexif()


MEMORY = """
import sys, types
from pathlib import Path
from PIL import Image, ImageDraw
import numpy as np
from contexto import make_ctx, run  # noqa: F401 - fixture compartida
from tools.media import fondo, recorte
from tools.media.specs import QuitarFondoOptions
from core.settings import get_settings
folder = Path(sys.argv[1])
def model(img):
    truth = Image.new("L", (320, 320), 0)
    ImageDraw.Draw(truth).ellipse((40, 40, 280, 280), fill=255)
    return np.asarray(truth, np.float32) / 255
model.side = 320
fondo.loaded_model = lambda settings: model
ctx = types.SimpleNamespace(options=QuitarFondoOptions(), settings=get_settings(), report=lambda *a: None, locale="es",
                            inputs=[types.SimpleNamespace(path=folder / "grande.jpg", name="grande.jpg")], output=lambda n: folder / n)
fondo.with_batch_zip = lambda ctx, outputs, name: outputs
fondo.run(ctx)
heavy = {"rembg", "numba", "cv2", "pymatting"} & set(sys.modules)
peak = next(int(line.split()[1]) for line in open("/proc/self/status") if line.startswith("VmHWM")) // 1024
print("PICO", peak, sorted(heavy))
"""


def test_a_big_photo_fits_in_the_worker(tmp_path):
    """El contenedor tiene 1,5 GB, y el modelo se lleva unos 350 MB. Con rembg no cabía ni una foto de 12 megapíxeles."""
    big = Image.new("RGB", (8000, 6000), SKY)
    ImageDraw.Draw(big).ellipse((1000, 750, 7000, 5250), fill=SKIN)
    big.save(tmp_path / "grande.jpg", quality=80)
    root = Path(__file__).resolve().parents[1]
    done = subprocess.run([sys.executable, "-c", MEMORY, str(tmp_path)], capture_output=True, text=True, timeout=120,
                          env={"PATH": "/usr/bin:/bin", "APP_ENV": "development", "SERVICE_ROLE": "test",
                               "PYTHONPATH": ":".join([str(root / "packages/tools"), str(root / "packages/core"), *sys.path])})
    assert "PICO" in done.stdout, done.stderr[-800:]
    _, peak, heavy = done.stdout.split(maxsplit=2)
    assert int(peak) < 800 and heavy.strip() == "[]"


def test_nothing_reports_to_its_maker():
    """onnxruntime avisa a Microsoft de cada uso si no se le dice que no (D-423)."""
    code = "import os; os.environ.pop('ORT_DISABLE_TELEMETRY', None); import core; print(os.environ['ORT_DISABLE_TELEMETRY'])"
    root = Path(__file__).resolve().parents[1]
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=root / "packages/core", timeout=60)
    assert done.stdout.strip() == "1", done.stderr
    docker = (root / "workers/Dockerfile").read_text(encoding="utf-8")
    base = docker[docker.index("AS base"):docker.index("COPY --from=uv")]
    assert "ORT_DISABLE_TELEMETRY=1" in base and "HF_HUB_DISABLE_TELEMETRY=1" in base
    assert "NEXT_TELEMETRY_DISABLED=1" in (root / "apps/web/Dockerfile").read_text(encoding="utf-8")
