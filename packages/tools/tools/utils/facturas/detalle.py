"""Los datos completos de una factura electrónica, para representarla (F4-D2, 7.14): UBL, CII y Facturae.

Todo se copia del XML tal como está escrito; el formato de fechas e importes y los nombres de los códigos los pone
`representar`. En Facturae se navega por rutas explícitas de hijos directos (una búsqueda por todo el subárbol confunde la
dirección de un centro administrativo con la del cliente, o el IRPF de una línea con su IVA; D-194).

Un «dato» suelto (de la cabecera o de una línea) es una tupla con su clave y sus valores: `("order", "PED-7")`,
`("period", inicio, fin)`, `("allowance", motivo, porcentaje, base, importe)` o `("text", texto)`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from tools.utils.facturas import lectura

NS = {**lectura.NS, "qdt": "urn:un:unece:uncefact:data:standard:QualifiedDataType:100"}
MAX_LINES = 2000
MAX_INVOICES = 200
MAX_TAXES = 50
MAX_ITEMS = 30  # de cada lista corta: referencias, notas, pagos, descuentos…
MAX_LEVEL = 6
Fact = tuple[str, ...]


@dataclass
class Party:
    name: str = ""
    vat: str = ""
    address: list[str] = field(default_factory=list)
    email: str = ""
    country: str = ""  # código, sin traducir
    trade_name: str = ""
    tax_number: str = ""  # el que no es el NIF-IVA
    registration: list[str] = field(default_factory=list)  # registro mercantil, forma jurídica
    ids: list[str] = field(default_factory=list)  # número de cliente o de proveedor, GLN…
    endpoint: str = ""  # dirección electrónica (Peppol) si no es un correo
    contact: str = ""
    phone: str = ""
    web: str = ""
    centres: list[tuple[str, str, str]] = field(default_factory=list)  # (papel, código, nombre) en Facturae


@dataclass
class Payment:
    means: str = ""
    text: str = ""
    due: str = ""
    amount: str = ""
    iban: str = ""
    holder: str = ""
    bic: str = ""
    reference: str = ""
    debit: str = ""  # cuenta en la que se carga
    mandate: str = ""
    card: str = ""
    info: str = ""


@dataclass
class Detail:
    syntax: str
    spec: str = ""
    kind: str = "factura"  # factura, abono (UBL CreditNote y CII 381) o rectificativa (Facturae OR y CR, y tipo 384)
    number: str = ""
    date: str = ""
    due: str = ""
    currency: str = ""
    language: str = ""
    seller: Party = field(default_factory=Party)
    buyer: Party = field(default_factory=Party)
    # descripcion, cantidad, unidad, precio, importe e iva; y además id, impuesto, por, extra (datos) y nivel
    lines: list[dict] = field(default_factory=list)
    line_count: int = 0  # todas las líneas del XML (se representan como mucho MAX_LINES)
    taxes: list[dict] = field(default_factory=list)  # categoria, tipo, base y cuota; motivo si lo hay
    withheld: list[dict] = field(default_factory=list)  # retenciones de Facturae (IRPF), mismas claves
    net: str = ""
    allowances: str = ""
    charges: str = ""
    tax: str = ""
    withheld_total: str = ""
    total: str = ""
    prepaid: str = ""
    payable: str = ""
    iban: str = ""
    payment_terms: str = ""
    notes: list[str] = field(default_factory=list)
    reference: str = ""
    corrected: str = ""
    invoice_count: int = 1  # Facturae en lote
    doc_type: str = ""  # UNTDID 1001
    variants: list[str] = field(default_factory=list)  # Facturae: simplificada, autofactura, recapitulativa o copia
    facts: list[Fact] = field(default_factory=list)  # referencias, periodo, fechas y motivo de la rectificación
    others: list[tuple[str, Party]] = field(default_factory=list)  # entrega, beneficiario del pago, representante fiscal…
    adjustments: list[Fact] = field(default_factory=list)  # descuentos y cargos de toda la factura
    extra_totals: list[tuple[str, str]] = field(default_factory=list)  # redondeo, suplidos, retención de garantía…
    lines_total: str = ""
    tax_other: tuple[str, str] = ("", "")  # el impuesto en la moneda contable: (importe, moneda)
    payments: list[Payment] = field(default_factory=list)
    legal: list[str] = field(default_factory=list)
    documents: list[tuple[str, str]] = field(default_factory=list)  # (nombre, descripción o dirección)


def _t(node, path: str) -> str:
    if node is None:
        return ""
    found = node.find(path, NS)
    return (found.text or "").strip() if found is not None and found.text else ""


def _all(node, path: str, limit: int = MAX_ITEMS) -> list:
    return node.findall(path, NS)[:limit] if node is not None else []


def _texts(node, path: str, limit: int = MAX_ITEMS) -> list[str]:
    return [n.text.strip() for n in _all(node, path, limit) if n.text and n.text.strip()]


def _facts(*pairs: tuple[str, str]) -> list[Fact]:
    return [p for p in pairs if any(p[1:])]


def _nonzero(value: str) -> str:
    """«0.00» no se enseña."""
    return value if re.sub(r"[0.,\s-]", "", value) else ""


def _note(text: str) -> str:
    """La nota sin el código de asunto que XRechnung le pone delante («#AAI#…»)."""
    return re.sub(r"^#[A-Z]{3}#\s*", "", text)


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(v for v in values if v))


# ——— UBL ———

def _ubl_address(addr) -> tuple[list[str], str]:
    town = " ".join(x for x in (_t(addr, "cbc:PostalZone"), _t(addr, "cbc:CityName")) if x)
    lines = [_t(addr, "cbc:StreetName"), _t(addr, "cbc:AdditionalStreetName"), *_texts(addr, "cac:AddressLine/cbc:Line", 5), town,
             _t(addr, "cbc:CountrySubentity")]
    return [x for x in lines if x], _t(addr, "cac:Country/cbc:IdentificationCode")


