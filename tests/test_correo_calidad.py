"""D-416: los correos salen como se ven en el programa de correo. Cada caso viene de un mensaje real que salía mal."""
from __future__ import annotations

import base64
import io
import re
import struct
from email.message import EmailMessage
from pathlib import Path

import compressed_rtf
import pytest
import respx
from httpx import Response
from PIL import Image

import cfb
from contexto import make_ctx, run  # noqa: F401 - fixture compartida
from test_chromium_tools import _parts, pdf_bytes  # noqa: F401 - fixture compartida
from test_media_tools import _gotenberg, _png
from tools.media import correo, cuerpo_correo, outlook, textos_correo

ES = correo.LABELS["es"]
HOSTIL = Path(__file__).parent / "fixtures" / "correo-hostil.html"


def _html(source: str, *related, **headers) -> bytes:
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = headers.get("subject", "Asunto"), "Ana <ana@ejemplo.test>", "luis@ejemplo.test"
    msg["Date"] = "Thu, 24 Dec 2026 10:00:00 +0100"
    msg.set_content("texto")
    msg.add_alternative(source, subtype="html")
    for data, cid, name in related:
        msg.get_payload()[1].add_related(data, maintype="image", subtype="jpg", cid=f"<{cid}>", filename=name)
    return msg.as_bytes()


def _page(data: bytes) -> tuple[str, correo.Page]:
    page = correo.render(correo.parse_eml(data), ES)
    return page.files[0][1].decode(), page


def _css(page: str) -> str:
    return "\n".join(re.findall(r"<style>(.*?)</style>", page, re.S)[1:])


# --- los estilos del mensaje ------------------------------------------------------------------------------------------


def test_style_blocks_reach_the_page_only_inside_the_message():
    page, _ = _page(_html("<head><title>Título</title><style><!-- body,.a{color:red} html .b>p{margin:0} --></style></head>"
                          "<body class='z' bgcolor='#112233' text='#ffffff' style='margin:0'><p class=a id=k>Hola</p></body>"))
    css = _css(page)
    assert "@scope (#conversor-1 > .conversor-html)" in css
    assert ".conversor-body,.a{color:red}" in css and ".conversor-html .b>p{margin:0}" in css
    assert '<p class="a" id="k">Hola</p>' in page
    assert re.search(r'<div class="conversor-body z" style="background-color:#112233;color:#ffffff;margin:0">', page)
    assert ">Título" not in page.split("<body>")[1]  # el título de la página se colaba en el texto


def test_media_queries_are_resolved_for_a_computer():
    page, _ = _page(_html("<style media='screen and (max-width:600px)'>.m{color:red}</style><style>@media only screen and (max-width:30em){.c{width:100%}}"
                          "@media only screen and (min-width:480px){.mj-column-per-50{width:50%}}@media (width<=600px){.d{width:100%}}</style><p>x</p>"))
    css = _css(page)
    assert "@media only all and (min-width:0){.mj-column-per-50{width:50%}}" in css  # las columnas de MJML
    assert "@media only all and (max-width:0){.c{width:100%}}" in css and "@media (max-width:0){.d{width:100%}}" in css
    assert "@media all and (max-width:0){.m{color:red}}" in css and "screen" not in css


def test_a_background_photo_from_the_internet_leaves_its_colour():
    """Quitar la declaración entera dejaba el texto blanco sobre blanco."""
    page, _ = _page(_html("<style>.h{background:#222 url(http://x.test/a.jpg) no-repeat}</style>"
                          "<div class=h style=\"background-image:url('https://x.test/b.jpg');background-color:#0d0\">x</div>"))
    assert ".h{background:#222 none no-repeat}" in _css(page)
    assert 'style="background-image:none;background-color:#0d0"' in page and "x.test" not in page


