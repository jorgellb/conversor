"""Defectos de las herramientas encontrados al revisar sus textos de ayuda (2026-12-09)."""
from __future__ import annotations

import dataclasses
import json
import shutil
from pathlib import Path

import pikepdf
import pytest

from core.errors import ToolError
from test_tools import make_ctx, run  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "contraseña-1"


def _registry_json() -> dict:
    return {t["slug_es"]: t for t in json.loads((ROOT / "packages/registry/registry.json").read_text(encoding="utf-8"))["tools"]}


def _text_pdf(dst: Path, *pages: str) -> Path:
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(dst))
    for text in pages:
        c.drawString(72, 700, text)
        c.showPage()
    c.save()
    return dst


def _locked(src: Path, dst: Path) -> Path:
    with pikepdf.open(src) as pdf:
        pdf.save(dst, encryption=pikepdf.Encryption(user=PASSWORD, owner="dueño-2"))
    return dst


def _blank_pdf(dst: Path, pages: int = 1) -> Path:
    pdf = pikepdf.new()
    for _ in range(pages):
        pdf.add_blank_page(page_size=(595, 842))
    pdf.save(dst)
    return dst


# --- organizar-pdf: el orden admite rangos y lo que no se entiende es un error ------------------------------------------


def test_organize_order_accepts_ranges_and_rejects_the_rest():
    from core.jobs import validate_options
    from core.options import parse_page_order
    from core.registry import load_registry

    assert parse_page_order("3, 1-2, 6-4, 3") == [3, 1, 2, 6, 5, 4, 3]
    assert parse_page_order(" ") == []
    for bad in ("1-3, x", "1-", "-2", "0", "2-0", "1–3", "1-200000"):
        with pytest.raises(ValueError):
            parse_page_order(bad)
    spec = load_registry().require("organizar-pdf")
    assert validate_options(spec, {"orden": "1-3, 5"})[0]["orden"] == [1, 2, 3, 5]
    assert validate_options(spec, {"orden": [2, 1]})[0]["orden"] == [2, 1]
    with pytest.raises(Exception) as err:
        validate_options(spec, {"orden": "1-3, siete"})
    assert getattr(err.value, "code", None) == "INVALID_OPTIONS"
    # El esquema publicado sigue siendo una lista de números: los enlaces y la API no cambian.
    assert spec.to_public()["options_schema"]["properties"]["orden"]["items"]["type"] == "integer"


# --- pdf-a-excel, pdf-a-ods y pdf-a-txt: el aviso de las páginas escaneadas nombra la herramienta, no su slug -----------


@pytest.mark.parametrize("tool", ["pdf-a-excel", "pdf-a-ods"])
def test_faithful_sheet_names_the_ocr_tool(make_ctx, tmp_path, tool):
    src = _blank_pdf(tmp_path / "escaneado.pdf")
    note = run(tool, make_ctx(tool, [src], {"modo": "fiel"}))[0]["note"]
    assert "«OCR de PDF»" in note and "ocr-pdf" not in note
    ctx = dataclasses.replace(make_ctx(tool, [src], {"modo": "fiel"}), locale="en")
    note = run(tool, ctx)[0]["note"]
    assert "“OCR PDF”" in note and "ocr-pdf" not in note


def test_txt_without_ocr_names_the_ocr_tool(make_ctx, tmp_path):
    src = _blank_pdf(tmp_path / "escaneado.pdf")
    note = run("pdf-a-txt", make_ctx("pdf-a-txt", [src], {"ocr_si_no_hay_texto": False}))[0]["note"]
    assert "«OCR de PDF»" in note and "ocr-pdf" not in note


# --- Las que devuelven un ZIP con varios archivos lo declaran en el registro ---------------------------------------------