def _ubl_party(party) -> Party:
    if party is None:
        return Party()
    legal, trade = _t(party, "cac:PartyLegalEntity/cbc:RegistrationName"), _t(party, "cac:PartyName/cbc:Name")
    schemes = [(_t(s, "cac:TaxScheme/cbc:ID").upper(), _t(s, "cbc:CompanyID")) for s in _all(party, "cac:PartyTaxScheme", 5)]
    vat = next((v for s, v in schemes if s == "VAT"), "") or (schemes[0][1] if schemes else "")
    address, country = _ubl_address(party.find("cac:PostalAddress", NS))
    email, endpoint = _t(party, "cac:Contact/cbc:ElectronicMail"), _t(party, "cbc:EndpointID")
    return Party(name=legal or trade, vat=vat, address=address, country=country, email=email or (endpoint if "@" in endpoint else ""),
                 trade_name=trade if legal and trade != legal else "", tax_number=next((v for _s, v in schemes if v != vat), ""),
                 registration=_unique([_t(party, "cac:PartyLegalEntity/cbc:CompanyID"), _t(party, "cac:PartyLegalEntity/cbc:CompanyLegalForm")]),
                 ids=_unique(_texts(party, "cac:PartyIdentification/cbc:ID", 5)), endpoint="" if "@" in endpoint and (endpoint == email or not email) else endpoint,
                 contact=_t(party, "cac:Contact/cbc:Name"), phone=_t(party, "cac:Contact/cbc:Telephone"))


def _ubl_adjustment(node) -> Fact:
    kind = "charge" if _t(node, "cbc:ChargeIndicator").lower() in ("true", "1") else "allowance"
    return (kind, _t(node, "cbc:AllowanceChargeReason"), _t(node, "cbc:MultiplierFactorNumeric"), _t(node, "cbc:BaseAmount"), _t(node, "cbc:Amount"))


def _ubl_line(line, quantity: str, level: int) -> dict:
    q, item, price = line.find(quantity, NS), line.find("cac:Item", NS), line.find("cac:Price", NS)
    base = price.find("cbc:BaseQuantity", NS) if price is not None else None
    title = _t(item, "cbc:Name")
    detail = [d for d in _texts(item, "cbc:Description", 5) if d != title]
    extra: list[Fact] = [("text", d) for d in (detail if title else detail[1:])]
    extra += [("prop", _t(p, "cbc:Name"), _t(p, "cbc:Value")) for p in _all(item, "cac:AdditionalItemProperty")]
    extra += _facts(("code", _t(item, "cac:SellersItemIdentification/cbc:ID")), ("buyer_code", _t(item, "cac:BuyersItemIdentification/cbc:ID")),
                    ("standard_code", _t(item, "cac:StandardItemIdentification/cbc:ID")),
                    ("class_code", ", ".join(_texts(item, "cac:CommodityClassification/cbc:ItemClassificationCode", 5))),
                    ("origin", _t(item, "cac:OriginCountry/cbc:IdentificationCode")),
                    ("period", _t(line, "cac:InvoicePeriod/cbc:StartDate"), _t(line, "cac:InvoicePeriod/cbc:EndDate")),
                    ("order_line", _t(line, "cac:OrderLineReference/cbc:LineID")), ("object", _t(line, "cac:DocumentReference/cbc:ID")),
                    ("cost_centre", _t(line, "cbc:AccountingCost")),
                    ("gross_price", _t(price, "cac:AllowanceCharge/cbc:BaseAmount"), _t(price, "cac:AllowanceCharge/cbc:Amount")))
    extra += [_ubl_adjustment(a) for a in _all(line, "cac:AllowanceCharge")]
    extra += [("text", _note(n)) for n in _texts(line, "cbc:Note", 5)]
    category = item.find("cac:ClassifiedTaxCategory", NS) if item is not None else None
    return {"descripcion": title or (detail[0] if detail else ""), "cantidad": (q.text or "").strip() if q is not None else "",
            "unidad": q.get("unitCode", "") if q is not None else "", "precio": _t(price, "cbc:PriceAmount"),
            "importe": _t(line, "cbc:LineExtensionAmount"), "iva": _t(category, "cbc:Percent"), "id": _t(line, "cbc:ID"),
            "impuestos": _facts((_t(category, "cbc:ID"), _t(category, "cbc:Percent"))) if category is not None else [],
            "por": ((base.text or "").strip(), base.get("unitCode", "")) if base is not None else ("", ""), "extra": extra, "nivel": level}


def _ubl_lines(d: Detail, nodes: list, quantity: str, budget: int, level: int = 0) -> None:
    for line in nodes:
        d.line_count += 1
        if len(d.lines) < budget:
            d.lines.append(_ubl_line(line, quantity, level))
        if level < MAX_LEVEL:
            _ubl_lines(d, line.findall("cac:SubInvoiceLine", NS) + line.findall("cac:SubCreditNoteLine", NS), quantity, budget, level + 1)


def _ubl_payment(node) -> Payment:
    means = node.find("cbc:PaymentMeansCode", NS)
    account = "cac:PayeeFinancialAccount"
    return Payment(means=(means.text or "").strip() if means is not None else "", text=means.get("name", "") if means is not None else "",
                   due=_t(node, "cbc:PaymentDueDate"), iban=_t(node, f"{account}/cbc:ID"), holder=_t(node, f"{account}/cbc:Name"),
                   bic=_t(node, f"{account}/cac:FinancialInstitutionBranch/cbc:ID"), reference=", ".join(_unique(_texts(node, "cbc:PaymentID", 5))),
                   debit=_t(node, "cac:PaymentMandate/cac:PayerFinancialAccount/cbc:ID"), mandate=_t(node, "cac:PaymentMandate/cbc:ID"),
                   card=_t(node, "cac:CardAccount/cbc:PrimaryAccountNumberID"), info=" ".join(_texts(node, "cbc:InstructionNote", 3)))


