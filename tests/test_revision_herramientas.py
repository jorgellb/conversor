"""Fallos de herramientas encontrados en la revisión del 2026-11-29 (D-277), cada uno con el archivo que lo provocaba."""
from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import pikepdf
import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageDraw, ImageFont

from core.errors import ToolError
from contexto import make_ctx, run  # noqa: F401  (fixture)

ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg")
tesseract = pytest.mark.skipif(not shutil.which("tesseract"), reason="tesseract")


def sound(dst: Path, *args: str) -> Path:
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *args, str(dst)], check=True)
    return dst


def seconds(path: str) -> float:
    out = subprocess.run(["ffmpeg", "-nostdin", "-i", path, "-progress", "pipe:1", "-loglevel", "error", "-f", "null", "-"], capture_output=True, text=True).stdout
    return int(re.findall(r"out_time_us=(\d+)", out)[-1]) / 1e6


def text_pdf(dst: Path, *pages: str) -> Path:
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(dst))
    for text in pages:
        c.drawString(72, 700, text)
        c.showPage()
    c.save()
    return dst


def scan(text: str, background: str = "white") -> bytes:
    img = Image.new("RGB", (1240, 1754), background)
    ImageDraw.Draw(img).text((120, 200), text, fill="black", font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 60))
    buf = io.BytesIO()
    img.save(buf, "PNG", dpi=(150, 150))
    return buf.getvalue()


def dark_pixels(img: Image.Image) -> int:
    return sum(img.convert("L").histogram()[:128])


@ffmpeg
def test_cut_audio_does_not_trust_the_estimated_duration(make_ctx, tmp_path):
    loud = sound(tmp_path / "ruido.wav", "-f", "lavfi", "-i", "anoisesrc=d=10:a=0.9:r=44100", "-f", "lavfi", "-i", "anullsrc=r=44100:d=50",
                 "-filter_complex", "[0:a][1:a]concat=n=2:v=0:a=1", "-t", "60")
    aac = sound(tmp_path / "vbr.aac", "-i", str(loud), "-c:a", "aac", "-b:a", "192k", "-f", "adts")
    out = run("cortar-audio", make_ctx("cortar-audio", [aac], {"salida": "wav"}))
    assert seconds(out[0]["path"]) == pytest.approx(60, abs=0.5)
    out = run("cortar-audio", make_ctx("cortar-audio", [aac], {"salida": "wav", "inicio": "40", "fin": "55"}))
    assert seconds(out[0]["path"]) == pytest.approx(15, abs=0.5)


@ffmpeg
def test_crossfade_longer_than_a_clip(make_ctx, tmp_path):
    clips = [sound(tmp_path / f"{n}.wav", "-f", "lavfi", "-i", f"sine=d={d}") for n, d in (("a", 1), ("b", 5))]
    out = run("unir-audios", make_ctx("unir-audios", clips, {"fundido_cruzado": 3, "salida": "wav"}))
    assert seconds(out[0]["path"]) == pytest.approx(5.5, abs=0.2)


@ffmpeg
def test_normalize_silence_is_explained(make_ctx, tmp_path):
    silence = sound(tmp_path / "silencio.wav", "-f", "lavfi", "-i", "anullsrc=d=3")
    with pytest.raises(ToolError) as err:
        run("normalizar-volumen", make_ctx("normalizar-volumen", [silence]))
    assert err.value.detail == "audio_silence"


def test_wrong_sheet_dimension_keeps_every_row(make_ctx, tmp_path):
    from openpyxl import Workbook

    wb = Workbook()
    for r in range(5):
        wb.active.append([f"c{r}", r, "x"])
    good, bad = tmp_path / "bueno.xlsx", tmp_path / "malo.xlsx"
    wb.save(good)
    with zipfile.ZipFile(good) as src, zipfile.ZipFile(bad, "w") as dst:
        for item in src.namelist():
            dst.writestr(item, re.sub(rb'<dimension ref="[^"]*"\s*/>', b'<dimension ref="A1"/>', src.read(item)))
    out = run("xlsx-a-csv", make_ctx("xlsx-a-csv", [bad]))
    assert len(Path(out[0]["path"]).read_text("utf-8-sig").splitlines()) == 5
    out = run("excel-a-json", make_ctx("excel-a-json", [bad]))
    assert "c4" in Path(out[0]["path"]).read_text("utf-8")


