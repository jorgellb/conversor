"""eml-a-pdf y msg-a-pdf (7.3): cabeceras y cuerpo como página, y los adjuntos convertibles como páginas siguientes.

EML con `email` de la biblioteca estándar; MSG con olefile y compressed-rtf (extract-msg es GPL, 11). El HTML del
mensaje se sanea (`cuerpo_correo.py`) y lo imprime el Chromium de `gotenberg`, sin red: las imágenes remotas no se cargan.
D-416: se abre también lo que va envuelto, que es donde suele estar el mensaje de verdad: el HTML dentro del RTF de
Outlook, «winmail.dat», los correos firmados con S/MIME y los mensajes reenviados como adjunto.
"""
from __future__ import annotations

import base64
import email
import email.policy
import html
import mimetypes
import re
import struct
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import unquote

import olefile

from core.errors import ErrorCode, ToolError
from tools.base import ToolContext, derived_name
from tools.media import cuerpo_correo, outlook, textos_correo
from tools.office import gotenberg
from tools.office.anyto import to_pdf
from tools.paginas import join
from tools.pdf.common import with_batch_zip

MAX_ATTACHMENTS = 100
MAX_DEPTH, MAX_MESSAGES = 4, 50  # mensajes dentro de mensajes
SMIME = {"application/pkcs7-mime", "application/x-pkcs7-mime"}
SIGNATURES = {"application/pkcs7-signature", "application/x-pkcs7-signature", "application/pgp-signature"}
# Las imágenes que pinta el navegador, por sus primeros bytes: el tipo que dice el correo falla a menudo («image/jpg»).
PICTURES = ((b"\x89PNG", "png", "image/png"), (b"\xff\xd8\xff", "jpg", "image/jpeg"), (b"GIF8", "gif", "image/gif"), (b"BM", "bmp", "image/bmp"))
PAGE_PX, PHOTO_MM = 680, 205  # ancho del texto en una hoja A4 y alto máximo de una foto
DATA_IMAGE = re.compile(r"data:image/(?:png|jpe?g|gif|webp|bmp|avif|svg\+xml)[;,]", re.I)
MIME_START = re.compile(rb"\A\s{0,20}(?:[A-Za-z][\w-]{0,60}:[^\n]{0,4000}\n(?:[ \t][^\n]{0,4000}\n){0,60}){0,60}?Content-Type:", re.I)


@dataclass
class Attachment:
    name: str
    data: bytes
    mime: str = "application/octet-stream"
    cid: str = ""
    inline: bool = False
    location: str = ""


@dataclass
class Mail:
    subject: str = ""
    sender: str = ""
    to: str = ""
    cc: str = ""
    bcc: str = ""
    date: str = ""
    html: str | None = None
    text: str | None = None
    rtf: bytes | None = None
    signed: bool = False
    encrypted: bool = False
    attachments: list[Attachment] = field(default_factory=list)
    nested: list[Mail] = field(default_factory=list)  # reenviados como adjunto: van detrás, cada uno con su cabecera