def _ubl(root) -> Detail:
    inv = lectura._ubl(root)
    credit = inv.kind == "abono"
    d = Detail("ubl", inv.spec, inv.kind, inv.number, inv.date, _t(root, "cbc:DueDate") or _t(root, "cac:PaymentMeans/cbc:PaymentDueDate"),
               inv.currency, doc_type=_t(root, "cbc:CreditNoteTypeCode" if credit else "cbc:InvoiceTypeCode"))
    d.seller = _ubl_party(root.find("cac:AccountingSupplierParty/cac:Party", NS))
    d.buyer = _ubl_party(root.find("cac:AccountingCustomerParty/cac:Party", NS))
    tag, qty = ("cac:CreditNoteLine", "cbc:CreditedQuantity") if credit else ("cac:InvoiceLine", "cbc:InvoicedQuantity")
    _ubl_lines(d, root.findall(tag, NS), qty, MAX_LINES)
    totals = root.findall("cac:TaxTotal", NS)
    own = next((x for x in totals if x.find("cbc:TaxAmount", NS) is not None
                and x.find("cbc:TaxAmount", NS).get("currencyID", d.currency) == d.currency), totals[0] if totals else None)
    for sub in _all(own, "cac:TaxSubtotal", MAX_TAXES):
        row = {"categoria": _t(sub, "cac:TaxCategory/cbc:ID"), "tipo": _t(sub, "cac:TaxCategory/cbc:Percent"),
               "base": _t(sub, "cbc:TaxableAmount"), "cuota": _t(sub, "cbc:TaxAmount")}
        reason = _t(sub, "cac:TaxCategory/cbc:TaxExemptionReason") or _t(sub, "cac:TaxCategory/cbc:TaxExemptionReasonCode")
        d.taxes.append({**row, "motivo": reason} if reason else row)
    d.tax = _t(own, "cbc:TaxAmount")
    for other in totals:
        amount = other.find("cbc:TaxAmount", NS)
        if other is not own and amount is not None and amount.get("currencyID", d.currency) != d.currency:
            d.tax_other = ((amount.text or "").strip(), amount.get("currencyID", ""))
    total = "cac:LegalMonetaryTotal"
    d.lines_total, d.net = _t(root, f"{total}/cbc:LineExtensionAmount"), _t(root, f"{total}/cbc:TaxExclusiveAmount")
    d.allowances, d.charges = _t(root, f"{total}/cbc:AllowanceTotalAmount"), _t(root, f"{total}/cbc:ChargeTotalAmount")
    d.total = _t(root, f"{total}/cbc:TaxInclusiveAmount")
    d.prepaid, d.payable = _t(root, f"{total}/cbc:PrepaidAmount"), _t(root, f"{total}/cbc:PayableAmount")
    d.extra_totals = _facts(("rounding", _nonzero(_t(root, f"{total}/cbc:PayableRoundingAmount"))))
    d.adjustments = [_ubl_adjustment(a) for a in _all(root, "cac:AllowanceCharge")]
    d.payments = [_ubl_payment(p) for p in _all(root, "cac:PaymentMeans")]
    d.iban = next((p.iban for p in d.payments if p.iban), "")
    d.payment_terms = "\n".join(_texts(root, "cac:PaymentTerms/cbc:Note", 10))
    d.notes = [_note(n) for n in _texts(root, "cbc:Note", 10)]
    d.reference = _t(root, "cbc:BuyerReference")
    refs = _all(root, "cac:BillingReference/cac:InvoiceDocumentReference")
    d.corrected = ", ".join(_unique([_t(r, "cbc:ID") for r in refs]))
    extra_docs = _all(root, "cac:AdditionalDocumentReference")
    objects = [r for r in extra_docs if _t(r, "cbc:DocumentTypeCode") == "130"]
    d.facts = _facts(("corrected_date", _t(refs[0], "cbc:IssueDate") if len(refs) == 1 else ""), ("tax_point", _t(root, "cbc:TaxPointDate")),
                     ("delivery_date", _t(root, "cac:Delivery/cbc:ActualDeliveryDate")),
                     ("period", _t(root, "cac:InvoicePeriod/cbc:StartDate"), _t(root, "cac:InvoicePeriod/cbc:EndDate")),
                     ("order", _t(root, "cac:OrderReference/cbc:ID")), ("sales_order", _t(root, "cac:OrderReference/cbc:SalesOrderID")),
                     ("contract", _t(root, "cac:ContractDocumentReference/cbc:ID")), ("project", _t(root, "cac:ProjectReference/cbc:ID")),
                     ("delivery_note", _t(root, "cac:DespatchDocumentReference/cbc:ID")), ("receipt", _t(root, "cac:ReceiptDocumentReference/cbc:ID")),
                     ("tender", _t(root, "cac:OriginatorDocumentReference/cbc:ID")),
                     ("object", ", ".join(_unique([_t(r, "cbc:ID") for r in objects]))), ("cost_centre", _t(root, "cbc:AccountingCost")))
    for ref in extra_docs:
        if ref not in objects:
            obj = ref.find("cac:Attachment/cbc:EmbeddedDocumentBinaryObject", NS)
            name = (obj.get("filename") if obj is not None else "") or _t(ref, "cbc:ID")
            d.documents.append((lectura.attachment_name(name, obj.get("mimeCode", "")) if obj is not None else name,
                                " · ".join(_unique([_t(ref, "cbc:DocumentDescription"), _t(ref, "cac:Attachment/cac:ExternalReference/cbc:URI")]))))
    place = root.find("cac:Delivery", NS)
    if place is not None:
        address, country = _ubl_address(place.find("cac:DeliveryLocation/cac:Address", NS))
        d.others.append(("delivery", Party(name=_t(place, "cac:DeliveryParty/cac:PartyName/cbc:Name"), address=address, country=country)))
    for key, path in (("payee", "cac:PayeeParty"), ("representative", "cac:TaxRepresentativeParty")):
        d.others.append((key, _ubl_party(root.find(path, NS))))
    return d


