"""El progreso de los trabajos largos (D-427): por página, por segundo de vídeo o por imagen, guardado a los pocos segundos y
sin volver nunca atrás."""
from __future__ import annotations

import random
import shutil
import subprocess
import time

import pytest

from contexto import make_ctx, run  # noqa: F401


@pytest.fixture()
def listen():
    """El contexto, con la lista de lo que va diciendo."""
    def hear(ctx):
        told = []
        ctx._send = lambda progress, message=None: told.append(round(progress, 3))
        return told

    return hear


def climbs(told: list[float], steps: int) -> bool:
    inner = [p for p in told if 0 < p < 1]
    return told == sorted(told) and len(set(inner)) >= steps


def test_inside_a_file_among_several(make_ctx, tmp_path, listen):  # noqa: F811
    for name in ("a.txt", "b.txt"):
        (tmp_path / name).write_text("x")
    ctx = make_ctx("comprimir-pdf", [tmp_path / "a.txt", tmp_path / "b.txt"])
    told = listen(ctx)
    ctx.report(0, None)
    ctx.inside(0.5)
    ctx.report(0.5, None)
    ctx.inside(0.5)
    ctx.inside(7)
    ctx.report(0.05, None)
    ctx.inside(1, 0.75)
    assert told == [0, 0.25, 0.5, 0.75, 0.99, 0.05, 0.8]


def test_the_progress_is_saved_soon_and_never_goes_back(monkeypatch):
    from tools import tasks

    saved = []

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    monkeypatch.setattr(tasks, "session_scope", Session)
    monkeypatch.setattr(tasks, "heartbeat", lambda _s, _job, progress, message: saved.append((progress, message)))
    monkeypatch.setattr(tasks, "PROGRESS_SECONDS", 0.02)
    hb = tasks._Heartbeat("t1")
    hb.start()

    def until(n: int) -> None:
        limit = time.monotonic() + 5
        while len(saved) < n and time.monotonic() < limit:
            time.sleep(0.01)

    try:
        time.sleep(0.2)
        assert saved == []  # sin novedades, solo el latido de cada medio minuto
        hb.tell(0.4, None)
        until(1)
        hb.tell(0.4001, None)
        time.sleep(0.2)
        assert saved == [(0.4, None)]
        hb.tell(0.1, "segunda pasada")
        until(2)
        assert saved[-1] == (0.4001, "segunda pasada")
        monkeypatch.setattr(tasks, "HEARTBEAT_SECONDS", 0.05)
        until(4)
        assert len(saved) >= 4  # y el latido sigue aunque no haya novedades
    finally:
        hb.stop_event.set()
        hb.join(5)


def scan(path, pages: int) -> None:
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.load_default(40)
    sheets = []
    for n in range(pages):
        sheet = Image.new("L", (1240, 1754), 255)
        ImageDraw.Draw(sheet).text((120, 200), f"Contrato de alquiler, hoja {n + 1}", font=font, fill=0)
        sheets.append(sheet)
    sheets[0].save(path, save_all=True, append_images=sheets[1:], resolution=150)


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="sin Tesseract")
@pytest.mark.parametrize("tool, options", [("ocr-pdf", {}), ("pdf-a-txt", {}), ("ocr-pdf", {"limpiar": True})])
def test_ocr_tells_every_page(make_ctx, tmp_path, listen, tool, options):  # noqa: F811
    scan(tmp_path / "escaneo.pdf", 4)
    ctx = make_ctx(tool, [tmp_path / "escaneo.pdf"], options)
    told = listen(ctx)
    run(tool, ctx)
    assert climbs(told, 4), told


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="sin FFmpeg")
def test_ffmpeg_tells_how_much_it_has_written(make_ctx, tmp_path, listen):  # noqa: F811
    src = tmp_path / "tono.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=20", str(src)], check=True)
    ctx = make_ctx("wav-a-mp3", [src])
    told = listen(ctx)
    run("wav-a-mp3", ctx)
    assert climbs(told, 1) and max(told) > 0.9, told


def test_compressing_a_pdf_tells_every_image(make_ctx, tmp_path, listen):  # noqa: F811
    from PIL import Image

    rng = random.Random(1)
    photos = [Image.frombytes("RGB", (300, 400), rng.randbytes(360_000)) for _ in range(5)]
    photos[0].save(tmp_path / "fotos.pdf", save_all=True, append_images=photos[1:])
    ctx = make_ctx("comprimir-pdf", [tmp_path / "fotos.pdf"])
    told = listen(ctx)
    run("comprimir-pdf", ctx)
    assert climbs(told, 4), told


@pytest.mark.needs_docling
def test_docling_tells_every_page(make_ctx, tmp_path, listen):  # noqa: F811
    pytest.importorskip("docling")
    from reportlab.pdfgen import canvas

    pdf = canvas.Canvas(str(tmp_path / "carta.pdf"))
    for n in range(6):
        pdf.drawString(72, 700, f"Hoja {n + 1} de una carta larga que hay que pasar a Word.")
        pdf.showPage()
    pdf.save()
    ctx = make_ctx("pdf-a-word", [tmp_path / "carta.pdf"], {"ocr_si_no_hay_texto": False})
    told = listen(ctx)
    run("pdf-a-word", ctx)
    assert climbs(told, 3) and max(told) == 0.9, told