def _fmt_date(dt: datetime | None) -> str:
    """Fecha con su desfase horario, que es la hora del remitente en EML y UTC en MSG."""
    if not dt:
        return ""
    text = dt.strftime("%d/%m/%Y %H:%M")
    offset = dt.utcoffset()
    if offset is None:
        return text
    minutes = int(offset.total_seconds() // 60)
    if not minutes:
        return f"{text} (UTC)"
    sign = "+" if minutes > 0 else "-"
    return f"{text} (UTC{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d})"


def _header(msg, name: str) -> str:
    try:
        value = re.sub(r"\s*[\r\n]+\s*", " ", str(msg.get(name, "") or "")).strip()
        return re.sub(r"^([\w -]+):\s*;$", r"\1", value)  # «undisclosed-recipients:;», un grupo vacío
    except Exception:  # noqa: BLE001 - `email` falla con algunas cabeceras rotas: sale lo que ponga
        raw = next((str(v) for k, v in msg.raw_items() if k.lower() == name.lower()), "")
        return re.sub(r"\s+", " ", raw).strip()


def _content(part) -> str:
    """Texto de una parte, con el juego de caracteres que de verdad usa (D-277, D-416)."""
    text = textos_correo.decode(part.get_payload(decode=True) or b"", part.get_content_charset())
    text = text.replace("\r\n", "\n").replace("\x00", "")
    if part.get_content_type() == "text/plain" and (part.get_param("format") or "").lower() == "flowed":
        text = textos_correo.unflow(text, (part.get_param("delsp") or "").lower() == "yes")
    return text


def _filename(part) -> str:
    """El nombre del adjunto; si viene en palabras codificadas con una letra partida entre dos, se rehace."""
    try:
        name = part.get_filename() or ""
    except Exception:  # noqa: BLE001 - un parámetro roto
        name = ""
    if name and "\ufffd" not in name and "=?" not in name:
        return name
    for key, value in part.raw_items():
        if key.lower() not in ("content-disposition", "content-type"):
            continue
        raw = textos_correo.mend_headers(f"{key}: {value}".encode("utf-8", "surrogateescape"))
        fixed = email.message_from_bytes(raw + b"\r\n\r\n", policy=email.policy.default).get_filename()
        if fixed and "=?" not in fixed:
            return fixed
    return name


def _leaves(part, depth: int = 0):
    """Las partes sin hijos y los mensajes incrustados enteros."""
    if part.get_content_type() in ("message/rfc822", "message/delivery-status") or not part.is_multipart() or depth > 20:
        yield part
        return
    for child in part.get_payload():
        yield from _leaves(child, depth + 1)


def _inner_message(part) -> bytes | None:
    """Un mensaje reenviado como adjunto; hay programas que lo mandan en Base64, y la norma no lo permite."""
    if not part.is_multipart():
        return None
    inner = part.get_payload(0)
    data = inner.as_bytes()
    if inner.keys():
        return data
    try:
        data = base64.b64decode(b"".join(data.split()), validate=True)
    except ValueError:
        return None
    return data if MIME_START.match(data[:20_000]) else None


def _merge(mail: Mail, inner: Mail) -> None:
    """Lo que iba envuelto en un correo firmado o en un winmail.dat, dentro del mensaje que lo traía."""
    if mail.html is None and (inner.html is not None or mail.text is None or not mail.text.strip()):
        mail.html, mail.rtf = inner.html, inner.rtf if inner.html is None else None
        mail.text = inner.text if inner.text else mail.text
    mail.signed, mail.encrypted = mail.signed or inner.signed, mail.encrypted or inner.encrypted
    mail.attachments.extend(inner.attachments)
    mail.nested.extend(inner.nested)


def _open_smime(data: bytes, depth: int) -> Mail | None:
    """El mensaje que va dentro de un «smime.p7m». Cifrado, solo se puede decir que lo está; None si no es un correo."""
    if MIME_START.match(data[:20_000]) and not re.search(rb"content-type:\s*application/(?:x-)?pkcs7-mime", data[:20_000], re.I):
        inner = parse_eml(data, depth + 1)  # Outlook guarda así los firmados «en claro»: el mensaje entero
        inner.signed = True
        return inner
    from tools.utils.firmados import unwrap_cms

    try:
        content, _ = unwrap_cms(data)
    except ToolError as exc:
        return Mail(encrypted=True) if exc.detail == "cms_encrypted" else None
    if not MIME_START.match(content[:20_000]):
        return None
    inner = parse_eml(content, depth + 1)
    inner.signed = True
    return inner


def _open_tnef(data: bytes) -> Mail:
    found = outlook.read_tnef(data)
    mail = Mail(text=found.text or None)
    if found.html:
        mail.html = textos_correo.decode(found.html, found.codec)
    elif found.rtf:
        mail.rtf = _decompress(found.rtf)
        if mail.rtf:
            mail.html = outlook.html_from_rtf(mail.rtf)
    if mail.html is not None or mail.text:
        mail.rtf = None
    mail.attachments = [Attachment(name=f.name or f"adjunto-{n}", data=f.data, mime=f.mime or mimetypes.guess_type(f.name)[0] or "application/octet-stream",
                                   cid=f.cid, inline=bool(f.cid)) for n, f in enumerate(found.files, 1)]
    return mail


def parse_eml(data: bytes, depth: int = 0) -> Mail:
    msg = email.message_from_bytes(textos_correo.mend_message(data), policy=email.policy.default)
    mail = Mail(subject=_header(msg, "Subject"), sender=_header(msg, "From"), to=_header(msg, "To"), cc=_header(msg, "Cc"), bcc=_header(msg, "Bcc"))
    date = _header(msg, "Date")
    try:
        mail.date = _fmt_date(parsedate_to_datetime(date)) if date else ""
    except (TypeError, ValueError):
        mail.date = date
    try:
        body = msg.get_body(preferencelist=("html", "plain"))
    except Exception:  # noqa: BLE001 - una estructura MIME rota: el primer texto que haya
        body = next((p for p in _leaves(msg) if p.get_content_type() in ("text/html", "text/plain")), None)
    if body is not None:
        content = _content(body)
        if body.get_content_type() == "text/html" and not cuerpo_correo.looks_like_text(content):
            mail.html = content
        else:
            mail.text = content
    alternatives = {id(leaf) for part in msg.walk() if part.get_content_type() == "multipart/alternative" for leaf in _leaves(part)}
    mail.encrypted = msg.get_content_type() == "multipart/encrypted"
    more: list[str] = []
    for part in _leaves(msg):
        if part is body:
            continue
        mime = part.get_content_type()
        if mime == "message/rfc822":
            try:
                inner = _inner_message(part) if depth < MAX_DEPTH else None
            except Exception:  # noqa: BLE001 - `email` no sabe volver a escribir algunos mensajes rotos
                inner = None
            if inner:
                mail.nested.append(parse_eml(inner, depth + 1))
            else:
                mail.attachments.append(Attachment(name=_filename(part) or "mensaje.eml", data=b"", mime=mime))
            continue
        if mime == "message/delivery-status":
            if body is None:  # un aviso de «no se ha podido entregar» sin más texto que el del servidor
                mail.text = f"{mail.text or ''}\n\n{str(part).partition(chr(10) * 2)[2]}".strip() or None
            continue
        disposition = part.get_content_disposition()
        name = _filename(part)
        if mime in SIGNATURES:
            mail.signed = True
            continue
        if mime in ("text/plain", "text/html") and body is not None and not name and disposition != "attachment":
            # Apple Mail parte el texto alrededor de los adjuntos; `get_body` solo da el primer trozo.
            text = _content(part) if id(part) not in alternatives else ""
            if text.strip():
                more.append(text if mime == "text/html" and not cuerpo_correo.looks_like_text(text) else f"<pre>{html.escape(text)}</pre>")
            continue
        cid = str(part.get("Content-ID", "") or "").strip().strip("<>")
        location = str(part.get("Content-Location", "") or "").strip()
        if disposition != "attachment" and not name and not cid and not location and mime not in SMIME:
            continue
        payload = part.get_payload(decode=True) or b""
        inner = None
        if mime in SMIME or name.lower() == "smime.p7m":
            inner = _open_smime(payload, depth) if depth < MAX_DEPTH else None
        elif outlook.is_tnef(payload):
            inner = _open_tnef(payload)
        if inner is not None:
            _merge(mail, inner)
            continue
        if not name:
            name = f"adjunto-{len(mail.attachments) + 1}{mimetypes.guess_extension(mime) or '.bin'}"
        mail.attachments.append(Attachment(name=name, data=payload, mime=mime, cid=cid, inline=bool(cid) and disposition != "attachment", location=location))
    if more:
        mail.html = (mail.html if mail.html is not None else f"<pre>{html.escape(mail.text or '')}</pre>") + "".join(more)
    return mail


# --- MSG (formato de Outlook, compuesto OLE2) ---------------------------------------------------------------------


def _filetime(value: int) -> datetime | None:
    if value <= 0:
        return None
    try:
        return datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=value / 10)
    except OverflowError:
        return None