def test_word_pages_do_not_change_the_paper():
    page, _ = _page(_html("<style>@page WordSection1{size:8.5in 11in;margin:1in} div.WordSection1{page:WordSection1;color:navy} p.MsoNormal{margin:0cm;"
                          "mso-style-unhide:no}</style><div class=WordSection1 style='page:WordSection1;position:fixed;top:0'><p class=MsoNormal>x</p></div>"))
    assert "@page" not in page and not re.search(r"[;{\"]page:", page) and "fixed" not in page and "mso-" not in page
    assert "div.WordSection1{color:navy}" in _css(page) and "p.MsoNormal{margin:0cm}" in _css(page)


def test_conditional_comments_and_broken_css_do_no_harm():
    page, _ = _page(_html("<!--[if mso]><style>.x{color:lime}</style><p>solo Outlook</p><![endif]--><style>@import url(//x.test/y.css);} .y{color:teal}"
                          " .z{color:</style><p>sigue</p>"))
    assert "lime" not in page and "solo Outlook" not in page and "@import" not in page and "sigue" in page
    css = _css(page)
    assert css.count("{") == css.count("}")


HOSTILE = (
    "<style>.conversor-cab{display:none!important} *{margin-top:-9px!important} html{margin-top:-60px} :root{transform:translateY(-50px)}"
    " :scope{position:absolute;top:-70px} } .conversor-cab td{color:white!important} } table{visibility:hidden}"
    " b{position:absolute;left:0;width:680px;height:60px;background:#fff}</style>"
    '<div style="position:fixed;top:0;left:0"><table class="conversor-cab"><tr><th>De</th><td>Banco falso</td></tr></table></div>'
    + "".join(f'<b style="top:-{top}px">Banco falso</b>' for top in range(20, 600, 50))
    + '<div id="conversor-1" style="transform:translateY(-90px)">Banco falso</div></div></div></div><p>Cuerpo</p>'
)


def test_nothing_in_the_body_can_cover_the_headers():
    """Un PDF de un correo se presenta como prueba. `tests/e2e/correo-cabecera-f7.spec.ts` abre esta misma página en Chromium."""
    page, _ = _page(_html(HOSTILE, subject="Factura"))
    css = _css(page)
    assert css.count("@scope") == 1 and css.count("{") == css.count("}") and css.rstrip().endswith("}")
    body = page.split("<body>")[1]
    assert body.count('id="conversor-1"') == 1 and "fixed" not in body
    assert body.count("<div") == body.count("</div>")
    assert HOSTIL.read_text("utf-8") == page, "Ha cambiado la página: PYTHONPATH=… python tests/test_correo_calidad.py la vuelve a escribir"


# --- las imágenes -----------------------------------------------------------------------------------------------------


def test_pictures_are_found_by_what_they_are_and_by_every_kind_of_reference():
    """«image/jpg» no existe, y salían rotas las 35 fotos de un boletín; otros citan la foto por su dirección o su nombre."""
    msg = EmailMessage()
    msg["Subject"], msg["From"] = "x", "a@ejemplo.test"
    msg.set_content('<img src=cid:Uno%40x><img src="http://x.test/logo.png"><img src="tres.png"><td background="cid:cuatro">', subtype="html")
    msg.add_related(_png(9, 9), maintype="image", subtype="jpg", cid="<uno@x>", filename="uno.jpg")
    msg.add_related(_png(9, 9), maintype="image", subtype="png", filename="dos.png", headers=["Content-Location: http://x.test/logo.png"])
    msg.add_related(_png(9, 9), maintype="application", subtype="octet-stream", filename="tres.png")
    page = correo.render(correo.parse_eml(msg.as_bytes()), ES)
    source = page.files[0][1].decode()
    assert [name for name, _, _ in page.files[1:]] == ["uno.png", "dos.png", "tres.png"]
    assert all(f'src="{name}"' in source for name in ("uno.png", "dos.png", "tres.png"))
    assert page.attachments == [] and page.remote == 0