# ——— CII ———

def _date(raw: str) -> str:
    return f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}" if re.fullmatch(r"\d{8}", raw or "") else raw


def _when(node, path: str) -> str:
    """Una fecha de CII: `<x><udt:DateTimeString format="102">20261224`."""
    found = node.find(path, NS) if node is not None else None
    child = next((c for c in found if isinstance(c.tag, str) and c.text), None) if found is not None else None
    return _date(child.text.strip()) if child is not None else ""


def _cii_party(party) -> Party:
    if party is None:
        return Party()
    addr = party.find("ram:PostalTradeAddress", NS)
    town = " ".join(x for x in (_t(addr, "ram:PostcodeCode"), _t(addr, "ram:CityName")) if x)
    lines = [_t(addr, "ram:LineOne"), _t(addr, "ram:LineTwo"), _t(addr, "ram:LineThree"), town, _t(addr, "ram:CountrySubDivisionName")]
    contact = party.find("ram:DefinedTradeContact", NS)
    # Correo de contacto; si no lo hay, la dirección electrónica (BT-34/BT-49), que en la práctica suele ser un correo.
    mail, endpoint = _t(contact, "ram:EmailURIUniversalCommunication/ram:URIID"), _t(party, "ram:URIUniversalCommunication/ram:URIID")
    email = mail or endpoint
    ids = [(n.get("schemeID", ""), (n.text or "").strip()) for n in _all(party, "ram:SpecifiedTaxRegistration/ram:ID", 5)]
    vat = next((v for s, v in ids if s == "VA"), "") or (ids[0][1] if ids else "")
    legal, trade = _t(party, "ram:Name"), _t(party, "ram:SpecifiedLegalOrganization/ram:TradingBusinessName")
    return Party(name=legal or trade, vat=vat, address=[x for x in lines if x], country=_t(addr, "ram:CountryID"), email=email,
                 trade_name=trade if legal and trade != legal else "", tax_number=next((v for _s, v in ids if v != vat), ""),
                 registration=_unique([_t(party, "ram:SpecifiedLegalOrganization/ram:ID"), _t(party, "ram:Description")]),
                 ids=_unique(_texts(party, "ram:ID", 5) + _texts(party, "ram:GlobalID", 5)), endpoint=endpoint if endpoint != email else "",
                 contact=_t(contact, "ram:PersonName") or _t(contact, "ram:DepartmentName"),
                 phone=_t(contact, "ram:TelephoneUniversalCommunication/ram:CompleteNumber"))


def _cii_adjustment(node) -> Fact:
    kind = "charge" if _t(node, "ram:ChargeIndicator/udt:Indicator").lower() in ("true", "1") else "allowance"
    return (kind, _t(node, "ram:Reason"), _t(node, "ram:CalculationPercent"), _t(node, "ram:BasisAmount"), _t(node, "ram:ActualAmount"))


def _cii_line(line) -> dict:
    document, product = line.find("ram:AssociatedDocumentLineDocument", NS), line.find("ram:SpecifiedTradeProduct", NS)
    agreement, settlement = line.find("ram:SpecifiedLineTradeAgreement", NS), line.find("ram:SpecifiedLineTradeSettlement", NS)
    q = line.find("ram:SpecifiedLineTradeDelivery/ram:BilledQuantity", NS)
    net = "ram:NetPriceProductTradePrice"
    base = agreement.find(f"{net}/ram:BasisQuantity", NS) if agreement is not None else None
    detail = _t(product, "ram:Description")
    extra: list[Fact] = _facts(("text", detail)) if detail != _t(product, "ram:Name") else []
    extra += [("prop", _t(p, "ram:Description"), _t(p, "ram:Value")) for p in _all(product, "ram:ApplicableProductCharacteristic")]
    gross = "ram:GrossPriceProductTradePrice"
    discount = _t(agreement, f"{gross}/ram:AppliedTradeAllowanceCharge/ram:ActualAmount")
    extra += _facts(("code", _t(product, "ram:SellerAssignedID")), ("buyer_code", _t(product, "ram:BuyerAssignedID")),
                    ("standard_code", _t(product, "ram:GlobalID")),
                    ("class_code", ", ".join(_texts(product, "ram:DesignatedProductClassification/ram:ClassCode", 5))),
                    ("origin", _t(product, "ram:OriginTradeCountry/ram:ID")),
                    ("period", _when(settlement, "ram:BillingSpecifiedPeriod/ram:StartDateTime"), _when(settlement, "ram:BillingSpecifiedPeriod/ram:EndDateTime")),
                    ("order_line", _t(agreement, "ram:BuyerOrderReferencedDocument/ram:LineID")),
                    ("object", _t(settlement, "ram:AdditionalReferencedDocument/ram:IssuerAssignedID")),
                    ("cost_centre", _t(settlement, "ram:ReceivableSpecifiedTradeAccountingAccount/ram:ID")),
                    ("gross_price", _t(agreement, f"{gross}/ram:ChargeAmount") if _nonzero(discount) else "", _nonzero(discount)))
    extra += [_cii_adjustment(a) for a in _all(settlement, "ram:SpecifiedTradeAllowanceCharge")]
    extra += [("text", n) for n in _texts(document, "ram:IncludedNote/ram:Content", 5)]
    rate = _t(settlement, "ram:ApplicableTradeTax/ram:RateApplicablePercent")
    return {"descripcion": _t(product, "ram:Name") or detail, "cantidad": (q.text or "").strip() if q is not None else "",
            "unidad": q.get("unitCode", "") if q is not None else "", "precio": _t(agreement, f"{net}/ram:ChargeAmount"),
            "importe": _t(settlement, "ram:SpecifiedTradeSettlementLineMonetarySummation/ram:LineTotalAmount"), "iva": rate,
            "id": _t(document, "ram:LineID"), "impuestos": _facts((_t(settlement, "ram:ApplicableTradeTax/ram:CategoryCode"), rate)),
            "por": ((base.text or "").strip(), base.get("unitCode", "")) if base is not None else ("", ""), "extra": extra,
            "nivel": 1 if _t(document, "ram:ParentLineID") else 0}