def _decompress(rtf: bytes) -> bytes | None:
    import compressed_rtf

    try:
        return compressed_rtf.decompress(rtf)
    except Exception:  # noqa: BLE001 - RTF dañado: el mensaje sale con su texto, o sin cuerpo
        return None


class _Msg:
    def __init__(self, ole: olefile.OleFileIO, prefix: str = "", header: int = 8, codec: str = ""):
        self.ole, self.prefix = ole, prefix
        path = f"{prefix}__properties_version1.0"
        self.fixed: dict[int, bytes] = {}
        data = ole.openstream(path).read() if ole.exists(path) else b""
        for off in range(header, len(data) - 15, 16):
            tag, = struct.unpack_from("<I", data, off)
            self.fixed.setdefault(tag, data[off + 8:off + 16])
        # PR_MESSAGE_CODEPAGE o, si no está, PR_INTERNET_CPID: el juego de los textos que no van en Unicode.
        self.codec = codec or outlook.codec_of(self.number(0x3FFD) or self.number(0x3FDE))

    def raw(self, prop: str) -> bytes | None:
        path = f"{self.prefix}__substg1.0_{prop}"
        return self.ole.openstream(path).read() if self.ole.get_type(path) == olefile.STGTY_STREAM else None

    def text(self, prop_id: str) -> str:
        data = self.raw(f"{prop_id}001F")
        if data is not None:
            return data.decode("utf-16-le", "replace").rstrip("\x00")
        data = self.raw(f"{prop_id}001E")
        return textos_correo.decode(data, self.codec).rstrip("\x00") if data is not None else ""

    def number(self, prop: int) -> int:
        value = self.fixed.get((prop << 16) | 0x0003)
        return struct.unpack_from("<I", value)[0] if value else 0

    def systime(self, prop_ids: tuple[int, ...]) -> datetime | None:
        for prop in prop_ids:
            value = self.fixed.get((prop << 16) | 0x0040)
            if value:
                return _filetime(struct.unpack("<q", value)[0])
        return None

    def storages(self, kind: str) -> list[str]:
        depth = self.prefix.count("/")
        return sorted({"/".join(e[:depth + 1]) for e in self.ole.listdir()
                       if len(e) > depth and "/".join(e).startswith(f"{self.prefix}{kind}")})