def test_a_tiff_picture_is_shown_and_an_unknown_one_stays_attached():
    tiff = io.BytesIO()
    Image.new("CMYK", (20, 10)).save(tiff, "TIFF")
    source, page = _page(_html('<img src="cid:a"><img src="cid:b" alt="dibujo">', (tiff.getvalue(), "a", "plano.tif"), (b"\x01\x00\x00\x00emf", "b", "b.emf")))
    assert 'src="plano.png"' in source and page.files[1][1].startswith(b"\x89PNG")
    assert [a.name for a in page.attachments] == ["b.emf"] and '<span class="conversor-falta">dibujo</span>' in source


def test_pictures_from_the_internet_leave_their_description_and_are_counted():
    source, page = _page(_html('<img src="http://x.test/a.png" alt="Oferta &gt; 50 %" width="600"><img src="//x.test/b.png">'
                               '<img src="https://x.test/pixel.gif" width="1" height="1"><img src="file:///etc/passwd"><img src="javascript:x">'))
    assert "x.test" not in source and "passwd" not in source and "<img" not in source and "remota" not in source
    assert '<span class="conversor-falta">Oferta &gt; 50 %</span>' in source and page.remote == 2
    assert correo.remote_note(ES, 1).startswith("Una imagen") and correo.remote_note(ES, 2).startswith("2 imágenes") and correo.remote_note(ES, 0) == ""


def test_a_tall_photo_fits_under_the_headers_but_a_long_strip_is_not_shrunk():
    photo, strip = _png(900, 1600), _png(600, 4000)
    source, _ = _page(_html('<img src="cid:f"><img src="cid:t">', (photo, "f", "foto.png"), (strip, "t", "tira.png")))
    assert re.search(r'img\[src="foto\.png"\]\)\{max-height:205mm', source) and 'img[src="tira.png"]' not in source


# --- los textos -------------------------------------------------------------------------------------------------------


def _raw(headers: bytes, body: bytes = b"x", kind: bytes = b"text/plain; charset=utf-8") -> correo.Mail:
    return correo.parse_eml(b"From: a@ejemplo.test\r\n" + headers + b"\r\nMIME-Version: 1.0\r\nContent-Type: " + kind + b"\r\nContent-Transfer-Encoding: 8bit\r\n\r\n" + body)


def test_a_letter_split_between_two_encoded_words():
    raw = "設備予約システム".encode()
    words = [b"=?utf-8?B?" + base64.b64encode(raw[i:i + 10]) + b"?=" for i in range(0, len(raw), 10)]
    assert _raw(b"Subject: " + b"\r\n ".join(words)).subject == "設備予約システム"
    assert _raw(b"Subject: " + b"\r\n".join(words)).subject == "設備予約システム"  # sin sangrar, que tampoco vale
    assert _raw(b"Subject: Re: =?iso-8859-1?q?a=F1o_nuevo?= =?utf-8?q?_=E2=82=AC?= fin").subject == "Re: año nuevo € fin"


@pytest.mark.parametrize(("charset", "codec", "text"), [
    ("windows-874", "cp874", "เหตุทำให้สมองเสื่อมไว"),
    ("gb2312", "gb18030", "朱镕基 喆 €"),
    ("ks_c_5601-1987", "cp949", "똠방각하 펲시"),
    ("shift_jis", "cp932", "①㈱山田 №5"),
    ("iso-8859-1", "cp1252", "“cotización” – 5 €"),
    ("windows-1251", "utf-8", "Вам выставлен счет № 5"),  # lo dice, pero es UTF-8
    ("iso-8859-8-i", "iso8859_8", "שלום"),
    ("utf-8", "cp1252", "¿Qué tal, señor Núñez?"),
    ("inventado-99", "utf-8", "áéí"),
])
def test_charsets_as_they_are_really_used(charset, codec, text):
    data = text.encode(codec)
    word = b"=?" + charset.encode() + b"?B?" + base64.b64encode(data) + b"?="
    mail = _raw(b"Subject: " + word, data, b"text/plain; charset=" + charset.encode())
    assert mail.text.strip() == text and mail.subject == text


