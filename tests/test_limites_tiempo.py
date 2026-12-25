"""El límite de tiempo de cada herramienta da para las páginas que promete el pase (D-427). Con una hora, el OCR y Docling
perdían a mitad un documento de 2.000 páginas, y PDF a PNG lo hacía a los diez minutos."""
from __future__ import annotations

import pytest

from core.plans import load_plans_file
from core.registry import load_registry
from core.settings import get_settings

# Segundos por página, medidos con escaneos A4 a 300 ppp y dos hilos; en Docling, con dos libros reales, uno con tablas.
PACE = {
    "comprimir-pdf": 0.10, "rasterizar-pdf": 0.07, "pdf-a-tiff": 0.10, "pdf-a-svg": 0.13, "validar-pdfa": 0.06,
    "pdf-a-jpg": 0.08, "pdf-a-png": 0.51, "pdf-a-webp": 0.21, "pdf-a-imagenes": 0.51,
    "pdf-a-txt": 1.5, "pdf-a-pdfa": 1.7, "ocr-pdf": 2.9, "imagen-a-texto": 1.5,
    **dict.fromkeys(("pdf-a-word", "pdf-a-odt", "pdf-a-rtf", "pdf-a-excel", "pdf-a-ods", "pdf-a-ppt", "pdf-a-odp", "pdf-a-markdown",
                     "pdf-a-html", "pdf-a-epub", "pdf-a-csv", "pdf-a-json", "copiar-de-pdf", "convertir-desde-pdf"), 2.6),
}


@pytest.mark.parametrize("tool", PACE)
def test_the_longest_document_of_the_pass_fits(tool):
    pages = load_plans_file(get_settings().PLANS_FILE)["pro"].pdf_pages
    assert load_registry().require(tool).time_limit >= 1.2 * PACE[tool] * pages
