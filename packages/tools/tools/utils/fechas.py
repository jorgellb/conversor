"""Fechas y horas como las escribe la gente en una hoja de cálculo: ISO, 03/04/2026, «3 de abril de 2026», «3-abr-26»,
«9:30 h», «5 p. m.»… Las usan csv-a-ics y csv-a-vcf. Lo que no se entiende da None: nunca se inventa una fecha."""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, time, tzinfo

MAX_CHARS = 80  # una fecha no es más larga; lo demás ni se mira
MONTHS = (("enero", "january"), ("febrero", "february"), ("marzo", "march"), ("abril", "april"), ("mayo", "may"), ("junio", "june"),
          ("julio", "july"), ("agosto", "august"), ("septiembre", "setiembre", "september"), ("octubre", "october"),
          ("noviembre", "november"), ("diciembre", "december"))
WEEKDAY = re.compile(r"(?:lun|mar|mie|jue|vie|sab|dom|mon|tue|wed|thu|fri|sat|sun)[a-z]{0,6}\.?,? ")
ISO = re.compile(r"(\d{4})([-/.]?)(\d{1,2})\2(\d{1,2})(?:[t ]+(.+))?")
NUMERIC = re.compile(r"(\d{1,2})([/.-])(\d{1,2})\2(\d{4}|\d{2})(?:,? +(.+))?")
DAY_MONTH = re.compile(r"(\d{1,2})(?:st|nd|rd|th|º)?[ /.-]{0,2}(?:de |of )?([a-z]{3,10})\.?[ /.,-]{0,2}(?:del? )?(\d{4}|\d{2})(?:,? +(.+))?")
MONTH_DAY = re.compile(r"([a-z]{3,10})\.? (\d{1,2})(?:st|nd|rd|th)?,? (\d{4})(?:,? +(.+))?")
CLOCK = re.compile(r"(\d{1,2})(?:[:.h](\d{2}))?(?:[:.]\d{2}(?:[.,]\d+)?)? ?(?:([ap])\.?(?: ?m\.?)?|h(?:oras|rs|r)?\.?)?")
RANGE = re.compile(r"(?:de |desde |from )?(.{1,14}?) ?(?:-|–|—| a | hasta | to )(?: ?las )? ?(.{1,14})")


def plain(text: str) -> str:
    """En minúsculas, sin tildes y con los espacios (también el duro y el fino de «9:30 a. m.») de uno en uno."""
    text = unicodedata.normalize("NFKD", str(text).replace("º", "")).lower()
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split())


def month_number(name: str) -> int | None:
    """«abr», «abril», «Apr»… → 4."""
    return next((n for n, names in enumerate(MONTHS, 1) if len(name) >= 3 and any(m.startswith(name) for m in names)), None)


def parse_time(text: str) -> time | None:
    """«9:30», «09:30:00», «9.30», «9h30», «9:30 h», «17 h», «9», «9:30 PM», «5 p. m.» y «24:00» (la medianoche)."""
    if len(text) > MAX_CHARS:
        return None
    m = CLOCK.fullmatch(plain(text))
    if not m:
        return None
    hour, minute = int(m[1]), int(m[2] or 0)
    if m[3]:
        if not 1 <= hour <= 12:
            return time(hour, minute) if hour < 24 and minute < 60 else None  # «17:00 PM»
        hour = hour % 12 + (12 if m[3] == "p" else 0)
    if hour == 24 and minute == 0:
        hour = 0
    return time(hour, minute) if hour < 24 and minute < 60 else None


def parse_time_range(text: str) -> tuple[time | None, time | None]:
    """«9:30-11:00», «9:30 a 11:00» y «de 9 a 11»; una sola hora da (hora, None)."""
    single = parse_time(text)
    if single is not None or len(text) > MAX_CHARS:
        return single, None
    m = RANGE.fullmatch(plain(text))
    start, end = (parse_time(m[1]), parse_time(m[2])) if m else (None, None)
    return (start, end) if start is not None and end is not None else (None, None)


def _date(year: int, month: int, day: int, past: bool) -> date | None:
    if year < 100:
        year += 2000
        if past and year > date.today().year:
            year -= 100  # un cumpleaños del 80 es de 1980
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_date(text: str, order: str = "dia_mes", zone: tzinfo | None = None, past: bool = False) -> tuple[date | None, time | None]:
    """(fecha, hora si la lleva). `order` decide 03/04/2026; `zone`, a qué zona se pasa una hora con «Z» o «+02:00»; `past`,
    que un año de dos cifras no puede estar por venir."""
    v = str(text).strip()
    if not v or len(v) > MAX_CHARS:
        return None, None
    if re.match(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}.*(?:[zZ]|[+-]\d{2}:?\d{2})$", v):
        try:
            aware = datetime.fromisoformat(v)
        except ValueError:
            return None, None
        try:
            aware = aware.astimezone(zone) if zone else aware
        except OverflowError:
            return None, None
        return aware.date(), aware.time().replace(second=0, microsecond=0, tzinfo=None)
    v = plain(v)
    weekday = WEEKDAY.match(v)
    if weekday and (month_number(v.split()[0].strip(".,")) is None or NUMERIC.fullmatch(v[weekday.end():])):
        v = v[weekday.end():]  # «mar 3, 2026» es el 3 de marzo; «mar 03/03/2026», un martes
    if m := ISO.fullmatch(v):
        found, rest = _date(int(m[1]), int(m[3]), int(m[4]), past) if m[2] or len(m[3]) == len(m[4]) == 2 else None, m[5]
    elif m := NUMERIC.fullmatch(v):
        a, b = int(m[1]), int(m[3])
        day, month = (a, b) if order == "dia_mes" else (b, a)
        found, rest = _date(int(m[4]), month, day, past), m[5]
    elif m := DAY_MONTH.fullmatch(v):
        month = month_number(m[2])
        found, rest = _date(int(m[3]), month, int(m[1]), past) if month else None, m[4]
    elif m := MONTH_DAY.fullmatch(v):
        month = month_number(m[1])
        found, rest = _date(int(m[3]), month, int(m[2]), past) if month else None, m[4]
    else:
        return None, None
    if found is None:
        return None, None
    return found, parse_time(rest.removeprefix("a las ").removeprefix("at ").strip()) if rest else None


def date_order(values, default: str) -> str:
    """Día/mes o mes/día según las propias fechas de la columna: un 25 no puede ser un mes. Sin ninguna que lo aclare, `default`."""
    day_first = month_first = 0
    for value in values:
        m = NUMERIC.match(plain(str(value)[:MAX_CHARS]))
        if m:
            day_first += int(m[1]) > 12 >= int(m[3])
            month_first += int(m[3]) > 12 >= int(m[1])
    if day_first == month_first:
        return default
    return "dia_mes" if day_first > month_first else "mes_dia"