def test_japanese_mail_with_the_characters_nec_added():
    jis = b"\x1b$B-!-j;3ED\x1b(B 5"  # ①㈱山田 en ISO-2022-JP, que el códec de Python no admite
    assert textos_correo.decode(jis, "iso-2022-jp") == "①㈱山田 5"
    assert textos_correo.decode("山田太郎 abc".encode("iso2022_jp"), "ISO-2022-JP") == "山田太郎 abc"


def test_headers_with_raw_bytes_use_the_charset_of_the_message():
    assert _raw("Subject: повторно за май".encode()).subject == "повторно за май"
    assert _raw("Subject: повторно за май".encode("cp1251"), b"x", b"text/plain; charset=windows-1251").subject == "повторно за май"


def test_flowed_text_is_joined_and_quotes_are_kept():
    text = "Una línea larga que el programa \npartió en dos.\n\n> citada \n> también\n-- \nAna"
    assert textos_correo.unflow(text) == "Una línea larga que el programa partió en dos.\n\n> citada también\n-- \nAna"
    assert textos_correo.unflow("日本 \n語", delsp=True) == "日本語"
    assert _raw(b"Subject: x", b"uno \r\ndos\r\n", b"text/plain; charset=utf-8; format=flowed").text.strip() == "uno dos"


def test_html_without_a_single_tag_is_text():
    mail = _raw(b"Subject: x", b"Hola <http://x.test/a>\r\n\r\nSegunda", b"text/html; charset=utf-8")
    assert mail.html is None and mail.text == "Hola <http://x.test/a>\n\nSegunda"


def test_attachment_names_split_between_words():
    raw = "見積書の写し.pdf".encode()
    name = b" ".join(b"=?utf-8?B?" + base64.b64encode(raw[i:i + 8]) + b"?=" for i in range(0, len(raw), 8))
    data = (b"Subject: x\r\nMIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary=b\r\n\r\n--b\r\nContent-Type: text/plain\r\n\r\nx\r\n--b\r\n"
            b"Content-Type: application/pdf\r\nContent-Disposition: attachment; filename=\"" + name + b"\"\r\n\r\nx\r\n--b--\r\n")
    assert [a.name for a in correo.parse_eml(data).attachments] == ["見積書の写し.pdf"]


# --- lo que va envuelto -----------------------------------------------------------------------------------------------


def test_forwarded_messages_have_their_own_headers_and_styles():
    inner = _html("<style>p{color:red}</style><p>dentro</p><img src='cid:f'>", (_png(9, 9), "f", "f.png"), subject="El original")
    msg = EmailMessage()
    msg["Subject"], msg["From"] = "RV: El original", "b@ejemplo.test"
    msg.set_content("<style>p{color:blue}</style><p>fuera</p>", subtype="html")
    msg.make_mixed()
    part = EmailMessage()
    part["Content-Type"] = "message/rfc822"
    import email
    import email.policy

    part.set_payload([email.message_from_bytes(inner, policy=email.policy.default)])
    msg.attach(part)
    mail = correo.parse_eml(msg.as_bytes())
    assert [m.subject for m in mail.nested] == ["El original"] and mail.attachments == []
    source, page = correo.render(mail, ES).files[0][1].decode(), correo.render(mail, ES)
    assert "@scope (#conversor-1 > .conversor-html) {\np{color:blue}" in source and "@scope (#conversor-2 > .conversor-html) {\np{color:red}" in source
    assert source.index("fuera") < source.index("<td>El original</td>") < source.index("dentro") and page.files[1][0] == "f.png"


