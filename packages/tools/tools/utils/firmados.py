"""Documentos firmados (7.13, F6-G, D-219): csig-a-pdf, p7m-a-pdf y xsig-a-pdf sacan el documento original.

- CAdES y PKCS#7 (.csig de AutoFirma, .p7m, .p7s): asn1crypto lee el SignedData (DER, PEM o Base64) y el contenido
  encapsulado sale tal cual, byte a byte (16.5); si dentro hay otra firma (firmado dos veces), se desenvuelve también.
- XAdES (.xsig): defusedxml (sin entidades ni DTD externos); el documento es el `ds:Object` o el nodo de contenido
  (`CONTENT` de AutoFirma) al que apunta la firma, en Base64 o como XML. Con una firma envuelta en el propio XML
  (Facturae firmada), el documento es ese XML sin la firma.
- Una factura electrónica (casi todos los .xsig que manda un proveedor) sale además en PDF para leerla, con la misma
  representación que facturae-a-pdf; y un correo firmado (el «smime.p7m» de Outlook), como su texto y sus adjuntos.
Aquí no se comprueba la firma: eso es verificar-firma, en `sign.verify`. Si el documento no es un PDF se entrega tal cual
y la nota lo dice (7.13).
"""
from __future__ import annotations

import base64
import binascii
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from core import filetype
from core.errors import ErrorCode, ToolError
from tools.base import ToolContext
from tools.pdf.common import with_batch_zip

MAX_BYTES = 100 * 1024 * 1024
MAX_NESTING = 5
MAX_PARTS = 100  # adjuntos de un correo firmado
DS = "http://www.w3.org/2000/09/xmldsig#"
SIGNED_EXTS = (".p7m", ".p7s", ".csig", ".xsig", ".p7b")
BASE64_RE = re.compile(rb"^[A-Za-z0-9+/=\s]+$")
# Las cabeceras con que empieza un correo o una parte suya: «Content-Type: multipart/mixed; …».
MIME_RE = re.compile(rb"\A\s{0,20}(?:[A-Za-z][\w-]{0,60}:[^\n]{0,2000}\n(?:[ \t][^\n]{0,2000}\n){0,50}){0,60}?Content-Type:", re.I)

NOTES = {
    "es": {"signed_by": "Firmado por {who}.", "signers": "{n} firmantes: {who}.", "levels": "Estaba firmado {n} veces (unas dentro de otras).",
           "not_pdf": "El documento firmado no es un PDF sino {ext}: se entrega tal cual; puedes convertirlo después.",
           "unchecked": "La firma no se ha comprobado aquí: para saber si es válida, usa Verificar firma.",
           "date": "{who} ({date})",
           "invoice": "Es una factura electrónica ({spec}): sale en PDF para leerla y en XML, que es lo que se firmó. Guarda también el archivo firmado: es el que vale.",
           "mail": "Es un correo firmado: estos son su texto y sus {n} adjuntos.", "mail_one": "Es un correo firmado: estos son su texto y su adjunto.",
           "mail_none": "Es un correo firmado sin adjuntos: este es su texto.", "message": "mensaje",
           "xml_rebuilt": "El XML se entrega sin la firma, con el resto tal cual.",
           "unverified": "Ninguna firma de este archivo se ha podido comprobar con su certificado: el documento puede no ser el firmado."},
    "en": {"signed_by": "Signed by {who}.", "signers": "{n} signers: {who}.", "levels": "It was signed {n} times (one inside another).",
           "not_pdf": "The signed document is not a PDF but {ext}: it is delivered as it is; you can convert it afterwards.",
           "unchecked": "The signature was not checked here: to know whether it is valid, use Verify signature.",
           "date": "{who} ({date})",
           "invoice": "It is an e-invoice ({spec}): you get it as a PDF to read and as XML, which is what was signed. Keep the signed file too: it is the valid one.",
           "mail": "It is a signed email: these are its text and its {n} attachments.", "mail_one": "It is a signed email: these are its text and its attachment.",
           "mail_none": "It is a signed email with no attachments: this is its text.", "message": "message",
           "xml_rebuilt": "The XML is delivered without the signature, with the rest as it was.",
           "unverified": "No signature in this file could be checked against its certificate: the document may not be the signed one."},
}