def _cii_payment(node) -> Payment:
    account = "ram:PayeePartyCreditorFinancialAccount"
    return Payment(means=_t(node, "ram:TypeCode"), text=_t(node, "ram:Information"),
                   iban=_t(node, f"{account}/ram:IBANID") or _t(node, f"{account}/ram:ProprietaryID"), holder=_t(node, f"{account}/ram:AccountName"),
                   bic=_t(node, "ram:PayeeSpecifiedCreditorFinancialInstitution/ram:BICID"),
                   debit=_t(node, "ram:PayerPartyDebtorFinancialAccount/ram:IBANID"),
                   card=_t(node, "ram:ApplicableTradeSettlementFinancialCard/ram:ID"))


def _cii(root) -> Detail:
    inv = lectura._cii(root)
    tx = root.find("rsm:SupplyChainTradeTransaction", NS)
    agreement, delivery, settlement = (tx.find(f"ram:ApplicableHeaderTrade{x}", NS) if tx is not None else None
                                       for x in ("Agreement", "Delivery", "Settlement"))
    terms = _all(settlement, "ram:SpecifiedTradePaymentTerms")
    dues = [_when(x, "ram:DueDateDateTime") for x in terms]
    d = Detail("cii", inv.spec, inv.kind, inv.number, inv.date, next((x for x in dues if x), ""), inv.currency,
               doc_type=_t(root, "rsm:ExchangedDocument/ram:TypeCode"))
    d.seller = _cii_party(agreement.find("ram:SellerTradeParty", NS) if agreement is not None else None)
    d.buyer = _cii_party(agreement.find("ram:BuyerTradeParty", NS) if agreement is not None else None)
    lines = tx.findall("ram:IncludedSupplyChainTradeLineItem", NS) if tx is not None else []
    d.line_count = len(lines)
    d.lines = [_cii_line(line) for line in lines[:MAX_LINES]]
    for tax in _all(settlement, "ram:ApplicableTradeTax", MAX_TAXES):
        row = {"categoria": _t(tax, "ram:CategoryCode"), "tipo": _t(tax, "ram:RateApplicablePercent"),
               "base": _t(tax, "ram:BasisAmount"), "cuota": _t(tax, "ram:CalculatedAmount")}
        reason = _t(tax, "ram:ExemptionReason") or _t(tax, "ram:ExemptionReasonCode")
        d.taxes.append({**row, "motivo": reason} if reason else row)
    summary = "ram:SpecifiedTradeSettlementHeaderMonetarySummation"
    d.lines_total, d.net = _t(settlement, f"{summary}/ram:LineTotalAmount"), _t(settlement, f"{summary}/ram:TaxBasisTotalAmount")
    d.allowances, d.charges = _t(settlement, f"{summary}/ram:AllowanceTotalAmount"), _t(settlement, f"{summary}/ram:ChargeTotalAmount")
    for k, amount in enumerate(_all(settlement, f"{summary}/ram:TaxTotalAmount", 3)):  # la segunda, en la moneda contable
        if amount.get("currencyID", d.currency) == d.currency or (k == 0 and not d.tax):
            d.tax = (amount.text or "").strip()
        else:
            d.tax_other = ((amount.text or "").strip(), amount.get("currencyID", ""))
    d.total, d.prepaid = _t(settlement, f"{summary}/ram:GrandTotalAmount"), _t(settlement, f"{summary}/ram:TotalPrepaidAmount")
    d.payable = _t(settlement, f"{summary}/ram:DuePayableAmount")
    d.extra_totals = _facts(("rounding", _nonzero(_t(settlement, f"{summary}/ram:RoundingAmount"))))
    d.adjustments = [_cii_adjustment(a) for a in _all(settlement, "ram:SpecifiedTradeAllowanceCharge")]
    d.payments = [_cii_payment(p) for p in _all(settlement, "ram:SpecifiedTradeSettlementPaymentMeans")]
    reference, mandate = _t(settlement, "ram:PaymentReference"), next((m for m in (_t(x, "ram:DirectDebitMandateID") for x in terms) if m), "")
    if (reference or mandate) and not d.payments:
        d.payments.append(Payment())
    for payment in d.payments[:1]:
        payment.reference, payment.mandate = reference, mandate
    d.payments += [Payment(due=due, amount=_t(x, "ram:PartialPaymentAmount")) for due, x in zip(dues[1:], terms[1:], strict=True) if due]
    d.iban = next((p.iban for p in d.payments if p.iban), "")
    d.payment_terms = "\n".join(x for x in (_t(term, "ram:Description") for term in terms) if x)
    d.notes = [_note(n) for n in _texts(root, "rsm:ExchangedDocument/ram:IncludedNote/ram:Content", 10)]
    d.reference = _t(agreement, "ram:BuyerReference")
    refs = _all(settlement, "ram:InvoiceReferencedDocument")
    d.corrected = ", ".join(_unique([_t(r, "ram:IssuerAssignedID") for r in refs]))
    extra_docs = _all(agreement, "ram:AdditionalReferencedDocument")
    typed = {code: ", ".join(_unique([_t(r, "ram:IssuerAssignedID") for r in extra_docs if _t(r, "ram:TypeCode") == code])) for code in ("50", "130")}
    d.facts = _facts(("corrected_date", _when(refs[0], "ram:FormattedIssueDateTime") if len(refs) == 1 else ""),
                     ("tax_point", next((x for x in (_when(tax, "ram:TaxPointDate") for tax in _all(settlement, "ram:ApplicableTradeTax")) if x), "")),
                     ("delivery_date", _when(delivery, "ram:ActualDeliverySupplyChainEvent/ram:OccurrenceDateTime")),
                     ("period", _when(settlement, "ram:BillingSpecifiedPeriod/ram:StartDateTime"), _when(settlement, "ram:BillingSpecifiedPeriod/ram:EndDateTime")),
                     ("order", _t(agreement, "ram:BuyerOrderReferencedDocument/ram:IssuerAssignedID")),
                     ("sales_order", _t(agreement, "ram:SellerOrderReferencedDocument/ram:IssuerAssignedID")),
                     ("contract", _t(agreement, "ram:ContractReferencedDocument/ram:IssuerAssignedID")),
                     ("project", " · ".join(_unique([_t(agreement, f"ram:SpecifiedProcuringProject/ram:{x}") for x in ("ID", "Name")]))),
                     ("delivery_note", _t(delivery, "ram:DespatchAdviceReferencedDocument/ram:IssuerAssignedID")),
                     ("receipt", _t(delivery, "ram:ReceivingAdviceReferencedDocument/ram:IssuerAssignedID")),
                     ("tender", typed["50"]), ("object", typed["130"]),
                     ("cost_centre", _t(settlement, "ram:ReceivableSpecifiedTradeAccountingAccount/ram:ID")),
                     ("creditor", _t(settlement, "ram:CreditorReferenceID")))
    for ref in extra_docs:
        if _t(ref, "ram:TypeCode") not in typed:
            obj = ref.find("ram:AttachmentBinaryObject", NS)
            name = (obj.get("filename") if obj is not None else "") or _t(ref, "ram:IssuerAssignedID")
            d.documents.append((lectura.attachment_name(name, obj.get("mimeCode", "")) if obj is not None else name,
                                " · ".join(_unique([_t(ref, "ram:Name"), _t(ref, "ram:URIID")]))))
    for key, node, path in (("delivery", delivery, "ram:ShipToTradeParty"), ("payee", settlement, "ram:PayeeTradeParty"),
                            ("representative", agreement, "ram:SellerTaxRepresentativeTradeParty")):
        d.others.append((key, _cii_party(node.find(path, NS) if node is not None else None)))
    return d