def test_spanish_csv_reaches_libreoffice_as_a_sheet(make_ctx, tmp_path, monkeypatch):
    from openpyxl import load_workbook
    from tools.office import gotenberg

    sent = {}

    def fake(url, path, name, fields):
        sent.update(name=name, data=Path(path).read_bytes())
        return text_pdf(tmp_path / "x.pdf", "x").read_bytes()

    monkeypatch.setattr(gotenberg, "libreoffice", fake)
    csv = tmp_path / "clientes.csv"
    csv.write_bytes("sep=;\r\nNombre;Importe;CP\r\nJosé Peña;1.234,56;04001\r\n".encode("cp1252"))
    run("csv-a-pdf", make_ctx("csv-a-pdf", [csv]))
    assert sent["name"].endswith(".xlsx")
    rows = list(load_workbook(io.BytesIO(sent["data"])).active.iter_rows(values_only=True))
    assert rows == [("Nombre", "Importe", "CP"), ("José Peña", "1.234,56", "04001")]


@tesseract
def test_ocr_txt_keeps_pages_that_already_had_text(make_ctx, tmp_path):
    import img2pdf

    digital = text_pdf(tmp_path / "digital.pdf", "TEXTO DIGITAL UNO")
    (tmp_path / "escaneo.pdf").write_bytes(img2pdf.convert(scan("FACTURA ESCANEADA")))
    mixed = tmp_path / "mixto.pdf"
    with pikepdf.open(digital) as a, pikepdf.open(tmp_path / "escaneo.pdf") as b:
        a.pages.extend(b.pages)
        a.save(mixed)
    out = run("ocr-pdf", make_ctx("ocr-pdf", [mixed], {"salida": "txt", "idiomas": ["eng"]}))
    pages = Path(out[0]["path"]).read_text("utf-8").split("\f")
    assert "TEXTO DIGITAL UNO" in pages[0] and "ESCANEADA" in pages[1]
    out = run("ocr-pdf", make_ctx("ocr-pdf", [digital], {"salida": "txt", "idiomas": ["eng"]}))
    assert "skipped" not in Path(out[0]["path"]).read_text("utf-8")


@tesseract
def test_ocr_background_and_cleaning_options_work(make_ctx, tmp_path):
    import img2pdf

    src = tmp_path / "amarillo.pdf"
    src.write_bytes(img2pdf.convert(scan("PAPEL AMARILLO", "#e8d9a8")))
    out = run("ocr-pdf", make_ctx("ocr-pdf", [src], {"idiomas": ["eng"], "quitar_fondo": True, "limpiar": True}))
    doc = pdfium.PdfDocument(out[0]["path"])
    assert "AMARILLO" in doc[0].get_textpage().get_text_range()
    assert min(doc[0].render(scale=0.5).to_pil().convert("RGB").getpixel((20, 20))) > 245


def form_pdf(dst: Path) -> Path:
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(dst), pagesize=(300, 200))
    c.acroForm.textfield(name="campo", value="VALOR RELLENO", x=20, y=80, width=200, height=30, borderWidth=0)
    c.showPage()
    c.save()
    return dst


def test_filled_fields_survive_rendering(make_ctx, tmp_path):
    src = form_pdf(tmp_path / "formulario.pdf")
    out = run("pdf-a-png", make_ctx("pdf-a-png", [src]))
    assert dark_pixels(Image.open(out[0]["path"])) > 50
    out = run("rasterizar-pdf", make_ctx("rasterizar-pdf", [src]))
    assert dark_pixels(pdfium.PdfDocument(out[0]["path"])[0].render(scale=2).to_pil()) > 50


