"""Codificaciones no occidentales (cirílico, griego, japonés, chino y coreano) de un texto que no es UTF-8 (D-279).

Las occidentales (Windows-1252, MS-DOS, Mac Roman…) las decide quien llama: aquí solo se responde cuando el texto no puede
ser occidental. La señal: en un texto occidental las letras con tilde van sueltas entre letras ASCII («Núñez»); en los
demás, los bytes altos van seguidos (la palabra entera).
"""
from __future__ import annotations

import re

SAMPLE = 200_000
# Letras más frecuentes de cada alfabeto: separan unas tablas de otras, que con los mismos bytes dan otras letras.
RU_COMMON = set("оеаинтсрвлкмдпуяыьгзбчй")
RU_LETTERS = set("абвгдежзийклмнопрстуфхцчшщъыьэюяёіїєґў")
EL_COMMON = set("αοιετσνηυρπκμλςάίόέήύώ")
EL_LETTERS = set("αβγδεζηθικλμνξοπρστυφχψωςάέήίόύώϊϋΐΰ")
ZH_COMMON = set("的一是不了在人有我他这中大来上国个到说们为子和你地出道也时年得就那要下以生会自着去之过家学对可她里后小么心多"
                "天而能好都然没日于起还发成事只作当想看文无开手十用主行方又如前所本见经头面公同三已老从动两长名姓地址电话"
                "這個來國說們為時會著過學對裡後麼無開見經頭動兩長電話號")
JA_COMMON = set("日本人名前東京都市区町村電話番号住所年月株式会社山田中川口木村田佐藤鈴木高橋渡辺伊加小林")
SINGLE = ("cp1251", "koi8_r", "cp866", "iso8859_5", "mac_cyrillic", "cp1253", "iso8859_7")
MULTI = ("cp932", "euc_jp", "gb18030", "big5", "cp949")
_WORD = re.compile(r"[^\W\d_]+")


def _runs(sample: bytes) -> float:
    """Parte de los bytes altos que tienen otro byte alto al lado."""
    high = near = 0
    previous = False
    n = len(sample)
    for i, b in enumerate(sample):
        is_high = b >= 0x80
        if is_high:
            high += 1
            if previous or (i + 1 < n and sample[i + 1] >= 0x80):
                near += 1
        previous = is_high
    return near / high if high else 0.0


def _alphabet(text: str, letters: set[str], common: set[str]) -> float:
    """0 a 1: palabras enteras del alfabeto, con mayúsculas solo al principio (o todas) y letras frecuentes."""
    total = good = frequent = count = 0
    for m in _WORD.finditer(text):
        word = m.group()
        if word.isascii():
            continue
        total += len(word)
        low = word.lower()
        if all(c in letters for c in low) and (word == low or word == word.upper() or word == word[0].upper() + low[1:]):
            good += len(word)
        for c in low:
            count += 1
            frequent += c in common
    other = sum(1 for c in text if c > "\x7f" and not c.isalpha() and c not in "«»“”„–—…№€°  ’")
    if not total:
        return 0.0
    return max(0.0, (good / total) * (frequent / count) - 2 * other / (total + other))


def _common_hangul(c: str) -> bool:
    try:
        return len(c.encode("euc_kr")) == 2  # las demás, Python las escribe con una secuencia de ocho bytes
    except UnicodeEncodeError:
        return False


def _cjk(text: str, codec: str) -> float:
    kana = han = common = hangul = odd = other = 0
    for c in text:
        o = ord(c)
        if o < 0x80:
            continue
        if 0x3040 <= o <= 0x30FF:
            kana += 1
        elif 0x4E00 <= o <= 0x9FFF:
            han += 1
            common += c in ZH_COMMON or c in JA_COMMON
        elif 0xAC00 <= o <= 0xD7A3:
            # Las sílabas raras de CP949 (fuera de KS X 1001) casi siempre son otra codificación mal leída.
            if _common_hangul(c):
                hangul += 1
            else:
                odd += 1
        elif 0x3000 <= o <= 0x303F or 0xFF01 <= o <= 0xFF5E:
            other += 1
        else:  # katakana de media anchura, letras de otros alfabetos, zona privada: la tabla no es esta
            odd += 1
    total = kana + han + hangul + other + odd
    if not total:
        return 0.0
    if codec in ("cp932", "euc_jp"):
        if not kana and not common:
            return 0.0
        value = (kana + 0.6 * common + 0.3 * (han - common) + 0.3 * other) / total
    elif codec == "cp949":
        value = (hangul + 0.2 * other) / total
    else:
        value = (common + 0.15 * (han - common) + 0.3 * other) / total
    return value - 2 * odd / total


def detect(raw: bytes) -> str | None:
    """El códec no occidental de `raw` (que no es UTF-8) o None si parece occidental o no está claro."""
    sample = raw[:SAMPLE]
    if sum(b >= 0x80 for b in sample) < 4 or _runs(sample) < 0.6:
        return None
    scored: list[tuple[float, int, str]] = []
    for i, codec in enumerate(SINGLE + MULTI):
        try:
            # Al recortar la muestra puede quedar un carácter de varios bytes a medias.
            text = sample.decode(codec) if len(raw) <= SAMPLE else sample[:-1].decode(codec, errors="ignore")
        except UnicodeDecodeError:
            continue
        if codec in MULTI:
            score = _cjk(text, codec)
        elif codec in ("cp1253", "iso8859_7"):
            score = _alphabet(text, EL_LETTERS, EL_COMMON)
        else:
            score = _alphabet(text, RU_LETTERS, RU_COMMON)
        scored.append((score, -i, codec))
    best = max(scored, default=(0.0, 0, ""))
    return best[2] if best[0] >= 0.3 else None
