"""Contraseñas difíciles, PDF cifrados con certificado, firmas que se rompen y ppp de las imágenes (D-370)."""
from __future__ import annotations

import io
import json
import unicodedata
from pathlib import Path

import pikepdf
import pytest
from PIL import Image
from pikepdf import Encryption, Permissions

from core.errors import ErrorCode, ToolError, message
from test_firmas import _blank, arch, sign  # noqa: F401  (fixture)
from test_tools import make_ctx, run  # noqa: F401  (fixture)
from tools.entradas import check_inputs, named_damage


def write(dst: Path, data: bytes | None = None, **save) -> Path:
    with pikepdf.open(io.BytesIO(data or _blank())) as pdf:
        pdf.save(dst, **save)
    return dst


def signed(dst: Path, arch) -> Path:  # noqa: F811
    dst.write_bytes(sign(arch, _blank(2), timestamp=False))
    return dst


def certified(dst: Path, arch) -> Path:  # noqa: F811
    from pyhanko.pdf_utils.crypt import pubkey
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.pdf_utils.writer import copy_into_new_writer

    w = copy_into_new_writer(PdfFileReader(io.BytesIO(_blank())))
    w.encrypt_pubkey([arch.get_cert("signer1")], policy=pubkey.RecipientEncryptionPolicy(ignore_key_usage=True))
    with open(dst, "wb") as f:
        w.write(f)
    return dst


def notes(ctx, outputs) -> list[str]:
    from tools.pdf.common import with_signature_notes

    return [o.get("note") or "" for o in with_signature_notes(ctx, outputs)]


# --- Contraseñas ---


@pytest.mark.parametrize("password", ["clave€2026", "пароль", "🔑llave", "ñ" * 63, unicodedata.normalize("NFD", "contraseña")])
def test_what_we_protect_we_can_open_again(make_ctx, tmp_path, password):
    src = write(tmp_path / "a.pdf")
    out = run("proteger-pdf", make_ctx("proteger-pdf", [src], secrets={"contrasena_apertura": password}))[0]["path"]
    pikepdf.open(out, password=unicodedata.normalize("NFC", password)).close()  # la que escribe cualquier teclado
    for typed in {password, unicodedata.normalize("NFC", password)}:
        free = run("desbloquear-pdf", make_ctx("desbloquear-pdf", [Path(out)], secrets={"contrasena": typed}))
        assert not pikepdf.open(free[0]["path"]).is_encrypted
        assert run("pdf-a-jpg", make_ctx("pdf-a-jpg", [Path(out)], {"dpi": 72}, secrets={"contrasena": typed}))


def test_a_password_stored_without_normalizing_still_opens(make_ctx, tmp_path):
    """Hechos por otros programas, o por nosotros antes: «ñ» guardada como n y ~."""
    stored = unicodedata.normalize("NFD", "contraseña")
    locked = write(tmp_path / "a.pdf", encryption=Encryption(user=stored, owner="otra", R=6))
    for tool in ("desbloquear-pdf", "pdf-a-jpg"):
        assert run(tool, make_ctx(tool, [locked], secrets={"contrasena": stored}))


@pytest.mark.parametrize("wrong", ["mala", "mala€", "плохо"])
@pytest.mark.parametrize("revision", [4, 6])
def test_a_wrong_password_is_never_an_internal_error(make_ctx, tmp_path, wrong, revision):
    locked = write(tmp_path / "a.pdf", encryption=Encryption(user="buena", owner="otra", R=revision))
    for tool in ("desbloquear-pdf", "pdf-a-jpg", "comprimir-pdf"):
        with pytest.raises(ToolError) as err:
            run(tool, make_ctx(tool, [locked], secrets={"contrasena": wrong}))
        assert err.value.code == ErrorCode.WRONG_PASSWORD


@pytest.mark.parametrize("options, passwords, detail", [
    ({"permitir_imprimir": False}, ("igual", "igual"), "protect_same_password"),
    ({"cifrado": "aes128"}, ("пароль", None), "protect_aes128_password"),
    ({"cifrado": "aes128"}, ("abrir", "clave€"), "protect_aes128_password"),
    ({}, ("ñ" * 127, None), "protect_long_password"),
])
def test_protections_that_would_not_work_are_explained(make_ctx, tmp_path, options, passwords, detail):
    secrets = dict(zip(("contrasena_apertura", "contrasena_propietario"), passwords))
    with pytest.raises(ToolError) as err:
        run("proteger-pdf", make_ctx("proteger-pdf", [write(tmp_path / "a.pdf")], options, secrets=secrets))
    assert (err.value.code, err.value.detail) == (ErrorCode.INVALID_OPTIONS, detail)
    for locale in ("es", "en"):
        assert message(err.value.code, locale, detail) != message(err.value.code, locale)


