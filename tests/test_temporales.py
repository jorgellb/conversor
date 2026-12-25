"""Los temporales de cada trabajo van a su carpeta, en disco: /tmp son 64 MB de memoria en los workers (D-424)."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest
from PIL import Image

from contexto import make_ctx, run  # noqa: F401 - fixture compartida
from tools.base import temporary_files_by


def test_the_folder_changes_and_comes_back(tmp_path, monkeypatch):
    monkeypatch.setenv("TMPDIR", "/tmp")
    before = tempfile.gettempdir()
    with pytest.raises(ZeroDivisionError):
        with temporary_files_by(tmp_path / "1"):
            with tempfile.NamedTemporaryFile(delete=False) as f:
                assert Path(f.name).parent == tmp_path / "1-tmp"
            assert os.environ["TMPDIR"] == str(tmp_path / "1-tmp")
            1 / 0
    assert tempfile.gettempdir() == before and os.environ["TMPDIR"] == "/tmp" and not (tmp_path / "1-tmp").exists()


@pytest.fixture
def full_tmp(tmp_path, monkeypatch):
    """Un /tmp en el que no cabe nada: quien escriba en él, falla."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "no-existe"))
    monkeypatch.setenv("TMPDIR", str(tmp_path / "no-existe"))


def test_csv_to_excel_does_not_use_tmp(make_ctx, tmp_path, full_tmp):
    pytest.importorskip("openpyxl")
    (tmp_path / "tabla.csv").write_text("id;nombre\n" + "\n".join(f"{n};Cliente {n}" for n in range(2000)), encoding="utf-8")
    assert run("csv-a-xlsx", make_ctx("csv-a-xlsx", [tmp_path / "tabla.csv"]))[0]["name"] == "tabla.xlsx"


def test_ocr_does_not_use_tmp(make_ctx, tmp_path, full_tmp):
    pytest.importorskip("ocrmypdf")
    from PIL import ImageDraw, ImageFont

    page = Image.new("RGB", (1240, 1754), "white")
    ImageDraw.Draw(page).text((150, 200), "Factura del pedido", fill="black", font=ImageFont.load_default(60))
    page.save(tmp_path / "escaneo.pdf", resolution=150)
    assert run("ocr-pdf", make_ctx("ocr-pdf", [tmp_path / "escaneo.pdf"], {"idiomas": ["spa"]}))[0]["name"].endswith(".pdf")
    page.save(tmp_path / "hoja.png", dpi=(150, 150))
    out = run("imagen-a-texto", make_ctx("imagen-a-texto", [tmp_path / "hoja.png"], {"idiomas": ["spa"]}))
    assert "pedido" in Path(out[0]["path"]).read_text(encoding="utf-8").lower()