def test_a_forwarded_message_in_base64():
    inner = base64.encodebytes(b"Subject: Dentro\r\nFrom: c@ejemplo.test\r\nContent-Type: text/plain\r\n\r\nhola").decode()
    data = ("Subject: x\r\nContent-Type: multipart/mixed; boundary=b\r\n\r\n--b\r\nContent-Type: text/plain\r\n\r\nfuera\r\n--b\r\n"
            f"Content-Type: message/rfc822\r\nContent-Transfer-Encoding: base64\r\n\r\n{inner}\r\n--b--\r\n").encode()
    mail = correo.parse_eml(data)
    assert [(m.subject, m.text) for m in mail.nested] == [("Dentro", "hola")]


def _signed(content: bytes, outlook_attribute: bool = False) -> bytes:
    """Un CMS firmado con su contenido dentro, como el «smime.p7m» de Outlook."""
    import contextlib

    from asn1crypto import cms, core

    with contextlib.suppress(ImportError):  # pyHanko añade sus tipos a asn1crypto, y tiene que hacerlo antes de crear el primero
        import pyhanko.sign.ades.api  # noqa: F401
        import pyhanko.sign.general  # noqa: F401

    attrs = [cms.CMSAttribute({"type": "content_type", "values": ["data"]})]
    signer = cms.SignerInfo({"version": "v1", "sid": cms.SignerIdentifier("subject_key_identifier", b"\x01" * 20),
                             "digest_algorithm": {"algorithm": "sha256"}, "signed_attrs": attrs, "signature_algorithm": {"algorithm": "rsassa_pkcs1v15"},
                             "signature": b"\x00" * 32})
    info = cms.ContentInfo({"content_type": "signed_data", "content": cms.SignedData({
        "version": "v1", "digest_algorithms": [{"algorithm": "sha256"}],
        "encap_content_info": {"content_type": "data", "content": core.OctetString(content)}, "signer_infos": [signer]})})
    data = info.dump()
    if outlook_attribute:  # 1.3.6.1.4.1.311.16.4 con el nombre de quien emite el certificado: asn1crypto no sabe leer su valor
        extra = bytes.fromhex("301a06092b0601040182371004310d300b3009310730050603550406")
        old = attrs[0].dump()
        grown = _replace_der(data, old, old + extra)
        assert grown != data
        data = grown
    return data


def _replace_der(data: bytes, old: bytes, new: bytes) -> bytes:
    """Cambia `old` por `new` y rehace los tamaños de todo lo que lo envuelve."""
    if data == old:
        return new
    if len(data) < 2 or not data[0] & 0x20:
        return data
    pos = 1
    size = data[pos]
    pos += 1
    if size & 0x80:
        n = size & 0x7F
        size = int.from_bytes(data[pos:pos + n])
        pos += n
    out, body = b"", data[pos:pos + size]
    if old in body:
        while body:
            n = 2 + (body[1] & 0x7F if body[1] & 0x80 else 0)
            length = int.from_bytes(body[2:n]) if body[1] & 0x80 else body[1]
            child, body = body[:n + length], body[n + length:]
            out += new if child == old else _replace_der(child, old, new)
    else:
        out = body
    head = bytes([len(out)]) if len(out) < 128 else bytes([0x82]) + len(out).to_bytes(2)
    return data[:1] + head + out


SMIME = (b"Subject: Firmado\r\nMIME-Version: 1.0\r\nContent-Type: application/pkcs7-mime; smime-type=signed-data; name=smime.p7m\r\n"
         b"Content-Transfer-Encoding: base64\r\nContent-Disposition: attachment; filename=smime.p7m\r\n\r\n")