@pytest.mark.parametrize("revision", [4, 6])
def test_password_with_accents_and_compress(make_ctx, tmp_path, revision):
    src, locked = text_pdf(tmp_path / "t.pdf", "hola"), tmp_path / f"r{revision}.pdf"
    with pikepdf.open(src) as pdf:
        pdf.save(locked, encryption=pikepdf.Encryption(user="contraseña", owner="dueño", R=revision))
    out = run("desbloquear-pdf", make_ctx("desbloquear-pdf", [locked], secrets={"contrasena": "contraseña"}))
    pikepdf.open(out[0]["path"]).close()
    assert run("comprimir-pdf", make_ctx("comprimir-pdf", [locked], secrets={"contrasena": "contraseña"}))
    with pytest.raises(ToolError) as err:
        run("desbloquear-pdf", make_ctx("desbloquear-pdf", [locked], secrets={"contrasena": "contraseño"}))
    assert err.value.code == "WRONG_PASSWORD"


def test_text_that_looks_like_a_formula_or_has_controls(tmp_path):
    from openpyxl import Workbook
    from tools.base import xml_text
    from tools.convert.oficina import _write_rows

    ws = Workbook().active
    _write_rows(ws, [['=HYPERLINK("http://x","y")', "a\x06b"]], 1, True, "es")
    assert ws["A1"].data_type == "s" and ws["B1"].value == "ab"
    assert xml_text("a\x06\x0bb\n\tñ") == "ab\n\tñ"


def test_gray_rasterizes_every_page_that_shares_an_object(make_ctx, tmp_path):
    pdf = pikepdf.new()
    tint = pdf.make_indirect(pikepdf.Dictionary(FunctionType=2, Domain=[0, 1], C0=[0, 0, 0, 0], C1=[0, 1, 1, 0], N=1))
    space = pikepdf.Array([pikepdf.Name.Separation, pikepdf.Name("/Marca"), pikepdf.Name.DeviceCMYK, tint])
    form = pdf.make_stream(b"/CS0 cs 1 scn 0 0 100 100 re f", Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Form, BBox=[0, 0, 100, 100],
                           Resources=pikepdf.Dictionary(ColorSpace=pikepdf.Dictionary(CS0=space)))
    for _ in range(2):
        page = pdf.add_blank_page(page_size=(100, 100))
        page.obj.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(F0=form))
        page.obj.Contents = pdf.make_stream(b"/F0 Do")
    src = tmp_path / "membrete.pdf"
    pdf.save(src)
    out = run("pdf-escala-de-grises", make_ctx("pdf-escala-de-grises", [src]))
    doc = pdfium.PdfDocument(out[0]["path"])
    for i in range(2):
        r, g, b = doc[i].render().to_pil().convert("RGB").getpixel((50, 50))
        assert max(r, g, b) - min(r, g, b) < 6, f"página {i + 1} en color"


