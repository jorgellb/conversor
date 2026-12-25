"""convertir-desde-pdf con un PDF protegido (D-450): la contraseña no estaba marcada como secreta, así que se guardaba en claro
con el trabajo y no llegaba al conversor, que la busca entre los secretos."""
from __future__ import annotations

import pikepdf
import pytest
from contexto import make_ctx, run  # noqa: F401
from core.errors import ErrorCode, ToolError
from core.jobs import validate_options
from core.registry import load_registry

TOOL = "convertir-desde-pdf"


@pytest.fixture
def locked(tmp_path):
    path = tmp_path / "protegido.pdf"
    with pikepdf.new() as pdf:
        pdf.add_blank_page(page_size=(200, 100))
        font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica))
        pdf.pages[0].Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
        pdf.pages[0].Contents = pdf.make_stream(b"BT /F1 18 Tf 10 40 Td (Saldo 1234) Tj ET")
        pdf.save(path, encryption=pikepdf.Encryption(user="clave", owner="otra"))
    return path


def test_la_contrasena_va_aparte_y_no_se_guarda_con_el_trabajo():
    spec = load_registry().require(TOOL)
    options, secrets = validate_options(spec, {"formato": "png", "contrasena": "clave"})
    assert secrets == {"contrasena": "clave"} and "contrasena" not in options and "clave" not in str(options)
    prop = spec.to_public()["options_schema"]["properties"]["contrasena"]
    assert prop["format"] == "password" and prop["writeOnly"] is True


@pytest.mark.parametrize("fmt", ["jpg", "png", "webp", "txt"])
def test_abre_el_pdf_protegido(make_ctx, locked, fmt):  # noqa: F811
    options, secrets = validate_options(load_registry().require(TOOL), {"formato": fmt, "contrasena": "clave"})
    out = run(TOOL, make_ctx(TOOL, [locked], options, secrets))
    assert len(out) == 1
    if fmt == "txt":
        with open(out[0]["path"], encoding="utf-8-sig") as text:
            assert "Saldo 1234" in text.read()


@pytest.mark.parametrize("fmt", ["png", "txt"])
@pytest.mark.parametrize("password,code", [(None, ErrorCode.PASSWORD_REQUIRED), ("mala", ErrorCode.WRONG_PASSWORD)])
def test_sin_ella_o_con_otra_lo_dice(make_ctx, locked, fmt, password, code):  # noqa: F811
    secrets = {"contrasena": password} if password else {}
    with pytest.raises(ToolError) as err:
        run(TOOL, make_ctx(TOOL, [locked], {"formato": fmt}, secrets))
    assert err.value.code == code