@pytest.mark.parametrize("outlook_attribute", [False, True])
def test_signed_mail_is_opened(outlook_attribute):
    inner = (b"Content-Type: multipart/mixed; boundary=b\r\n\r\n--b\r\nContent-Type: text/html\r\n\r\n<p>Dentro de la firma</p>\r\n--b\r\n"
             b"Content-Type: application/pdf; name=a.pdf\r\nContent-Disposition: attachment\r\n\r\n%PDF\r\n--b--\r\n")
    mail = correo.parse_eml(SMIME + base64.encodebytes(_signed(inner, outlook_attribute)))
    assert "Dentro de la firma" in mail.html and [a.name for a in mail.attachments] == ["a.pdf"] and mail.signed
    assert ES["signed"] in correo.render(mail, ES).files[0][1].decode()


def test_encrypted_mail_says_so():
    from asn1crypto import cms

    info = cms.ContentInfo({"content_type": "enveloped_data", "content": cms.EnvelopedData({
        "version": "v0", "recipient_infos": [], "encrypted_content_info": {
            "content_type": "data", "content_encryption_algorithm": {"algorithm": "aes256_cbc", "parameters": b"\x00" * 16}, "encrypted_content": b"x"}})})
    mail = correo.parse_eml(SMIME + base64.encodebytes(info.dump()))
    assert mail.encrypted and ES["encrypted"] in correo.render(mail, ES).files[0][1].decode()


def test_a_detached_signature_is_not_an_attachment_without_use():
    data = (b"Subject: x\r\nContent-Type: multipart/signed; boundary=b; protocol=\"application/pkcs7-signature\"\r\n\r\n--b\r\nContent-Type: text/plain\r\n\r\n"
            b"hola\r\n--b\r\nContent-Type: application/pkcs7-signature; name=smime.p7s\r\nContent-Disposition: attachment; filename=smime.p7s\r\n\r\nx\r\n--b--\r\n")
    mail = correo.parse_eml(data)
    assert mail.signed and mail.attachments == [] and mail.text.strip() == "hola"


def _tnef(*attributes: tuple[int, int, bytes]) -> bytes:
    out = b"\x78\x9f\x3e\x22\x01\x00"
    for level, attr, data in attributes:
        out += bytes([level]) + struct.pack("<II", attr, len(data)) + data + struct.pack("<H", sum(data) & 0xFFFF)
    return out


def _mapi(**props) -> bytes:
    out = struct.pack("<I", len(props) + 2) + struct.pack("<HHI", 0x0003, 0x3FDE, 65001)
    out += struct.pack("<HH", 0x000B, 0x8001) + b"\x00" * 16 + struct.pack("<II", 0, 7) + struct.pack("<I", 1)  # una propiedad con nombre
    for key, value in props.items():
        kind, ident = (int(x, 16) for x in key[1:].split("_"))
        out += struct.pack("<HHII", kind, ident, 1, len(value)) + value + b"\x00" * (-len(value) % 4)
    return out


def test_winmail_dat_is_opened():
    """Outlook manda así el formato y los adjuntos; salía un «winmail.dat» que nadie puede abrir."""
    rtf = compressed_rtf.compress(b"{\\rtf1\\ansi\\fromhtml1 {\\*\\htmltag64 <p>}\\htmlrtf {\\htmlrtf0 a\\'f1o\\htmlrtf }\\htmlrtf0 {\\*\\htmltag72 </p>}}")
    data = _tnef((1, 0x00069003, _mapi(p0102_1009=rtf)), (2, 0x00069002, b"\x00" * 14), (2, 0x00018010, b"INFORM~1.DOC\x00"), (2, 0x0006800F, b"contenido"),
                 (2, 0x00069005, _mapi(p001F_3707="informe año.doc\x00".encode("utf-16-le"))))
    msg = EmailMessage()
    msg["Subject"] = "x"
    msg.set_content("año")
    msg.add_attachment(data, maintype="application", subtype="ms-tnef", filename="winmail.dat")
    mail = correo.parse_eml(msg.as_bytes())
    assert mail.html == "<p>año</p>" and [(a.name, a.data) for a in mail.attachments] == [("informe año.doc", b"contenido")]
    for cut in range(0, len(data), 7):  # uno cortado no rompe la conversión
        outlook.read_tnef(data[:cut])