# ——— Facturae ———

def _kids(node, name: str) -> list:
    if node is None:
        return []
    return [c for c in node if isinstance(c.tag, str) and c.tag.rsplit("}", 1)[-1] == name]


def _p(node, path: str):
    """Primer nodo por una ruta de hijos directos por nombre local (`Invoices/Invoice`; `A|B` es uno u otro), sin bajar a
    otros subárboles."""
    for part in path.split("/"):
        if node is None:
            return None
        options = []
        for alt in part.split("|"):
            options = _kids(node, alt)
            if options:
                break
        node = options[0] if options else None
    return node


def _pt(node, path: str) -> str:
    found = _p(node, path)
    return (found.text or "").strip() if found is not None and found.text else ""


def _facturae_taxes(node) -> list[dict]:
    """Una fila por impuesto y otra por su recargo de equivalencia, que va dentro del mismo `Tax`."""
    out = []
    for tax in _kids(node, "Tax")[:MAX_TAXES]:
        base = _pt(tax, "TaxableBase/TotalAmount")
        row = {"categoria": _pt(tax, "TaxTypeCode"), "tipo": _pt(tax, "TaxRate"), "base": base, "cuota": _pt(tax, "TaxAmount/TotalAmount")}
        euros = [_pt(tax, f"{x}/EquivalentInEuros") for x in ("TaxableBase", "TaxAmount")]
        out.append({**row, "euros": euros} if all(euros) else row)
        if _nonzero(_pt(tax, "EquivalenceSurcharge")):
            out.append({"categoria": "RE", "tipo": _pt(tax, "EquivalenceSurcharge"), "base": base, "cuota": _pt(tax, "EquivalenceSurchargeAmount/TotalAmount")})
    return out


def _person(entity) -> str:
    return " ".join(x for x in (_pt(entity, "Name"), _pt(entity, "FirstSurname"), _pt(entity, "SecondSurname")) if x)


def _facturae_party(node) -> Party:
    """SellerParty o BuyerParty: TaxIdentification y LegalEntity o Individual (nunca sus AdministrativeCentres)."""
    if node is None:
        return Party()
    vat = _pt(node, "TaxIdentification/TaxIdentificationNumber")
    entity = _p(node, "LegalEntity|Individual")
    if entity is None:
        return Party(vat=vat)
    person = entity.tag.rsplit("}", 1)[-1] == "Individual"
    legal, trade = _person(entity) if person else _pt(entity, "CorporateName"), "" if person else _pt(entity, "TradeName")
    addr = _p(entity, "AddressInSpain|OverseasAddress")
    town = " ".join(x for x in (_pt(addr, "PostCode") or _pt(addr, "PostCodeAndTown"), _pt(addr, "Town")) if x)
    province = _pt(addr, "Province")
    record = _p(entity, "RegistrationData")
    register = [f"{label} {_pt(record, tag)}" for tag, label in (("RegisterOfCompaniesLocation", "RM"), ("Volume", "tomo"), ("Book", "libro"),
                ("Section", "sección"), ("Folio", "folio"), ("Sheet", "hoja")) if _pt(record, tag)] if record is not None else []
    centres = [(_pt(c, "RoleTypeCode"), _pt(c, "CentreCode"), _person(c) or _pt(c, "CentreDescription"))
               for c in _kids(_p(node, "AdministrativeCentres"), "AdministrativeCentre")[:10]]
    contact = _p(entity, "ContactDetails")
    return Party(name=legal or trade, vat=vat, address=[x for x in (_pt(addr, "Address"), town, province if province != _pt(addr, "Town") else "") if x],
                 country=_pt(addr, "CountryCode"), email=_pt(contact, "ElectronicMail"), trade_name=trade if legal and trade != legal else "",
                 registration=[", ".join(register + _unique([_pt(record, "AdditionalRegistrationData")]))] if record is not None and register else [],
                 contact=_pt(contact, "ContactPersons"), phone=_pt(contact, "Telephone"), web=_pt(contact, "WebAddress"),
                 centres=[c for c in centres if c[1] or c[2]])