def test_the_same_password_is_fine_without_restrictions(make_ctx, tmp_path):
    both = {"contrasena_apertura": "igual", "contrasena_propietario": "igual"}
    assert run("proteger-pdf", make_ctx("proteger-pdf", [write(tmp_path / "a.pdf")], secrets=both))


def test_a_batch_says_which_file_the_password_does_not_open(make_ctx, tmp_path):
    ok = write(tmp_path / "uno.pdf", encryption=Encryption(user="buena", owner="x", R=6))
    other = write(tmp_path / "dos.pdf", encryption=Encryption(user="distinta", owner="y", R=6))
    for tool in ("desbloquear-pdf", "pdf-a-jpg"):
        ctx = make_ctx(tool, [ok, other], secrets={"contrasena": "buena"})
        with pytest.raises(ToolError) as err:
            run(tool, ctx)
        detail = named_damage(err.value.code, err.value.detail, ctx.inputs, err.value.path)
        assert detail == "pdf_wrong_password:dos.pdf"
        assert "«dos.pdf»" in message(err.value.code, "es", detail)
        assert named_damage(err.value.code, None, ctx.inputs[:1], err.value.path) is None  # con uno solo no hace falta


def test_restrictions_are_removed_only_with_a_password(make_ctx, tmp_path):
    no_print = Permissions(print_lowres=False, print_highres=False)
    locked = write(tmp_path / "a.pdf", encryption=Encryption(user="", owner="propia", allow=no_print, R=6))
    with pytest.raises(ToolError) as err:
        run("desbloquear-pdf", make_ctx("desbloquear-pdf", [locked]))
    assert (err.value.code, err.value.detail) == (ErrorCode.PASSWORD_REQUIRED, "unlock_owner")
    assert "contraseña de propietario" in message(err.value.code, "es", err.value.detail)
    both = write(tmp_path / "b.pdf", encryption=Encryption(user="abre", owner="propia", allow=no_print, R=6))
    for path, known in ((locked, "propia"), (both, "abre"), (both, "propia")):
        out = run("desbloquear-pdf", make_ctx("desbloquear-pdf", [path], secrets={"contrasena": known}))
        assert not pikepdf.open(out[0]["path"]).is_encrypted
    # Cifrado sin contraseña ni restricciones: no hay nada que pedir.
    free = write(tmp_path / "c.pdf", encryption=Encryption(user="", owner="propia", allow=Permissions(modify_assembly=True), R=6))
    assert not pikepdf.open(run("desbloquear-pdf", make_ctx("desbloquear-pdf", [free]))[0]["path"]).is_encrypted


# --- Cifrado con certificado ---


def test_encrypted_for_a_certificate_is_not_damaged(make_ctx, tmp_path, arch):  # noqa: F811
    locked = certified(tmp_path / "Acta.pdf", arch)
    for tool in ("desbloquear-pdf", "pdf-a-jpg", "comprimir-pdf"):
        with pytest.raises(ToolError) as err:
            check_inputs(make_ctx(tool, [locked], secrets={"contrasena": "x"}))
        assert (err.value.code, err.value.detail) == (ErrorCode.UNSUPPORTED_FORMAT, "pdf_certificate:Acta.pdf")
    # Con contraseña normal sigue su camino, y cada herramienta la pide a su manera.
    check_inputs(make_ctx("pdf-a-jpg", [write(tmp_path / "b.pdf", encryption=Encryption(user="u", owner="d", R=6))]))


# --- Firmas ---


def test_changing_a_signed_pdf_says_the_signature_is_lost(make_ctx, tmp_path, arch):  # noqa: F811
    src = signed(tmp_path / "Contrato.pdf", arch)
    for tool, secrets in (("proteger-pdf", {"contrasena_apertura": "x"}), ("metadatos-pdf", {}), ("optimizar-pdf-web", {})):
        options = {"titulo": "Otro"} if tool == "metadatos-pdf" else {}
        ctx = make_ctx(tool, [src], options, secrets=secrets)
        [note] = notes(ctx, run(tool, ctx))
        assert "«Contrato.pdf» lleva una firma digital" in note, tool