def test_batch_tools_declare_the_zip():
    tools = _registry_json()
    for slug in ("imagenes-a-pdf", "png-a-pdf", "jpg-a-pdf", "webp-a-pdf", "gif-a-pdf", "bmp-a-pdf", "tiff-a-pdf",
                 "eliminar-paginas-pdf", "organizar-pdf", "numerar-paginas-pdf", "marca-de-agua-pdf",
                 "png-a-jpg", "webp-a-jpg", "comprimir-imagen", "redimensionar-imagen", "cambiar-unidades-stl"):
        assert "zip" in tools[slug]["outputs"], slug
        assert tools[slug]["outputs"][0] != "zip", slug  # la salida principal sigue siendo la primera


def test_images_to_pdf_on_the_server_gives_the_zip_it_declares(make_ctx, tmp_path):
    from PIL import Image

    files = []
    for name in ("a.png", "b.png"):
        Image.new("RGB", (40, 30), "white").save(tmp_path / name)
        files.append(tmp_path / name)
    out = run("png-a-pdf", make_ctx("png-a-pdf", files, {"unir": False}))
    assert [Path(o["name"]).suffix for o in out] == [".pdf", ".pdf", ".zip"]
    assert {Path(o["name"]).suffix.lstrip(".") for o in out} <= set(_registry_json()["png-a-pdf"]["outputs"])


# --- pdf-a-word: la etiqueta de «editable_imagenes» dice lo que hace ----------------------------------------------------


def test_word_mode_label_says_what_it_does():
    tools = _registry_json()
    for slug in ("pdf-a-word", "pdf-a-odt", "pdf-a-rtf"):
        modo = tools[slug]["options_schema"]["properties"]["modo"]
        assert modo["enum"] == ["editable", "editable_imagenes", "fiel"], slug
        assert modo["x-labels"]["editable_imagenes"] == {"es": "Editable, con imágenes a doble resolución",
                                                          "en": "Editable, with images at double resolution"}, slug
    for path in (ROOT / "apps/web/content").glob("*/*.json"):
        text = path.read_text(encoding="utf-8")
        assert "vectoriales como imágenes" not in text and "vector graphics as images" not in text, path


def test_hub_mode_labels_fit_every_format():
    # convertir-desde-pdf: «Modo» vale para documentos, presentaciones y hojas; la etiqueta no puede ser solo la de Word.
    modo = _registry_json()["convertir-desde-pdf"]["options_schema"]["properties"]["modo"]
    assert set(modo["x-show-if"]["formato"]) == {"docx", "odt", "rtf", "pptx", "odp", "xlsx", "ods", "txt"}
    label = modo["x-labels"]["editable_imagenes"]
    for words in ("doble resolución", "presentaciones", "hoja aparte"):
        assert words in label["es"], words
    for words in ("double resolution", "presentations", "separate sheet"):
        assert words in label["en"], words


# --- Contraseña en el servidor: pdf-a-txt, girar-pdf y pdf-a-jpg (y sus hermanas) --------------------------------------


@pytest.mark.parametrize("tool", ["pdf-a-txt", "girar-pdf", "pdf-a-jpg", "pdf-a-png", "pdf-a-webp", "pdf-a-imagenes"])
def test_server_tools_take_the_pdf_password_as_a_secret(tool):
    from core.jobs import validate_options
    from core.registry import load_registry

    spec = load_registry().require(tool)
    assert spec.secret_fields == ("contrasena",)
    prop = spec.to_public()["options_schema"]["properties"]["contrasena"]
    assert prop["format"] == "password" and prop.get("x-advanced") is True
    data, secrets = validate_options(spec, {"contrasena": PASSWORD})
    assert "contrasena" not in data and secrets == {"contrasena": PASSWORD}


def test_txt_reads_a_locked_pdf_with_its_password(make_ctx, tmp_path):
    locked = _locked(_text_pdf(tmp_path / "t.pdf", "Hola cerrada"), tmp_path / "cerrado.pdf")
    options = {"ocr_si_no_hay_texto": False}
    with pytest.raises(ToolError) as err:
        run("pdf-a-txt", make_ctx("pdf-a-txt", [locked], options))
    assert err.value.code == "PASSWORD_REQUIRED"
    with pytest.raises(ToolError) as err:
        run("pdf-a-txt", make_ctx("pdf-a-txt", [locked], options, {"contrasena": "otra"}))
    assert err.value.code == "WRONG_PASSWORD"
    out = run("pdf-a-txt", make_ctx("pdf-a-txt", [locked], options, {"contrasena": PASSWORD}))
    assert "Hola cerrada" in Path(out[0]["path"]).read_text(encoding="utf-8")


