"""Nombres en español e inglés de los códigos de una factura electrónica, para enseñarlos en lugar del código.

Las listas de Facturae salen de los comentarios de su XSD; las de EN 16931, de UNTDID 1001 (tipo de documento), 4461 (forma
de pago) y 5305 (categoría del impuesto) y de la recomendación 20 de UN/ECE (unidades). Un código que no esté aquí se
enseña tal cual.
"""
from __future__ import annotations

import re

from tools.utils.facturas.generar import ISO3

ES, EN = 0, 1


def name(table: dict[str, tuple[str, str]], code: str, lang: str) -> str:
    """El nombre en el idioma de la representación, o el propio código si no se conoce."""
    found = table.get((code or "").strip().upper())
    return found[EN if lang == "en" else ES] if found else code


# Tipo de documento (UNTDID 1001). Los que no están se llaman «Factura» o «Abono», según el formato.
DOCUMENTS = {
    "81": ("Abono", "Credit note"), "83": ("Abono", "Credit note"), "261": ("Autofactura de abono", "Self-billed credit note"),
    "325": ("Factura proforma", "Pro forma invoice"), "326": ("Factura parcial", "Partial invoice"), "383": ("Nota de cargo", "Debit note"),
    "384": ("Factura rectificativa", "Corrective invoice"), "386": ("Factura de anticipo", "Prepayment invoice"),
    "389": ("Autofactura", "Self-billed invoice"), "396": ("Abono", "Credit note"), "532": ("Abono", "Credit note"),
    "751": ("Datos contables de una factura", "Invoice information for accounting purposes"),
    "875": ("Factura parcial de obra", "Partial construction invoice"),
    "876": ("Factura parcial final de obra", "Partial final construction invoice"),
    "877": ("Factura final de obra", "Final construction invoice"),
    # FatturaPA (TipoDocumento)
    "TD02": ("Factura de anticipo", "Prepayment invoice"), "TD03": ("Anticipo de honorarios", "Prepayment on professional fees"),
    "TD04": ("Abono", "Credit note"), "TD05": ("Nota de cargo", "Debit note"), "TD06": ("Minuta de honorarios", "Professional fee invoice"),
    "TD16": ("Integración de factura con inversión del sujeto pasivo", "Reverse charge supplement"),
    "TD17": ("Autofactura de servicios del extranjero", "Self-billed invoice for services from abroad"),
    "TD18": ("Integración de compra intracomunitaria", "Intra-Community purchase supplement"),
    "TD19": ("Autofactura de compra de bienes (art. 17.2)", "Self-billed invoice for goods (art. 17.2)"),
    "TD20": ("Autofactura de regularización", "Self-billed regularisation invoice"),
    "TD21": ("Autofactura por exceso de plafond", "Self-billed invoice for exceeding the plafond"),
    "TD22": ("Extracción de depósito IVA", "Withdrawal from a VAT warehouse"),
    "TD23": ("Extracción de depósito IVA con pago del IVA", "Withdrawal from a VAT warehouse with VAT payment"),
    "TD24": ("Factura diferida", "Deferred invoice"), "TD25": ("Factura diferida (venta en cadena)", "Deferred invoice (chain sale)"),
    "TD26": ("Venta de bienes amortizables", "Sale of depreciable assets"), "TD27": ("Factura de autoconsumo o cesión gratuita", "Invoice for own use or free supply"),
    "TD28": ("Compra a San Marino con IVA", "Purchase from San Marino with VAT"),
}