def _person(name: str, address: str) -> str:
    """«Nombre <dirección>»; la dirección interna de Exchange («/O=EXCHANGELABS/…») no le dice nada a nadie."""
    name = name.strip().strip("'\"").strip()
    address = "" if address.lower().startswith("/o=") else address.strip().strip("'")
    return f"{name} <{address}>" if name and address and name.lower() != address.lower() else name or address


def _recipients(m: _Msg) -> dict[int, str]:
    """Para (1), CC (2) y CCO (3) con sus direcciones: el mensaje solo guarda los nombres que se ven."""
    found: dict[int, list[str]] = {}
    for storage in m.storages("__recip_version1.0_")[:500]:
        r = _Msg(m.ole, f"{storage}/", codec=m.codec)
        who = _person(r.text("3001"), r.text("39FE") or r.text("3003"))
        if who:
            found.setdefault(r.number(0x0C15) & 0xF, []).append(who)
    return {kind: "; ".join(people) for kind, people in found.items() if any("@" in p for p in people)}


def _msg_body(m: _Msg, mail: Mail) -> None:
    """HTML, o el HTML que Outlook metió en el RTF, o el texto, o el RTF."""
    data = m.raw("10130102")
    if data:
        mail.html = textos_correo.decode(data.rstrip(b"\x00"), outlook.codec_of(m.number(0x3FDE), "utf-8"))
        return
    rtf = _decompress(m.raw("10090102") or b"")
    if rtf:
        mail.html = outlook.html_from_rtf(rtf)
    if mail.html is None:
        mail.text = m.text("1000") or None
    if mail.html is None and mail.text is None:
        mail.rtf = rtf