# --- CMS --------------------------------------------------------------------------------------------------------------


def cms_bytes(raw: bytes) -> bytes:
    """DER de un CMS que puede venir en PEM («-----BEGIN PKCS7-----»), en Base64 (algunos .p7m de la administración) o con
    las cabeceras del correo delante («Content-Type: application/pkcs7-mime»)."""
    if raw[:1] != b"\x30" and MIME_RE.match(raw[:20_000]):
        from email import message_from_bytes

        part = message_from_bytes(raw)
        if part.get_content_type() in ("application/pkcs7-mime", "application/x-pkcs7-mime"):
            raw = part.get_payload(decode=True) or raw
    stripped = raw.strip()
    if stripped.startswith(b"-----BEGIN"):
        body = b"".join(line for line in stripped.splitlines() if not line.startswith(b"-----"))
        try:
            return base64.b64decode(body, validate=False)
        except (binascii.Error, ValueError) as exc:
            raise ToolError(ErrorCode.CORRUPT_FILE, "PEM no válido") from exc
    if stripped[:1] != b"\x30" and BASE64_RE.fullmatch(stripped[:4096]):
        try:
            return base64.b64decode(b"".join(stripped.split()), validate=True)
        except (binascii.Error, ValueError):
            pass
    return raw


def load_signed_data(raw: bytes):
    """El SignedData de un CMS, o ToolError si no lo es."""
    from asn1crypto import cms

    data = cms_bytes(raw)
    try:
        info = cms.ContentInfo.load(data)
        kind = info["content_type"].native
        if kind in ("enveloped_data", "encrypted_data", "authenticated_enveloped_data"):
            raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "cms_encrypted")
        if kind != "signed_data":
            raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "cms_not_signed")
        signed = info["content"]
        # Fuerza la lectura de lo que se usa: un DER roto falla aquí y no más tarde. No la de todos los atributos: Outlook
        # añade uno suyo (1.3.6.1.4.1.311.16.4) que asn1crypto no entiende, y sus correos firmados parecían dañados (D-416).
        signed["encap_content_info"]["content"].native  # noqa: B018
        for choice in signed["certificates"] or []:
            choice.chosen.native  # noqa: B018
        for si in signed["signer_infos"]:
            (si["sid"].native, si["signature"].native, si["digest_algorithm"].native)
        return signed
    except ToolError:
        raise
    except Exception as exc:  # noqa: BLE001 - asn1crypto lanza ValueError, TypeError o KeyError según el defecto
        raise ToolError(ErrorCode.CORRUPT_FILE, "cms") from exc


def _day(when: datetime, locale: str) -> str:
    """La fecha que puso el ordenador del firmante, en hora de aquí si dice su zona."""
    from tools.utils.facturas.representar import day

    return day((when.astimezone(ZoneInfo("Europe/Madrid")) if when.tzinfo else when).date().isoformat(), locale)


def _dated(name: str, when: datetime | None, locale: str) -> str:
    return name if when is None else NOTES.get(locale, NOTES["es"])["date"].format(who=name, date=_day(when, locale))


def _signing_time(si) -> datetime | None:
    try:
        when = next((a["values"][0].native for a in si["signed_attrs"] or [] if a["type"].native == "signing_time"), None)
        return when if isinstance(when, datetime) else None
    except (ValueError, TypeError, KeyError, IndexError):
        return None


