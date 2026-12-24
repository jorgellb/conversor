"""Lo que Outlook guarda a su manera (D-416): el HTML dentro del RTF de un MSG y el «winmail.dat» de un correo.

- Outlook para Windows casi nunca guarda el HTML de un mensaje tal cual: lo mete en el cuerpo RTF (`\\fromhtml1`,
  MS-OXRTFEX), con las etiquetas en grupos `\\*\\htmltag` y lo que solo vale para el RTF entre `\\htmlrtf` y `\\htmlrtf0`.
- «winmail.dat» es TNEF (MS-OXTNEF): el cuerpo y los adjuntos de quien escribe con formato enriquecido.
Todo se lee en Python, sin confiar en ningún tamaño que declare el archivo.
"""
from __future__ import annotations

import codecs
import re
import struct
from dataclasses import dataclass, field

MAX_PARTS = 100  # adjuntos de un winmail.dat
MAX_GROUPS = 2000  # grupos RTF anidados

# Página de códigos de Windows → códec de Python, cuando no es «cp<número>».
CODEPAGES = {65001: "utf-8", 20127: "cp1252", 28591: "cp1252", 28605: "iso8859_15", 28598: "iso8859_8", 38598: "iso8859_8", 936: "gb18030",
             54936: "gb18030", 51936: "gb18030", 51932: "euc_jp", 50220: "iso2022_jp", 50221: "iso2022_jp", 50222: "iso2022_jp",
             51949: "cp949", 950: "big5hkscs", 20866: "koi8_r", 21866: "koi8_u", 10000: "mac_roman", 1200: "utf-16-le", 52936: "hz"}
# Juego de caracteres de una fuente RTF (`\fcharset`) → códec.
FONT_CHARSETS = {0: "cp1252", 77: "mac_roman", 128: "cp932", 129: "cp949", 130: "johab", 134: "gb18030", 136: "big5hkscs", 161: "cp1253",
                 162: "cp1254", 163: "cp1258", 177: "cp1255", 178: "cp1256", 186: "cp1257", 204: "cp1251", 222: "cp874", 238: "cp1250",
                 254: "cp437"}
SYMBOLS = {"par": "\n", "line": "\n", "tab": "\t", "lquote": "‘", "rquote": "’", "ldblquote": "“", "rdblquote": "”", "bullet": "•",
           "endash": "–", "emdash": "—", "enspace": "\u2002", "emspace": "\u2003", "zwj": "\u200d", "zwnj": "\u200c"}
# Grupos del RTF que no son texto del mensaje.
SKIPPED = {"fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "pntext", "pntxta", "pntxtb", "header", "footer", "headerl",
           "headerr", "footerl", "footerr", "footnote", "listtable", "listoverridetable", "revtbl"}
BARE_AMP = re.compile(r"&(?!#?\w{1,31};)")
TOKEN = re.compile(rb"\\([A-Za-z]{1,32})(-?\d{1,10})? ?|\\'([0-9A-Fa-f]{2})|\\([^A-Za-z'])|([{}])|[\r\n]+|([^\\{}\r\n]+)", re.S)


def codec_of(codepage: int | None, default: str = "cp1252") -> str:
    """El códec de Python de una página de códigos de Windows (1251, 936, 28592, 65001…)."""
    if not codepage:
        return default
    if codepage in CODEPAGES:
        return CODEPAGES[codepage]
    name = f"iso8859_{codepage - 28590}" if 28592 <= codepage <= 28606 else f"cp{codepage}"
    try:
        return codecs.lookup(name).name
    except LookupError:
        return default


def _font_codecs(rtf: bytes, default: str) -> dict[int, str]:
    """`\\fN` → códec, según la tabla de fuentes: Outlook escribe cada alfabeto con el juego de su fuente."""
    start = rtf.find(b"{\\fonttbl")
    if start < 0:
        return {}
    fonts: dict[int, str] = {}
    current = None
    depth = 0
    for m in TOKEN.finditer(rtf, start, start + 200_000):
        if m[5] == b"{":
            depth += 1
        elif m[5] == b"}":
            depth -= 1
            if depth <= 0:
                break
        elif m[1] == b"f" and m[2]:
            current = int(m[2])
        elif m[1] in (b"fcharset", b"cpg") and m[2] and current is not None:
            n = int(m[2])
            fonts[current] = codec_of(n, default) if m[1] == b"cpg" else FONT_CHARSETS.get(n, default) if n else default
    return fonts