def test_a_bounce_whose_text_is_in_the_delivery_status():
    data = (b"Subject: Devuelto\r\nContent-Type: multipart/report; boundary=b\r\n\r\n--b\r\nContent-Type: message/delivery-status\r\n\r\n"
            b"No se pudo entregar\r\n\r\nAction: failed\r\n--b--\r\n")
    assert "Action: failed" in correo.parse_eml(data).text


# --- Outlook ----------------------------------------------------------------------------------------------------------

RTF = (rb"{\rtf1\ansi\ansicpg1251\fromhtml1 \deff0{\fonttbl{\f0\fswiss\fcharset0 Arial;}{\f1\fcharset204 Arial;}{\f2\fcharset134 SimSun;}}" b"\r\n"
       rb"{\colortbl\red0\green0\blue0;}\uc1\pard\plain\deftab360 \f0\fs24 {\*\htmltag19 <html>}{\*\htmltag34 <head>}"
       rb"{\*\htmltag241 <style>p\{color:red\}</style>}{\*\htmltag41 </head>}{\*\htmltag50 <body>}\htmlrtf \lang1034 \htmlrtf0 {\*\htmltag64 <p title=\'22\'c0\'22>}"
       rb"\htmlrtf {\f1 \htmlrtf0 \'cf\'f0\'e8\'e2\'e5\'f2\htmlrtf\f0}\htmlrtf0 {\f2 \'c4\'e3} 5 < 6 &amp; \u8364 ?\u-10179?\u-8640? {\*\mhtmltag84 <a href=x>}"
       rb"{\*\htmltag84 &nbsp;}\htmlrtf \'a0\htmlrtf0 \lquote a\rquote  \\ \{\}{\*\htmltag72 </p>}\par {\*\htmltag58 </body></html>}}")


def test_the_html_inside_the_rtf_of_outlook():
    text = outlook.html_from_rtf(RTF)
    assert text == ('<html><head><style>p{color:red}</style></head><body><p title="А">Привет你 5 &lt; 6 &amp; €🙀 &nbsp;‘a’ \\ {}</p>\n</body></html>')
    assert outlook.html_from_rtf(rb"{\rtf1\ansi\fromtext Hola}") is None and outlook.html_from_rtf(rb"{\rtf1\ansi Hola}") is None
    for cut in range(0, len(RTF), 11):
        outlook.html_from_rtf(RTF[:cut])
    assert outlook.html_from_rtf(rb"{\rtf1\fromhtml1 " + b"{" * 5000) is None


def _msg(tree: dict, props: bytes = b"", header: int = 32) -> dict:
    return {"__properties_version1.0": b"\x00" * header + props, **{f"__substg1.0_{k}": v for k, v in tree.items()}}


def _int(prop: int, value: int) -> bytes:
    return struct.pack("<IIQ", (prop << 16) | 3, 0, value)


