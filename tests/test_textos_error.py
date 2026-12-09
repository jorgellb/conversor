"""Textos de error (5.3, D-336): cada código y cada detalle que puede emitir el servidor llega a la persona con su texto.

Se comprueba a partir del código fuente: un `ToolError` o `AppError` con un detalle con forma de clave («clave» o
«clave:valores») necesita su texto en `DETAILS` (o estar en `LOG_DETAILS`, los que solo sirven para el registro); si no,
la persona ve el genérico del código. Los textos de la web (`errors.*` de apps/web/messages) cubren todos los códigos.
"""
from __future__ import annotations

import ast
import json
import re
import string
import uuid
from pathlib import Path

import pytest

from core.errors import DETAILS, LOG_DETAILS, MESSAGES, ErrorCode, message

ROOT = Path(__file__).resolve().parents[1]
SOURCES = [ROOT / "packages/core/core", ROOT / "packages/tools/tools", ROOT / "apps/api/app"]
KEY_RE = re.compile(r"^([a-z][a-z0-9_]*)(:|$)")
PLACEHOLDERS = {"need", "max", "pages"}
# Códigos que solo existen en la web: sin red (o sin la API) y una tarea cancelada.
WEB_ONLY = {"NETWORK", "CANCELLED"}


def _files() -> list[Path]:
    return [p for base in SOURCES for p in sorted(base.rglob("*.py")) if "tests" not in p.parts]


def _calls():
    """(archivo, línea, nodo del código, nodo del detalle) de cada ToolError/AppError del código fuente."""
    for path in _files():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name not in ("ToolError", "AppError"):
                continue
            code = node.args[0] if node.args else None
            detail = None
            if name == "ToolError" and len(node.args) > 1:
                detail = node.args[1]
            if name == "AppError" and len(node.args) > 2:
                detail = node.args[2]
            for kw in node.keywords:
                if kw.arg == "detail":
                    detail = kw.value
            yield f"{path.relative_to(ROOT)}:{node.lineno}", code, detail


def _literals(node):
    """Las cadenas fijas que puede valer el detalle (las dos ramas de un `a if b else c`) y si es una f-string."""
    if isinstance(node, ast.IfExp):
        return _literals(node.body) + _literals(node.orelse)
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [(node.value, False)]
    if isinstance(node, ast.JoinedStr) and node.values and isinstance(node.values[0], ast.Constant):
        return [(node.values[0].value, True)]
    return []


def _fields(text: str) -> set[str]:
    return {f for _, f, _, _ in string.Formatter().parse(text) if f is not None}


def test_every_code_has_message_in_both_languages():
    assert set(MESSAGES) == {c.value for c in ErrorCode}
    for code, texts in MESSAGES.items():
        assert texts.get("es") and texts.get("en"), code


def test_details_have_both_languages_and_same_placeholders():
    assert not set(DETAILS) & LOG_DETAILS
    for key, texts in DETAILS.items():
        assert texts.get("es") and texts.get("en"), key
        assert _fields(texts["es"]) == _fields(texts["en"]), key
        assert _fields(texts["es"]) <= PLACEHOLDERS, key
        # Con valores de muestra, el texto sale entero y sin llaves.
        for lang in ("es", "en"):
            out = message("INVALID_OPTIONS", lang, f"{key}:7>5")
            assert out == texts[lang].format(need="7", max="5", pages="7>5") and "{" not in out, key


def test_emitted_codes_exist():
    codes = {c.value for c in ErrorCode}
    for where, code, _ in _calls():
        if isinstance(code, ast.Attribute) and isinstance(code.value, ast.Name) and code.value.id == "ErrorCode":
            assert code.attr in codes, where
        elif isinstance(code, ast.Constant):
            assert code.value in codes, where


def test_emitted_detail_keys_have_text():
    """Un detalle con forma de clave sin texto enseñaría el genérico del código («Alguna opción no es válida»)."""
    missing = []
    for where, _, detail in _calls():
        for value, formatted in _literals(detail):
            m = KEY_RE.match(value)
            if not m or (formatted and not m.group(2)):
                continue  # texto libre para el registro, o una f-string que no empieza por «clave:»
            key = m.group(1)
            if key in DETAILS:
                if not m.group(2):
                    # Sin valores, un texto con {need} o {max} saldría con las llaves.
                    assert not _fields(DETAILS[key]["es"]), f"{where}: «{key}» necesita valores («{key}:…»)"
            elif key not in LOG_DETAILS:
                missing.append(f"{where}: {key}")
    assert not missing, "detalles sin texto en core.errors.DETAILS:\n" + "\n".join(missing)


def test_no_orphan_detail_texts():
    """Cada texto de DETAILS (y cada clave de LOG_DETAILS) lo usa algún sitio del código."""
    constants: set[str] = set()
    heads: set[str] = set()
    for path in _files():
        if path.name == "errors.py" and path.parent.name == "core":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                constants.add(node.value.partition(":")[0])
            elif isinstance(node, ast.JoinedStr) and node.values and isinstance(node.values[0], ast.Constant):
                heads.add(node.values[0].value)
    # f"tts_voice_{lang}" da tts_voice_es y tts_voice_en.
    used = lambda key: key in constants or any(len(h) > 4 and key.startswith(h) for h in heads)  # noqa: E731
    orphans = sorted(k for k in [*DETAILS, *LOG_DETAILS] if not used(k))
    assert not orphans, f"textos que nadie emite: {orphans}"


