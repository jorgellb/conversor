"""Qué pista de sonido se usa cuando un vídeo trae varias, y cuál ha sido (D-436).

Antes era siempre la primera, sin decirlo: de una película en dos idiomas se podía transcribir el que no era, y para sacar el
otro no había manera. Ahora manda el número elegido; si no, el idioma pedido para transcribir; y si no, la que el vídeo marca
como predeterminada, que es la que suena al abrirlo.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

LANGUAGE_NAMES = {
    "es": ("español", "Spanish"), "en": ("inglés", "English"), "ca": ("catalán", "Catalan"), "eu": ("euskera", "Basque"),
    "gl": ("gallego", "Galician"), "fr": ("francés", "French"), "de": ("alemán", "German"), "it": ("italiano", "Italian"),
    "pt": ("portugués", "Portuguese"), "nl": ("neerlandés", "Dutch"), "pl": ("polaco", "Polish"), "ro": ("rumano", "Romanian"),
    "ru": ("ruso", "Russian"), "uk": ("ucraniano", "Ukrainian"), "ar": ("árabe", "Arabic"), "zh": ("chino", "Chinese"),
    "ja": ("japonés", "Japanese"), "ko": ("coreano", "Korean"), "hi": ("hindi", "Hindi"), "tr": ("turco", "Turkish"),
}
# Los vídeos marcan el idioma con tres letras (ISO 639-2), algunos con dos maneras.
THREE = {"spa": "es", "eng": "en", "cat": "ca", "eus": "eu", "baq": "eu", "glg": "gl", "fra": "fr", "fre": "fr", "deu": "de", "ger": "de",
         "ita": "it", "por": "pt", "nld": "nl", "dut": "nl", "pol": "pl", "ron": "ro", "rum": "ro", "rus": "ru", "ukr": "uk", "ara": "ar",
         "zho": "zh", "chi": "zh", "cmn": "zh", "jpn": "ja", "kor": "ko", "hin": "hi", "tur": "tr"}
# Lo que escriben los programas en el nombre de una pista de MP4 cuando nadie le ha puesto uno.
UNNAMED = re.compile(r"handler|core media|iso media|gpac|^(sound|stereo|mono|audio)( track)?$", re.IGNORECASE)
COMMENTARY = re.compile(r"coment|comment|audiodesc|descripti", re.IGNORECASE)
MAX_LISTED = 8
TEXTS = {
    "es": {"used": "El vídeo tiene {n} pistas de sonido{list} y se ha usado la {k}.", "number": "Para otra, pon su número en «Pista de sonido».",
           "language": "Para otra, elige su idioma.", "one": "El vídeo solo tiene una pista de sonido.",
           "few": "El vídeo solo tiene {n} pistas de sonido{list} y se ha usado la {k}.", "blank": "sin nombre"},
    "en": {"used": "The video has {n} audio tracks{list} and number {k} was used.", "number": "For another one, enter its number in “Audio track”.",
           "language": "For another one, choose its language.", "one": "The video has only one audio track.",
           "few": "The video has only {n} audio tracks{list} and number {k} was used.", "blank": "no name"},
}


@dataclass(frozen=True)
class Sound:
    stream: dict
    note: str = ""

    @property
    def map(self) -> str:
        """La pista, como la pide FFmpeg."""
        return f"0:{self.stream['index']}" if "index" in self.stream else "0:a:0"


def _tags(stream: dict) -> dict[str, str]:
    return {k.lower(): " ".join(str(v).split()) for k, v in (stream.get("tags") or {}).items()}


def language_of(stream: dict) -> str:
    """El idioma de la pista en dos letras, o «» si no lo dice."""
    code = re.split(r"[-_]", _tags(stream).get("language", "").lower())[0]
    code = THREE.get(code, code)
    return code if code in LANGUAGE_NAMES else ""


def _title(stream: dict) -> str:
    tags = _tags(stream)
    title = tags.get("title") or tags.get("name") or tags.get("handler_name", "")
    return "" if UNNAMED.search(title) else title[:40]


def _flag(stream: dict, *names: str) -> bool:
    return any((stream.get("disposition") or {}).get(name) for name in names)


def _secondary(stream: dict) -> bool:
    """Comentarios del director o audiodescripción: en el idioma pedido, pero no es lo que se dice en la película."""
    return _flag(stream, "comment", "visual_impaired") or bool(COMMENTARY.search(_title(stream)))


def _label(stream: dict, locale: str) -> str:
    names, title = LANGUAGE_NAMES.get(language_of(stream)), _title(stream)
    language = (names[1] if locale == "en" else names[0]) if names else ""
    if language and title and title.lower() != language.lower():
        title = f"{language}, {title}"
    return title or language


def _listed(streams: list[dict], locale: str) -> str:
    """« (1: español; 2: inglés)», o nada si ninguna dice qué es."""
    labels = [_label(s, locale) for s in streams[:MAX_LISTED]]
    if not any(labels):
        return ""
    blank = TEXTS.get(locale, TEXTS["es"])["blank"]
    return " (" + "; ".join([f"{n}: {label or blank}" for n, label in enumerate(labels, 1)] + (["…"] if len(streams) > MAX_LISTED else [])) + ")"


def _spoken(streams: list[dict], language: str, usual: dict) -> dict:
    """La pista de ese idioma. Antes que unos comentarios en él, una que no diga el suyo: muchas veces solo los llevan escritos
    las pistas añadidas, y la principal no."""
    if not any(language_of(s) == language for s in streams):
        return usual
    fits = [s for s in streams if language_of(s) == language or _tags(s).get("language", "und").lower() in ("", "und")]
    return min(fits, key=lambda s: (_secondary(s), language_of(s) != language, s is not usual))


def pick(streams: list[dict], locale: str = "es", number: int | None = None, language: str = "auto", hint: str = "number") -> Sound:
    """La pista que toca de las de sonido (`streams`, al menos una). `hint`: qué opción tiene la herramienta para cambiarla."""
    t = TEXTS.get(locale, TEXTS["es"])
    if len(streams) == 1:
        return Sound(streams[0], t["one"] if number and number > 1 else "")
    if number and number <= len(streams):
        return Sound(streams[number - 1])
    usual = next((s for s in streams if _flag(s, "default")), streams[0])
    chosen = _spoken(streams, language, usual)
    note = t["few" if number else "used"].format(n=len(streams), list=_listed(streams, locale), k=streams.index(chosen) + 1)
    return Sound(chosen, note if number else f"{note} {t[hint]}")
