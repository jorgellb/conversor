"""Números escritos en una celda de texto (D-67): una sola regla para pdf-a-excel, imagen-a-excel y ticket-a-excel.

Sin dependencias: se usa en `workerconvert`, `workerocr` y `workerai`.
"""
from __future__ import annotations

import re

NUMBER = {"es": re.compile(r"^-?(\d{1,3}(\.\d{3})+|\d+)(,\d+)?$"), "en": re.compile(r"^-?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?$")}
CURRENCY = ("€", "$", "£")
MAX_DIGITS = 15  # cifras significativas que un número de Excel (doble precisión) guarda sin perder ninguna


def parse_number(text: str, locale: str, currency: bool = False) -> int | float | None:
    """Número escrito como en el idioma de la página («1.234,56» en español, «1,234.56» en inglés) o None.

    Se queda en texto (None) lo que parece un código y no una cantidad: con un cero delante («08001», un código postal;
    «0», «0,5» y «-0,25» sí son números) o con más de 15 cifras (una cuenta o un IBAN, que el número redondearía). Los
    enteros se leen con `int`, nunca pasando por `float`. Con `currency`, quita antes los símbolos €, $ y £.
    """
    t = text.strip().replace(" ", "").replace(" ", "")
    if currency:
        for symbol in CURRENCY:
            t = t.replace(symbol, "")
    pattern = NUMBER.get(locale, NUMBER["es"])
    if not t or not pattern.match(t):
        return None
    t = t.replace(",", "") if locale == "en" else t.replace(".", "").replace(",", ".")
    whole, _, decimals = t.lstrip("-").partition(".")
    if len(whole) > 1 and whole.startswith("0"):
        return None
    if len((whole + decimals).lstrip("0")) > MAX_DIGITS:
        return None
    if not decimals:
        return int(t)
    try:
        return float(t)
    except ValueError:
        return None


MAX_AMOUNT = 40  # letras: un texto más largo no es una cantidad, y la expresión tardaría de más en decirlo
AMOUNT = re.compile(r"""^(?P<open>\()?(?P<sign>[-−–])?\s*(?P<before>[€$£])?\s*(?P<number>\d[\d.,\s]*?)\s*(?P<after>€|\$|£|%|EUR|USD|GBP)?
                        \s*(?P<late>[-−–])?(?P<close>\))?$""", re.X)


def parse_amount(text: str, locale: str) -> tuple[int | float, str] | None:
    """Una cantidad como se escribe en una factura o en un balance («189,90 €», «11,2 %», «(8.120,00)», «85,00-») y el
    formato de Excel que la pinta igual; None si es texto. Así se puede sumar sin que cambie lo que se ve."""
    text = text.strip()
    m = AMOUNT.match(text) if len(text) <= MAX_AMOUNT else None
    if m is None or bool(m["open"]) != bool(m["close"]) or (m["before"] and m["after"]) or sum(bool(m[k]) for k in ("open", "sign", "late")) > 1:
        return None
    written = re.sub(r"\s", "", m["number"])
    value = parse_number(written, locale)
    if value is None:
        return None
    thousands, point = (",", ".") if locale == "en" else (".", ",")
    decimals = len(written.partition(point)[2])
    if m["late"] and not decimals:
        return None  # «4300-» es más un código que una cantidad
    code = ("#,##0" if thousands in written or m["before"] or m["after"] not in (None, "%") else "0") + ("." + "0" * decimals if decimals else "")
    if m["after"] == "%":
        value = round(value / 100, decimals + 2)
        code += "%" if re.search(r"\d%", text) else "\\ %"
    elif m["after"]:
        code += f'\\ "{m["after"]}"'
    elif m["before"]:
        code = f'"{m["before"]}"{code}'
    if m["open"]:
        code = f"{code};({code})"
    if m["open"] or m["sign"] or m["late"]:
        value = -value
    return value, "General" if code == "0" else code