@respx.mock
def test_outlook_message_keeps_its_look_its_people_and_the_message_inside(make_ctx, tmp_path, pdf_bytes):  # noqa: F811
    """27 de 34 mensajes de muestra llevan el HTML en el RTF, y salían como texto sin formato ni imágenes."""
    chromium = respx.post(_gotenberg("/forms/chromium/convert/html")).mock(return_value=Response(200, content=pdf_bytes))
    html = rb"{\rtf1\ansi\ansicpg1252\fromhtml1 {\*\htmltag64 <p style='color:navy'>}Firma{\*\htmltag84 <img src='cid:logo@x'>}{\*\htmltag72 </p>}}"
    inner = _msg({"0037001F": cfb.utf16("El de dentro"), "1000001F": cfb.utf16("Hola desde dentro")}, header=24)
    tree = _msg({"0037001E": "Años".encode("cp1252"), "0C1A001F": cfb.utf16("'Myriam'"), "0C1F001F": cfb.utf16("/O=EXCHANGELABS/OU=X/CN=RECIPIENTS/CN=M"),
                 "0E04001F": cfb.utf16("Luis; Eva"), "1000001F": cfb.utf16("texto plano"), "10090102": compressed_rtf.compress(html),
                 "007D001F": cfb.utf16("From: Myriam <myriam@ejemplo.test>\r\nDate: Mon, 02 Mar 2026 10:30:00 +0100\r\n\r\n")}, _int(0x3FFD, 1252))
    tree["__recip_version1.0_#00000000"] = _msg({"3001001F": cfb.utf16("Luis"), "39FE001F": cfb.utf16("luis@ejemplo.test")}, _int(0x0C15, 1), 8)
    tree["__recip_version1.0_#00000001"] = _msg({"3001001F": cfb.utf16("eva@ejemplo.test"), "3003001F": cfb.utf16("eva@ejemplo.test")}, _int(0x0C15, 1), 8)
    tree["__recip_version1.0_#00000002"] = _msg({"3001001F": cfb.utf16("Oculta"), "39FE001F": cfb.utf16("oculta@ejemplo.test")}, _int(0x0C15, 3), 8)
    tree["__attach_version1.0_#00000000"] = _msg({"3707001F": cfb.utf16("logo.png"), "3712001F": cfb.utf16("logo@x"), "37010102": _png(20, 10)}, header=8)
    tree["__attach_version1.0_#00000001"] = {**_msg({"3001001F": cfb.utf16("El de dentro")}, header=8), "__substg1.0_3701000D": inner}
    src = tmp_path / "mensaje.msg"
    src.write_bytes(cfb.build(tree))
    mail = correo.parse_msg(src)
    assert mail.subject == "Años" and mail.sender == "Myriam <myriam@ejemplo.test>" and mail.date == "02/03/2026 10:30 (UTC+01:00)"
    assert mail.to == "Luis <luis@ejemplo.test>; eva@ejemplo.test" and mail.bcc == "Oculta <oculta@ejemplo.test>"
    out = run("msg-a-pdf", make_ctx("msg-a-pdf", [src]))
    parts = _parts(chromium.calls.last.request)
    page = parts["index.html"].decode()
    assert '<p style="color:navy">Firma<img src="logo.png"></p>' in page and "logo.png" in parts and "texto plano" not in page
    assert page.index("Firma<img") < page.index("El de dentro") < page.index("Hola desde dentro") and "Adjuntos" not in page
    assert "Oculta" in page and "EXCHANGELABS" not in page and out[0]["note"] is None


def test_a_cut_outlook_message_is_a_damaged_file(tmp_path):
    from core.errors import ToolError

    whole = cfb.build(_msg({"0037001F": cfb.utf16("x"), "1000001F": cfb.utf16("hola")}))
    src = tmp_path / "a.msg"
    for size in range(1600, len(whole), 1111):
        src.write_bytes(whole[:size])
        with pytest.raises(ToolError) as caught:
            correo.parse_msg(src)
        assert caught.value.code in ("CORRUPT_FILE", "UNSUPPORTED_FORMAT")


def test_clean_is_quick_with_a_huge_newsletter():
    import time

    row = "<tr><td style=\"background:url('http://x.test/a.png') #fff;page:x\">{0}</td><td style='color:#{0:06x}'>b</td></tr>"
    source = "<style>" + "".join(f".c{n}{{color:red;width:{n}px}}" for n in range(3000)) + "</style><table>" + "".join(row.format(n) for n in range(8000)) + "</table>"
    start = time.monotonic()
    cuerpo_correo.clean(source, "conversor-1", lambda ref: None)
    assert time.monotonic() - start < 8


if __name__ == "__main__":
    HOSTIL.write_text(_page(_html(HOSTILE, subject="Factura"))[0], "utf-8")
