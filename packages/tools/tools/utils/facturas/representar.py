"""Representación legible de una factura electrónica (F4-D2, A.2 y 7.14): la plantilla HTML.

Se usa en factura-electronica-a-pdf y en sus páginas propias (facturae-a-pdf, ubl-a-pdf y cii-a-pdf): el HTML se
imprime con el Chromium de `gotenberg` (sin red) y el XML original se incrusta sin cambiar un byte. Los datos los lee
`detalle`. Los importes no se recalculan ni se redondean: solo se escriben con la coma o el punto del idioma, y sin los
ceros que sobran («1200.000000» es «1200,00»). Los códigos se enseñan con su nombre (`codigos`; D-396).
"""
from __future__ import annotations

import html
import re
from decimal import Decimal, InvalidOperation

from tools.utils.facturas import codigos
from tools.utils.facturas.detalle import MAX_LINES, Detail, Party, Payment, attachments_of, detail, detail_of, details_of

__all__ = ["MAX_LINES", "Detail", "Party", "attachments_of", "detail", "detail_of", "details_of", "language_of", "render", "warnings"]
SYMBOLS = {"EUR": "€", "GBP": "£", "USD": "US$"}
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
NBSP = "\u00a0"
# Descuentos por pronto pago y recargos por demora de XRechnung: `#SKONTO#TAGE=14#PROZENT=2.00#`.
TERMS = re.compile(r"#(SKONTO|VERZUG)#TAGE=(\d+)#PROZENT=(\d+(?:\.\d+)?)#(?:BASISBETRAG=(-?\d+(?:\.\d+)?)#)?")

