"""Plantilla común de los correos que manda el servidor (enviar por correo, solicitudes de firma y recibos del pase).

Cada correo se escribe como una lista de bloques (párrafo, botón con su enlace, código, cita y nota) y `compose` saca
las dos versiones con la misma información:

- **Texto plano**, para los clientes sin HTML, los lectores de pantalla y las pruebas e2e que leen Mailpit. El enlace
  de la acción es la primera dirección del texto.
- **HTML de una columna** en la línea sobria de la web (D-274): fondo casi blanco, tinta, una línea fina y el naranja
  de la marca solo en el botón. Legible en el móvil (ancho fluido hasta 560 px) y en modo oscuro (`color-scheme` y una
  hoja `prefers-color-scheme` para los clientes que la entienden; los que invierten colores reciben tonos que lo
  aguantan). Todo lo que viene del usuario (nombres de archivo, nombres, mensajes) se escapa: un nombre como
  `<b>x</b>` se lee tal cual y no se interpreta.

La web (Better Auth) tiene su gemela en `apps/web/src/lib/mail-template.ts`: si cambia el aspecto aquí, cambia allí.
"""
from __future__ import annotations

import html as _html
import re
from dataclasses import dataclass
from datetime import datetime
from email.utils import formataddr, parseaddr
from zoneinfo import ZoneInfo

MADRID = ZoneInfo("Europe/Madrid")
MONTHS = {"es": ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
                 "noviembre", "diciembre"],
          "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                 "November", "December"]}
SUBJECT_MAX = 200


@dataclass(frozen=True)
class P:
    """Párrafo. Los saltos de línea se respetan."""

    text: str


@dataclass(frozen=True)
class Button:
    """La acción del correo: un botón con texto que dice qué hace y, debajo, el mismo enlace en claro."""

    label: str
    url: str


@dataclass(frozen=True)
class Link:
    """Enlace secundario: «Etiqueta: dirección»."""

    label: str
    url: str


@dataclass(frozen=True)
class Code:
    """Un código para copiar (el de firmar)."""

    code: str


@dataclass(frozen=True)
class Quote:
    """Texto de otra persona (el mensaje de quien pide la firma, el motivo de un rechazo), citado y escapado."""

    label: str
    text: str


@dataclass(frozen=True)
class Note:
    """Letra pequeña al pie (por qué te llega, cómo avisar de un abuso). Las direcciones de `links` que aparecen en el
    texto se enlazan en el HTML; nada más se enlaza (un nombre de archivo que parezca una dirección sigue siendo texto)."""

    text: str
    links: tuple[str, ...] = ()


Block = P | Button | Link | Code | Quote | Note


@dataclass(frozen=True)
class Mail:
    subject: str
    text: str
    html: str
    reply_to: str | None = None


TEXTS = {
    "es": {"fallback": "Si el botón no funciona, copia y pega este enlace en el navegador:", "quotes": ("«", "»")},
    "en": {"fallback": "If the button does not work, copy and paste this link into your browser:", "quotes": ("“", "”")},
}


def when(moment: datetime, locale: str) -> str:
    """«el 5 de diciembre de 2026 a las 14:30 (hora peninsular)» o «5 December 2026 at 14:30 (mainland Spain time)»:
    sin fechas ambiguas como 05/12 y con la zona dicha (D-306)."""
    t = moment.astimezone(MADRID)
    if locale == "en":
        return f"{t.day} {MONTHS['en'][t.month - 1]} {t.year} at {t:%H:%M} (mainland Spain time)"
    return f"el {t.day} de {MONTHS['es'][t.month - 1]} de {t.year} a las {t:%H:%M} (hora peninsular)"


def header(value: str, limit: int = SUBJECT_MAX) -> str:
    """Valor de cabecera de una sola línea: un nombre de archivo con saltos de línea no puede añadir cabeceras."""
    return " ".join(str(value).split())[:limit]


