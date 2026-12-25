"""El servidor abre los DOCX, XLSX y PPTX con contraseña antes de convertirlos (D-482)."""
from __future__ import annotations

import base64
import hashlib
import io
import struct
import zipfile
from pathlib import Path

import pytest
from contexto import make_ctx, run  # noqa: F401  (fixture)

import cfb
from core.errors import ErrorCode, ToolError, message

pytest.importorskip("olefile")
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes  # noqa: E402

from tools.office import cifrado, gotenberg  # noqa: E402

KEY = bytes(range(32))
SALT, DATA_SALT = b"s" * 16, b"d" * 16


def _docx(size: int = 0) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Override PartName="/word/document.xml" '
                    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        zf.writestr("word/document.xml", "<w:document/>")
        zf.writestr("word/media/relleno.bin", bytes(i * 7 % 251 for i in range(256)) * (size // 256))
    return out.getvalue()


def _aes(mode, data: bytes, key: bytes) -> bytes:
    work = Cipher(algorithms.AES(key), mode).encryptor()
    return work.update(data + bytes(-len(data) % 16)) + work.finalize()


def _sized(data: bytes, n: int) -> bytes:
    return data[:n].ljust(n, b"\x36")


def _agile(data: bytes, password: str, bits: int = 256, name: str = "SHA512") -> dict:
    """Como lo escribe Office 2010 en adelante; con «SHA1» y 256, como lo escribe Apache POI y LibreOffice no lo entiende."""
    algo, size = name.lower(), bits // 8
    h = hashlib.new(algo, SALT + password.encode("utf-16-le")).digest()
    for i in range(1000):
        h = hashlib.new(algo, struct.pack("<I", i) + h).digest()

    def wrap(block: str, value: bytes) -> str:
        return base64.b64encode(_aes(modes.CBC(SALT), value, _sized(hashlib.new(algo, h + bytes.fromhex(block)).digest(), size))).decode()

    verifier = b"v" * 16
    how = f'saltSize="16" blockSize="16" keyBits="{bits}" cipherAlgorithm="AES" cipherChaining="ChainingModeCBC" hashAlgorithm="{name}"'
    xml = (f'<encryption xmlns="http://schemas.microsoft.com/office/2006/encryption" xmlns:p="http://schemas.microsoft.com/office/2006/keyEncryptor/password">'
           f'<keyData {how} saltValue="{base64.b64encode(DATA_SALT).decode()}"/><keyEncryptors><keyEncryptor><p:encryptedKey spinCount="1000" {how} '
           f'saltValue="{base64.b64encode(SALT).decode()}" encryptedVerifierHashInput="{wrap("fea7d2763b4b9e79", verifier)}" '
           f'encryptedVerifierHashValue="{wrap("d7aa0f6d3061344e", hashlib.new(algo, verifier).digest())}" '
           f'encryptedKeyValue="{wrap("146e0be7abacd0d6", KEY[:size])}"/></keyEncryptor></keyEncryptors></encryption>')
    body = b"".join(_aes(modes.CBC(_sized(hashlib.new(algo, DATA_SALT + struct.pack("<I", n)).digest(), 16)), data[at:at + 4096], KEY[:size])
                    for n, at in enumerate(range(0, len(data), 4096)))
    return {"EncryptionInfo": struct.pack("<HHI", 4, 4, 0x40) + xml.encode(), "EncryptedPackage": struct.pack("<Q", len(data)) + body}


def _standard(data: bytes, password: str, algorithm: int = 0x660E) -> dict:
    """Como lo escribe Office 2007."""
    h = hashlib.sha1(SALT + password.encode("utf-16-le")).digest()
    for i in range(50_000):
        h = hashlib.sha1(struct.pack("<I", i) + h).digest()
    final = hashlib.sha1(h + bytes(4)).digest().ljust(64, b"\0")
    key = hashlib.sha1(bytes(b ^ 0x36 for b in final)).digest()[:16]
    header = struct.pack("<8I", 0x24, 0, algorithm, 0x8004, 128, 0x18, 0, 0) + "Microsoft\0".encode("utf-16-le")
    verifier = b"v" * 16
    info = (struct.pack("<HHII", 3, 2, 0x24, len(header)) + header + struct.pack("<I", 16) + SALT + _aes(modes.ECB(), verifier, key)
            + struct.pack("<I", 20) + _aes(modes.ECB(), hashlib.sha1(verifier).digest(), key))
    return {"EncryptionInfo": info, "EncryptedPackage": struct.pack("<Q", len(data)) + _aes(modes.ECB(), data, key)}


def _save(path: Path, streams: dict) -> Path:
    path.write_bytes(cfb.build(streams))
    return path


@pytest.fixture()
def sent(monkeypatch):
    """Lo que le llega a Gotenberg."""
    calls: list[tuple[bytes, str, dict]] = []

    def fake(_url, path, name, fields, timeout=600):
        import pikepdf

        calls.append((path.read_bytes(), name, fields))
        pdf = pikepdf.new()
        pdf.add_blank_page()
        out = io.BytesIO()
        pdf.save(out)
        return out.getvalue()

    monkeypatch.setattr(gotenberg, "libreoffice", fake)
    return calls


@pytest.mark.parametrize("size", [0, 9000, 3_000_000])
@pytest.mark.parametrize(("bits", "name"), [(256, "SHA512"), (128, "SHA1"), (256, "SHA1"), (192, "SHA384")])
def test_the_document_reaches_the_converter_already_open(make_ctx, tmp_path, sent, bits, name, size):  # noqa: F811
    data = _docx(size)
    path = _save(tmp_path / "nómina.docx", _agile(data, "Clave ñ €1", bits, name))
    run("word-a-pdf", make_ctx("word-a-pdf", [path], {}, {"contrasena": "Clave ñ €1"}))
    [(got, upload, fields)] = sent
    assert zipfile.ZipFile(io.BytesIO(got)).read("word/media/relleno.bin") == zipfile.ZipFile(io.BytesIO(data)).read("word/media/relleno.bin")
    assert upload == "documento.docx" and "password" not in fields


def test_office_2007_and_the_password_nobody_wrote(make_ctx, tmp_path, sent):  # noqa: F811
    run("word-a-pdf", make_ctx("word-a-pdf", [_save(tmp_path / "a.docx", _standard(_docx(9000), "pass"))], {}, {"contrasena": "pass"}))
    # Con la edición protegida, Office cifra con una contraseña suya y lo abre sin pedir nada; escribir otra no estorba.
    for n, secrets in enumerate(({}, {"contrasena": "cualquiera"})):
        run("word-a-pdf", make_ctx("word-a-pdf", [_save(tmp_path / f"b{n}.docx", _agile(_docx(), "VelvetSweatshop"))], {}, secrets))
    assert len(sent) == 3 and all(got.startswith(b"PK") for got, _, _ in sent)


@pytest.mark.parametrize(("streams", "secrets", "code", "detail"), [
    (lambda: _agile(_docx(), "buena"), {}, ErrorCode.PASSWORD_REQUIRED, "office_password"),
    (lambda: _agile(_docx(), "buena"), {"contrasena": "mala"}, ErrorCode.WRONG_PASSWORD, "office_wrong_password:nómina.docx"),
    (lambda: _standard(_docx(), "buena"), {"contrasena": "mala"}, ErrorCode.WRONG_PASSWORD, "office_wrong_password:nómina.docx"),
    (lambda: _standard(_docx(), "x", 0x6801), {"contrasena": "x"}, ErrorCode.UNSUPPORTED_FORMAT, "office_old_cipher:nómina.docx"),
    (lambda: {"EncryptedPackage": b"p" * 9000, "\x06DataSpaces": {"Version": b"v" * 76}}, {"contrasena": "x"}, ErrorCode.UNSUPPORTED_FORMAT, "office_rights:nómina.docx"),
    (lambda: _agile(b"esto no es un documento" * 400, "x"), {"contrasena": "x"}, ErrorCode.CORRUPT_FILE, "file_damaged:nómina.docx"),
    (lambda: {**_agile(_docx(), "x"), "EncryptionInfo": struct.pack("<HHI", 4, 4, 0x40) + b"<encryption"}, {"contrasena": "x"}, ErrorCode.CORRUPT_FILE, "file_damaged:nómina.docx"),
    (lambda: {**_agile(_docx(), "x"), "EncryptedPackage": struct.pack("<Q", 1 << 40) + b"p" * 9000}, {"contrasena": "x"}, ErrorCode.CORRUPT_FILE, "file_damaged:nómina.docx"),
])
def test_what_cannot_be_opened_says_why(make_ctx, tmp_path, sent, streams, secrets, code, detail):  # noqa: F811
    path = _save(tmp_path / "nómina.docx", streams())
    with pytest.raises(ToolError) as err:
        run("word-a-pdf", make_ctx("word-a-pdf", [path], {}, secrets))
    assert (err.value.code, err.value.detail) == (code, detail) and not sent
    assert "{" not in message(code, "es", detail) and ("nómina.docx" in message(code, "en", detail) or detail == "office_password")


def test_a_big_document_is_not_loaded_whole(make_ctx, tmp_path):  # noqa: F811
    path = _save(tmp_path / "grande.docx", _agile(_docx(6_000_000), "x"))
    import olefile

    with olefile.OleFileIO(str(path)) as ole:
        pieces = [len(p) for p in cifrado._stream(ole, "EncryptedPackage")]
        assert max(pieces) <= cifrado.READ and sum(pieces) == ole.get_size("EncryptedPackage") > 6_000_000


def test_a_stream_shorter_than_it_says(make_ctx, tmp_path, sent):  # noqa: F811
    """Un libro hecho con ExtenXLS dice 7848 bytes y tiene 6144: Office lo abre, y no le falta nada."""
    data = _docx(9000)
    path = _save(tmp_path / "a.docx", _agile(data, "x"))
    raw = path.read_bytes()
    at = raw.index("EncryptedPackage".encode("utf-16-le")) + 120
    size = struct.unpack_from("<I", raw, at)[0]
    path.write_bytes(raw[:at] + struct.pack("<I", size + 5000) + raw[at + 4:])
    run("word-a-pdf", make_ctx("word-a-pdf", [path], {}, {"contrasena": "x"}))
    assert sent[0][0] == data


def test_a_loop_of_sectors_ends(tmp_path):
    import olefile

    path = _save(tmp_path / "a.docx", _agile(_docx(9000), "x"))
    with olefile.OleFileIO(str(path)) as ole:
        entry = ole.direntries[ole._find("EncryptedPackage")]
        ole.fat[entry.isectStart + 1] = entry.isectStart
        entry.size = 1 << 40
        with pytest.raises(ValueError):
            list(cifrado._stream(ole, "EncryptedPackage"))
