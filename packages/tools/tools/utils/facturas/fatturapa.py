"""Factura electrónica italiana (FatturaPA 1.2, la única que admite el Sistema di Interscambio): sus datos, para representarla.

Es lo que lleva dentro casi cualquier `.xml.p7m`. No pertenece a EN 16931 ni tiene aquí su XSD, así que no se valida: solo se
lee. Un archivo puede llevar varias facturas del mismo emisor (`FatturaElettronicaBody`). El formato no da la base ni la
cuota totales: se suman las de su desglose (`DatiRiepilogo`), que es lo que hace el visor de la Agenzia delle Entrate.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from core.errors import ErrorCode, ToolError
from tools.utils.facturas import lectura
from tools.utils.facturas.detalle import MAX_INVOICES, MAX_ITEMS, MAX_LINES, MAX_TAXES, Detail, Fact, Party, Payment, _facts, _kids, _nonzero, _p, _pt, _unique

SPLIT_PAYMENT = "Scissione dei pagamenti (art. 17-ter DPR 633/1972)"


def is_fatturapa(root) -> bool:
    return isinstance(root.tag, str) and root.tag.rsplit("}", 1)[-1] == "FatturaElettronica" and _p(root, "FatturaElettronicaHeader") is not None


def _sum(values: list[str]) -> str:
    try:
        return str(sum(Decimal(v) for v in values if v)) if any(values) else ""
    except InvalidOperation:
        return ""


def _party(node) -> Party:
    if node is None:
        return Party()
    data = _p(node, "DatiAnagrafici")
    who, seat = _p(data, "Anagrafica"), _p(node, "Sede")
    vat, code = _pt(data, "IdFiscaleIVA/IdCodice"), _pt(data, "CodiceFiscale")
    # El emisor pone el nombre dentro de DatiAnagrafici; el tercero que emite por él, también.
    name = _pt(who, "Denominazione") or " ".join(x for x in (_pt(who, "Titolo"), _pt(who, "Nome"), _pt(who, "Cognome")) if x)
    town = " ".join(x for x in (_pt(seat, "CAP"), _pt(seat, "Comune"), f"({_pt(seat, 'Provincia')})" if _pt(seat, "Provincia") else "") if x)
    rea, contact = _p(node, "IscrizioneREA"), _p(node, "Contatti")
    capital = _pt(rea, "CapitaleSociale")
    register = [" ".join(x for x in ("REA", _pt(rea, "Ufficio"), _pt(rea, "NumeroREA")) if x) if rea is not None else "",
                f"capitale sociale {capital}" if capital else "", " ".join(x for x in (_pt(data, "AlboProfessionale"), _pt(data, "ProvinciaAlbo"), _pt(data, "NumeroIscrizioneAlbo")) if x)]
    return Party(name=name, vat=_pt(data, "IdFiscaleIVA/IdPaese") + vat if vat else "", tax_number=code if code != vat else "",
                 address=[x for x in (" ".join(y for y in (_pt(seat, "Indirizzo"), _pt(seat, "NumeroCivico")) if y), town) if x], country=_pt(seat, "Nazione"),
                 registration=[x for x in register if x], email=_pt(contact, "Email"), phone=_pt(contact, "Telefono"))


def _adjustments(node) -> list[Fact]:
    """ScontoMaggiorazione: SC, descuento; MG, recargo. Trae el porcentaje, el importe o los dos."""
    return [("charge" if _pt(x, "Tipo") == "MG" else "allowance", "", _nonzero(_pt(x, "Percentuale")), "", _nonzero(_pt(x, "Importo")))
            for x in _kids(node, "ScontoMaggiorazione")[:MAX_ITEMS]]


def _tax(node) -> tuple[str, str]:
    """(categoría, tipo): la naturaleza si no lleva IVA («N2.1» es una de las N2), o el IVA con su porcentaje."""
    nature = _pt(node, "Natura")
    return (nature.split(".")[0], "") if nature else ("S", _pt(node, "AliquotaIVA"))


def _line(line) -> dict:
    codes = [": ".join(x for x in (_pt(c, "CodiceTipo"), _pt(c, "CodiceValore")) if x) for c in _kids(line, "CodiceArticolo")[:MAX_ITEMS]]
    other = [("prop", _pt(x, "TipoDato"), " ".join(v for v in (_pt(x, "RiferimentoTesto"), _nonzero(_pt(x, "RiferimentoNumero")), _pt(x, "RiferimentoData")) if v))
             for x in _kids(line, "AltriDatiGestionali")[:MAX_ITEMS]]
    extra = _facts(("code", ", ".join(codes)), ("period", _pt(line, "DataInizioPeriodo"), _pt(line, "DataFinePeriodo")),
                   ("cost_centre", _pt(line, "RiferimentoAmministrazione")))
    tax = _tax(line)
    return {"descripcion": _pt(line, "Descrizione"), "cantidad": _pt(line, "Quantita"), "unidad": _pt(line, "UnitaMisura"), "precio": _pt(line, "PrezzoUnitario"),
            "importe": _pt(line, "PrezzoTotale"), "iva": tax[1], "id": _pt(line, "NumeroLinea"), "impuestos": [tax], "por": ("", ""),
            "extra": extra + [x for x in other if x[1] and x[2]] + _adjustments(line), "nivel": 0}


def _summary(node) -> dict:
    category, rate = _tax(node)
    reason = _unique([_pt(node, "RiferimentoNormativo"), SPLIT_PAYMENT if _pt(node, "EsigibilitaIVA") == "S" else ""])
    return {"categoria": category, "tipo": rate, "base": _pt(node, "ImponibileImporto"), "cuota": _pt(node, "Imposta"), "motivo": ". ".join(reason)}


def _payment(node) -> Payment:
    return Payment(means=_pt(node, "ModalitaPagamento"), due=_pt(node, "DataScadenzaPagamento"), amount=_pt(node, "ImportoPagamento"), iban=_pt(node, "IBAN"),
                   bic=_pt(node, "BIC"), holder=_pt(node, "Beneficiario"), text=_pt(node, "IstitutoFinanziario"), reference=_pt(node, "CodicePagamento"))


def _references(nodes: list, number: str = "IdDocumento", date: str = "Data") -> list[str]:
    """Pedidos, contratos, albaranes o facturas relacionadas: número y fecha de cada uno, seguidos y sin repetir."""
    pairs = dict.fromkeys((_pt(x, number), _pt(x, date)) for x in nodes if _pt(x, number))
    return [value for pair in pairs for value in pair]


def _invoice(root, body, spec: str, budget: int) -> Detail:
    header, general, goods = _p(root, "FatturaElettronicaHeader"), _p(body, "DatiGenerali"), _p(body, "DatiBeniServizi")
    doc = _p(general, "DatiGeneraliDocumento")
    kind = _pt(doc, "TipoDocumento")
    d = Detail("fatturapa", spec, "abono" if kind == "TD04" else "factura", _pt(doc, "Numero"), _pt(doc, "Data"), "", _pt(doc, "Divisa"), "it", doc_type=kind)
    d.seller, d.buyer = _party(_p(header, "CedentePrestatore")), _party(_p(header, "CessionarioCommittente"))
    recipient = _pt(header, "DatiTrasmissione/CodiceDestinatario")
    d.buyer.endpoint = _pt(header, "DatiTrasmissione/PECDestinatario") or (recipient if recipient.strip("0X") else "")
    issuer = _p(header, "TerzoIntermediarioOSoggettoEmittente")
    d.others = [("representative", _party(_p(header, "RappresentanteFiscale"))), ("issuer", _party(issuer))]
    lines = _kids(goods, "DettaglioLinee")
    d.line_count, d.lines = len(lines), [_line(x) for x in lines[:max(0, budget)]]
    d.taxes = [_summary(x) for x in _kids(goods, "DatiRiepilogo")[:MAX_TAXES]]
    d.net, d.tax = _sum([x["base"] for x in d.taxes]), _sum([x["cuota"] for x in d.taxes])
    d.total = _pt(doc, "ImportoTotaleDocumento") or _sum([d.net, d.tax])
    held = _kids(doc, "DatiRitenuta")[:MAX_TAXES]
    d.withheld = [{"categoria": _pt(x, "TipoRitenuta"), "tipo": _pt(x, "AliquotaRitenuta"), "base": "", "cuota": _pt(x, "ImportoRitenuta")} for x in held]
    d.adjustments = [("charge", _pt(x, "TipoCassa"), _pt(x, "AlCassa"), _pt(x, "ImponibileCassa"), _pt(x, "ImportoContributoCassa"))
                     for x in _kids(doc, "DatiCassaPrevidenziale")[:MAX_ITEMS]] + _adjustments(doc)
    # El total de FatturaPA es antes de la retención, al revés que en Facturae: aquí se resta después.
    d.extra_totals = _facts(("rounding", _nonzero(_pt(doc, "Arrotondamento"))), ("withheld_total", _nonzero(_sum([x["cuota"] for x in d.withheld]))))
    boxes = _kids(body, "DatiPagamento")[:MAX_ITEMS]
    d.payments = [_payment(x) for box in boxes for x in _kids(box, "DettaglioPagamento")[:MAX_ITEMS]][:MAX_ITEMS]
    if len(d.payments) == 1 or len(boxes) == 1 and _pt(boxes[0], "CondizioniPagamento") == "TP01":  # de una vez, o a plazos
        d.payable = _sum([p.amount for p in d.payments])
    d.due = next((p.due for p in d.payments if p.due), "")
    d.iban = next((p.iban for p in d.payments if p.iban), "")
    linked = {key: _kids(general, name)[:MAX_ITEMS] for key, name in (("order", "DatiOrdineAcquisto"), ("contract", "DatiContratto"), ("receipt", "DatiRicezione"),
                                                                    ("agreement", "DatiConvenzione"), ("related", "DatiFattureCollegate"))}
    references = {key: _references(nodes) for key, nodes in linked.items()}
    corrected = references.pop("related") if kind == "TD04" else []
    d.corrected = ", ".join(corrected[::2])
    every = [x for nodes in linked.values() for x in nodes]
    regime, stamp = _pt(header, "CedentePrestatore/DatiAnagrafici/RegimeFiscale"), _p(doc, "DatiBollo")
    d.facts = _facts(("corrected_date", corrected[1] if len(corrected) == 2 else ""), *((key, *values) for key, values in references.items()),
                     ("delivery_note", *_references(_kids(general, "DatiDDT")[:MAX_ITEMS], "NumeroDDT", "DataDDT")))
    d.facts += [("prop", name, value) for name, tag in (("CUP", "CodiceCUP"), ("CIG", "CodiceCIG")) if (value := ", ".join(_unique([_pt(x, tag) for x in every])))]
    # El importe del timbre se puede omitir: es de 2 €, pero no lo dice el archivo.
    d.facts += _facts(("stamp", _nonzero(_pt(stamp, "ImportoBollo"))), ("regime", regime if regime != "RF01" else ""))
    d.reference = _pt(_p(header, "CedentePrestatore"), "RiferimentoAmministrazione")
    causes = [(x.text or "").strip() for x in _kids(doc, "Causale")[:MAX_ITEMS]]
    d.notes = ["\n".join(x for x in causes if x)] if any(causes) else []
    d.documents = [(name, _pt(x, "DescrizioneAttachment")) for name, x in _attachments(body)]
    return d


def _attachments(body) -> list[tuple[str, object]]:
    out = []
    for k, x in enumerate(_kids(body, "Allegati")[:lectura.MAX_ATTACHMENTS], 1):
        name, kind = _pt(x, "NomeAttachment") or f"allegato-{k}", _pt(x, "FormatoAttachment").lower()
        packed = _pt(x, "AlgoritmoCompressione").upper() == "ZIP"
        if packed and not name.lower().endswith(".zip"):
            name += ".zip"
        elif "." not in name and kind.isalnum() and len(kind) <= 5:
            name += f".{kind}"
        out.append((name, x))
    return out


def attachments(root) -> list[tuple[str, str, bytes]]:
    """[(nombre, tipo MIME, contenido)] de los `Allegati`: casi siempre, la misma factura en PDF."""
    out = []
    for body in _kids(root, "FatturaElettronicaBody")[:MAX_INVOICES]:
        for name, node in _attachments(body):
            if len(out) < lectura.MAX_ATTACHMENTS and (content := lectura._b64(_pt(node, "Attachment"))):
                out.append((lectura.attachment_name(name, ""), "", content))
    return out


def details(root) -> list[Detail]:
    """Todas las facturas del archivo; entre todas, como mucho MAX_LINES líneas."""
    version = root.get("versione") or ""
    bodies = _kids(root, "FatturaElettronicaBody")
    out, left = [], MAX_LINES
    for body in bodies[:MAX_INVOICES]:
        d = _invoice(root, body, f"FatturaPA {version}" if version.isalnum() else "FatturaPA", left)
        d.invoice_count = len(bodies)
        left -= len(d.lines)
        out.append(d)
    if not out:
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "not_invoice")
    return out


def open_invoice(data: bytes):
    """(árbol, datos) de una factura de cualquiera de las sintaxis que se saben representar: las de `lectura` y FatturaPA.
    `validar-factura-electronica` usa la de `lectura`, porque FatturaPA no es de EN 16931."""
    root = lectura.parse_xml(data)
    if not is_fatturapa(root):
        return lectura.invoice_of(root)
    d = details(root)[0]
    return root, lectura.Invoice("fatturapa", d.spec, d.kind, d.number, d.date, d.seller.name, d.seller.vat, d.buyer.name, d.buyer.vat, d.currency, d.total,
                                 attachments=attachments(root))