def address(value: str | None) -> str | None:
    """Una dirección de correo suelta para Reply-To, o nada si no lo parece (sin saltos, comas ni nombres)."""
    if not value:
        return None
    _, addr = parseaddr(header(value, 320))
    return addr if re.fullmatch(r"[^@\s<>\"',;]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,}", addr or "") else None


def sender(mail_from: str, site: str) -> str:
    """`MAIL_FROM` con el nombre del sitio delante si solo trae la dirección: en la bandeja se lee quién lo manda."""
    name, addr = parseaddr(mail_from)
    if name or not addr:
        return mail_from
    return formataddr((header(site, 80), addr))


def _esc(text: str) -> str:
    return _html.escape(text, quote=True).replace("\n", "<br>")


def _text(blocks: list[Block], locale: str) -> list[str]:
    t = TEXTS.get(locale, TEXTS["es"])
    open_q, close_q = t["quotes"]
    out: list[str] = []
    for b in blocks:
        if isinstance(b, P | Note):
            out.append(b.text)
        elif isinstance(b, Button):
            out.append(f"{b.label}:\n{b.url}")
        elif isinstance(b, Link):
            out.append(f"{b.label}:\n{b.url}")
        elif isinstance(b, Code):
            out.append(f"    {b.code}")
        elif isinstance(b, Quote):
            out.append(f"{b.label}\n{open_q}{b.text}{close_q}")
    return out


# Colores de la web (globals.css): tinta #15171b, gris #5a606b, línea #e6e6e2, fondo #f3f3f1 y naranja de la marca
# (#b35609, 6,9:1 con el blanco del botón). En oscuro, los de su tema: papel #15181c, texto #eceef1, enlace #f0954a.
FONT = "Inter,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
STYLE = (
    ":root{color-scheme:light dark}"
    "a{color:#a14d07}"
    "@media (prefers-color-scheme:dark){"
    ".m-bg{background:#0e1013!important}.m-card{background:#15181c!important;border-color:#262a31!important}"
    ".m-fg{color:#eceef1!important}.m-muted{color:#a3a9b4!important}a{color:#f0954a!important}"
    ".m-code{background:#0e1013!important;border-color:#363c45!important;color:#eceef1!important}"
    ".m-quote{border-color:#363c45!important}"
    "a.m-btn{background:#b35609!important;color:#ffffff!important}}"
)


def _html_block(b: Block, locale: str) -> str:
    t = TEXTS.get(locale, TEXTS["es"])
    p = "margin:0 0 16px;font-size:16px;line-height:1.55;color:#15171b"
    if isinstance(b, P):
        return f'<p class="m-fg" style="{p}">{_esc(b.text)}</p>'
    if isinstance(b, Button):
        url = _html.escape(b.url, quote=True)
        return (
            '<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:8px 0 12px">'
            f'<tr><td style="border-radius:6px;background:#b35609"><a class="m-btn" href="{url}" '
            'style="display:inline-block;padding:12px 20px;border-radius:6px;background:#b35609;color:#ffffff;'
            f'font-size:16px;font-weight:600;line-height:1.25;text-decoration:none">{_esc(b.label)}</a></td></tr></table>'
            f'<p class="m-muted" style="margin:0 0 20px;font-size:13px;line-height:1.5;color:#5a606b">{_esc(t["fallback"])}'
            f'<br><a href="{url}" style="color:#a14d07;word-break:break-all">{_esc(b.url)}</a></p>'
        )
    if isinstance(b, Link):
        url = _html.escape(b.url, quote=True)
        return (f'<p class="m-fg" style="{p}">{_esc(b.label)}:<br>'
                f'<a href="{url}" style="color:#a14d07;word-break:break-all">{_esc(b.url)}</a></p>')
    if isinstance(b, Code):
        return ('<p class="m-code" style="margin:0 0 16px;padding:12px 16px;border:1px solid #d3d3cd;border-radius:6px;'
                "background:#f3f3f1;color:#15171b;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;"
                f'font-size:28px;font-weight:600;letter-spacing:6px;text-align:center">{_esc(b.code)}</p>')
    if isinstance(b, Quote):
        return (f'<p class="m-fg" style="margin:0 0 6px;font-size:16px;line-height:1.55;color:#15171b">{_esc(b.label)}</p>'
                '<p class="m-quote m-fg" style="margin:0 0 16px;padding:2px 0 2px 14px;border-left:3px solid #d3d3cd;'
                f'font-size:16px;line-height:1.55;color:#15171b">{_esc(b.text)}</p>')
    if isinstance(b, Note):
        text = _esc(b.text)
        for url in b.links:
            safe = _html.escape(url, quote=True)
            text = text.replace(safe, f'<a href="{safe}" style="color:#a14d07;word-break:break-all">{safe}</a>', 1)
        return f'<p class="m-muted" style="margin:0 0 10px;font-size:13px;line-height:1.5;color:#5a606b">{text}</p>'
    raise TypeError(type(b).__name__)