LABELS = {
    "es": {"factura": "Factura", "abono": "Factura rectificativa (abono)", "rectificativa": "Factura rectificativa", "number": "Número",
           "date": "Fecha", "due": "Vencimiento", "seller": "Emisor", "buyer": "Cliente", "vat": "NIF", "tax_number": "N.º fiscal",
           "trade": "Nombre comercial", "register": "Registro", "ids": "Identificador", "endpoint": "Dirección electrónica", "contact": "Contacto", "desc": "Concepto", "qty": "Cantidad", "line": "N.º",
           "price": "Precio", "amount": "Importe", "rate": "Impuesto", "taxes": "Desglose de impuestos", "withheld": "Retenciones",
           "base": "Base", "quota": "Cuota", "net": "Base imponible", "lines_total": "Suma de las líneas", "allowances": "Descuentos",
           "charges": "Recargos", "tax": "Impuestos", "withheld_total": "Retenciones", "total": "Total", "prepaid": "Anticipos",
           "payable": "Importe a pagar", "adjustments": "Descuentos y cargos de la factura", "payment": "Forma de pago", "paying": "Pago", "iban": "IBAN",
           "account": "Cuenta", "holder": "Titular", "bic": "BIC", "pay_reference": "Referencia de pago", "debit": "Se carga en",
           "mandate": "Mandato", "card": "Tarjeta", "terms": "Condiciones de pago", "notes": "Notas", "legal": "Menciones legales",
           "documents": "Documentos adjuntos", "reference": "Referencia del cliente", "corrected": "Rectifica la factura", "spec": "Formato",
           "corrected_date": "Fecha de la rectificada", "reason": "Motivo", "method": "Método de rectificación", "corrected_period": "Periodo rectificado",
           "operation_date": "Fecha de la operación", "tax_point": "Fecha de devengo", "delivery_date": "Fecha de entrega", "place": "Lugar de expedición",
           "period": "Periodo", "order": "Pedido", "sales_order": "Pedido del vendedor", "contract": "Contrato", "project": "Proyecto",
           "delivery_note": "Albarán", "receipt": "Recepción", "tender": "Licitación", "object": "Objeto facturado", "cost_centre": "Referencia contable",
           "creditor": "Identificador del acreedor", "agreement": "Convenio", "stamp": "Impuesto de timbre", "regime": "Régimen fiscal", "file": "Expediente", "related": "Factura relacionada", "rate_eur": "Tipo de cambio",
           "code": "Ref.", "buyer_code": "Ref. del cliente", "standard_code": "Código", "class_code": "Clasificación", "origin": "Origen",
           "order_line": "Línea del pedido", "gross": "Precio {price}, menos {discount} de descuento", "per": "por {n}",
           "allowance": "Descuento", "charge": "Recargo", "of": "de", "delivery": "Entrega", "payee": "Beneficiario del pago",
           "representative": "Representante fiscal", "issuer": "Expedida por", "assignee": "Crédito cedido a: se paga a",
           "simplified": "simplificada", "self_billed": "autofactura", "summary": "recapitulativa", "copy": "copia", "surcharge": "Recargo de equivalencia",
           "in_euros": "En euros: base {base}, cuota {tax}", "tax_other": "Impuestos en {currency}", "rounding": "Redondeo", "expenses": "Suplidos",
           "financial": "Gastos financieros", "guarantee": "Retención de garantía", "in_kind": "Pago en especie",
           "from": "desde el {a}", "until": "hasta el {b}", "span": "del {a} al {b}",
           "skonto": "{p} % de descuento si se paga en {n} días", "skonto_none": "Sin descuento: {n} días", "verzug": "{p} % de recargo por demora a partir de {n} días",
           "on": "sobre {base}", "page": "Página",
           "truncated": "Se muestran {shown} de {total} líneas; el XML original las tiene todas.",
           "batch": "Este archivo contiene {n} facturas; se representan las {shown} primeras.",
           "footer": "Representación legible de una factura electrónica. El documento con validez es el XML original"},
    "en": {"factura": "Invoice", "abono": "Credit note", "rectificativa": "Corrective invoice", "number": "Number", "date": "Date",
           "due": "Due date", "seller": "Seller", "buyer": "Customer", "vat": "VAT ID", "tax_number": "Tax number", "trade": "Trading name",
           "register": "Registration", "ids": "Identifier", "endpoint": "Electronic address", "contact": "Contact", "desc": "Item", "qty": "Quantity", "line": "No.", "price": "Price", "amount": "Amount",
           "rate": "Tax", "taxes": "Tax breakdown", "withheld": "Withholdings", "base": "Taxable amount", "quota": "Tax",
           "net": "Total without tax", "lines_total": "Sum of lines", "allowances": "Allowances", "charges": "Charges", "tax": "Taxes",
           "withheld_total": "Withholdings", "total": "Total", "prepaid": "Prepaid", "payable": "Amount due",
           "adjustments": "Invoice allowances and charges", "payment": "Method", "paying": "Payment", "iban": "IBAN", "account": "Account", "holder": "Account holder",
           "bic": "BIC", "pay_reference": "Payment reference", "debit": "Debited account", "mandate": "Mandate", "card": "Card",
           "terms": "Payment terms", "notes": "Notes", "legal": "Legal statements", "documents": "Attached documents",
           "reference": "Customer reference", "corrected": "Corrects invoice", "spec": "Format", "corrected_date": "Date of corrected invoice",
           "reason": "Reason", "method": "Correction method", "corrected_period": "Corrected period", "operation_date": "Transaction date",
           "tax_point": "Tax point date", "delivery_date": "Delivery date", "place": "Place of issue", "period": "Period", "order": "Order",
           "sales_order": "Sales order", "contract": "Contract", "project": "Project", "delivery_note": "Delivery note", "receipt": "Receipt",
           "tender": "Tender", "object": "Invoiced object", "cost_centre": "Accounting reference", "creditor": "Creditor identifier", "agreement": "Agreement",
           "stamp": "Stamp duty", "regime": "Tax scheme", "file": "File",
           "related": "Related invoice", "rate_eur": "Exchange rate", "code": "Ref.", "buyer_code": "Customer ref.", "standard_code": "Code",
           "class_code": "Classification", "origin": "Origin", "order_line": "Order line", "gross": "Price {price}, less {discount} discount",
           "per": "per {n}", "allowance": "Discount", "charge": "Surcharge", "of": "of", "delivery": "Delivery", "payee": "Payee",
           "representative": "Tax representative", "issuer": "Issued by", "assignee": "Receivable assigned: pay to", "simplified": "simplified",
           "self_billed": "self-billed", "summary": "summary", "copy": "copy", "surcharge": "Equivalence surcharge",
           "in_euros": "In euros: taxable amount {base}, tax {tax}", "tax_other": "Taxes in {currency}", "rounding": "Rounding",
           "expenses": "Reimbursable expenses", "financial": "Financial expenses", "guarantee": "Guarantee withheld", "in_kind": "Payment in kind",
           "from": "from {a}", "until": "until {b}", "span": "{a} to {b}", "skonto": "{p}% discount if paid within {n} days",
           "skonto_none": "No discount: {n} days", "verzug": "{p}% late payment surcharge after {n} days", "on": "on {base}", "page": "Page",
           "truncated": "Showing {shown} of {total} lines; the original XML has all of them.",
           "batch": "This file contains {n} invoices; the first {shown} are represented.",
           "footer": "Human-readable representation of an e-invoice. The legally valid document is the original XML"},
}
CSS = """@page{size:A4;margin:16mm 16mm 18mm;@bottom-right{content:%s;font:8pt 'Noto Sans','DejaVu Sans',sans-serif;color:#555}}
body{font:9.5pt/1.45 'Noto Sans','DejaVu Sans',sans-serif;color:#111;margin:0;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
section+section{break-before:page}h1{font-size:19pt;line-height:1.2;margin:0}h2{font-size:11pt;margin:6mm 0 1.5mm;break-after:avoid}
h3{font-size:8.5pt;color:#555;margin:0 0 1mm;font-weight:600}.top{display:flex;justify-content:space-between;gap:10mm;align-items:flex-start}
.parties{display:grid;grid-template-columns:1fr 1fr;gap:5mm 8mm;margin:6mm 0}.p{border-top:1.5pt solid #111;padding-top:2mm}.p.o{border-top:.5pt solid #999}
.n{font-weight:600;font-size:10.5pt}table{border-collapse:collapse;width:100%%}th,td{padding:1.4mm 2mm;text-align:left;vertical-align:top}
.l th{border-bottom:1pt solid #111;font-size:8.5pt;font-weight:600;white-space:nowrap}.l td{border-bottom:.5pt solid #ccc}.l th:first-child,.l td:first-child{padding-left:0}
.l th:last-child,.l td:last-child{padding-right:0}tr{break-inside:avoid}thead{display:table-header-group}.r{text-align:right}td.r,.k{white-space:nowrap}
.meta{width:auto;max-width:95mm}.meta th{color:#555;font-weight:400;white-space:nowrap}.meta th,.meta td{padding:.4mm 0 .4mm 4mm}
.x{color:#444;font-size:8.5pt}.x div{white-space:pre-line}.tot{width:78mm;margin:5mm 0 0 auto;break-inside:avoid}.tot th{font-weight:400;padding-left:0}
.tot td{padding-right:0}.tot .g th,.tot .g td{font-weight:700;border-top:1pt solid #111;font-size:11pt}.pay{display:grid;grid-template-columns:max-content 1fr;
gap:.6mm 4mm;margin:0 0 3mm;break-inside:avoid}.pay dt{color:#555}.pay dd{margin:0}.t{white-space:pre-line;margin:0 0 1.5mm}
footer{margin-top:9mm;color:#555;font-size:8pt}.w{border:1px solid #bf8700;background:#fff8c5;padding:2mm 3mm}"""