def signer_names(signed, locale: str = "es") -> list[str]:
    """Nombre común de cada firmante (por el emisor y el número de serie de su SignerInfo) y, si lo dice, cuándo firmó."""
    certs = {}
    for choice in signed["certificates"] or []:
        if choice.name == "certificate":
            cert = choice.chosen
            certs[(cert.issuer.dump(), cert.serial_number)] = cert
    names = []
    for si in signed["signer_infos"]:
        sid = si["sid"]
        cert = None
        if sid.name == "issuer_and_serial_number":
            cert = certs.get((sid.chosen["issuer"].dump(), sid.chosen["serial_number"].native))
        else:
            key_id = sid.chosen.native
            cert = next((c for c in certs.values() if c.key_identifier == key_id), None)
        subject = cert.subject.native if cert is not None else {}
        names.append(_dated(str(subject.get("common_name") or subject.get("organization_name") or "?"), _signing_time(si), locale))
    return names


def unwrap_cms(raw: bytes, locale: str = "es") -> tuple[bytes, list[list[str]]]:
    """El contenido encapsulado, byte a byte, y los firmantes de cada capa. Sin contenido (firma separada), error."""
    layers: list[list[str]] = []
    data = raw
    for _ in range(MAX_NESTING):
        signed = load_signed_data(data)
        layers.append(signer_names(signed, locale))
        content = signed["encap_content_info"]["content"]
        if content.native is None:
            if not len(signed["signer_infos"]):
                raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "cms_only_certificates")
            raise ToolError(ErrorCode.INVALID_OPTIONS, "cms_detached")
        data = content.native if isinstance(content.native, bytes) else content.contents
        try:
            load_signed_data(data)
        except ToolError:
            return data, layers
    raise ToolError(ErrorCode.LIMIT_EXCEEDED, "cms_nesting")


# --- XAdES ------------------------------------------------------------------------------------------------------------


def unwrap_xades(raw: bytes, locale: str = "es") -> tuple[bytes, list[str], bool, int]:
    """(documento, firmantes comprobados, si se ha rehecho el XML, firmas válidas). El documento es el que cubren las firmas
    que se verifican (D-222): con Ids repetidos o con firmas válidas que apuntan a documentos distintos, no se extrae
    nada, porque no se sabría cuál es el firmado."""
    from tools.utils import xades

    root = xades.parse(raw)
    if xades.duplicate_ids(root):
        raise ToolError(ErrorCode.INVALID_OPTIONS, "xades_duplicate_ids")
    sigs = xades.signatures(root)
    if not sigs:
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "xades_no_signature")
    index = xades.by_id(root)
    candidates = []
    for i, sig in enumerate(sigs):
        refs = xades.data_references(sig, index)
        target = _target(root, sig, refs, index)
        if target is None:
            continue
        cert = xades.leaf(xades.certificates(sig))
        ok = cert is not None and xades.reference_ok(raw, i, cert)[0] and xades.covers_document(root, sig, refs)
        candidates.append((ok, target, cert, sig))
    if not candidates:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "xades_detached")
    verified = [c for c in candidates if c[0]]
    chosen = verified or candidates[:1]
    if len({id(c[1]) if c[1] is not root else "doc" for c in chosen}) > 1:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "xades_ambiguous")
    target = chosen[0][1]
    names = [_dated(_cn(c[2]), _xades_time(c[3]), locale) for c in verified]
    if target is root:
        return _without_signatures(root, sigs), names, True, len(verified)
    data, rebuilt = _node_content(target)
    return data, names, rebuilt, len(verified)


def _target(root, sig, refs, index):
    """El nodo firmado: la raíz si la referencia es URI="" (firma envuelta), el nodo de su Id o None (separada)."""
    for ref in refs:
        uri = ref.get("URI")
        if uri == "":
            return root
        if uri.startswith("#") and uri[1:] in index:
            return index[uri[1:]]
    return None


def _xades_time(sig) -> datetime | None:
    node = next((n for n in sig.iter("{*}SigningTime") if "etsi.org" in n.tag), None)
    try:
        return datetime.fromisoformat((node.text or "").strip()) if node is not None else None
    except ValueError:
        return None