@pytest.mark.skipif(not shutil.which("tesseract"), reason="sin Tesseract")
def test_txt_ocr_of_a_locked_pdf(make_ctx, fixtures_dir, tmp_path):
    locked = _locked(fixtures_dir / "escaneado.pdf", tmp_path / "escaneado-cerrado.pdf")
    out = run("pdf-a-txt", make_ctx("pdf-a-txt", [locked], {}, {"contrasena": PASSWORD}))
    assert len("".join(Path(out[0]["path"]).read_text(encoding="utf-8").split())) > 10


def test_rotate_a_locked_pdf_on_the_server(make_ctx, tmp_path):
    locked = _locked(_text_pdf(tmp_path / "g.pdf", "uno", "dos"), tmp_path / "cerrado.pdf")
    with pytest.raises(ToolError) as err:
        run("girar-pdf", make_ctx("girar-pdf", [locked], {"angulo": 90}))
    assert err.value.code == "PASSWORD_REQUIRED"
    out = run("girar-pdf", make_ctx("girar-pdf", [locked], {"angulo": 90}, {"contrasena": PASSWORD}))
    with pikepdf.open(out[0]["path"]) as pdf:
        assert [int(p.obj.get("/Rotate", 0)) for p in pdf.pages] == [90, 90]


@pytest.mark.skipif(not shutil.which("tesseract"), reason="sin Tesseract")
def test_autoorient_a_locked_pdf(make_ctx, fixtures_dir, tmp_path):
    src = tmp_path / "torcido.pdf"
    with pikepdf.open(fixtures_dir / "escaneado.pdf") as pdf:
        pdf.pages[0].rotate(90, relative=True)
        pdf.save(src)
    locked = _locked(src, tmp_path / "torcido-cerrado.pdf")
    out = run("girar-pdf", make_ctx("girar-pdf", [locked], {"autoorientar": True, "paginas": "1"}, {"contrasena": PASSWORD}))
    with pikepdf.open(out[0]["path"]) as pdf:
        assert int(pdf.pages[0].obj.get("/Rotate", 0)) % 360 == 0


def test_pdf_to_jpg_of_a_locked_pdf(make_ctx, tmp_path):
    locked = _locked(_text_pdf(tmp_path / "j.pdf", "uno"), tmp_path / "cerrado.pdf")
    with pytest.raises(ToolError) as err:
        run("pdf-a-jpg", make_ctx("pdf-a-jpg", [locked]))
    assert err.value.code == "PASSWORD_REQUIRED"
    out = run("pdf-a-jpg", make_ctx("pdf-a-jpg", [locked], {}, {"contrasena": PASSWORD}))
    assert out[0]["name"].endswith(".jpg") and Path(out[0]["path"]).stat().st_size > 0


# --- plans.yaml: sin share_days, que nadie leía (la caducidad de compartir-pdf la fija routers/share.py) ----------------


def test_plans_have_no_dead_share_days_and_old_rows_still_load():
    import yaml

    from core.plans import PlanLimits, load_plans_file

    raw = yaml.safe_load((ROOT / "config/plans.yaml").read_text(encoding="utf-8"))["plans"]
    assert all("share_days" not in limits for limits in raw.values())
    assert set(raw["free"]) == set(PlanLimits.model_fields) - {"id"}  # cada límite del YAML se lee
    # Las filas de `plans` sembradas antes aún llevan share_days: se ignora sin romper la carga (core/jobs.py).
    row = {**raw["pro"], "share_days": 7}
    assert PlanLimits(id="pro", **row).retention_hours == 24
    assert load_plans_file(ROOT / "config/plans.yaml")["free"].retention_hours == 24