# Categoría del impuesto (UNTDID 5305): el nombre y si lleva detrás el porcentaje.
CATEGORIES = {
    "S": ("IVA", "VAT"), "Z": ("IVA a tipo cero", "Zero-rated VAT"), "E": ("Exenta de IVA", "Exempt from VAT"),
    "AE": ("Inversión del sujeto pasivo", "Reverse charge"), "K": ("Entrega intracomunitaria exenta", "Intra-Community supply, exempt"),
    "G": ("Exportación exenta", "Export, exempt"), "O": ("No sujeta a IVA", "Not subject to VAT"), "L": ("IGIC", "IGIC"),
    "M": ("IPSI", "IPSI"), "B": ("IVA con pago dividido", "VAT, split payment"),
}
RATED = {"S", "L", "M", "B"}
# FatturaPA: la naturaleza de lo que no lleva IVA y las retenciones, que sí llevan porcentaje.
_WITHHELD = {
    "RT01": ("Retención de IRPF (personas físicas)", "Withholding tax (individuals)"),
    "RT02": ("Retención (personas jurídicas)", "Withholding tax (companies)"), "RT03": ("Cotización INPS", "INPS contribution"),
    "RT04": ("Cotización ENASARCO", "ENASARCO contribution"), "RT05": ("Cotización ENPAM", "ENPAM contribution"),
    "RT06": ("Otra cotización de previsión", "Other pension contribution"),
}
CATEGORIES |= {
    "N1": ("Excluida de IVA (art. 15)", "Excluded from VAT (art. 15)"), "N2": ("No sujeta a IVA", "Not subject to VAT"),
    "N3": ("No imponible", "Non-taxable"), "N4": ("Exenta de IVA", "Exempt from VAT"), "N5": ("Régimen del margen", "Margin scheme"),
    "N6": ("Inversión del sujeto pasivo", "Reverse charge"), "N7": ("IVA pagado en otro país de la UE", "VAT paid in another EU country"),
    **_WITHHELD,
}
RATED |= set(_WITHHELD)
# Régimen fiscal del emisor (FatturaPA, RegimeFiscale); el ordinario, RF01, no se dice.
REGIMES = {
    "RF02": ("Contribuyentes mínimos", "Minimum taxpayers"), "RF04": ("Agricultura y pesca", "Agriculture and fishing"),
    "RF05": ("Venta de sal y tabaco", "Sale of salt and tobacco"), "RF06": ("Comercio de cerillas", "Trade in matches"), "RF07": ("Editorial", "Publishing"),
    "RF08": ("Telefonía pública", "Public telephone services"), "RF09": ("Reventa de billetes de transporte y aparcamiento", "Resale of transport and parking tickets"),
    "RF10": ("Espectáculos y juegos", "Entertainment and gaming"), "RF11": ("Agencias de viajes", "Travel agencies"), "RF12": ("Agroturismo", "Farm holidays"),
    "RF13": ("Ventas a domicilio", "Door-to-door sales"), "RF14": ("Bienes usados, arte y antigüedades", "Second-hand goods, art and antiques"),
    "RF15": ("Subastas de arte y antigüedades", "Auctions of art and antiques"), "RF16": ("IVA de caja con la Administración", "Cash VAT with public bodies"),
    "RF17": ("IVA de caja", "Cash VAT"), "RF18": ("Otro", "Other"), "RF19": ("Forfettario (tanto alzado)", "Forfettario (flat rate)"),
    "RF20": ("Franquicia de IVA de la UE", "EU VAT exemption scheme"),
}
# Cajas de previsión de las profesiones colegiadas (FatturaPA, TipoCassa): por el nombre con el que se las conoce.
FUNDS = {code: (f"Caja de previsión: {short}", f"Pension fund: {short}") for code, short in {
    "TC01": "Cassa Forense", "TC02": "CNPADC", "TC03": "Cassa Geometri", "TC04": "Inarcassa", "TC05": "Cassa del Notariato", "TC06": "CNPR",
    "TC07": "ENASARCO", "TC08": "ENPACL", "TC09": "ENPAM", "TC10": "ENPAF", "TC11": "ENPAV", "TC12": "ENPAIA", "TC13": "Fondo spedizionieri",
    "TC14": "INPGI", "TC15": "ONAOSI", "TC16": "CASAGIT", "TC17": "EPPI", "TC18": "EPAP", "TC19": "ENPAB", "TC20": "ENPAPI", "TC21": "ENPAP",
    "TC22": "INPS"}.items()}