def _cn(cert) -> str:
    subject = cert.subject.native if cert is not None else {}
    return str(subject.get("common_name") or subject.get("organization_name") or "?")


def _node_content(node) -> tuple[bytes, bool]:
    """Base64 (`Encoding` o texto que solo puede serlo) o el XML de dentro tal cual lo escribe lxml (True)."""
    from lxml import etree

    encoding = (node.get("Encoding") or "").lower()
    text = (node.text or "").strip()
    children = [c for c in node if isinstance(c.tag, str)]
    if children and not text:
        return b"".join(etree.tostring(c, with_tail=False, encoding="UTF-8", xml_declaration=i == 0) for i, c in enumerate(children)), True
    if "base64" in encoding or (text and not children and re.fullmatch(r"[A-Za-z0-9+/=\s]+", text) and len("".join(text.split())) % 4 == 0):
        try:
            return base64.b64decode("".join(text.split()), validate=True), False
        except (binascii.Error, ValueError) as exc:
            raise ToolError(ErrorCode.CORRUPT_FILE, "Base64 no válido en la firma") from exc
    return (node.text or "").encode("utf-8"), False


def _without_signatures(root, sigs) -> bytes:
    """El documento sin sus firmas, con lxml: se conservan los prefijos, los comentarios, las instrucciones y las
    declaraciones de espacios de nombres del original."""
    from lxml import etree

    for sig in sigs:
        parent = sig.getparent()
        if parent is None:
            continue
        if sig.tail:
            prev = sig.getprevious()
            if prev is not None:
                prev.tail = (prev.tail or "") + sig.tail
            else:
                parent.text = (parent.text or "") + sig.tail
        parent.remove(sig)
    tree = root.getroottree()
    return etree.tostring(tree, xml_declaration=True, encoding=tree.docinfo.encoding or "UTF-8")


# --- Lo que había dentro ----------------------------------------------------------------------------------------------


def _invoice_pdf(ctx: ToolContext, data: bytes, xml_name: str, n: int) -> tuple[Path, str, list[str], list[tuple[str, bytes]]] | None:
    """(PDF, especificación, avisos, anexos) si el documento firmado es una factura electrónica; None si no lo es o si no se puede
    imprimir: el documento firmado se entrega siempre."""
    from tools.utils.facturas import convertir, fatturapa, representar
    from tools.utils.facturas.validar import spec_label

    try:
        root, inv = fatturapa.open_invoice(data)
        details = representar.details_of(root, inv)
        lang = representar.language_of(details[0], ctx.locale, "factura")
        label = spec_label(inv)
        pdf = convertir._pdf(ctx, representar.render(details, lang, label, xml_name), False, n)
        return pdf, label, representar.warnings(details, lang), [(name, content) for name, _mime, content in representar.attachments_of(root, inv)]
    except ToolError:
        return None


def _mail_parts(data: bytes, t: dict) -> tuple[list[tuple[str, bytes]], int] | None:
    """([(nombre, contenido)], adjuntos) de un correo firmado: su texto y lo que lleva adjunto."""
    if not MIME_RE.match(data[:20_000]):
        return None
    from email import message_from_bytes, policy

    from tools.utils.facturas.lectura import attachment_name

    root = message_from_bytes(data, policy=policy.default)
    texts: dict[str, str] = {}
    files: list[tuple[str, bytes]] = []
    for part in root.walk():
        if part.is_multipart() or len(files) >= MAX_PARTS:
            continue
        kind, name = part.get_content_type(), part.get_filename()
        content = part.get_payload(decode=True) or b""
        if name or not kind.startswith("text/"):
            if content and kind not in ("application/pkcs7-signature", "application/x-pkcs7-signature"):
                files.append((attachment_name(name or "", kind), content))
        elif kind not in texts and kind in ("text/plain", "text/html"):
            try:
                texts[kind] = content.decode(part.get_content_charset() or "utf-8", errors="replace")
            except LookupError:
                texts[kind] = content.decode("utf-8", errors="replace")
    kind = "text/plain" if texts.get("text/plain", "").strip() else "text/html"
    body = [(t["message"] + (".txt" if kind == "text/plain" else ".html"), texts[kind].encode("utf-8-sig"))] if texts.get(kind, "").strip() else []
    return (files + body, len(files)) if files or body else None