@dataclass
class _Group:
    codec: str
    skip: bool = False  # tabla de fuentes, imágenes…
    tag: bool = False  # `\*\htmltag`: HTML literal
    hidden: bool = False  # `\htmlrtf`: solo para quien lea el RTF
    uc: int = 1


def html_from_rtf(rtf: bytes) -> str | None:
    """El HTML original que Outlook metió en el RTF, o None si el RTF no viene de HTML."""
    if not re.search(rb"\\fromhtml1?(?![0-9])", rtf[:4096]):
        return None
    m = re.search(rb"\\ansicpg(\d{1,5})", rtf[:4096])
    default = codec_of(int(m[1]) if m else None)
    fonts = _font_codecs(rtf, default)
    m = re.search(rb"\\deff(\d{1,5})", rtf[:4096])
    base = fonts.get(int(m[1]), default) if m else default
    out: list[str] = []
    run = bytearray()  # bytes seguidos del mismo juego: un carácter chino o japonés son dos
    g = _Group(base)
    stack: list[_Group] = []
    fresh = star = False  # al abrir un grupo, su primera palabra dice qué es
    fallback = 0  # caracteres de repuesto que siguen a `\uN`

    def flush() -> None:
        if run:
            text = run.decode(default if g.tag else g.codec, "replace")
            # Entre etiquetas va texto; algún programa deja ahí las entidades ya escritas («&amp;»).
            out.append(text if g.tag else BARE_AMP.sub("&amp;", text).replace("<", "&lt;").replace(">", "&gt;"))
            run.clear()

    pos, end = 0, len(rtf)
    while pos < end:
        m = TOKEN.match(rtf, pos)
        if m is None:  # una barra al final del archivo
            break
        pos = m.end()
        shown = not g.skip and (g.tag or not g.hidden)
        if m[5] == b"{":
            flush()
            if len(stack) >= MAX_GROUPS:
                return None
            stack.append(g)
            g = _Group(g.codec, g.skip, g.tag, g.hidden, g.uc)
            fresh, star, fallback = True, False, 0
            continue
        if m[5] == b"}":
            flush()
            if not stack:
                break
            g = stack.pop()
            fresh = star = False
            fallback = 0
            continue
        if m[4] == b"*":
            star = True
            continue
        if m[1]:
            word, n = m[1].decode(), int(m[2]) if m[2] else None
            if word == "bin":
                pos += max(0, n or 0)
                continue
            if fresh and star:
                flush()
                g.tag = word == "htmltag" and not g.skip
                g.skip = not g.tag
            elif fresh and word in SKIPPED:
                g.skip = True
            elif word == "htmlrtf":
                flush()
                g.hidden = n != 0
            elif word in ("f", "plain"):
                flush()
                g.codec = fonts.get(n if word == "f" else -1, base)
            elif word == "uc":
                g.uc = max(0, min(n or 0, 10))
            elif word == "u" and n is not None:
                flush()
                if shown:
                    out.append(chr(n % 0x10000))
                fallback = g.uc
                fresh = star = False
                continue
            elif fallback:
                fallback -= 1
            elif shown and word in SYMBOLS:
                flush()
                out.append(SYMBOLS[word])
            fresh = star = False
            continue
        fresh = star = False
        if m[3]:
            data = bytes([int(m[3], 16)])
        elif m[4]:
            if m[4] in b"~_-":
                flush()
                if shown and m[4] != b"-":
                    out.append("\xa0" if m[4] == b"~" else "\xad")
                continue
            data = m[4] if m[4] in b"\\{}" else b""
            if m[4] in b"\r\n" and shown:
                flush()
                out.append("\n")
        else:
            data = m[6] or b""
        if fallback and data:
            used = min(fallback, len(data))
            data, fallback = data[used:], fallback - used
        if shown:
            run += data
    flush()
    text = "".join(out).encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")  # los emojis van en dos `\u`
    return text if text.strip() else None


# --- winmail.dat ---------------------------------------------------------------------------------------------------

