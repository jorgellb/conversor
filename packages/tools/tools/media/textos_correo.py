"""Los textos de un correo, con el juego de caracteres que de verdad usan (D-416).

El módulo `email` de Python lee cada palabra codificada de una cabecera por separado y se fía del nombre del juego de
caracteres; en los correos reales una letra japonesa va partida entre dos palabras, «gb2312» lleva letras de GBK, «windows-874»
no existe para Python y un texto que dice ser «windows-1251» viene en UTF-8.
"""
from __future__ import annotations

import base64
import binascii
import codecs
import quopri
import re

# Lo que el correo dice → lo que de verdad usa (las mismas equivalencias que los navegadores), o que Python no conoce.
ALIASES = {
    "us-ascii": "cp1252", "ascii": "cp1252", "iso-8859-1": "cp1252", "latin1": "cp1252", "latin-1": "cp1252", "iso-8859-9": "cp1254",
    "iso-8859-11": "cp874", "tis-620": "cp874", "windows-874": "cp874", "gb2312": "gb18030", "gbk": "gb18030", "x-gbk": "gb18030",
    "gb_2312-80": "gb18030", "cp936": "gb18030", "ks_c_5601-1987": "cp949", "ks_c_5601": "cp949", "euc-kr": "cp949", "x-windows-949": "cp949",
    "shift_jis": "cp932", "shift-jis": "cp932", "sjis": "cp932", "x-sjis": "cp932", "windows-31j": "cp932", "big5": "big5hkscs",
    "x-x-big5": "big5hkscs", "iso-8859-8-i": "iso8859_8", "iso-8859-6-i": "iso8859_6", "unicode-1-1-utf-7": "utf-7", "x-mac-cyrillic": "mac_cyrillic",
    "macintosh": "mac_roman", "x-macintosh": "mac_roman", "unicode-1-1-utf-8": "utf-8", "utf8mb4": "utf-8", "cp-850": "cp850",
}
ONE_BYTE = re.compile(r"cp(?:125\d|874|85\d|866|437)|iso8859_|koi8|mac_", re.I)
WORD = rb"=\?([\w.:+-]{1,40})(?:\*[\w-]{1,20})?\?([bBqQ])\?([^?\r\n]{0,4000})\?="
ENCODED = re.compile(WORD)
ENCODED_RUN = re.compile(rb"=\?[^?\s]{1,60}\?[bBqQ]\?[^?\r\n]{0,4000}\?=(?:[ \t\r\n]*=\?[^?\s]{1,60}\?[bBqQ]\?[^?\r\n]{0,4000}\?=)*")
JIS = re.compile(rb"\x1b(\$[@B]|\([BJI]|\$\(D)")


def codec_of(charset: str | None) -> str | None:
    """El códec de Python de un nombre de juego de caracteres, o None si no se sabe cuál es."""
    name = (charset or "").strip().strip("\"'").lower()
    name = ALIASES.get(name, name)
    try:
        return codecs.lookup(name).name if name else None
    except (LookupError, ValueError):
        return None