def _read_msg(ole: olefile.OleFileIO, prefix: str = "", depth: int = 0) -> Mail:
    m = _Msg(ole, prefix, 32 if not prefix else 24)
    # Las cabeceras de internet, si el mensaje llegó de fuera: la dirección y la hora de quien lo envió.
    try:
        internet = email.message_from_string(m.text("007D"), policy=email.policy.default)
    except Exception:  # noqa: BLE001 - `email` falla con algunas cabeceras rotas
        internet = email.message_from_string("", policy=email.policy.default)
    people = _recipients(m)
    address = m.text("5D01") or m.text("5D02") or m.text("0C1F")
    sender = _person(m.text("0C1A") or m.text("0042"), address)
    if "@" not in sender:
        sender = _header(internet, "From") or sender
    when = m.systime((0x0039, 0x0E06))
    try:
        sent = parsedate_to_datetime(_header(internet, "Date"))
        if when is None or (sent.tzinfo and abs(sent - when) < timedelta(days=1)):
            when = sent
    except (TypeError, ValueError):
        pass
    mail = Mail(subject=m.text("0037"), sender=sender, to=people.get(1) or m.text("0E04"), cc=people.get(2) or m.text("0E03"),
                bcc=people.get(3) or m.text("0E02"), date=_fmt_date(when))
    _msg_body(m, mail)
    smime = m.text("001A").upper().startswith("IPM.NOTE.SMIME")
    for storage in m.storages("__attach_version1.0_")[:MAX_ATTACHMENTS]:
        a = _Msg(ole, f"{storage}/", codec=m.codec)
        data = a.raw("37010102")
        name = a.text("3707") or a.text("3704") or a.text("3001") or f"adjunto-{len(mail.attachments) + 1}"
        if data is None:
            inner = _read_msg(ole, f"{storage}/__substg1.0_3701000D/", depth + 1) if depth < MAX_DEPTH and ole.exists(f"{storage}/__substg1.0_3701000D") else None
            if inner is not None and any((inner.subject, inner.html, inner.text, inner.rtf, inner.attachments, inner.nested)):
                mail.nested.append(inner)
            else:  # un objeto OLE (una hoja pegada): se nombra en la cabecera y en la nota, pero no se convierte
                mail.attachments.append(Attachment(name=name, data=b""))
            continue
        mime = a.text("370E").lower()
        inner = None
        if smime or mime in SMIME or name.lower() == "smime.p7m":
            inner = _open_smime(data, depth)
        elif outlook.is_tnef(data):
            inner = _open_tnef(data)
        if inner is not None:
            _merge(mail, inner)
            continue
        if mime in SIGNATURES:
            mail.signed = True
            continue
        cid = a.text("3712").strip("<>")
        mail.attachments.append(Attachment(name=name, data=data, mime=mime or mimetypes.guess_type(name)[0] or "application/octet-stream", cid=cid,
                                           inline=bool(cid), location=a.text("3713")))
    return mail


def parse_msg(path: Path) -> Mail:
    if not olefile.isOleFile(str(path)):
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "No es un mensaje de Outlook")
    try:
        with olefile.OleFileIO(str(path)) as ole:
            return _read_msg(ole)
    except (OSError, ValueError, IndexError, struct.error) as exc:  # cortado o con las tablas rotas
        raise ToolError(ErrorCode.CORRUPT_FILE, "El mensaje de Outlook está dañado") from exc


# --- La página del mensaje ----------------------------------------------------------------------------------------


def _safe_name(name: str, used: set[str]) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "imagen"
    out, n = stem, 2
    while out.lower() in used or out.lower() == "index.html":
        out = f"{n}-{stem}"
        n += 1
    used.add(out.lower())
    return out


def _picture(data: bytes) -> tuple[bytes, str, str] | None:
    """(bytes, extensión, tipo) de una imagen que pinte el navegador; un TIFF se pasa a PNG."""
    for magic, ext, mime in PICTURES:
        if data.startswith(magic):
            return data, ext, mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return data, "webp", "image/webp"
    if re.match(rb"\s*(?:<\?xml[^>]*>\s*)?(?:<!--.*?-->\s*)*(?:<!DOCTYPE svg[^>]*>\s*)?<svg\b", data[:4000], re.S | re.I):
        return data, "svg", "image/svg+xml"
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        from io import BytesIO

        from PIL import Image

        from tools.tiff import mended

        try:
            with Image.open(BytesIO(mended(data, 40_000_000) or data)) as im:
                out = BytesIO()
                im.convert("RGBA" if "A" in im.getbands() else "RGB").save(out, "PNG")
                return out.getvalue(), "png", "image/png"
        except Exception:  # noqa: BLE001 - una imagen rota se queda como adjunto
            return None
    return None


def _tall(data: bytes) -> bool:
    """Una foto que no cabría en la hoja debajo de la cabecera. Una tira mucho más alta que ancha (un boletín hecho de una sola
    imagen) no cuenta: encogida no se podría leer, y se reparte en varias hojas."""
    from io import BytesIO

    from PIL import Image

    try:
        with Image.open(BytesIO(data)) as im:
            w, h = im.size[::-1] if im.getexif().get(274, 1) in (5, 6, 7, 8) else im.size
    except Exception:  # noqa: BLE001 - un SVG o una imagen rota: sin límite
        return False
    return h < 2.2 * w and h * min(1, PAGE_PX / w) > PHOTO_MM * 96 / 25.4


@dataclass
class Page:
    files: list[tuple[str, bytes, str]]  # index.html y las imágenes que cita
    attachments: list[Attachment]  # los que no se ven ya en el cuerpo
    remote: int = 0  # imágenes de internet que no se han descargado
    rtf: bytes | None = None


