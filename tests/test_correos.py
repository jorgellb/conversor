"""Correos del servidor (`core.mails`): cada uno en español y en inglés, con asunto, texto plano y HTML que dicen lo
mismo, lo que escribe el usuario escapado, enlaces absolutos a la web pública y cabeceras de una sola línea.

Sin base de datos: se componen los correos tal como los mandan la API y beat.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from email import message_from_bytes, policy

import pytest

from core import mails, signreq
from core.models import Order, SignatureRequest
from core.settings import Settings

WEB = "https://ejemplo.test"
EVIL = 'x<img src=x onerror=alert(1)>"&'  # nombre de archivo, de persona o mensaje con HTML


@pytest.fixture()
def settings() -> Settings:
    return Settings(APP_NAME="Producto Demo", PUBLIC_WEB_URL=WEB, PUBLIC_FILES_URL="https://files.ejemplo.test",
                    MAIL_FROM="no-responder@ejemplo.test")


def _req(locale: str, **kw) -> SignatureRequest:
    data = {"id": uuid.uuid4(), "locale": locale, "document_name": f"contrato {EVIL}.pdf", "owner_email": "pide@ejemplo.test",
            "message": f"Firma antes del viernes\n{EVIL}", "expires_at": datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)}
    return SignatureRequest(**{**data, **kw})


def _check(mail: mails.Mail, locale: str) -> None:
    """Lo común a todos: idioma, nada sin escapar, enlaces absolutos y versión de texto completa."""
    assert "\n" not in mail.subject and len(mail.subject) <= mails.SUBJECT_MAX
    assert f'<html lang="{locale}">' in mail.html and '<meta name="color-scheme" content="light dark">' in mail.html
    assert "<img" not in mail.html and "onerror=alert(1)>" not in mail.html
    for href in re.findall(r'href="([^"]+)"', mail.html):
        assert href.startswith(("https://ejemplo.test/", "https://files.ejemplo.test/")), href
    assert "localhost" not in mail.text and "localhost" not in mail.html
    # El texto plano termina con quién lo manda y su web; cada enlace del HTML está también en el texto.
    assert mail.text.endswith(f"-- \nProducto Demo\n{WEB}/{locale}\n")
    for href in set(re.findall(r'href="([^"]+)"', mail.html)):
        assert href.replace("&amp;", "&") in mail.text


def test_when_is_unambiguous_and_says_the_time_zone():
    moment = datetime(2026, 12, 5, 13, 30, tzinfo=timezone.utc)
    assert mails.when(moment, "es") == "el 5 de diciembre de 2026 a las 14:30 (hora peninsular)"
    assert mails.when(moment, "en") == "5 December 2026 at 14:30 (mainland Spain time)"


def test_headers_cannot_be_injected_and_sender_has_a_name():
    assert mails.header("Hola\r\nBcc: otro@ejemplo.test") == "Hola Bcc: otro@ejemplo.test"
    assert mails.address("pide@ejemplo.test\r\nBcc: x@y.z") is None
    assert mails.address(" Pide@Ejemplo.test ") == "Pide@Ejemplo.test"
    assert mails.sender("no-responder@ejemplo.test", "Producto Demo") == "Producto Demo <no-responder@ejemplo.test>"
    assert mails.sender("Otro <a@ejemplo.test>", "Producto Demo") == "Otro <a@ejemplo.test>"


def test_smtp_message_has_text_and_html_alternatives(monkeypatch):
    """`send_mail` arma multipart/alternative con el texto primero y Reply-To de una sola línea."""
    from core import external

    sent = []

    class FakeSMTP:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, **kw):
            pass

        def send_message(self, msg):
            sent.append(msg.as_bytes())

    monkeypatch.setattr(external.smtplib, "SMTP", FakeSMTP)
    mail = mails.compose("es", "Producto Demo", WEB, "Asunto\ncon salto", [mails.P("Hola")], reply_to="ana@ejemplo.test")
    mails.send(external.send_mail, "smtp://mailpit:1025", "no-responder@ejemplo.test", "Producto Demo", ["b@ejemplo.test"], mail)
    msg = message_from_bytes(sent[0], policy=policy.default)
    assert msg["Subject"] == "Asunto con salto" and msg["Reply-To"] == "ana@ejemplo.test"
    assert msg["From"] == "Producto Demo <no-responder@ejemplo.test>"
    assert msg.get_content_type() == "multipart/alternative"
    assert [p.get_content_type() for p in msg.iter_parts()] == ["text/plain", "text/html"]
    assert msg.get_body(("plain",)).get_content().startswith("Hola")


@pytest.mark.parametrize("locale", ["es", "en"])
def test_share_result_mail(settings, locale):
    from app.routers.share import result_mail

    expires = datetime(2026, 12, 10, 9, 15, tzinfo=timezone.utc)
    url = "https://files.ejemplo.test/s/abc/informe.pdf?t=tok"
    own = result_mail(settings, locale, "ana@ejemplo.test", True, f"informe {EVIL}.pdf", url, "abc", expires)
    other = result_mail(settings, locale, "ana@ejemplo.test", False, f"informe {EVIL}.pdf", url, "abc", expires)
    for mail in (own, other):
        _check(mail, locale)
        assert url in mail.text and mails.when(expires, locale) in mail.text
        assert f"{WEB}/{locale}/{'contacto' if locale == 'es' else 'contact'}?abuso=abc" in mail.text
    # A otra persona: quién lo manda, y su respuesta le llega a ella; a uno mismo, sin Reply-To.
    assert own.reply_to is None and other.reply_to == "ana@ejemplo.test"
    assert ("te envía un archivo" if locale == "es" else "sent you a file") in other.subject
    assert ("Tu archivo de Producto Demo" if locale == "es" else "Your file from Producto Demo") in own.subject
    assert ("Descargar «informe" if locale == "es" else "Download “informe") in own.text


KINDS = {
    "invite": {"footer": True, "name": f"Eva {EVIL}", "url": f"{WEB}/es/firmar-documento#tok", "expires": "el 20",
               "message": f"Hola\n{EVIL}"},
    "remind": {"footer": True, "name": "Eva", "url": f"{WEB}/es/firmar-documento#tok", "expires": "el 20", "message": ""},
    "code": {"code": "012345", "minutes": signreq.CODE_MINUTES},
    "signed_owner": {"name": "Luis", "email": "luis@ejemplo.test", "done": 1, "total": 2},
    "completed_owner": {"doc_url": "https://files.ejemplo.test/r/1/a.pdf?t=x", "cert_url": "https://files.ejemplo.test/r/1/c.pdf?t=y",
                        "until": "el 8 de enero"},
    "completed_signer": {"name": "Eva", "doc_url": "https://files.ejemplo.test/r/1/a.pdf?t=x",
                         "cert_url": "https://files.ejemplo.test/r/1/c.pdf?t=y", "until": "el 8 de enero"},
    "declined_owner": {"name": "Luis", "email": "luis@ejemplo.test", "reason": f"No estoy de acuerdo {EVIL}"},
    "cancelled_signer": {"name": "Eva"},
    "expired_owner": {"done": 1, "total": 3},
    "failed_owner": {"reason": "CORRUPT_FILE"},
    "closed_signer": {"name": "Eva", "why": "ha caducado"},
}


@pytest.mark.parametrize("locale", ["es", "en"])
@pytest.mark.parametrize("kind", sorted(KINDS))
def test_signature_request_mails(settings, locale, kind):
    req = _req(locale)
    values = dict(KINDS[kind])
    footer = values.pop("footer", False)
    mail = signreq.compose(settings, req, kind, footer, **values)
    _check(mail, locale)
    assert "contrato x" in mail.subject  # el documento, siempre en el asunto
    # Lo que llega a un firmante por algo de quien pide la firma: si responde, le contesta a él, y se lo dice.
    if kind in signreq.TO_SIGNER:
        assert mail.reply_to == "pide@ejemplo.test" and "pide@ejemplo.test" in mail.text.split("-- \n")[0]
    else:
        assert mail.reply_to is None
    for key in ("url", "doc_url", "cert_url"):
        if key in values:
            assert values[key] in mail.text
    if footer:
        assert f"?abuso={req.id}" in mail.text
    # Nada de inglés en los correos en español ni al revés.
    other = signreq.MAILS["en" if locale == "es" else "es"][kind][1]
    for block in other:
        if block[0] == "p" and "{" not in block[1]:
            assert block[1] not in mail.text


def test_signature_code_mail_shows_the_code_and_its_real_expiry(settings):
    mail = signreq.compose(settings, _req("es"), "code", code="012345", minutes=signreq.CODE_MINUTES)
    assert re.search(r"\b(\d{6})\b", mail.text).group(1) == "012345"  # lo que lee la e2e en Mailpit
    assert f"Caduca en {signreq.CODE_MINUTES} minutos" in mail.text
    assert ">012345</p>" in mail.html and "letter-spacing" in mail.html


def test_signature_message_and_reason_are_quoted_and_escaped(settings):
    invite = signreq.compose(settings, _req("es"), "invite", True, **{k: v for k, v in KINDS["invite"].items() if k != "footer"})
    assert "Su mensaje:\n«Hola\nx<img" in invite.text
    assert "Hola<br>x&lt;img src=x onerror=alert(1)&gt;&quot;&amp;" in invite.html
    # Sin mensaje no queda la etiqueta vacía; sin motivo, se dice.
    remind = signreq.compose(settings, _req("es", message=""), "remind", True, **{k: v for k, v in KINDS["remind"].items() if k != "footer"})
    assert "Su mensaje" not in remind.text
    declined = signreq.compose(settings, _req("en"), "declined_owner", name="Luis", email="luis@ejemplo.test", reason="")
    assert "No reason was given." in declined.text and "Reason:" not in declined.text


def test_signature_failure_says_why_in_words(settings):
    es = signreq.compose(settings, _req("es"), "failed_owner", reason="PASSWORD_REQUIRED")
    en = signreq.compose(settings, _req("en"), "failed_owner", reason="WORKER_LOST")
    assert "protegido con contraseña" in es.text and "PASSWORD_REQUIRED" not in es.text
    assert "the sealing service failed" in en.text and "WORKER_LOST" not in en.text


@pytest.mark.parametrize("locale", ["es", "en"])
def test_pass_receipt_and_refund(settings, locale, monkeypatch):
    from app.billing import service
    from core import external

    sent: list[dict] = []
    monkeypatch.setattr(external, "send_mail", lambda smtp, sender, to, subject, body, **kw: sent.append(
        {"to": to, "subject": subject, "body": body, "from": sender, **kw}))
    order = Order(id=uuid.uuid4(), user_id="u", email="ana@ejemplo.test", hours=24, currency="EUR", total_cents=100,
                  base_cents=83, vat_cents=17, vat_rate_bp=2100, locale=locale)
    until = datetime(2026, 12, 5, 13, 30, tzinfo=timezone.utc)
    service.receipt_mail(settings, order, until, "S2026-000001")
    service.refund_mail(settings, order, "R2026-000001")
    receipt, refund = sent
    for mail in sent:
        assert mail["to"] == ["ana@ejemplo.test"] and mail["from"] == "Producto Demo <no-responder@ejemplo.test>"
        assert f'<html lang="{locale}">' in mail["html"] and mail["reply_to"] is None
        assert f"{WEB}/{locale}/{'cuenta' if locale == 'es' else 'account'}#compras" in mail["body"]
    if locale == "es":
        assert receipt["subject"] == "Producto Demo: tu pase de 24 horas está activo"
        assert "hasta el 5 de diciembre de 2026 a las 14:30 (hora peninsular)" in receipt["body"]
        assert "1,00 €, IVA incluido" in receipt["body"] and "Ver la factura S2026-000001" in receipt["body"]
        assert refund["subject"] == "Producto Demo: se ha devuelto el importe de tu pase"
        assert "(1,00 €)" in refund["body"] and "rectificativa R2026-000001" in refund["body"]
    else:
        assert receipt["subject"] == "Producto Demo: your 24-hour pass is active"
        assert "until 5 December 2026 at 14:30 (mainland Spain time)" in receipt["body"]
        assert "€1.00, VAT included" in receipt["body"] and "View invoice S2026-000001" in receipt["body"]
        assert refund["subject"] == "Producto Demo: your pass has been refunded"
        assert "(€1.00)" in refund["body"] and "corrective invoice R2026-000001" in refund["body"]


def test_amounts_in_each_language():
    from app.billing.service import amount_text

    assert amount_text(100, "EUR", "es") == "1,00 €" and amount_text(1250, "EUR", "en") == "€12.50"
    assert amount_text(5, "USD", "es") == "0,05 USD"