def _facturae_adjustments(node) -> list[Fact]:
    """Descuentos y cargos de una línea o de toda la factura."""
    out: list[Fact] = []
    for box, item, key in (("DiscountsAndRebates|GeneralDiscounts", "Discount", "allowance"), ("Charges|GeneralSurcharges", "Charge", "charge")):
        for x in _kids(_p(node, box), item)[:MAX_ITEMS]:
            out.append((key, _pt(x, f"{item}Reason"), _pt(x, f"{item}Rate"), "", _pt(x, f"{item}Amount")))
    return out


def _facturae_line(line) -> dict:
    taxes = _facturae_taxes(_p(line, "TaxesOutputs"))
    special = _p(line, "SpecialTaxableEvent")
    notes = [_pt(n, "DeliveryNoteNumber") for n in _kids(_p(line, "DeliveryNotesReferences"), "DeliveryNote")[:10]]
    extra = _facts(("text", _pt(line, "AdditionalLineItemInformation")), ("code", _pt(line, "ArticleCode")),
                   ("period", _pt(line, "LineItemPeriod/StartDate"), _pt(line, "LineItemPeriod/EndDate")), ("operation_date", _pt(line, "TransactionDate")),
                   ("contract", _pt(line, "ReceiverContractReference") or _pt(line, "IssuerContractReference")),
                   ("order", _pt(line, "ReceiverTransactionReference") or _pt(line, "IssuerTransactionReference")),
                   ("file", _pt(line, "FileReference")), ("delivery_note", ", ".join(_unique(notes))),
                   ("event", _pt(special, "SpecialTaxableEventCode"), _pt(special, "SpecialTaxableEventReason")))
    return {"descripcion": _pt(line, "ItemDescription"), "cantidad": _pt(line, "Quantity"), "unidad": _pt(line, "UnitOfMeasure"),
            "precio": _pt(line, "UnitPriceWithoutTax"), "importe": _pt(line, "GrossAmount") or _pt(line, "TotalCost"),
            "iva": taxes[0]["tipo"] if taxes else "",  # el IVA, no el IRPF de TaxesWithheld
            "id": _pt(line, "SequenceNumber"), "impuestos": [(x["categoria"], x["tipo"]) for x in taxes], "por": ("", ""),
            "extra": extra + _facturae_adjustments(line), "nivel": 0}


def _facturae_payment(node) -> Payment:
    credit, debit = _p(node, "AccountToBeCredited"), _p(node, "AccountToBeDebited")
    return Payment(means=_pt(node, "PaymentMeans"), due=_pt(node, "InstallmentDueDate"), amount=_pt(node, "InstallmentAmount"),
                   iban=_pt(credit, "IBAN") or _pt(credit, "AccountNumber"), bic=_pt(credit, "BIC"), debit=_pt(debit, "IBAN") or _pt(debit, "AccountNumber"),
                   reference=_pt(node, "PaymentReconciliationReference"), info=_pt(node, "CollectionAdditionalInformation"))