def render(mail: Mail, labels: dict[str, str]) -> Page:
    """El mensaje, y detrás los que traiga reenviados, cada uno con su cabecera; las imágenes incrustadas, como archivos."""
    page = Page([], [], rtf=mail.rtf)
    used: set[str] = set()
    sheets: list[str] = [PAGE_CSS]
    blocks: list[str] = []

    def add(m: Mail) -> None:
        number = len(blocks) + 1
        shown: dict[int, str] = {}  # posición del adjunto → su archivo

        def resolve(ref: str) -> str | None:
            ref = ref.strip()
            if ref[:5].lower() == "data:":
                return ref if DATA_IMAGE.match(ref) else None
            key = unquote(ref[4:] if ref[:4].lower() == "cid:" else ref).strip("<> ").lower()
            for n, att in enumerate(m.attachments):
                # Un `src="logo.png"` sin más se refiere a la imagen adjunta que se llama así.
                if key and key in (att.cid.lower(), unquote(att.location).lower(), att.name.lower()):
                    if n not in shown:
                        picture = _picture(att.data)
                        if picture is None:
                            return None
                        name = _safe_name(att.name, used)
                        if not name.lower().endswith((f".{picture[1]}", ".jpeg")):
                            name = _safe_name(f"{Path(name).stem}.{picture[1]}", used)
                        shown[n] = name
                        page.files.append((name, picture[0], picture[2]))
                        if _tall(picture[0]):
                            sheets.append(f':where(.conversor-html) :where(img[src="{name}"]){{max-height:{PHOTO_MM}mm;object-fit:contain}}')
                    return shown[n]
            return None

        if m.html is not None:
            body, css, remote = cuerpo_correo.clean(m.html, f"conversor-{number}", resolve, labels["picture"])
            page.remote += remote
            if css:
                sheets.append(css)
        elif m.text is not None and m.text.strip():
            body = f"<pre>{html.escape(m.text)}</pre>"
        else:
            body = f"<p><em>{html.escape(labels['rtf' if m.rtf else 'encrypted' if m.encrypted else 'nobody'])}</em></p>"
        rest = [a for n, a in enumerate(m.attachments) if n not in shown]
        page.attachments.extend(rest)
        rows = [(labels["from"], m.sender), (labels["to"], m.to), (labels["cc"], m.cc), (labels["bcc"], m.bcc), (labels["date"], m.date),
                (labels["subject"], m.subject), (labels["attachments"], ", ".join(a.name for a in rest)),
                (labels["signature"], labels["signed"] if m.signed else "")]
        head = "".join(f"<tr><th>{html.escape(k)}</th><td>{html.escape(v)}</td></tr>" for k, v in rows if v)
        blocks.append(f'<table class="conversor-cab{" conversor-otro" if number > 1 else ""}">{head}</table>'
                      f'<div class="conversor-cuerpo" id="conversor-{number}">{body}</div>')
        for inner in m.nested:
            if len(blocks) < MAX_MESSAGES:
                add(inner)

    add(mail)
    page.attachments = page.attachments[:MAX_ATTACHMENTS]
    styles = "".join(f"<style>{css}</style>" for css in sheets)
    source = (f'<!doctype html><html><head><meta charset="utf-8"><title>{html.escape(mail.subject or labels["message"])}</title>{styles}</head>'
              f"<body>{''.join(blocks)}</body></html>")
    page.files.insert(0, ("index.html", source.encode("utf-8", "replace"), "text/html"))
    return page


