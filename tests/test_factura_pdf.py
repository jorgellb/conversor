"""El PDF de las facturas del pase (D-413): cualquier nombre europeo, líneas largas enteras y nada fuera de los márgenes."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pypdfium2 as pdfium
import pytest

from app.billing.invoices import _wrap, render_pdf

MARGIN = 20 / 25.4 * 72
SETTINGS = SimpleNamespace(APP_NAME="Producto Demo", VERIFACTU_QR_URL="https://ejemplo.test/qr")
ISSUER = {"name": "Nombre Apellido Apellido", "tax_id": "12345678Z", "email": "hola@ejemplo.test",
          "address": "Calle de la Constitución, 125, 3.º izquierda, 28013 Madrid"}


def _invoice(buyer: dict, **over):
    line = {"description": "Pase de 24 horas: herramientas avanzadas", "quantity": 1, "base_cents": 83, "vat_cents": 17, "total_cents": 100}
    data = {"locale": "es", "kind": "F1", "number": "F2026-000001", "issued_at": datetime(2026, 12, 24, tzinfo=timezone.utc),
            "order_id": uuid.UUID(int=7), "issuer": ISSUER, "buyer": buyer, "lines": [line], "vat_rate_bp": 2100, "base_cents": 83,
            "vat_cents": 17, "total_cents": 100, "record_hash": "A" * 64}
    return SimpleNamespace(**{**data, **over})


def _read(data: bytes) -> tuple[str, list[tuple[float, float, float, float]]]:
    """El texto de la hoja y la caja de cada letra."""
    pdf = pdfium.PdfDocument(data)
    assert len(pdf) == 1
    page = pdf[0].get_textpage()
    boxes = [page.get_charbox(i) for i in range(page.count_chars()) if page.get_text_range(i, 1).strip()]
    return " ".join(page.get_text_range().split()), boxes


@pytest.mark.parametrize("name", ["Łukasz Żółć", "Ștefan Țurcanu", "Γιώργος Παπαδόπουλος", "Марія Шевченко", "Şükrü Öğütçü", "Jiří Dvořák"])
def test_european_names_are_written_as_they_are(name):
    text, _ = _read(render_pdf(SETTINGS, _invoice({"name": name, "tax_id": "X1", "address": "Calle 1", "city": "Madrid"})))
    assert name in text


def test_long_details_are_complete_and_inside_the_page():
    buyer = {"name": "Łukasz Żółć i Wspólnicy, Spółka z ograniczoną odpowiedzialnością " * 3, "tax_id": "PL1234567890",
             "address": "Avenida de los Reyes Católicos, 214, escalera B, planta 11, puerta 4, polígono industrial Sur " * 3,
             "postal_code": "00-001", "city": "Warszawa", "country": "PL",
             "email": "un.correo.larguisimo.sin.ningun.espacio.por.donde.partirlo.y.que.no.cabe@ejemplo.test"}
    text, boxes = _read(render_pdf(SETTINGS, _invoice(buyer)))
    compact = text.replace(" ", "")
    for value in [*buyer.values(), ISSUER["address"]]:
        assert value.replace(" ", "") in compact, value
    assert "00-001 Warszawa (PL)" in text
    assert min(b[0] for b in boxes) >= MARGIN - 1
    assert max(b[2] for b in boxes) <= 595.3 - MARGIN + 1
    # Los datos empujan la tabla hacia abajo en vez de pisarla: las dos columnas no se solapan con el concepto.
    assert text.index("Warszawa") < text.index("CONCEPTO") < text.index("Pase de 24 horas")


def test_the_two_columns_do_not_touch():
    """La dirección del emisor llegaba hasta la columna del cliente y las dos se leían juntas."""
    _, boxes = _read(render_pdf(SETTINGS, _invoice({"name": "Ana", "tax_id": "X1", "address": "Calle 1", "city": "Madrid"})))
    party = [b for b in boxes if 560 < b[1] < 690]
    left = max(b[2] for b in party if b[0] < 297)
    right = min(b[0] for b in party if b[0] >= 297)
    assert right - left > 10


def test_spain_and_simplified_invoices_say_nothing_about_the_country():
    text, _ = _read(render_pdf(SETTINGS, _invoice({"name": "Ana", "tax_id": "X1", "address": "C/ 1", "city": "Madrid", "country": "ES"})))
    assert "(ES)" not in text
    text, _ = _read(render_pdf(SETTINGS, _invoice({"email": "ana@ejemplo.test"}, kind="F2")))
    assert "ana@ejemplo.test" in text and "Factura simplificada" in text


def test_wrap_loses_nothing():
    render_pdf(SETTINGS, _invoice({}))  # da de alta las letras
    value = "una " + "x" * 200 + " y otra"
    lines = _wrap(value, "NotoSans-Regular", 9.5, 200)
    assert "".join(lines).replace(" ", "") == value.replace(" ", "")
    assert _wrap("", "NotoSans-Regular", 9.5, 200) == []