# Impuestos de Facturae (TaxTypeCodeType).
TAXES = {
    "01": ("IVA", "VAT"), "02": ("IPSI", "IPSI"), "03": ("IGIC", "IGIC"), "04": ("IRPF", "IRPF"), "05": ("Otro impuesto", "Other tax"),
    "06": ("ITP y AJD", "ITP and AJD"), "07": ("Impuestos especiales", "Excise duty"), "08": ("Renta de aduanas", "Customs duty"),
    "09": ("IGTECM", "IGTECM"), "10": ("Impuesto canario sobre combustibles", "Canary Islands fuel duty"), "11": ("IIIMAB", "IIIMAB"),
    "12": ("ICIO", "ICIO"), "13": ("IMVDN", "IMVDN"), "14": ("IMSN", "IMSN"), "15": ("IMGSN", "IMGSN"), "16": ("IMPN", "IMPN"),
    "17": ("IVA, régimen de agencias de viajes", "VAT, travel agency scheme"), "18": ("IGIC, régimen de agencias de viajes", "IGIC, travel agency scheme"),
    "19": ("IPSI, régimen de agencias de viajes", "IPSI, travel agency scheme"), "20": ("Impuesto sobre primas de seguros", "Insurance premium tax"),
    "21": ("Recargo de liquidación de aseguradoras", "Insurer winding-up surcharge"), "22": ("IVPEE", "IVPEE"),
    "23": ("Impuesto sobre combustible nuclear gastado", "Spent nuclear fuel tax"),
    "24": ("Impuesto sobre almacenamiento nuclear", "Nuclear storage tax"), "25": ("Impuesto sobre depósitos bancarios", "Bank deposit tax"),
    "26": ("Impuesto canario sobre el tabaco", "Canary Islands tobacco duty"), "27": ("Impuesto sobre gases fluorados", "Fluorinated gas tax"),
    "28": ("IRNR", "IRNR"), "29": ("Impuesto sobre Sociedades", "Corporation tax"),
}
EVENTS = {"01": ("Operación sujeta y exenta", "Taxable and exempt transaction"), "02": ("Operación no sujeta", "Non-taxable transaction")}

# Formas de pago: UNTDID 4461 (EN 16931) y PaymentMeansType de Facturae, que usan los mismos números para otras cosas.
PAYMENTS = {
    "1": ("", ""), "2": ("Domiciliación (ACH)", "Direct debit (ACH)"), "10": ("Efectivo", "Cash"), "20": ("Cheque", "Cheque"),
    "21": ("Cheque bancario", "Banker's draft"), "23": ("Cheque bancario", "Bank cheque"), "30": ("Transferencia", "Credit transfer"),
    "31": ("Transferencia", "Credit transfer"), "42": ("Ingreso en cuenta", "Payment to bank account"), "48": ("Tarjeta", "Bank card"),
    "49": ("Domiciliación bancaria", "Direct debit"), "54": ("Tarjeta de crédito", "Credit card"), "55": ("Tarjeta de débito", "Debit card"),
    "57": ("Orden permanente", "Standing agreement"), "58": ("Transferencia SEPA", "SEPA credit transfer"),
    "59": ("Adeudo directo SEPA", "SEPA direct debit"), "60": ("Pagaré", "Promissory note"), "68": ("Pago en línea", "Online payment service"),
    "97": ("Compensación", "Clearing between partners"), "ZZZ": ("Acordada entre las partes", "Agreed between the parties"),
    # FatturaPA (ModalitaPagamento)
    "MP01": ("Efectivo", "Cash"), "MP02": ("Cheque", "Cheque"), "MP03": ("Cheque bancario", "Banker's draft"),
    "MP04": ("Efectivo en Tesorería", "Cash at the Treasury"), "MP05": ("Transferencia", "Credit transfer"), "MP06": ("Pagaré", "Promissory note"),
    "MP07": ("Recibo bancario", "Bank payment slip"), "MP08": ("Tarjeta", "Card"), "MP09": ("Domiciliación (RID)", "Direct debit (RID)"),
    "MP10": ("Domiciliación (RID utenze)", "Direct debit (RID utenze)"), "MP11": ("Domiciliación (RID veloce)", "Direct debit (RID veloce)"),
    "MP12": ("Recibo bancario (RiBa)", "Bank receipt (RiBa)"), "MP13": ("Recibo bancario (MAV)", "Bank payment slip (MAV)"),
    "MP14": ("Carta de pago de Hacienda", "Tax office receipt"), "MP15": ("Traspaso a cuenta de contabilidad especial", "Transfer to a special accounting account"),
    "MP16": ("Domiciliación bancaria", "Direct debit"), "MP17": ("Domiciliación postal", "Postal direct debit"),
    "MP18": ("Recibo de cuenta postal", "Postal payment slip"), "MP19": ("Adeudo directo SEPA", "SEPA direct debit"),
    "MP20": ("Adeudo directo SEPA CORE", "SEPA direct debit CORE"), "MP21": ("Adeudo directo SEPA B2B", "SEPA direct debit B2B"),
    "MP22": ("Retenido de importes ya cobrados", "Withheld from sums already collected"), "MP23": ("PagoPA", "PagoPA"),
}
PAYMENTS_FACTURAE = {
    "01": ("Al contado", "Cash"), "02": ("Recibo domiciliado", "Direct debit"), "03": ("Recibo", "Receipt"), "04": ("Transferencia", "Credit transfer"),
    "05": ("Letra aceptada", "Accepted bill of exchange"), "06": ("Crédito documentario", "Documentary credit"),
    "07": ("Contrato de adjudicación", "Contract award"), "08": ("Letra de cambio", "Bill of exchange"),
    "09": ("Pagaré a la orden", "Transferable promissory note"), "10": ("Pagaré no a la orden", "Non-transferable promissory note"),
    "11": ("Cheque", "Cheque"), "12": ("Reposición", "Open account reimbursement"), "13": ("Especial", "Special payment"),
    "14": ("Compensación", "Set-off"), "15": ("Giro postal", "Postal order"), "16": ("Cheque conformado", "Certified cheque"),
    "17": ("Cheque bancario", "Banker's draft"), "18": ("Contra reembolso", "Cash on delivery"), "19": ("Tarjeta", "Card"),
}