def test_everyday_photos_become_one_upright_page(make_ctx, tmp_path):
    photo = Image.new("RGB", (400, 200), "red")
    exif = Image.Exif()
    exif[0x0112] = 0
    zero, mpo, turned, clear = (tmp_path / n for n in ("cero.jpg", "movil.jpg", "girada.webp", "logo.webp"))
    photo.save(zero, exif=exif)
    photo.save(mpo, format="MPO", save_all=True, append_images=[Image.new("RGB", (400, 200), "blue")])
    exif[0x0112] = 6
    photo.save(turned, exif=exif)
    Image.new("RGBA", (100, 100), (0, 0, 0, 0)).save(clear)
    for tool in ("imagenes-a-pdf", "convertir-a-pdf"):
        for src in (zero, mpo, turned, clear):
            out = run(tool, make_ctx(tool, [src]))
            doc = pdfium.PdfDocument(out[0]["path"])
            assert len(doc) == 1, (tool, src.name)
            page = doc[0].render().to_pil().convert("RGB")
            if src == clear:
                assert page.getpixel((page.width // 2, page.height // 2)) == (255, 255, 255), tool
            if src == turned and tool == "imagenes-a-pdf":
                assert page.height > page.width


def test_cut_images_and_huge_margins_are_explained(make_ctx, tmp_path):
    buf = io.BytesIO()
    Image.effect_noise((300, 300), 80).save(buf, "PNG")
    cut = tmp_path / "cortada.png"
    cut.write_bytes(buf.getvalue()[: len(buf.getvalue()) // 2])
    with pytest.raises(ToolError) as err:
        run("imagenes-a-pdf", make_ctx("imagenes-a-pdf", [cut]))
    assert err.value.code == "CORRUPT_FILE"
    good = tmp_path / "bien.png"
    good.write_bytes(buf.getvalue())
    with pytest.raises(ToolError) as err:
        run("imagenes-a-pdf", make_ctx("imagenes-a-pdf", [good], {"tamano_pagina": "A4", "margen": "personalizado", "margen_personalizado": 200}))
    assert err.value.code == "INVALID_OPTIONS"


def test_event_after_midnight_ends_the_next_day(make_ctx, tmp_path):
    csv = tmp_path / "fiesta.csv"
    csv.write_text("Subject,Start Date,Start Time,End Time\nFiesta,12/31/2026,22:00,02:00\n", "utf-8")
    out = run("csv-a-ics", make_ctx("csv-a-ics", [csv]))
    assert re.search(r"DTEND[^:]*:20270101T020000", Path(out[0]["path"]).read_text("utf-8"))


def test_single_image_too_tall_is_a_limit(make_ctx, tmp_path):
    src = text_pdf(tmp_path / "largo.pdf", *["p"] * 12)
    with pytest.raises(ToolError) as err:
        run("pdf-a-webp", make_ctx("pdf-a-webp", [src], {"salida": "una_sola"}))
    assert err.value.code == "LIMIT_EXCEEDED"


def test_declared_separator_is_not_data(make_ctx, tmp_path):
    csv = tmp_path / "excel.csv"
    csv.write_text("sep=;\r\nNombre;Edad\r\nAna;30\r\n", "utf-8")
    out = run("csv-a-json", make_ctx("csv-a-json", [csv]))
    data = json.loads(Path(out[0]["path"]).read_text("utf-8"))
    assert data[0]["Nombre"] == "Ana"


def test_yaml_values_do_not_change(make_ctx, tmp_path):
    src = tmp_path / "datos.yaml"
    src.write_text("hora: 12:30\npais: NO\ncp: 01234\nn: 12\nd: 1.5\ne: 1e3\nsi: true\nnada: ~\n", "utf-8")
    out = run("yaml-a-json", make_ctx("yaml-a-json", [src]))
    assert json.loads(Path(out[0]["path"]).read_text("utf-8")) == {
        "hora": "12:30", "pais": "NO", "cp": "01234", "n": 12, "d": 1.5, "e": 1000.0, "si": True, "nada": None}


def test_braces_are_text_in_srt(make_ctx, tmp_path):
    src = tmp_path / "a.srt"
    src.write_text("1\n00:00:01,000 --> 00:00:02,000\n{\\an8}Hola {risas}\n", "utf-8")
    out = run("srt-a-vtt", make_ctx("srt-a-vtt", [src]))
    assert "Hola {risas}" in Path(out[0]["path"]).read_text("utf-8")


def test_mail_keeps_every_text_and_its_accents():
    from tools.media.correo import parse_eml

    apple = (b"Subject: x\r\nMIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary=b\r\n\r\n--b\r\nContent-Type: text/plain\r\n"
             b"Content-Transfer-Encoding: 8bit\r\n\r\n" + "Año uno".encode() + b"\r\n--b\r\nContent-Type: image/png; name=a.png\r\n\r\nx\r\n--b\r\n"
             b"Content-Type: text/plain; charset=utf-8\r\n\r\nSegunda parte\r\n--b\r\nContent-Type: message/rfc822\r\n\r\n"
             b"Subject: Reenviado\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nCuerpo reenviado\r\n--b--\r\n")
    mail = parse_eml(apple)
    assert "Año uno" in mail.html and "Segunda parte" in mail.html
    assert [(m.subject, m.text) for m in mail.nested] == [("Reenviado", "Cuerpo reenviado")]  # con su propia cabecera (D-416)
    assert [a.name for a in mail.attachments] == ["a.png"]


# --- D-279 ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("codec", "text"), [
    ("cp1251", "Имя;Город\nИван Петров;Москва\nОльга Смирнова;Казань\n"),
    ("koi8_r", "Имя;Город\nИван Петров;Москва\nОльга Смирнова;Казань\n"),
    ("cp866", "Имя;Город\nИван Петров;Москва\nОльга Смирнова;Казань\n"),
    ("cp1253", "Όνομα;Πόλη\nΓιώργος Παπαδόπουλος;Αθήνα\n"),
    ("cp932", "名前;住所\n山田太郎;東京都千代田区\nすずき;おおさか\n"),
    ("euc_jp", "名前;住所\n山田太郎;東京都千代田区\nテスト;こんにちは\n"),
    ("gb18030", "姓名;地址;电话\n李小明;北京市中国;123\n这是一个测试;;\n"),
    ("big5", "姓名;地址\n這是一個測試;中國人的電話\n"),
    ("cp949", "이름;주소\n김철수;서울특별시\n"),
])
def test_non_western_text_is_read_with_its_own_table(codec, text):
    from tools.office.chromium_a_pdf import decode_text
    from tools.utils.datos import decode

    assert decode(text.encode(codec))[0] == text
    assert decode_text(text.encode(codec)) == text


@pytest.mark.parametrize("codec", ["cp1252", "cp850", "mac_roman", "iso8859_15"])
@pytest.mark.parametrize("text", ["Nombre;Población\nJosé Núñez;Cádiz\nÑOÑO AÑEJO;Málaga\n", "AÑO;TÍTULO\nÁÉÍÓÚ;ÑÑÑ camión\n", "São João;ações\nnão é;coração\n"])
def test_western_text_is_never_taken_for_another_alphabet(codec, text):
    from tools import textenc

    assert textenc.detect(text.encode(codec)) is None


def test_xml_in_shift_jis():
    from tools.utils.datos import from_xml

    raw = '<?xml version="1.0" encoding="Shift_JIS"?>\n<人><名前>山田</名前></人>'.encode("cp932")
    assert from_xml(raw, False) == {"人": {"名前": "山田"}}
    with pytest.raises(ToolError):
        from_xml(b'<?xml version="1.0" encoding="EUC-JP"?><a>\xff\xff</a>', False)


def test_gray_images_with_lossless_compression(make_ctx, tmp_path):
    from tools.pdf.imagen import images_pdf  # noqa: F401  (el motor que usan las demás)

    import os

    noise = Image.frombytes("RGB", (300, 300), os.urandom(270_000))
    src = tmp_path / "color.pdf"
    noise.save(src, "PDF", resolution=72, quality=95)
    out = run("comprimir-pdf", make_ctx("comprimir-pdf", [src], {"nivel": "sin_perdida", "imagenes_gris": True}))
    with pikepdf.open(out[0]["path"]) as pdf:
        spaces = [str(x.get("/ColorSpace")) for x in pdf.objects if isinstance(x, pikepdf.Stream) and x.get("/Subtype") == "/Image"]
    assert spaces == ["/DeviceGray"]


def _images(path):
    with pikepdf.open(path) as pdf:
        return [(str(x.ColorSpace), x.get("/Filter"), pikepdf.PdfImage(x).as_pil_image().convert("L"))
                for x in pdf.objects if isinstance(x, pikepdf.Stream) and x.get("/Subtype") == "/Image"]


@pytest.mark.parametrize("quality", [30, 60, 95])
def test_gray_lossless_jpeg_never_grows(make_ctx, tmp_path, quality):
    """D-280: se guarda la luminancia con las tablas del original; antes, un JPEG de calidad baja se quedaba en color."""
    from PIL import ImageChops, ImageStat

    img = Image.effect_mandelbrot((400, 300), (-2, -1.2, 1, 1.2), 60).convert("L")
    img = Image.merge("RGB", (img, img.rotate(90), ImageChops.invert(img)))
    src = tmp_path / "foto.pdf"
    img.save(src, "PDF", quality=quality)
    out = run("comprimir-pdf", make_ctx("comprimir-pdf", [src], {"nivel": "sin_perdida", "imagenes_gris": True}))
    ((space, _, gray),) = _images(out[0]["path"])
    ((_, _, original),) = _images(src)
    assert space == "/DeviceGray" and Path(out[0]["path"]).stat().st_size < src.stat().st_size
    assert ImageStat.Stat(ImageChops.difference(gray, original)).mean[0] < 3


def test_gray_lossless_flate_is_exact(make_ctx, tmp_path):
    img = Image.merge("RGB", [Image.linear_gradient("L").rotate(a) for a in (0, 90, 180)])
    src = tmp_path / "flate.pdf"
    with pikepdf.new() as pdf:
        pdf.add_blank_page(page_size=(256, 256))
        x = pdf.make_stream(img.tobytes(), Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image, Width=256, Height=256,
                            BitsPerComponent=8, ColorSpace=pikepdf.Name.DeviceRGB)
        pdf.pages[0].Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=x))
        pdf.pages[0].Contents = pdf.make_stream(b"q 256 0 0 256 0 0 cm /Im0 Do Q")
        pdf.save(src, recompress_flate=True)
    out = run("comprimir-pdf", make_ctx("comprimir-pdf", [src], {"nivel": "sin_perdida", "imagenes_gris": True}))
    ((space, _, gray),) = _images(out[0]["path"])
    assert space == "/DeviceGray" and gray.tobytes() == img.convert("L").tobytes()