FIXED = {0x0002: 4, 0x0003: 4, 0x0004: 4, 0x000A: 4, 0x000B: 4, 0x0005: 8, 0x0006: 8, 0x0007: 8, 0x0014: 8, 0x0040: 8, 0x0048: 16}


@dataclass
class TnefFile:
    name: str = ""
    data: bytes = b""
    mime: str = ""
    cid: str = ""


@dataclass
class Tnef:
    html: bytes | None = None
    rtf: bytes | None = None
    text: str = ""
    codec: str = "cp1252"
    files: list[TnefFile] = field(default_factory=list)


def is_tnef(data: bytes) -> bool:
    return data[:4] == b"\x78\x9f\x3e\x22"


def _mapi(data: bytes, codec: str) -> dict[int, bytes | str]:
    """Las propiedades MAPI con texto o bytes (MS-OXTNEF 2.1.3.4), hasta donde se puedan leer."""
    out: dict[int, bytes | str] = {}
    count, = struct.unpack_from("<I", data)
    pos = 4
    for _ in range(min(count, 5000)):
        kind, ident = struct.unpack_from("<HH", data, pos)
        pos += 4
        if ident >= 0x8000:  # propiedad con nombre: GUID y número, o GUID y texto
            by_name, = struct.unpack_from("<I", data, pos + 16)
            pos += 20
            size, = struct.unpack_from("<I", data, pos)
            pos += 4 + (((size + 3) & ~3) if by_name else 0)
        base = kind & 0x0FFF
        values = 1
        if kind & 0x1000 or base not in FIXED:
            values, = struct.unpack_from("<I", data, pos)
            pos += 4
        for _ in range(values):
            if base in FIXED:
                pos += FIXED[base]
            else:
                size, = struct.unpack_from("<I", data, pos)
                raw = data[pos + 4:pos + 4 + size]
                pos += 4 + ((size + 3) & ~3)
                if base == 0x001F:
                    out.setdefault(ident, raw.decode("utf-16-le", "replace").rstrip("\x00"))
                elif base == 0x001E:
                    out.setdefault(ident, raw.decode(codec, "replace").rstrip("\x00"))
                else:
                    out.setdefault(ident, raw)
            if pos > len(data):
                return out
    return out


def read_tnef(data: bytes) -> Tnef:
    """El cuerpo y los adjuntos de un winmail.dat; de uno cortado, lo que se pueda leer."""
    out = Tnef()
    current: TnefFile | None = None
    pos = 6
    while pos + 9 <= len(data):
        attr, size = struct.unpack_from("<II", data, pos + 1)
        value = data[pos + 9:pos + 9 + size]
        pos += 9 + size + 2
        try:
            if attr == 0x00069007:  # attOemCodepage
                out.codec = codec_of(struct.unpack_from("<I", value)[0])
            elif attr == 0x0002800C:  # attBody
                out.text = value.decode(out.codec, "replace").rstrip("\x00")
            elif attr == 0x00069003:  # attMAPIProps, las del mensaje
                props = _mapi(value, out.codec)
                body, rtf, text = props.get(0x1013), props.get(0x1009), props.get(0x1000)
                out.html = body.encode() if isinstance(body, str) else body
                out.rtf = rtf if isinstance(rtf, bytes) else None
                out.text = out.text or (text if isinstance(text, str) else "")
            elif attr == 0x00069002:  # attAttachRenddata: empieza otro adjunto
                if len(out.files) >= MAX_PARTS:
                    break
                current = TnefFile()
                out.files.append(current)
            elif current is None:
                continue
            elif attr == 0x00018010:  # attAttachTitle, el nombre corto
                current.name = current.name or value.decode(out.codec, "replace").rstrip("\x00")
            elif attr == 0x0006800F:  # attAttachData
                current.data = value
            elif attr == 0x00069005:  # attAttachment, sus propiedades MAPI
                props = _mapi(value, out.codec)
                name, content = props.get(0x3707) or props.get(0x3001), props.get(0x3701)
                current.name = name if isinstance(name, str) and name else current.name
                if not current.data and isinstance(content, bytes):
                    current.data = content
                current.mime = str(props.get(0x370E) or "")
                current.cid = str(props.get(0x3712) or "").strip("<>")
        except (struct.error, IndexError):  # un atributo roto no impide leer los demás
            continue
    out.files = [f for f in out.files if f.data]
    return out