def test_no_signature_note_when_nothing_is_broken(make_ctx, tmp_path, arch):  # noqa: F811
    src, plain = signed(tmp_path / "firmado.pdf", arch), write(tmp_path / "normal.pdf")
    ctx = make_ctx("optimizar-pdf-web", [plain])
    assert notes(ctx, run("optimizar-pdf-web", ctx)) == [""]
    # Otra firma se añade al final sin tocar la primera.
    ctx, twice = make_ctx("comprimir-pdf", [src]), tmp_path / "dos-firmas.pdf"
    twice.write_bytes(sign(arch, src.read_bytes(), timestamp=False, field="Firma2"))
    assert notes(ctx, [{"path": str(twice)}]) == [""]
    # Un informe o un resumen en PDF no lleva la firma del original.
    assert notes(ctx, [{"path": str(plain)}]) == [""]


def test_unlocking_a_pdf_that_was_not_locked_keeps_it_as_is(make_ctx, tmp_path, arch):  # noqa: F811
    src = signed(tmp_path / "firmado.pdf", arch)
    ctx = make_ctx("desbloquear-pdf", [src])
    out = run("desbloquear-pdf", ctx)
    assert Path(out[0]["path"]).read_bytes() == src.read_bytes()
    assert notes(ctx, out) == ["No tenía contraseña ni restricciones: es una copia igual."]


def test_in_a_batch_only_the_signed_file_gets_the_note(make_ctx, tmp_path, arch):  # noqa: F811
    ctx = make_ctx("proteger-pdf", [write(tmp_path / "normal.pdf"), signed(tmp_path / "firmado.pdf", arch)],
                   secrets={"contrasena_apertura": "x"})
    first, second, bundle = notes(ctx, run("proteger-pdf", ctx))
    assert not first and "«firmado.pdf»" in second and bundle == "zip"


# --- PDF a imágenes ---


@pytest.mark.parametrize("fmt", ["jpg", "png"])
@pytest.mark.parametrize("sheet", ["una_por_pagina", "una_sola"])
def test_images_carry_their_real_resolution(make_ctx, tmp_path, fmt, sheet):
    ctx = make_ctx(f"pdf-a-{fmt}", [write(tmp_path / "a.pdf")], {"dpi": 300, "salida": sheet})
    img = Image.open(run(f"pdf-a-{fmt}", ctx)[0]["path"])
    assert img.info["dpi"] == pytest.approx((300, 300), abs=0.5)
    assert img.width / img.info["dpi"][0] * 72 == pytest.approx(612, abs=1)


@pytest.mark.parametrize("fmt, side", [("jpg", 65_500), ("webp", 16_383)])
def test_very_long_pages_fit_in_the_format(make_ctx, tmp_path, fmt, side):
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(20, 14_400))
    pdf.save(tmp_path / "tique.pdf")
    out = run(f"pdf-a-{fmt}", make_ctx(f"pdf-a-{fmt}", [tmp_path / "tique.pdf"], {"dpi": 600}))
    img = Image.open(out[0]["path"])
    assert side - 5 <= img.height <= side


def test_black_and_white_sheet_stays_black_and_white(make_ctx, tmp_path):
    ctx = make_ctx("pdf-a-png", [write(tmp_path / "a.pdf", _blank(2))], {"color": "bn", "salida": "una_sola", "dpi": 72})
    assert Image.open(run("pdf-a-png", ctx)[0]["path"]).mode == "1"


# --- El trabajo entero, con la API y el worker ---


def test_the_job_shows_the_note_and_the_name(api, user_token, tus_upload, tmp_path, arch):  # noqa: F811
    token = user_token()
    head = {"Authorization": f"Bearer {token}"}

    def job(tool: str, paths: list[Path], options: dict) -> dict:
        ids = [tus_upload(token, tool, p)[0] for p in paths]
        return api.post("/v1/jobs", json={"tool": tool, "upload_ids": ids, "options": options}, headers=head).json()

    done = job("proteger-pdf", [signed(tmp_path / "Contrato.pdf", arch)], {"contrasena_apertura": "abre"})
    assert done["status"] == "succeeded", done
    assert "«Contrato.pdf» lleva una firma digital" in json.dumps(done, ensure_ascii=False)
    failed = job("desbloquear-pdf", [certified(tmp_path / "Acta.pdf", arch)], {"contrasena": "x"})
    assert failed["error"]["code"] == "UNSUPPORTED_FORMAT" and "certificado" in failed["error"]["message"]
    pair = [write(tmp_path / f"{n}.pdf", encryption=Encryption(user=n, owner="o", allow=Permissions(), R=6)) for n in ("uno", "dos")]
    failed = job("desbloquear-pdf", pair, {"contrasena": "uno"})
    assert failed["error"]["code"] == "WRONG_PASSWORD" and "«dos.pdf»" in failed["error"]["message"]