def _tiny(path, **info):
    """Un PDF mínimo que al volver a guardarse no puede ocupar menos."""
    with pikepdf.new() as pdf:
        pdf.add_blank_page()
        if info:
            pdf.docinfo["/Author"] = info["author"]
        pdf.save(path)
    return path


def test_what_was_asked_for_is_kept_even_if_larger(make_ctx, tmp_path, monkeypatch):
    """D-280: antes se devolvía el original, con los metadatos que se había pedido quitar."""
    from tools.pdf import comprimir_pdf

    real = comprimir_pdf.compress_one

    def padded(src, dst, *args):
        stats = real(src, dst, *args)
        dst.write_bytes(dst.read_bytes() + b"\n%" + b"x" * 5000)
        return stats

    monkeypatch.setattr(comprimir_pdf, "compress_one", padded)
    src = _tiny(tmp_path / "a.pdf", author="Secreto")
    out = run("comprimir-pdf", make_ctx("comprimir-pdf", [src], {"quitar_metadatos": True}))
    with pikepdf.open(out[0]["path"]) as pdf:
        assert "/Author" not in pdf.docinfo
    assert "lo que pediste" in out[0]["note"]
    # Sin nada que quitar, vuelve el original.
    plain = _tiny(tmp_path / "b.pdf")
    out = run("comprimir-pdf", make_ctx("comprimir-pdf", [plain], {"quitar_marcadores": True, "quitar_adjuntos": True}))
    assert out[0]["note"] == "NOT_SMALLER" and Path(out[0]["path"]).read_bytes() == plain.read_bytes()


def test_the_result_warns_about_lost_accessibility(make_ctx, tmp_path):
    src = tmp_path / "t.pdf"
    with pikepdf.new() as pdf:
        pdf.add_blank_page()
        pdf.Root.MarkInfo = pikepdf.Dictionary(Marked=True)
        pdf.save(src)
    out = run("comprimir-pdf", make_ctx("comprimir-pdf", [src], {"quitar_estructura": True}))
    assert "accesible" in out[0]["note"]


def test_cmyk_psd_layers_become_png():
    from tools.media.fotos import _cmyk_layer

    plain = _cmyk_layer(Image.new("CMYK", (4, 4), (0, 255, 255, 0)))
    assert plain.mode == "RGB" and plain.getpixel((0, 0))[0] > 200