# ——— Formato ———

def number(raw: str, lang: str, decimals: int = 2) -> str:
    """El número con los separadores del idioma: como poco con `decimals` decimales, y nunca con menos cifras de las que
    trae. En español, los millares solo se separan a partir de cinco cifras, como en «Crear factura»."""
    try:
        value = Decimal((raw or "").strip())
    except InvalidOperation:
        return raw
    if not value.is_finite() or abs(value.adjusted()) > 20:
        return raw
    whole, _, part = format(abs(value), "f").partition(".")
    if len(part) > 8:  # un `xs:double` como 0.30000000000000004
        whole, _, part = format(round(abs(value), 8), "f").partition(".")
    part = part.rstrip("0").ljust(decimals, "0")
    if lang == "en" or len(whole) > 4:
        whole = re.sub(r"(?<=\d)(?=(\d{3})+$)", "," if lang == "en" else ".", whole)
    sign = "-" if value < 0 and (whole + part).strip("0,.") else ""
    return sign + whole + (("." if lang == "en" else ",") + part if part else "")


def money(raw: str, currency: str, lang: str) -> str:
    if not raw:
        return ""
    text, symbol = number(raw, lang), SYMBOLS.get(currency, currency)
    if not symbol:
        return text
    if lang == "en":
        glue = "" if currency in SYMBOLS else NBSP
        return f"-{symbol}{glue}{text[1:]}" if text.startswith("-") else f"{symbol}{glue}{text}"
    return f"{text}{NBSP}{symbol}"