_UNIT = ("ud.", "unit")
UNITS = {
    "C62": _UNIT, "H87": _UNIT, "EA": _UNIT, "NAR": _UNIT, "XPP": _UNIT, "PCE": _UNIT, "HUR": ("h", "h"), "MIN": ("min", "min"), "SEC": ("s", "s"),
    "DAY": ("días", "days"), "E49": ("jornadas", "working days"), "WEE": ("semanas", "weeks"), "MON": ("meses", "months"), "ANN": ("años", "years"),
    "KGM": ("kg", "kg"), "GRM": ("g", "g"), "MGM": ("mg", "mg"), "TNE": ("t", "t"), "LTR": ("l", "l"), "MLT": ("ml", "ml"), "CLT": ("cl", "cl"),
    "HLT": ("hl", "hl"), "MTR": ("m", "m"), "CMT": ("cm", "cm"), "MMT": ("mm", "mm"), "KMT": ("km", "km"), "MTK": ("m²", "m²"),
    "MTQ": ("m³", "m³"), "HAR": ("ha", "ha"), "KWH": ("kWh", "kWh"), "MWH": ("MWh", "MWh"), "KWT": ("kW", "kW"), "WTT": ("W", "W"),
    "GB": ("GB", "GB"), "E34": ("GB", "GB"), "SET": ("juegos", "sets"), "PR": ("pares", "pairs"), "DZN": ("docenas", "dozen"),
    "XBX": ("cajas", "boxes"), "XCT": ("cajas", "cartons"), "XPK": ("paquetes", "packages"), "XPX": ("palés", "pallets"),
    "XBG": ("bolsas", "bags"), "XBO": ("botellas", "bottles"), "XRO": ("rollos", "rolls"), "NMP": ("paquetes", "packs"),
    "LS": ("global", "lump sum"), "E48": ("servicios", "service units"), "P1": ("%", "%"), "ZZ": ("", ""),
}
UNITS_FACTURAE = {
    "01": _UNIT, "02": ("h", "h"), "03": ("kg", "kg"), "04": ("l", "l"), "05": ("", ""), "06": ("cajas", "boxes"), "07": ("bandejas", "trays"),
    "08": ("barriles", "barrels"), "09": ("bidones", "jerricans"), "10": ("bolsas", "bags"), "11": ("bombonas", "carboys"),
    "12": ("botellas", "bottles"), "13": ("botes", "canisters"), "14": ("briks", "Tetra Briks"), "15": ("cl", "cl"), "16": ("cm", "cm"),
    "17": ("cubos", "bins"), "18": ("docenas", "dozen"), "19": ("estuches", "cases"), "20": ("garrafas", "demijohns"), "21": ("g", "g"),
    "22": ("km", "km"), "23": ("latas", "cans"), "24": ("manojos", "bunches"), "25": ("m", "m"), "26": ("mm", "mm"),
    "27": ("packs de 6", "6-packs"), "28": ("paquetes", "packages"), "29": ("raciones", "portions"), "30": ("rollos", "rolls"),
    "31": ("sobres", "envelopes"), "32": ("tarrinas", "tubs"), "33": ("m³", "m³"), "34": ("s", "s"), "35": ("W", "W"), "36": ("kWh", "kWh"),
}