PAGE_CSS = (
    f"body{{margin:0;font-family:{gotenberg.SANS};font-size:10.5pt;color:#111}}"
    ".conversor-cab{border-collapse:collapse;margin:0 0 12px;width:100%}.conversor-otro{margin-top:24px;border-top:2px solid #999}"
    ".conversor-cab th{text-align:left;color:#555;font-weight:600;padding:2px 10px 2px 0;width:7em;vertical-align:top}"
    ".conversor-otro tr:first-child>*{padding-top:12px}"
    ".conversor-cab td{padding:2px 0;overflow-wrap:anywhere}.conversor-cuerpo{border-top:1px solid #ccc;padding-top:10px}"
    ":where(.conversor-cuerpo) :where(pre){white-space:pre-wrap;overflow-wrap:anywhere;font-family:inherit}"
    + cuerpo_correo.BASE_CSS
)
LABELS = {
    "es": {"from": "De", "to": "Para", "cc": "CC", "bcc": "CCO", "date": "Fecha", "subject": "Asunto", "attachments": "Adjuntos",
           "signature": "Firma", "signed": "El mensaje lleva una firma digital, que aquí no se comprueba.",
           "nobody": "El mensaje no tiene cuerpo de texto.", "rtf": "El cuerpo del mensaje sigue en las páginas siguientes.",
           "encrypted": "El mensaje está cifrado: solo puede leerlo su destinatario, con su clave o su certificado.",
           "message": "Mensaje", "picture": "imagen", "skipped": "Adjuntos que no se pueden convertir: {names}.",
           "remote_one": "Una imagen del correo está en internet y no se ha descargado, para no avisar al remitente.",
           "remote": "{n} imágenes del correo están en internet y no se han descargado, para no avisar al remitente."},
    "en": {"from": "From", "to": "To", "cc": "CC", "bcc": "BCC", "date": "Date", "subject": "Subject", "attachments": "Attachments",
           "signature": "Signature", "signed": "The message carries a digital signature, which is not checked here.",
           "nobody": "The message has no text body.", "rtf": "The message body continues on the following pages.",
           "encrypted": "The message is encrypted: only its recipient can read it, with their key or certificate.",
           "message": "Message", "picture": "image", "skipped": "Attachments that cannot be converted: {names}.",
           "remote_one": "One image in the email is on the internet and was not downloaded, so the sender is not alerted.",
           "remote": "{n} images in the email are on the internet and were not downloaded, so the sender is not alerted."},
}


def to_parts(ctx: ToolContext, mail: Mail, labels: dict[str, str], n: int, attached: bool, indent: str = "") -> tuple[list[tuple[str, Path]], list[str], int]:
    """El mensaje en PDF y, si se piden, sus adjuntos: (marcador y archivo), los que no se pueden convertir y las imágenes que faltan."""
    page = render(mail, labels)
    message = ctx.work / f"mensaje-{n}.pdf"
    message.write_bytes(gotenberg.chromium_html_files(ctx.settings.GOTENBERG_URL, page.files,
                                                      gotenberg.page_fields(ctx.options.papel, "vertical", 15, True, False, "print")))
    parts: list[tuple[str, Path]] = [(mail.subject or labels["message"], message)]
    skipped: list[str] = []
    if page.rtf:
        rtf_path = ctx.work / f"cuerpo-{n}.rtf"
        rtf_path.write_bytes(page.rtf)
        body = to_pdf(ctx, rtf_path, "cuerpo.rtf", f"{n}-rtf")
        if body:
            parts.append((f"{indent}{labels['message']}", body))
    for k, att in enumerate(page.attachments if attached else []):
        folder = ctx.work / f"adj-{n}-{k}"
        folder.mkdir(parents=True, exist_ok=True)
        src = folder / (re.sub(r"[^A-Za-z0-9._-]+", "_", att.name).strip("._") or "adjunto")
        src.write_bytes(att.data)
        try:
            pdf = to_pdf(ctx, src, att.name, f"{n}-{k}")
        except ToolError as exc:
            if exc.transient:
                raise
            pdf = None
        if pdf is None:
            skipped.append(att.name)
        else:
            parts.append((f"{indent}{att.name}", pdf))
    return parts, skipped, page.remote


def remote_note(labels: dict[str, str], count: int) -> str:
    return "" if not count else labels["remote_one"] if count == 1 else labels["remote"].format(n=count)


def run(ctx: ToolContext) -> list[dict]:
    labels = LABELS.get(ctx.locale, LABELS["es"])
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        ext = (inp.ext or Path(inp.name).suffix.lstrip(".")).lower()
        mail = parse_msg(inp.path) if ext == "msg" else parse_eml(inp.path.read_bytes())
        parts, skipped, remote = to_parts(ctx, mail, labels, n, ctx.options.adjuntos)
        name = derived_name(inp.name, "", "pdf")
        dst = ctx.output(name)
        join(parts, dst, ctx.plan.pdf_pages)
        notes = [labels["skipped"].format(names=", ".join(skipped)) if skipped else "", remote_note(labels, remote)]
        outputs.append({"path": str(dst), "name": name, "note": " ".join(x for x in notes if x) or None})
    return with_batch_zip(ctx, outputs, "correos-pdf.zip")