def day(raw: str, lang: str) -> str:
    """Una fecha ISO (con su zona horaria o sin ella): 24/12/2026 o 24 Dec 2026, que no se confunde con la de Estados Unidos."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})(?!\d)", raw or "")
    if m is None or not 1 <= int(m[2]) <= 12:
        return raw
    return f"{int(m[3])} {MONTHS[int(m[2]) - 1]} {m[1]}" if lang == "en" else f"{m[3]}/{m[2]}/{m[1]}"


def _span(start: str, end: str, t: dict, lang: str) -> str:
    a, b = day(start, lang), day(end, lang)
    if a and b:
        return a if a == b else t["span"].format(a=a, b=b)
    return t["from"].format(a=a) if a else t["until"].format(b=b)


def iban(raw: str) -> str:
    """En grupos de cuatro, como se escribe."""
    compact = re.sub(r"\s", "", raw or "")
    return " ".join(compact[k:k + 4] for k in range(0, len(compact), 4)) if re.fullmatch(r"[A-Z]{2}\d{2}[A-Za-z0-9]{8,30}", compact) else raw


def _percent(raw: str, lang: str) -> str:
    return f"{number(raw, lang, 0)}{'' if lang == 'en' else NBSP}%" if raw else ""


def _terms(text: str, t: dict, lang: str, currency: str) -> str:
    def one(m: re.Match) -> str:
        rate = number(m[3], lang, 0)
        key = "verzug" if m[1] == "VERZUG" else "skonto" if rate != "0" else "skonto_none"
        base = " " + t["on"].format(base=money(m[4], currency, lang)) if m[4] else ""
        return t[key].format(p=rate, n=m[2]) + base
    return TERMS.sub(one, text)


# ——— Plantilla ———

def language_of(d: Detail, locale: str, option: str) -> str:
    """«[El de la factura]» (A.2): Facturae declara su idioma; UBL y CII no, y se usa el de la página."""
    if option in ("es", "en"):
        return option
    lang = (d.language or "").lower()[:2]
    return lang if lang in ("es", "en") else ("en" if locale == "en" else "es")


def _as_list(d: Detail | list[Detail]) -> list[Detail]:
    return d if isinstance(d, list) else [d]


def warnings(d: Detail | list[Detail], lang: str) -> list[str]:
    """Lo que la representación no enseña entero (también va en la nota del archivo)."""
    t, all_ = LABELS[lang], _as_list(d)
    out = []
    shown, total = sum(len(x.lines) for x in all_), sum(x.line_count for x in all_)
    if total > shown:
        out.append(t["truncated"].format(shown=number(str(shown), lang, 0), total=number(str(total), lang, 0)))
    if all_[0].invoice_count > len(all_):
        out.append(t["batch"].format(n=all_[0].invoice_count, shown=len(all_)))
    return out


def title(d: Detail, lang: str) -> str:
    t = LABELS[lang]
    base = codigos.name(codigos.DOCUMENTS, d.doc_type, lang) if d.doc_type in codigos.DOCUMENTS else t[d.kind]
    return f"{base} ({', '.join(t[v] for v in d.variants)})" if d.variants else base


class _Page:
    """Una factura en HTML. Todo lo que viene del XML pasa por `e`."""

    def __init__(self, d: Detail, lang: str, spec_label: str):
        self.d, self.lang, self.t, self.spec = d, lang, LABELS[lang], spec_label
        self.facturae = d.syntax == "facturae"

    def e(self, text: str) -> str:
        return html.escape(text or "")

    def cash(self, raw: str) -> str:
        return money(raw, self.d.currency, self.lang)

    def country(self, code: str) -> str:
        return codigos.name(codigos.COUNTRIES, code, self.lang)

    def unit(self, code: str) -> str:
        return codigos.name(codigos.UNITS_FACTURAE if self.facturae else codigos.UNITS, code, self.lang)

    def tax(self, category: str, rate: str) -> str:
        """«IVA 21 %», «Exenta de IVA», «IGIC 7 %», «Recargo de equivalencia 5,2 %»."""
        if category == "RE":
            return f"{self.t['surcharge']} {_percent(rate, self.lang)}"
        label = codigos.tax(category, self.facturae, self.lang)
        shown = _percent(rate, self.lang) if self.facturae or not category or category in codigos.RATED or category not in codigos.CATEGORIES else ""
        return (NBSP if len(label) < 8 else " ").join(x for x in (label, shown) if x)

    def fact(self, fact: tuple[str, ...]) -> tuple[str, str]:
        """(etiqueta, valor) de un dato suelto; sin etiqueta, el texto se basta solo."""
        key, *values = fact
        t, lang = self.t, self.lang
        if key == "text":
            return "", values[0]
        if key == "prop":
            return values[0], values[1]
        if key in ("period", "corrected_period"):
            return t[key], _span(values[0], values[1], t, lang)
        if key in ("allowance", "charge"):
            return "", f"{t[key]}: {self.adjustment(fact) + ', ' if values[0] or values[1] else ''}{self.cash(self.signed(fact))}"
        if key == "event":
            return "", ": ".join(x for x in (codigos.name(codigos.EVENTS, values[0], lang), values[1]) if x)
        if key == "gross_price":
            return "", t["gross"].format(price=self.cash(values[0]), discount=self.cash(values[1])) if all(values) else ""
        if key == "origin":
            return t[key], self.country(values[0])
        if key == "rate":
            return t["rate_eur"], number(values[0], lang)
        if key == "stamp":
            return t[key], self.cash(values[0])
        if key == "regime":
            return t[key], codigos.name(codigos.REGIMES, values[0], lang)
        # Un valor, o varios con su fecha: («123», «2026-09-01», «124», «»).
        dates = [*values[1::2], ""]
        return t[key], ", ".join(day(v, lang) + (f" ({day(when, lang)})" if when else "") for v, when in zip(values[::2], dates))

    def adjustment(self, fact: tuple[str, ...]) -> str:
        """«Cliente fiel (10 % de 1.200,00 €)»."""
        key, reason, rate, base, _amount = fact
        how = _percent(rate, self.lang) + (f" {self.t['of']} {self.cash(base)}" if base and rate else "")
        return (codigos.name(codigos.FUNDS, reason, self.lang) or self.t[key]) + (f" ({how})" if how else "")

    def party(self, p: Party, label: str, extra: str = "") -> str:
        t, e = self.t, self.e
        rows = [f"{t['vat']}: {p.vat}" if p.vat else "", f"{t['tax_number']}: {p.tax_number}" if p.tax_number else "",
                f"{t['trade']}: {p.trade_name}" if p.trade_name else "", ", ".join(x for x in (*p.address, self.country(p.country)) if x),
                f"{t['contact']}: {p.contact}" if p.contact else "", " · ".join(x for x in (p.email, p.phone, p.web) if x)]
        small = [f"{t[k]}: {'; '.join(v)}" for k, v in (("register", p.registration), ("ids", p.ids), ("endpoint", [p.endpoint])) if any(v)]
        small += [f"{codigos.centre(role, code, self.lang)}: {' · '.join(x for x in (code, name) if x)}" for role, code, name in p.centres]
        body = "".join(f"<div>{e(x)}</div>" for x in rows if x) + "".join(f"<div class=\"x\">{e(x)}</div>" for x in small if x)
        name = f"<div class=\"n\">{e(p.name or '—')}</div>" if p.name or not extra else ""
        return f"<div class=\"p{extra}\"><h3>{e(label)}</h3>{name}{body}</div>"

    def meta(self) -> str:
        d, t, lang = self.d, self.t, self.lang
        rows = [(t["number"], d.number), (t["date"], day(d.date, lang)), (t["due"], day(d.due, lang)), (t["reference"], d.reference),
                (t["corrected"], d.corrected), *(self.fact(f) for f in d.facts), (t["spec"], self.spec)]
        return "<table class=\"meta\">" + "".join(f"<tr><th>{self.e(k)}</th><td>{self.e(v)}</td></tr>" for k, v in rows if v) + "</table>"

    def line_rows(self) -> str:
        d, t, e, lang = self.d, self.t, self.e, self.lang
        numbered = any(x["id"] and x["id"] != str(k) for k, x in enumerate(d.lines, 1))
        head = (f"<th>{e(t['line'])}</th>" if numbered else "") + f"<th>{e(t['desc'])}</th>" + "".join(
            f"<th class=\"r\">{e(t[k])}</th>" for k in ("qty", "price", "rate", "amount"))
        rows = []
        for x in d.lines:
            unit, (per, per_unit) = self.unit(x["unidad"]), x["por"]
            facts = [self.fact(f) for f in x["extra"]]
            # Lo que tiene etiqueta va seguido, en una línea; lo demás, cada cosa en la suya.
            tagged = f"{NBSP}· ".join(f"{k}: {v}" for k, v in facts if k and v)
            small = "".join(f"<div>{e(v)}</div>" for k, v in facts if v and not k) + (f"<div>{e(tagged)}</div>" if tagged else "")
            price = e(number(x["precio"], lang))
            if per and number(per, lang, 0) != "1":
                per_text = t["per"].format(n=" ".join(v for v in (number(per, lang, 0), self.unit(per_unit) or unit) if v))
                price += f"<div class=\"x\">{e(per_text)}</div>"
            taxes = "".join(f"<div>{e(self.tax(category, rate))}</div>" for category, rate in x["impuestos"])
            quantity = f"{number(x['cantidad'], lang, 0)}{NBSP}{unit}" if unit and x["cantidad"] else number(x["cantidad"], lang, 0)
            indent = f" style=\"padding-left:{5 * x['nivel']}mm\"" if x["nivel"] else ""
            rows.append((f"<tr><td class=\"k\">{e(x['id'])}</td>" if numbered else "<tr>")
                        + f"<td{indent}><div class=\"t\" style=\"margin:0\">{e(x['descripcion'])}</div>" + (f"<div class=\"x\">{small}</div>" if small else "")
                        + f"</td><td class=\"r\">{e(quantity)}</td><td class=\"r\">{price}</td><td class=\"r\" style=\"white-space:normal\">{taxes}</td>"
                        f"<td class=\"r\">{e(number(x['importe'], lang))}</td></tr>")
        return f"<table class=\"l\"><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>" if rows else ""

    def tax_table(self, heading: str, rows: list[dict]) -> str:
        if not rows:
            return ""
        t, e = self.t, self.e
        body = ""
        for x in rows:
            euros = t["in_euros"].format(base=money(x["euros"][0], "EUR", self.lang), tax=money(x["euros"][1], "EUR", self.lang)) if x.get("euros") else ""
            notes = "".join(f"<div class=\"x\">{e(v)}</div>" for v in (x.get("motivo", ""), euros) if v)
            body += (f"<tr><td>{e(self.tax(x['categoria'], x['tipo']))}{notes}</td><td class=\"r\">{e(self.cash(x['base']))}</td>"
                     f"<td class=\"r\">{e(self.cash(x['cuota']))}</td></tr>")
        return (f"<h2>{e(heading)}</h2><table class=\"l\"><thead><tr><th>{e(t['rate'])}</th><th class=\"r\">{e(t['base'])}</th>"
                f"<th class=\"r\">{e(t['quota'])}</th></tr></thead><tbody>{body}</tbody></table>")

    def adjustments(self) -> str:
        if not self.d.adjustments:
            return ""
        body = "".join(f"<tr><td>{self.e(self.adjustment(a))}</td><td class=\"r\">{self.e(self.cash(self.signed(a)))}</td></tr>" for a in self.d.adjustments)
        return (f"<h2>{self.e(self.t['adjustments'])}</h2><table class=\"l\"><thead><tr><th>{self.e(self.t['desc'])}</th>"
                f"<th class=\"r\">{self.e(self.t['amount'])}</th></tr></thead><tbody>{body}</tbody></table>")

    @staticmethod
    def signed(fact: tuple[str, ...]) -> str:
        amount = fact[4]
        if fact[0] == "charge" or not amount:
            return amount
        return amount[1:] if amount.startswith("-") else f"-{amount}"

    def totals(self) -> str:
        d, t = self.d, self.t
        # La suma de las líneas solo se dice si hay algo entre ella y la base.
        subtotal = d.lines_total if number(d.lines_total, "en") != number(d.net, "en") else ""
        minus = {"allowances": self.signed(("allowance", "", "", "", d.allowances)) if subtotal else "",
                 "withheld_total": self.signed(("allowance", "", "", "", d.withheld_total)), "prepaid": self.signed(("allowance", "", "", "", d.prepaid))}
        rows = [(t["lines_total"], subtotal), (t["allowances"], minus["allowances"]), (t["charges"], d.charges if subtotal else ""), (t["net"], d.net),
                (t["tax"], d.tax), (t["withheld_total"], minus["withheld_total"]), (t["total"], d.total), (t["prepaid"], minus["prepaid"])]
        rows += [(t[k], self.signed(("allowance", "", "", "", v)) if k in ("guarantee", "in_kind", "withheld_total") else v) for k, v in d.extra_totals]
        shown = [(k, v) for k, v in rows if v and number(v, "en").strip("-0.,") or k in (t["net"], t["tax"], t["total"]) and v]
        out = "".join(f"<tr><th>{self.e(k)}</th><td class=\"r\">{self.e(self.cash(v))}</td></tr>" for k, v in shown)
        if d.payable:
            out += f"<tr class=\"g\"><th>{self.e(t['payable'])}</th><td class=\"r\">{self.e(self.cash(d.payable))}</td></tr>"
        if d.tax_other[0]:
            out += (f"<tr class=\"x\"><th>{self.e(t['tax_other'].format(currency=d.tax_other[1]))}</th>"
                    f"<td class=\"r\">{self.e(money(d.tax_other[0], d.tax_other[1], self.lang))}</td></tr>")
        return f"<table class=\"tot\">{out}</table>"

    def payment(self, p: Payment) -> str:
        t, lang = self.t, self.lang
        means = codigos.name(codigos.PAYMENTS_FACTURAE if self.facturae else codigos.PAYMENTS, p.means, lang)
        account = iban(p.iban)
        rows = [(t["payment"], " · ".join(dict.fromkeys(x for x in (means, p.text) if x))), (t["due"], day(p.due, lang) if p.due != self.d.due or p.amount else ""),
                (t["amount"], self.cash(p.amount)), (t["iban"] if account != p.iban or re.match(r"[A-Z]{2}\d{2} ", account) else t["account"], account),
                (t["holder"], p.holder), (t["bic"], p.bic), (t["pay_reference"], p.reference), (t["debit"], iban(p.debit)), (t["mandate"], p.mandate),
                (t["card"], p.card), ("", p.info)]
        body = "".join(f"<dt>{self.e(k)}</dt><dd>{self.e(v)}</dd>" for k, v in rows if v)
        return f"<dl class=\"pay\">{body}</dl>" if body else ""

    def payments(self) -> str:
        d, t = self.d, self.t
        body = "".join(self.payment(p) for p in d.payments)
        if d.payment_terms:
            body += f"<h3>{self.e(t['terms'])}</h3><p class=\"t\">{self.e(_terms(d.payment_terms, t, self.lang, d.currency))}</p>"
        return f"<h2>{self.e(t['paying'])}</h2>{body}" if body else ""

    def texts(self, heading: str, values: list[str]) -> str:
        return f"<h2>{self.e(heading)}</h2>" + "".join(f"<p class=\"t\">{self.e(v)}</p>" for v in values) if values else ""

    def section(self, warn: list[str], footer: str) -> str:
        d, t, e = self.d, self.t, self.e
        others = "".join(self.party(p, t[key], " o") for key, p in d.others if p.name or p.address or p.vat)
        documents = [" · ".join(dict.fromkeys(x for x in pair if x)) for pair in d.documents]
        return (f"<section><div class=\"top\"><h1>{e(title(d, self.lang))}</h1>{self.meta()}</div>" + "".join(f"<p class=\"w\">{e(w)}</p>" for w in warn)
                + f"<div class=\"parties\">{self.party(d.seller, t['seller'])}{self.party(d.buyer, t['buyer'])}{others}</div>"
                + self.line_rows() + self.adjustments() + self.tax_table(t["taxes"], d.taxes) + self.tax_table(t["withheld"], d.withheld)
                + self.totals() + self.payments() + self.texts(t["notes"], d.notes) + self.texts(t["legal"], d.legal)
                + self.texts(t["documents"], [x for x in documents if x]) + f"<footer>{e(footer)}</footer></section>")


def render(d: Detail | list[Detail], lang: str, spec_label: str, embedded_name: str) -> str:
    """El documento entero: una factura, o todas las de un lote de Facturae, cada una en su hoja."""
    all_ = _as_list(d)
    t = LABELS[lang]
    warn = warnings(all_, lang)
    footer = f"{t['footer']} ({embedded_name})."
    body = "".join(_Page(x, lang, spec_label).section(warn if k == 0 else [], footer) for k, x in enumerate(all_))
    head = f"{title(all_[0], lang)} {all_[0].number}".strip()
    counter = f'"{t["page"]} " counter(page) " / " counter(pages)'
    return (f"<!doctype html><html lang=\"{lang}\"><head><meta charset=\"utf-8\"><title>{html.escape(head)}</title>"
            f"<style>{CSS % counter}</style></head><body>{body}</body></html>")