# --- Herramienta ------------------------------------------------------------------------------------------------------


def output_name(original: str, data: bytes, ctx: ToolContext) -> tuple[str, str]:
    """«contrato.pdf.csig» → «contrato.pdf»; sin extensión dentro, la que digan sus bytes."""
    name = original
    while Path(name).suffix.lower() in SIGNED_EXTS:
        name = name[: -len(Path(name).suffix)]
    probe = ctx.work / "documento.bin"
    probe.parent.mkdir(parents=True, exist_ok=True)
    probe.write_bytes(data)
    found = filetype.detect(probe, Path(name).suffix.lstrip("."))
    probe.unlink()
    ext = found.ext if found is not None else ""
    if data.lstrip()[:5] == b"<?xml" and not ext.startswith(("xml", "svg", "html")):
        ext = "xml"
    stem, inner = Path(name).stem or "documento", Path(name).suffix.lstrip(".").lower()
    if inner and (not ext or filetype.normalize_ext(inner) == ext or (found and filetype.family_of(inner) == found.family)):
        return f"{stem}.{inner}", filetype.normalize_ext(inner)
    return f"{stem}.{ext or 'bin'}", ext or "bin"


def run(ctx: ToolContext) -> list[dict]:
    t = NOTES.get(ctx.locale, NOTES["es"])
    outputs = []
    used: set[str] = set()
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        if inp.path.stat().st_size > MAX_BYTES:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "file_mb:>100")
        raw = inp.path.read_bytes()
        notes = []
        if ctx.tool == "xsig-a-pdf":
            data, names, rebuilt, valid = unwrap_xades(raw, ctx.locale)
            layers = [names] if names else []
            if not valid:
                notes.append(t["unverified"])
            if rebuilt and data.lstrip()[:5] == b"<?xml":
                notes.append(t["xml_rebuilt"])
        else:
            data, layers = unwrap_cms(raw, ctx.locale)
        who = [w for layer in layers for w in layer]
        if who:
            notes.insert(0, t["signed_by"].format(who=", ".join(who)) if len(who) == 1 else t["signers"].format(n=len(who), who=", ".join(who)))
        if len(layers) > 1:
            notes.append(t["levels"].format(n=len(layers)))
        name, ext = output_name(inp.name, data, ctx)
        files = [(name, data)]
        if mail := _mail_parts(data, t):
            files, attached = mail
            notes.append(t["mail"].format(n=attached) if attached > 1 else t["mail_one" if attached else "mail_none"])
        elif ext == "xml" and (invoice := _invoice_pdf(ctx, data, name, n)):
            pdf, spec, warnings, attached = invoice
            files = [(f"{Path(name).stem}.pdf", pdf.read_bytes()), *files, *attached]
            notes += [t["invoice"].format(spec=spec), *warnings]
        elif b"%PDF-" not in data[:1024]:
            notes.append(t["not_pdf"].format(ext=ext.upper()))
        notes.append(t["unchecked"])
        for k, (out_name, content) in enumerate(files):
            stem, suffix, copies = Path(out_name).stem, Path(out_name).suffix, 1
            while out_name in used:  # dos adjuntos con el mismo nombre
                copies += 1
                out_name = f"{stem}-{copies}{suffix}"
            used.add(out_name)
            dst = ctx.output(out_name)
            dst.write_bytes(content)
            outputs.append({"path": str(dst), "name": out_name, "note": " ".join(notes) if k == 0 else ""})
    return with_batch_zip(ctx, outputs, f"{ctx.tool}.zip")