def compose(locale: str, site: str, web: str, subject: str, blocks: list[Block], notes: list[Block] | None = None,
            reply_to: str | None = None) -> Mail:
    """El correo en texto y en HTML. `notes` va al pie, en letra pequeña; `web` es `PUBLIC_WEB_URL`."""
    lang = "en" if locale == "en" else "es"
    web = web.rstrip("/")
    notes = notes or []
    subject = header(subject)
    text = "\n\n".join(_text(blocks, lang) + _text(notes, lang)) + f"\n\n-- \n{site}\n{web}/{lang}\n"
    # Lo que la bandeja enseña junto al asunto: el primer párrafo que no sea el saludo («Hola, Eva:»).
    first = next((b.text for b in blocks if isinstance(b, P) and not re.fullmatch(r"[^.]{0,60}[:,]", b.text)), "")
    body = "".join(_html_block(b, lang) for b in blocks)
    foot = "".join(_html_block(b, lang) for b in notes)
    home = _html.escape(f"{web}/{lang}", quote=True)
    html = (
        f'<!DOCTYPE html><html lang="{lang}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light dark"><meta name="supported-color-schemes" content="light dark">'
        f"<title>{_html.escape(subject)}</title><style>{STYLE}</style></head>"
        f'<body class="m-bg" style="margin:0;padding:0;background:#f3f3f1;font-family:{FONT}">'
        # Lo que el cliente enseña junto al asunto en la lista, en lugar del nombre del sitio.
        f'<div style="display:none;max-height:0;overflow:hidden;opacity:0">{_html.escape(first[:140])}</div>'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" class="m-bg" '
        'style="background:#f3f3f1"><tr><td align="center" style="padding:24px 12px">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" class="m-card" '
        'style="max-width:560px;background:#ffffff;border:1px solid #e6e6e2;border-radius:8px">'
        '<tr><td style="padding:28px 24px 12px">'
        f'<p class="m-fg" style="margin:0 0 20px;font-size:15px;font-weight:700;color:#15171b">{_html.escape(site)}</p>'
        f"{body}</td></tr>"
        + (f'<tr><td style="padding:4px 24px 16px;border-top:1px solid #e6e6e2">{foot}</td></tr>' if foot else "")
        + "</table>"
        '<p class="m-muted" style="margin:16px 0 0;font-size:12px;line-height:1.5;color:#5a606b">'
        f'<a href="{home}" style="color:#5a606b">{_html.escape(site)}</a></p>'
        "</td></tr></table></body></html>"
    )
    return Mail(subject=subject, text=text, html=html, reply_to=address(reply_to))


def send(send_fn, smtp_url: str, mail_from: str, site: str, to: list[str], mail: Mail) -> None:
    """Manda `mail` con `send_fn` (por defecto `core.external.send_mail`; las pruebas lo sustituyen)."""
    send_fn(smtp_url, sender(mail_from, site), to, mail.subject, mail.text, html=mail.html, reply_to=mail.reply_to)