def _iso2022jp(data: bytes) -> str:
    """ISO-2022-JP con lo que añadió NEC (①, ㈱, №), que Python no conoce: cada par pasa a Shift JIS."""
    out, pos, mode = [], 0, b"(B"
    for m in [*JIS.finditer(data), None]:
        chunk = data[pos:m.start() if m else len(data)]
        if mode in (b"$@", b"$B"):
            pairs = bytearray()
            for hi, lo in zip(chunk[::2], chunk[1::2]):
                row, cell = hi - 0x21, lo - 0x21
                if not (0 <= row < 94 and 0 <= cell < 94):
                    pairs += bytes((hi, lo))
                    continue
                pairs.append(row // 2 + (0x81 if row < 62 else 0xC1))
                pairs.append(cell + (0x9F if row % 2 else 0x40 if cell < 63 else 0x41))
            out.append(pairs.decode("cp932", "replace"))
        elif mode == b"(I":  # katakana de media anchura
            out.append(bytes(b | 0x80 for b in chunk).decode("cp932", "replace"))
        else:
            out.append(chunk.decode("cp1252", "replace"))
        if m:
            pos, mode = m.end(), m[1]
    return "".join(out)


def decode(data: bytes, charset: str | None) -> str:
    """El texto, con el juego declarado si le cuadra."""
    codec = codec_of(charset)
    if codec and codec.startswith("iso2022_jp"):
        return _iso2022jp(data)
    if codec is None or ONE_BYTE.match(codec.replace("-", "_").replace("windows_", "cp")):
        # En un juego de un byte cualquier cosa «vale»: si los bytes son UTF-8 correcto, es UTF-8 mal declarado.
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return data.decode(codec or "cp1252", "replace")
    try:
        return data.decode(codec)
    except (UnicodeDecodeError, LookupError):
        pass
    try:
        return data.decode("utf-8" if codec != "utf-8" else "cp1252")
    except UnicodeDecodeError:
        return data.decode(codec, "replace")


def _join_words(m: re.Match) -> bytes:
    """Una serie de palabras codificadas, como una sola en UTF-8."""
    pieces: list[tuple[str, bytes]] = []
    for word in ENCODED.finditer(m[0]):
        charset, kind, text = word[1].decode("ascii").lower(), word[2].lower(), word[3]
        if kind == b"b":
            text = re.sub(rb"[^A-Za-z0-9+/]", b"", text)
            try:
                raw = base64.b64decode(text + b"=" * (-len(text) % 4))
            except (binascii.Error, ValueError):
                return m[0]
        else:
            raw = quopri.decodestring(text.replace(b"_", b" "), header=False)
        if pieces and pieces[-1][0] == charset:
            pieces[-1] = (charset, pieces[-1][1] + raw)
        else:
            pieces.append((charset, raw))
    text = "".join(decode(raw, charset) for charset, raw in pieces)
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", text)
    return b"=?utf-8?B?" + base64.b64encode(text.encode("utf-8", "replace")) + b"?="


def mend_headers(raw: bytes) -> bytes:
    """Las cabeceras de un mensaje de forma que `email` las lea bien: sin letras partidas y en UTF-8."""
    # Un programa que corta la línea sin sangrarla deja el resto del mensaje fuera de las cabeceras.
    raw = re.sub(rb"(\r?\n)(?==\?[\w.:+-]+\?[bBqQ]\?)", rb"\1 ", raw)
    if not raw.isascii():
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            m = re.search(rb"charset\s*=\s*\"?([\w.:+-]+)", raw, re.I) or re.search(rb"=\?([\w.:+-]+)\?[bBqQ]\?", raw)
            raw = decode(raw, m[1].decode("ascii") if m else None).encode("utf-8")
    return ENCODED_RUN.sub(_join_words, raw)


def mend_message(data: bytes) -> bytes:
    m = re.search(rb"\r?\n\r?\n", data)
    end = m.start() if m else len(data)
    return mend_headers(data[:end]) + data[end:]


def unflow(text: str, delsp: bool = False) -> str:
    """`format=flowed` (RFC 3676): una línea que acaba en espacio sigue en la siguiente, dentro de la misma cita."""
    out: list[tuple[int, str]] = []
    open_line = False
    for line in text.splitlines():
        quoted = line.lstrip(">")
        depth = len(line) - len(quoted)
        quoted = quoted.removeprefix(" ")
        if open_line and out and out[-1][0] == depth and quoted != "-- ":
            out[-1] = (depth, out[-1][1] + quoted)
        else:
            out.append((depth, quoted))
        open_line = quoted.endswith(" ") and quoted != "-- "
        if open_line and delsp:
            out[-1] = (depth, out[-1][1][:-1])
    return "\n".join(">" * depth + (" " if depth else "") + line for depth, line in out)