def _facturae_invoice(root, spec: str, invoice, budget: int) -> Detail:
    header, issue, totals = _p(invoice, "InvoiceHeader"), _p(invoice, "InvoiceIssueData"), _p(invoice, "InvoiceTotals")
    code = _pt(header, "InvoiceClass")
    d = Detail("facturae", spec, "rectificativa" if code in ("OR", "CR") else "factura",
               (_pt(header, "InvoiceSeriesCode") + _pt(header, "InvoiceNumber")).strip(), _pt(issue, "IssueDate"), "",
               _pt(issue, "InvoiceCurrencyCode"), _pt(issue, "LanguageName"))
    d.variants = [v for v, yes in (("simplified", _pt(header, "InvoiceDocumentType") == "FA"), ("self_billed", _pt(header, "InvoiceDocumentType") == "AF"),
                                   ("summary", code in ("OC", "CC")), ("copy", code in ("CO", "CR", "CC"))) if yes]
    parties, file_header = _p(root, "Parties"), _p(root, "FileHeader")
    d.seller, d.buyer = _facturae_party(_p(parties, "SellerParty")), _facturae_party(_p(parties, "BuyerParty"))
    lines = _kids(_p(invoice, "Items"), "InvoiceLine")
    d.line_count = len(lines)
    d.lines = [_facturae_line(line) for line in lines[:max(0, budget)]]
    d.taxes, d.withheld = _facturae_taxes(_p(invoice, "TaxesOutputs")), _facturae_taxes(_p(invoice, "TaxesWithheld"))
    d.lines_total = _pt(totals, "TotalGrossAmount")
    d.net, d.tax = _pt(totals, "TotalGrossAmountBeforeTaxes"), _pt(totals, "TotalTaxOutputs")
    d.allowances, d.charges = _pt(totals, "TotalGeneralDiscounts"), _pt(totals, "TotalGeneralSurcharges")
    d.adjustments = _facturae_adjustments(totals)
    d.withheld_total = _nonzero(_pt(totals, "TotalTaxesWithheld"))
    d.total, d.payable = _pt(totals, "InvoiceTotal"), _pt(totals, "TotalExecutableAmount")
    d.prepaid = _nonzero(_pt(totals, "TotalPaymentsOnAccount"))
    subsidies = [(_pt(s, "SubsidyDescription"), _pt(s, "SubsidyAmount")) for s in _kids(_p(totals, "Subsidies"), "Subsidy")[:MAX_ITEMS]]
    d.extra_totals = _facts(("expenses", _nonzero(_pt(totals, "TotalReimbursableExpenses"))), ("financial", _nonzero(_pt(totals, "TotalFinancialExpenses"))),
                            ("guarantee", _nonzero(_pt(totals, "AmountsWithheld/WithholdingAmount"))),
                            ("in_kind", _nonzero(_pt(totals, "PaymentInKind/PaymentInKindAmount"))))
    d.payments = [_facturae_payment(x) for x in _kids(_p(invoice, "PaymentDetails"), "Installment")[:MAX_ITEMS]]
    d.due = d.payments[0].due if d.payments else ""
    d.iban = next((p.iban for p in d.payments if p.iban), "")
    corrective = _p(header, "Corrective")
    d.corrected = (_pt(corrective, "InvoiceSeriesCode") + _pt(corrective, "InvoiceNumber")).strip()
    d.facts = _facts(("corrected_date", _pt(corrective, "InvoiceIssueDate")),
                     ("reason", ". ".join(_unique([_pt(corrective, "ReasonDescription"), _pt(corrective, "AdditionalReasonDescription")]))),
                     ("method", _pt(corrective, "CorrectionMethodDescription")),
                     ("corrected_period", _pt(corrective, "TaxPeriod/StartDate"), _pt(corrective, "TaxPeriod/EndDate")),
                     ("operation_date", _pt(issue, "OperationDate")), ("place", _pt(issue, "PlaceOfIssue/PlaceOfIssueDescription")),
                     ("period", _pt(issue, "InvoicingPeriod/StartDate"), _pt(issue, "InvoicingPeriod/EndDate")),
                     ("order", _pt(issue, "ReceiverTransactionReference")), ("contract", _pt(issue, "ReceiverContractReference")),
                     ("file", _pt(issue, "FileReference")), ("rate", _nonzero(_pt(issue, "ExchangeRateDetails/ExchangeRate"))),
                     ("related", _pt(invoice, "AdditionalData/RelatedInvoice")))
    d.notes = _unique([_pt(issue, "InvoiceDescription"), _pt(invoice, "AdditionalData/InvoiceAdditionalInformation"),
                       _pt(totals, "AmountsWithheld/WithholdingReason"), *(f"{text}: {amount}" for text, amount in subsidies if text)])
    d.legal = _unique([(x.text or "").strip() for x in _kids(_p(invoice, "LegalLiterals"), "LegalReference")[:MAX_ITEMS]])
    for k, att in enumerate(_kids(_p(invoice, "AdditionalData/RelatedDocuments"), "Attachment")[:lectura.MAX_ATTACHMENTS], 1):
        packed = _pt(att, "AttachmentCompressionAlgorithm").upper() == "ZIP"
        d.documents.append((f"anexo-{k}.{'zip' if packed else _pt(att, 'AttachmentFormat').lower() or 'bin'}", _pt(att, "AttachmentDescription")))
    factoring = _p(file_header, "FactoringAssignmentData")
    d.others = [("issuer", _facturae_party(_p(file_header, "ThirdParty"))), ("assignee", _facturae_party(_p(factoring, "Assignee")))]
    if factoring is not None:  # crédito cedido: se paga al cesionario, en su cuenta
        d.payments += [_facturae_payment(x) for x in _kids(_p(factoring, "PaymentDetails"), "Installment")[:MAX_ITEMS]]
        d.legal += _unique([_pt(factoring, "FactoringAssignmentClauses")])
    return d


def details_of(root, inv) -> list[Detail]:
    """Todas las facturas del archivo: una en UBL y CII, y las del lote en Facturae. Entre todas, como mucho MAX_LINES líneas."""
    if inv.syntax == "ubl":
        return [_ubl(root)]
    if inv.syntax == "cii":
        return [_cii(root)]
    if inv.syntax == "fatturapa":
        from tools.utils.facturas import fatturapa

        return fatturapa.details(root)
    spec = f"Facturae {lectura.facturae_version(root).replace('_', '.')}"
    invoices = _kids(_p(root, "Invoices"), "Invoice")
    out, left = [], MAX_LINES
    for invoice in invoices[:MAX_INVOICES] or [None]:
        d = _facturae_invoice(root, spec, invoice, left)
        d.invoice_count = max(1, len(invoices))
        left -= len(d.lines)
        if len(invoices) > 1:
            d.documents = [(batch_name(d.number, name), text) for name, text in d.documents]
        out.append(d)
    return out


def batch_name(number: str, name: str) -> str:
    """En un lote, cada anexo con el número de su factura."""
    return f"{re.sub(r'[^0-9A-Za-z._-]+', '-', number).strip('-.')}-{name}"


def attachments_of(root, inv) -> list[tuple[str, str, bytes]]:
    """Los anexos que trae el XML (nombre, tipo y contenido): los de todas las facturas, si es un lote."""
    invoices = _kids(_p(root, "Invoices"), "Invoice")[:MAX_INVOICES] if inv.syntax == "facturae" else []
    if len(invoices) < 2:
        return [(lectura.attachment_name(name, mime), mime, content) for name, mime, content in inv.attachments]
    out = []
    for invoice in invoices:
        header = _p(invoice, "InvoiceHeader")
        number = (_pt(header, "InvoiceSeriesCode") + _pt(header, "InvoiceNumber")).strip()
        out += [(batch_name(number, name), mime, content) for name, mime, content in lectura.facturae_attachments(invoice)]
    return out[:MAX_ITEMS]


def detail_of(root, inv) -> Detail:
    return details_of(root, inv)[0]


def detail(data: bytes) -> Detail:
    return detail_of(*lectura.read_invoice(data))