@pytest.mark.parametrize("locale", ["es", "en"])
def test_web_has_a_text_for_every_code(locale):
    errors = json.loads((ROOT / f"apps/web/messages/{locale}.json").read_text(encoding="utf-8"))["errors"]
    codes = {c.value for c in ErrorCode}
    assert codes - set(errors) == set(), "códigos sin texto en la web"
    extra = set(errors) - codes - WEB_ONLY - {"details"}
    assert not extra, f"textos de la web para códigos que no existen: {extra}"
    assert all(isinstance(v, str) and v for k, v in errors.items() if k != "details")


@pytest.mark.parametrize("locale", ["es", "en"])
def test_browser_details_shared_with_server_say_the_same(locale):
    """Los detalles que lanzan también las herramientas del navegador (rangos, bgcode…) dicen lo mismo en los dos lados."""
    details = json.loads((ROOT / f"apps/web/messages/{locale}.json").read_text(encoding="utf-8"))["errors"]["details"]
    differ = {k: v for k, v in details.items() if k in DETAILS and v != DETAILS[k][locale]}
    assert not differ, differ


def test_range_errors_carry_the_typed_range():
    from core.options import parse_page_ranges

    with pytest.raises(ValueError) as err:
        parse_page_ranges("1-x", 10)
    assert message("INVALID_OPTIONS", "es", str(err.value)) == "«1-x» no es un rango de páginas válido: escríbelo como 1-3, 5, 8-."
    with pytest.raises(ValueError) as err:
        parse_page_ranges("20-30", 10)
    assert message("INVALID_OPTIONS", "en", str(err.value)) == "The range does not include any page of the document, which has 10."


# --- Errores de la API: código estable y texto, sin mensajes de librerías ----------------------------------------------


def test_upload_rejection_says_size_and_limit():
    from app.internal.app import _reject
    from core.errors import mb_detail

    mb = 1024 * 1024
    body = json.loads(_reject(413, ErrorCode.FILE_TOO_LARGE, "es", mb_detail("upload_mb", 30 * mb + 1, 25 * mb))["HTTPResponse"]["Body"])
    assert body["error"] == {"code": "FILE_TOO_LARGE", "message": "El archivo pesa 31 MB y tu plan admite 25 MB por archivo."}
    body = json.loads(_reject(403, ErrorCode.LIMIT_EXCEEDED, "en", "video_plan")["HTTPResponse"]["Body"])
    assert body["error"]["message"] == "Videos need the 24-hour pass."


def test_expired_link_page_explains_what_happened():
    from app.internal.app import link_gone_page

    assert "ha caducado o se ha retirado" in link_gone_page("/s/0f/informe.pdf", "es-ES,es;q=0.9")
    assert "Convert the file again" in link_gone_page("/d/0f/informe.pdf", "en-GB")
    assert "<script" not in link_gone_page("/d/<script>/x", "") and "copiado entero" in link_gone_page("/x", "")


def test_expired_link_page_brings_its_own_security_headers():
    """Caddy copia la respuesta de forward_auth sin las cabeceras de las descargas: la página de files. lleva las suyas."""
    from app.internal.app import link_gone_response

    resp = link_gone_response("/s/0f/informe.pdf", "es")
    assert resp.status_code == 403 and resp.headers["content-type"].startswith("text/html")
    csp = resp.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "frame-ancestors 'none'" in csp and "script-src" not in csp
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["referrer-policy"] == "no-referrer"
    assert "no-store" in resp.headers["cache-control"]


def test_unknown_routes_and_bad_bodies_have_stable_codes(api):
    resp = api.get("/v1/no-existe", headers={"Accept-Language": "en"})
    assert resp.status_code == 404 and resp.json() == {"error": {"code": "NOT_FOUND", "message": "Not found."}}
    resp = api.put("/v1/jobs", json={})
    assert resp.status_code == 405 and resp.json()["error"]["code"] == "NOT_FOUND"
    resp = api.post("/v1/session/anon", json={"turnstile_token": ["no", "es", "texto"]})
    body = resp.json()["error"]
    assert resp.status_code == 422 and body["code"] == "INVALID_OPTIONS"
    # Dónde y qué tipo de fallo, sin el texto en inglés de Pydantic.
    assert body["errors"] and all(set(e) == {"loc", "type"} for e in body["errors"])


def test_invalid_options_do_not_echo_what_was_sent():
    """Las opciones no válidas dicen dónde y qué tipo de fallo, como la validación de la API (D-336), sin devolver lo
    enviado: una contraseña demasiado larga no vuelve en la respuesta (ni en lo que la guarde por el camino)."""
    from core.errors import AppError
    from core.jobs import validate_options
    from core.registry import load_registry

    secret = "contraseña-secreta-" + "x" * 200
    spec = load_registry().require("proteger-pdf")
    with pytest.raises(AppError) as err:
        validate_options(spec, {"contrasena_apertura": secret, "cifrado": "rot13"})
    errors = err.value.extra["errors"]
    assert {tuple(e["loc"]) for e in errors} == {("contrasena_apertura",), ("cifrado",)}
    assert all(set(e) == {"loc", "type"} for e in errors) and "secreta" not in json.dumps(err.value.extra)


def test_expired_share_link_gets_a_page_not_a_blank(internal):
    headers = {"X-Forwarded-Uri": f"/s/{uuid.uuid4()}/informe.pdf?t=x", "Accept-Language": "es"}
    resp = internal.get("/files/authorize", headers=headers)
    assert resp.status_code == 403 and resp.headers["content-type"].startswith("text/html")
    assert "El enlace compartido ha caducado o se ha retirado" in resp.text