# Centros administrativos del cliente (RoleTypeCodeType). En una factura para FACe los tres primeros son los DIR3.
DIR3 = re.compile(r"[A-Z]{1,2}\d{7,8}")
CENTRES_FACE = {"01": ("Oficina contable", "Accounting office"), "02": ("Órgano gestor", "Managing body"),
                "03": ("Unidad tramitadora", "Processing unit"), "04": ("Órgano proponente", "Proposing body")}
CENTRES = {"01": ("Centro fiscal", "Fiscal centre"), "02": ("Centro receptor", "Receiving centre"), "03": ("Centro pagador", "Paying centre"),
           "04": ("Centro comprador", "Buying centre"), "05": ("Centro cobrador", "Collecting centre"), "06": ("Centro vendedor", "Selling centre"),
           "07": ("Receptor del pago", "Payment receiver"), "08": ("Receptor del cobro", "Collection receiver"), "09": ("Centro emisor", "Issuing centre")}

COUNTRIES = {
    "ES": ("España", "Spain"), "PT": ("Portugal", "Portugal"), "FR": ("Francia", "France"), "DE": ("Alemania", "Germany"), "IT": ("Italia", "Italy"),
    "NL": ("Países Bajos", "Netherlands"), "BE": ("Bélgica", "Belgium"), "AT": ("Austria", "Austria"), "IE": ("Irlanda", "Ireland"),
    "LU": ("Luxemburgo", "Luxembourg"), "GB": ("Reino Unido", "United Kingdom"), "CH": ("Suiza", "Switzerland"), "AD": ("Andorra", "Andorra"),
    "US": ("Estados Unidos", "United States"), "MX": ("México", "Mexico"), "AR": ("Argentina", "Argentina"), "CO": ("Colombia", "Colombia"),
    "CL": ("Chile", "Chile"), "PL": ("Polonia", "Poland"), "SE": ("Suecia", "Sweden"), "DK": ("Dinamarca", "Denmark"), "FI": ("Finlandia", "Finland"),
    "NO": ("Noruega", "Norway"), "CZ": ("Chequia", "Czechia"), "GR": ("Grecia", "Greece"), "RO": ("Rumanía", "Romania"), "HU": ("Hungría", "Hungary"),
    "BG": ("Bulgaria", "Bulgaria"), "HR": ("Croacia", "Croatia"), "CY": ("Chipre", "Cyprus"), "EE": ("Estonia", "Estonia"), "LV": ("Letonia", "Latvia"),
    "LT": ("Lituania", "Lithuania"), "MT": ("Malta", "Malta"), "SK": ("Eslovaquia", "Slovakia"), "SI": ("Eslovenia", "Slovenia"),
    "IS": ("Islandia", "Iceland"), "LI": ("Liechtenstein", "Liechtenstein"), "MC": ("Mónaco", "Monaco"), "SM": ("San Marino", "San Marino"),
    "GI": ("Gibraltar", "Gibraltar"), "MA": ("Marruecos", "Morocco"), "PE": ("Perú", "Peru"), "VE": ("Venezuela", "Venezuela"),
    "UY": ("Uruguay", "Uruguay"), "EC": ("Ecuador", "Ecuador"), "BR": ("Brasil", "Brazil"), "CA": ("Canadá", "Canada"), "CN": ("China", "China"),
    "JP": ("Japón", "Japan"), "IN": ("India", "India"), "AU": ("Australia", "Australia"), "TR": ("Turquía", "Türkiye"),
    "AE": ("Emiratos Árabes Unidos", "United Arab Emirates"),
}
COUNTRIES.update({ISO3[two]: names for two, names in list(COUNTRIES.items()) if two in ISO3})  # Facturae usa los de tres letras


def tax(category: str, facturae: bool, lang: str) -> str:
    return name(TAXES if facturae else CATEGORIES, category, lang)


def centre(role: str, code: str, lang: str) -> str:
    table = CENTRES_FACE if role in CENTRES_FACE and DIR3.fullmatch(code or "") else CENTRES
    return name(table, role, lang)
