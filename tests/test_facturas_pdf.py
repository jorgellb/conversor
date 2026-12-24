"""F4, lote D2: factura-electronica-a-pdf, facturae-a-pdf, ubl-a-pdf y cii-a-pdf (A.2 y 7.14).

Gotenberg se simula con respx (devuelve un PDF en blanco; el PDF/A-3b real lo hace su Chromium en e2e-compose) y
veraPDF con el informe MRR de `test_desde_pdf.mrr`; lo que se comprueba aquí es lo que hace el código: la plantilla, la
petición a Gotenberg, el XML incrustado byte a byte como archivo asociado y el paso a `ocr`.
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

import pikepdf
import pytest
import respx
from httpx import Response

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "fixtures"))

import facturas  # noqa: E402
from core.errors import ToolError  # noqa: E402
from test_desde_pdf import fake_verapdf, mrr  # noqa: E402,F401 - fixture compartida
from contexto import make_ctx, run  # noqa: E402,F401 - fixture compartida

CHROMIUM = "/forms/chromium/convert/html"


LOCAL_KOSIT = Path.home() / ".cache" / "conversor-motores" / "kosit" / "root"


@pytest.fixture(autouse=True)
def facturae_xsd(monkeypatch):
    """XSD de Facturae del repositorio y de UBL y CII de la configuración de KoSIT (KOSIT_HOME en la CI, la caché local
    de motores aquí)."""
    import os

    from core.settings import get_settings

    monkeypatch.setattr(get_settings(), "FACTURAE_XSD_DIR", ROOT / "infra" / "facturae")
    home = Path(os.environ.get("KOSIT_HOME") or LOCAL_KOSIT)
    if not (home / "xrechnung" / "resources" / "ubl").exists():
        pytest.skip("sin los XSD de UBL y CII de KoSIT (KOSIT_HOME)")
    monkeypatch.setattr(get_settings(), "KOSIT_HOME", home)


def _blank() -> bytes:
    pdf = pikepdf.new()
    pdf.add_blank_page()
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def _gotenberg():
    from core.settings import get_settings

    return respx.post(f"{get_settings().GOTENBERG_URL.rstrip('/')}{CHROMIUM}").mock(return_value=Response(200, content=_blank()))


def _file(tmp_path: Path, name: str, data: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def _html_sent(route) -> str:
    body = route.calls.last.request.content
    start = body.index(b"<!doctype html>")
    return body[start:body.index(b"</html>", start) + 7].decode()


def _first_stage(make_ctx, tool: str, files, options=None, locale="es"):
    from tools.base import Handoff

    ctx = make_ctx(tool, files, options or {})
    ctx.locale = locale
    with pytest.raises(Handoff) as step:
        run(tool, ctx)
    return ctx, step.value


@respx.mock
def test_pdfa3_embeds_the_original_xml_byte_for_byte_and_hands_off_to_verapdf(make_ctx, tmp_path, fake_verapdf):
    route = _gotenberg()
    xml = facturas.ubl_invoice(facturas.UBL_PEPPOL)
    ctx, step = _first_stage(make_ctx, "factura-electronica-a-pdf", [_file(tmp_path, "F-42.xml", xml)])
    body = route.calls.last.request.content.decode("latin-1")
    assert 'name="pdfa"\r\n\r\nPDF/A-3b' in body
    assert (step.group, step.queue, step.stage) == ("ocr", "ocr", "verapdf")
    staged = ctx.store.job_dir(ctx.job_id) / "stage" / "0.pdf"
    with pikepdf.open(staged) as pdf:
        assert pdf.attachments["F-42.xml"].get_file().read_bytes() == xml  # sin cambiar un byte
        spec = pdf.attachments["F-42.xml"].obj
        assert spec.AFRelationship == pikepdf.Name.Source and spec.EF.F.Subtype == pikepdf.Name("/application/xml")
        assert spec.objgen in [f.objgen for f in pdf.Root.AF]
    ctx.stage = step.stage
    out = run("factura-electronica-a-pdf", ctx)
    assert fake_verapdf[0] == [("F-42.pdf", "3b")]
    assert out[0]["name"] == "F-42.pdf" and out[0]["note"] == ("PDF/A-3 con el XML original incrustado sin cambios (F-42.xml). "
                                                              "Cumple: PDF/A-3b.")


@respx.mock
def test_plain_pdf_needs_no_verapdf_and_carries_no_xml(make_ctx, tmp_path):
    route = _gotenberg()
    out = run("cii-a-pdf", make_ctx("cii-a-pdf", [_file(tmp_path, "f.xml", facturas.cii_invoice())], {"salida": "pdf"}))
    assert 'name="pdfa"' not in route.calls.last.request.content.decode("latin-1")
    with pikepdf.open(out[0]["path"]) as pdf:
        assert not pdf.attachments and "/AF" not in pdf.Root
    assert out[0]["note"] == "PDF sin el XML incrustado."


@respx.mock
def test_representation_content_language_and_escaping(make_ctx, tmp_path):
    route = _gotenberg()
    hostile = facturas.ubl_invoice().replace(b"Cliente Pruebas SA", b"Cliente &lt;script&gt;alert(1)&lt;/script&gt;")
    _first_stage(make_ctx, "ubl-a-pdf", [_file(tmp_path, "f.xml", hostile)])
    page = _html_sent(route)
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert "Factura" in page and "Importe a pagar" in page and "2002,55\u00a0€" in page and "Licencia anual del portal" in page
    assert "ES91 2100 0418 4502 0005 1332" in page and "Desglose de impuestos" in page
    _first_stage(make_ctx, "ubl-a-pdf", [_file(tmp_path, "g.xml", facturas.ubl_invoice())], {"idioma": "en"})
    assert '<html lang="en">' in _html_sent(route) and "Amount due" in _html_sent(route)
    # Facturae declara su idioma: con «el de la factura» manda el de la factura aunque la página esté en inglés.
    _first_stage(make_ctx, "facturae-a-pdf", [_file(tmp_path, "h.xml", facturas.facturae())], locale="en")
    assert '<html lang="es">' in _html_sent(route)


@respx.mock
def test_wrong_syntax_invalid_facturae_and_not_an_invoice(make_ctx, tmp_path):
    from core.errors import ToolError

    _gotenberg()
    with pytest.raises(ToolError) as err:
        run("facturae-a-pdf", make_ctx("facturae-a-pdf", [_file(tmp_path, "u.xml", facturas.ubl_invoice())]))
    assert (err.value.code, err.value.detail) == ("UNSUPPORTED_FORMAT", "invoice_syntax:ubl>facturae")
    broken = facturas.facturae().replace(b"<Modality>I</Modality>", b"<Modality>X</Modality>")
    with pytest.raises(ToolError) as err:
        run("facturae-a-pdf", make_ctx("facturae-a-pdf", [_file(tmp_path, "m.xml", broken)]))
    assert err.value.detail == "facturae_xsd_invalid"
    with pytest.raises(ToolError) as err:
        run("factura-electronica-a-pdf", make_ctx("factura-electronica-a-pdf", [_file(tmp_path, "n.xml", b"<pedido/>")]))
    assert err.value.code == "UNSUPPORTED_FORMAT"
    with pytest.raises(ToolError) as err:
        run("factura-electronica-a-pdf", make_ctx("factura-electronica-a-pdf", [_file(tmp_path, "x.xml",
            b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/hostname">]><x>&e;</x>')]))
    assert err.value.code == "CORRUPT_FILE"


@respx.mock
def test_batch_produces_a_zip(make_ctx, tmp_path, fake_verapdf):
    _gotenberg()
    ctx, step = _first_stage(make_ctx, "factura-electronica-a-pdf",
                             [_file(tmp_path, "a.xml", facturas.ubl_invoice()), _file(tmp_path, "b.xml", facturas.cii_invoice())])
    ctx.stage = step.stage
    out = run("factura-electronica-a-pdf", ctx)
    assert [o["name"] for o in out] == ["a.pdf", "b.pdf", "facturas-pdf.zip"]


# --- Revisión de F4-D2 (D-194) ---------------------------------------------------------------------------------------


def _facturae_tree(data: bytes):
    from lxml import etree

    return etree.fromstring(data)


def _el(tag: str, text: str | None = None, *children):
    from lxml import etree

    el = etree.Element(tag)
    el.text = text
    el.extend(children)
    return el


def _withheld(rate: str, base: str, amount: str):
    return _el("TaxesWithheld", None, _el("Tax", None, _el("TaxTypeCode", "04"), _el("TaxRate", rate),
                                         _el("TaxableBase", None, _el("TotalAmount", base)), _el("TaxAmount", None, _el("TotalAmount", amount))))


def _irpf_facturae() -> bytes:
    """Facturae de un profesional con IRPF del 15 %: TaxesWithheld en cada línea (antes de TaxesOutputs) y en la
    factura (después), y TotalTaxesWithheld."""
    from lxml import etree

    root = _facturae_tree(facturas.facturae())
    for line in root.iter("InvoiceLine"):
        line.find("TaxesOutputs").addprevious(_withheld("15.00", line.findtext("TotalCost"), "0.00"))
    invoice = root.find("Invoices/Invoice")
    invoice.find("TaxesOutputs").addnext(_withheld("15.00", "1655.00", "248.25"))
    invoice.find("InvoiceTotals/TotalTaxesWithheld").text = "248.25"
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8")


def test_facturae_irpf_is_not_taken_for_vat_and_withholdings_are_shown():
    from tools.utils.facturas import representar

    data = _irpf_facturae()
    d = representar.detail(data)
    assert {line["iva"] for line in d.lines} == {"21.00"}
    assert d.withheld == [{"categoria": "04", "tipo": "15.00", "base": "1655.00", "cuota": "248.25"}]
    assert d.withheld_total == "248.25"
    page = representar.render(d, "es", "Facturae 3.2.2", "f.xml")
    assert "<h2>Retenciones</h2>" in page and "<th>Retenciones</th><td class=\"r\">-248,25\u00a0€</td>" in page
    assert "Retenciones" not in representar.render(representar.detail(facturas.facturae()), "es", "", "f.xml")  # 0.00 no se enseña


def test_facturae_parties_ignore_administrative_centres_and_join_surnames():
    from lxml import etree

    from tools.utils.facturas import representar

    root = _facturae_tree(facturas.facturae())
    buyer = root.find("Parties/BuyerParty")
    centre = _el("AdministrativeCentres", None, _el("AdministrativeCentre", None, _el("CentreCode", "L01"), _el("RoleTypeCode", "01"),
                                                         _el("Name", "Oficina contable"),
                                                         _el("AddressInSpain", None, _el("Address", "Plaza Oficina 9"), _el("PostCode", "41001"),
                                                             _el("Town", "Sevilla"), _el("Province", "Sevilla"), _el("CountryCode", "ESP"))))
    buyer.find("LegalEntity").addprevious(centre)
    seller = root.find("Parties/SellerParty")
    legal = seller.find("LegalEntity")
    address = legal.find("AddressInSpain")
    person = _el("Individual", None, _el("Name", "Juan"), _el("FirstSurname", "Pérez"), _el("SecondSurname", "García"), address)
    legal.addprevious(person)
    seller.remove(legal)
    seller.find("TaxIdentification/PersonTypeCode").text = "F"
    data = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
    d = representar.detail(data)
    assert d.seller.name == "Juan Pérez García" and d.seller.address[0] == "Calle Mayor 1"
    assert d.buyer.name == "Cliente Pruebas SA" and "Plaza Oficina 9" not in d.buyer.address


def test_truncated_lines_and_facturae_batches(monkeypatch):
    import re

    from lxml import etree

    from tools.utils.facturas import lectura, representar

    base = facturas.ubl_invoice()
    line = re.search(rb"<cac:InvoiceLine>.*?</cac:InvoiceLine>", base, re.S).group(0)
    many = base.replace(line, line * 2100, 1)  # 2 líneas de muestra: 2100 copias de la primera + la segunda = 2101
    d = representar.detail(many)
    assert len(d.lines) == 2000 and representar.warnings(d, "es") == ["Se muestran 2000 de 2101 líneas; el XML original las tiene todas."]
    root = _facturae_tree(facturas.facturae())
    invoices = root.find("Invoices")
    second = etree.fromstring(etree.tostring(invoices.find("Invoice")))
    second.find("InvoiceHeader/InvoiceNumber").text = "43"
    invoices.append(second)
    all_ = representar.details_of(*lectura.read_invoice(etree.tostring(root)))
    assert [d.number for d in all_] == ["F202642", "F202643"] and representar.warnings(all_, "en") == []
    page = representar.render(all_, "es", "Facturae 3.2.2", "lote.xml")
    assert page.count("<section>") == 2 and "F202643" in page  # antes solo se representaba la primera
    monkeypatch.setattr("tools.utils.facturas.detalle.MAX_INVOICES", 1)
    all_ = representar.details_of(*lectura.read_invoice(etree.tostring(root)))
    assert representar.warnings(all_, "en") == ["This file contains 2 invoices; the first 1 are represented."]


@respx.mock
def test_one_bad_file_does_not_stop_the_batch(make_ctx, tmp_path, fake_verapdf):
    _gotenberg()
    files = [_file(tmp_path, "buena.xml", facturas.facturae()), _file(tmp_path, "ubl.xml", facturas.ubl_invoice()),
             _file(tmp_path, "nada.xml", b"<pedido/>")]
    ctx, step = _first_stage(make_ctx, "facturae-a-pdf", files)
    ctx.stage = step.stage
    out = run("facturae-a-pdf", ctx)
    names = [o["name"] for o in out]
    assert names == ["buena.pdf", "no-convertidas.txt", "facturas-pdf.zip"]
    text = Path(out[1]["path"]).read_text(encoding="utf-8")
    assert "- ubl.xml: Esta página convierte otra sintaxis" in text and "- nada.xml: El archivo no es una factura" in text
    assert out[1]["note"] == "2 archivo(s) no se han convertido: mira el motivo en este archivo."


@respx.mock
def test_ubl_and_cii_are_checked_against_their_xsd(make_ctx, tmp_path):
    from core.errors import ToolError

    _gotenberg()
    bad = facturas.ubl_invoice().replace(b"<cbc:IssueDate>", b"<cbc:Basura>x</cbc:Basura><cbc:IssueDate>", 1)
    with pytest.raises(ToolError) as err:
        run("ubl-a-pdf", make_ctx("ubl-a-pdf", [_file(tmp_path, "mal.xml", bad)], {"salida": "pdf"}))
    assert (err.value.code, err.value.detail) == ("CORRUPT_FILE", "invoice_xsd_invalid")
    out = run("cii-a-pdf", make_ctx("cii-a-pdf", [_file(tmp_path, "c.xml", facturas.cii_invoice(facturas.CII_MINIMUM))], {"salida": "pdf"}))
    assert out[0]["name"] == "c.pdf"


@respx.mock
def test_verapdf_failure_still_delivers_the_pdf_and_a_failed_check_brings_the_report(make_ctx, tmp_path, fake_verapdf, monkeypatch):
    from core.errors import ErrorCode, ToolError
    from test_desde_pdf import mrr as make_mrr

    _gotenberg()
    ctx, step = _first_stage(make_ctx, "factura-electronica-a-pdf", [_file(tmp_path, "a.xml", facturas.ubl_invoice())])
    ctx.stage = step.stage

    def broken(*_a, **_k):
        raise ToolError(ErrorCode.ENGINE_FAILED, "veraPDF")

    with monkeypatch.context() as m:
        m.setattr("tools.ocr.verapdf.run_verapdf", broken)
        out = run("factura-electronica-a-pdf", ctx)
    assert [o["name"] for o in out] == ["a.pdf"] and out[0]["note"].endswith("No se ha podido comprobar con veraPDF.")
    ctx, step = _first_stage(make_ctx, "factura-electronica-a-pdf", [_file(tmp_path, "b.xml", facturas.ubl_invoice())])
    ctx.stage = step.stage
    fake_verapdf[1]["xml"] = make_mrr(False)
    out = run("factura-electronica-a-pdf", ctx)
    assert out[0]["note"].startswith("PDF/A-3 con el XML original") and "No cumple" in out[0]["note"]
    assert any(o["name"].endswith(".html") for o in out)


# --- Lo que la representación enseña y cómo lo escribe (D-396) --------------------------------------------------------


def _text(page: str) -> str:
    import html
    import re

    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<style.*?</style>", "", page, flags=re.S)))).replace("\u00a0", " ")


def _page(data: bytes, lang: str = "es") -> str:
    from tools.utils.facturas import lectura, representar

    return _text(representar.render(representar.details_of(*lectura.read_invoice(data)), lang, "", "f.xml"))


@pytest.mark.parametrize(("raw", "es", "en"), [
    ("1200.000000", "1200,00", "1,200.00"), ("12345.6", "12.345,60", "12,345.60"), ("-1234567.891", "-1.234.567,891", "-1,234,567.891"),
    ("0.30000000000000004", "0,30", "0.30"), ("-0.00", "0,00", "0.00"), ("1E2", "100,00", "100.00"), ("0.00880", "0,0088", "0.0088"),
    ("1E400000000", "1E400000000", "1E400000000"), ("NaN", "NaN", "NaN"), ("dos", "dos", "dos"), ("", "", ""),
])
def test_amounts_are_written_as_in_each_language_without_losing_digits(raw, es, en):
    from tools.utils.facturas.representar import number

    assert (number(raw, "es"), number(raw, "en")) == (es, en)


def test_dates_ibans_money_and_payment_discounts():
    from tools.utils.facturas import representar as r

    assert (r.day("2026-12-24", "es"), r.day("2026-12-24+01:00", "en"), r.day("20 de mayo", "es"), r.day("2026-99-01", "es")) == (
        "24/12/2026", "24 Dec 2026", "20 de mayo", "2026-99-01")
    assert r.iban("ES9121000418450200051332") == "ES91 2100 0418 4502 0005 1332" and r.iban("0049 1500") == "0049 1500"
    assert (r.money("-5", "EUR", "en"), r.money("5", "CHF", "en"), r.money("5", "CHF", "es")) == ("-€5.00", "CHF\u00a05.00", "5,00\u00a0CHF")
    d = r.detail(facturas.ubl_invoice())
    d.payment_terms = "#SKONTO#TAGE=14#PROZENT=2.00#\n#VERZUG#TAGE=30#PROZENT=5.00#"
    page = _text(r.render(d, "es", "", "f.xml"))
    assert "2 % de descuento si se paga en 14 días" in page and "5 % de recargo por demora a partir de 30 días" in page and "SKONTO" not in page


def test_codes_are_shown_by_name():
    for data in (facturas.ubl_invoice(), facturas.cii_invoice(), facturas.facturae()):
        page = _page(data)
        assert "IVA 21 %" in page and "10 ud." in page and "España" in page, data[:80]
        assert "C62" not in page and "ESP" not in page
    assert "VAT 21%" in _page(facturas.ubl_invoice(), "en") and "10 unit" in _page(facturas.ubl_invoice(), "en")


UBL_LINE = b"""<cac:InvoiceLine><cbc:ID>7</cbc:ID><cbc:Note>Entregado en mano</cbc:Note><cbc:InvoicedQuantity unitCode="KGM">250</cbc:InvoicedQuantity>
<cbc:LineExtensionAmount currencyID="EUR">45.00</cbc:LineExtensionAmount>
<cac:InvoicePeriod><cbc:StartDate>2026-11-01</cbc:StartDate><cbc:EndDate>2026-11-30</cbc:EndDate></cac:InvoicePeriod>
<cac:AllowanceCharge><cbc:ChargeIndicator>false</cbc:ChargeIndicator><cbc:AllowanceChargeReason>Cliente fiel</cbc:AllowanceChargeReason>
<cbc:MultiplierFactorNumeric>10</cbc:MultiplierFactorNumeric><cbc:Amount currencyID="EUR">5.00</cbc:Amount><cbc:BaseAmount currencyID="EUR">50.00</cbc:BaseAmount></cac:AllowanceCharge>
<cac:Item><cbc:Description>Calibre 8, lavada</cbc:Description><cbc:Name>Grava</cbc:Name><cac:SellersItemIdentification><cbc:ID>GR-8</cbc:ID></cac:SellersItemIdentification>
<cac:ClassifiedTaxCategory><cbc:ID>E</cbc:ID><cbc:Percent>0</cbc:Percent><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:ClassifiedTaxCategory></cac:Item>
<cac:Price><cbc:PriceAmount currencyID="EUR">20.00</cbc:PriceAmount><cbc:BaseQuantity unitCode="KGM">100</cbc:BaseQuantity></cac:Price></cac:InvoiceLine>"""


def test_a_ubl_line_says_its_discount_price_base_period_and_notes():
    import re

    base = facturas.ubl_invoice()
    first = re.search(rb"<cac:InvoiceLine>.*?</cac:InvoiceLine>", base, re.S).group(0)
    page = _page(base.replace(first, UBL_LINE, 1))
    for text in ("250 kg", "20,00 por 100 kg", "Exenta de IVA", "Calibre 8, lavada", "Entregado en mano", "Ref.: GR-8",
                 "Periodo: del 01/11/2026 al 30/11/2026", "Descuento: Cliente fiel (10 % de 50,00 €), -5,00 €"):
        assert text in page, text


def test_ubl_sublines_and_accounting_currency():
    from tools.utils.facturas import representar

    base = facturas.ubl_invoice()
    sub = UBL_LINE.replace(b"InvoiceLine>", b"SubInvoiceLine>").replace(b"Grava", b"Arena")
    page = representar.render(representar.detail(base.replace(b"</cac:InvoiceLine>", sub + b"</cac:InvoiceLine>", 1)), "es", "", "f.xml")
    assert "Arena" in page and "padding-left:5mm" in page
    other = b'<cac:TaxTotal><cbc:TaxAmount currencyID="SEK">4000.00</cbc:TaxAmount></cac:TaxTotal>'
    page = _page(base.replace(b"<cac:TaxTotal>", other + b"<cac:TaxTotal>", 1))
    assert "Impuestos en SEK 4000,00 SEK" in page and "Impuestos 347,55 €" in page  # y no 4000 € de impuestos


def _full_facturae() -> bytes:
    """Una Facturae para la Administración con lo que traen las de verdad; cumple el XSD (se comprueba en su prueba)."""
    from lxml import etree

    root = _facturae_tree(facturas.facturae())
    invoice, buyer = root.find("Invoices/Invoice"), root.find("Parties/BuyerParty")
    address = [_el("Address", "Plaza Nueva 1"), _el("PostCode", "41001"), _el("Town", "Sevilla"), _el("Province", "Sevilla"), _el("CountryCode", "ESP")]
    centres = [_el("AdministrativeCentre", None, _el("CentreCode", "L01410917"), _el("RoleTypeCode", role), _el("Name", name),
                   _el("AddressInSpain", None, *[_el(a.tag, a.text) for a in address])) for role, name in (("01", "Intervención"), ("02", "Alcaldía"))]
    buyer.find("LegalEntity").addprevious(_el("AdministrativeCentres", None, *centres))
    line = invoice.find("Items/InvoiceLine")
    line.find("TotalCost").addnext(_el("DiscountsAndRebates", None, _el("Discount", None, _el("DiscountReason", "Cliente habitual"),
                                                                     _el("DiscountRate", "10.0000"), _el("DiscountAmount", "120.000000"))))
    line.find("GrossAmount").text = "1080.000000"
    line.append(_el("ArticleCode", "LIC-01"))
    tax = invoice.find("TaxesOutputs/Tax")
    tax.extend([_el("EquivalenceSurcharge", "5.20"), _el("EquivalenceSurchargeAmount", None, _el("TotalAmount", "79.82"))])
    plan = invoice.find("PaymentDetails")
    later = etree.fromstring(etree.tostring(plan.find("Installment")))
    later.find("InstallmentDueDate").text = "2027-02-28"
    plan.append(later)
    attached = _el("Attachment", None, _el("AttachmentCompressionAlgorithm", "NONE"), _el("AttachmentFormat", "pdf"), _el("AttachmentEncoding", "BASE64"),
                   _el("AttachmentDescription", "Parte de horas"), _el("AttachmentData", "JVBERi0xLjQK"))
    legal = _el("LegalLiterals", None, _el("LegalReference", "Recargo de equivalencia: art. 154 de la Ley 37/1992."))
    plan.addnext(legal)
    legal.addnext(_el("AdditionalData", None, _el("RelatedDocuments", None, attached)))
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8")


def test_a_facturae_shows_dir3_surcharge_discounts_every_due_date_and_legal_mentions():
    page = _page(_full_facturae())
    for text in ("Oficina contable: L01410917 · Intervención", "Órgano gestor: L01410917 · Alcaldía", "Recargo de equivalencia 5,2 % 1655,00 € 79,82 €",
                 "Descuento: Cliente habitual (10 %), -120,00 €", "1080,00", "Ref.: LIC-01", "28/02/2027", "Transferencia",
                 "Recargo de equivalencia: art. 154 de la Ley 37/1992.", "anexo-1.pdf · Parte de horas"):
        assert text in page, text


@respx.mock
def test_the_attachments_of_the_invoice_travel_in_the_pdfa3_and_not_in_the_plain_pdf(make_ctx, tmp_path, fake_verapdf):
    _gotenberg()
    data = _full_facturae()
    ctx, step = _first_stage(make_ctx, "facturae-a-pdf", [_file(tmp_path, "f.xml", data)])  # pasa también el XSD oficial
    with pikepdf.open(ctx.store.job_dir(ctx.job_id) / "stage" / "0.pdf") as pdf:
        assert pdf.attachments["anexo-1.pdf"].get_file().read_bytes() == b"%PDF-1.4\n" and pdf.attachments["f.xml"].get_file().read_bytes() == data
        assert [str(f.AFRelationship) for f in pdf.Root.AF] == ["/Source", "/Supplement"]
        assert pdf.attachments["anexo-1.pdf"].obj.EF.F.Subtype == pikepdf.Name("/application/pdf")
    ctx.stage = step.stage
    assert "También lleva los anexos de la factura: anexo-1.pdf." in run("facturae-a-pdf", ctx)[0]["note"]
    out = run("facturae-a-pdf", make_ctx("facturae-a-pdf", [_file(tmp_path, "g.xml", data)], {"salida": "pdf"}))
    with pikepdf.open(out[0]["path"]) as pdf:
        assert not pdf.attachments


def test_only_ordinary_documents_are_attached_and_names_do_not_clash():
    from tools.utils.facturas import convertir

    files = [("../a.pdf", "application/pdf", b"1"), ("factura.XML", "text/xml", b"2"), ("a.pdf", "", b"3"), ("virus.exe", "application/pdf", b"4"),
             ("enorme.png", "image/png", b"0" * (convertir.MAX_EXTRA_BYTES + 1))]
    from tools.utils.facturas.lectura import attachment_name

    kept = convertir._supplements([(attachment_name(n, m), m, c) for n, m, c in files], "factura.xml")
    assert kept == [("a.pdf", "application/pdf", b"1"), ("factura-2.XML", "text/xml", b"2"), ("a-2.pdf", "application/pdf", b"3")]


# ——— FatturaPA: la factura italiana, que casi siempre llega como .xml.p7m (D-403) ———

@respx.mock
def test_italian_invoice_is_represented_with_its_own_rules(make_ctx, tmp_path):
    sent = _gotenberg()
    out = run("factura-electronica-a-pdf", make_ctx("factura-electronica-a-pdf", [_file(tmp_path, "it.xml", facturas.fatturapa())], {"salida": "pdf"}))
    page = sent.calls[0].request.content.decode("utf-8", "replace").replace("\u00a0", " ")
    for text in ("Minuta de honorarios", "ALPHA SRL", "IT01234567890", "FatturaPA FPR12", "Caja de previsión: Inarcassa (4 % de 1000,00 €)",
                 "Retención de IRPF (personas físicas) 20 %", "Excluida de IVA (art. 15)", "Transferencia", "IT60 X054 2811 1010 0000 0123 456",
                 "123 (01/09/2012)", "C-9 (31/01/2026)", "Forfettario (tanto alzado)", "copia di cortesia.pdf", "Lavori di novembre"):
        assert text in page, text
    total, held, payable = (page.index(x) for x in ("1318,80 €", "-200,00 €", "1118,80 €"))
    assert total < held < payable  # el total italiano es antes de la retención
    assert "sin comprobar su esquema" in out[0]["note"]


def test_italian_credit_note_batch_and_amounts():
    from tools.utils.facturas import fatturapa, representar

    root, inv = fatturapa.open_invoice(facturas.fatturapa("TD04", bodies=3))
    details = representar.details_of(root, inv)
    assert (inv.syntax, inv.number, inv.total) == ("fatturapa", "123", "1318.80") and len(details) == 3 == details[0].invoice_count
    d = details[0]
    assert (d.kind, d.net, d.tax, d.total, d.payable) == ("abono", "1090.00", "228.80", "1318.80", "1118.80")
    assert [name for name, _mime, _content in inv.attachments] == ["copia di cortesia.pdf"] * 3
    assert "<h1>Abono</h1>" in representar.render(details, "es", d.spec, "it.xml") and "<h1>Credit note</h1>" in representar.render(d, "en", d.spec, "it.xml")


def test_italian_invoice_is_still_out_of_the_validator_and_of_the_other_pages(make_ctx, tmp_path):
    from tools.utils.facturas import lectura

    with pytest.raises(ToolError) as err:
        lectura.read_invoice(facturas.fatturapa())  # la que usa validar-factura-electronica, que lo dice en su informe
    assert err.value.detail == "not_invoice"
    with pytest.raises(ToolError) as err:
        run("facturae-a-pdf", make_ctx("facturae-a-pdf", [_file(tmp_path, "it.xml", facturas.fatturapa())]))
    assert err.value.detail == "invoice_syntax:fatturapa>facturae"
    empty = facturas.fatturapa().split(b"<FatturaElettronicaBody>")[0] + b"</p:FatturaElettronica>"
    with pytest.raises(ToolError) as err:
        run("factura-electronica-a-pdf", make_ctx("factura-electronica-a-pdf", [_file(tmp_path, "vacia.xml", empty)]))
    assert err.value.detail == "not_invoice"
