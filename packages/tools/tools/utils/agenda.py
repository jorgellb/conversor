"""Contactos y calendarios (7.13, F6-I, D-224): vcf-a-csv, csv-a-vcf, vcf-a-excel, ics-a-csv, csv-a-ics e ics-a-excel.

- vCard con vobject (Apache-2.0): 2.1, 3.0 y 4.0 al leer; 3.0 al escribir, la que importan Google, Outlook, iCloud y los
  móviles. Las columnas siguen las plantillas de importación de Google Contacts y de Outlook (7.13), o una propia. Un CSV de
  cualquier otro origen se lee por el significado de sus títulos («Móvil», «Tel. fijo», «Nombre y apellidos», «C.P.»…).
- iCalendar con icalendar (BSD-2-Clause): los eventos a una fila cada uno, con las plantillas de importación de Google
  Calendar y de Outlook o completa (con la zona horaria y la regla de repetición); al escribir, con su VTIMEZONE.
Categoría `data` con «vcf» o «ics» en el nombre: nunca crean cliente de IA (6.6 y 16.3). Las celdas que parecen una
fórmula llevan apóstrofo delante (12.3).
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

from core.errors import ErrorCode, ToolError
from tools.base import ToolContext, derived_name
from tools.pdf.common import with_batch_zip
from tools.utils.datos import MAX_DATA_BYTES, _safe_sheet_title, _write_csv, decode, guard_formula, read_csv, table_start, unguard
from tools.utils.fechas import date_order, parse_date, parse_time, parse_time_range, plain

MAX_ITEMS = 100_000

NOTES = {
    "es": {"contacts": "{n} contacto(s).", "events": "{n} evento(s).", "photos": "{n} foto(s) de contacto no caben en una tabla y no se han incluido.",
           "recurring": "{n} evento(s) que se repiten salen una sola vez: las plantillas de Google y Outlook no admiten repeticiones (en «Columnas», elige «Completas (zona horaria, asistentes, repetición)»).",
           "skipped_rows": "{n} fila(s) sin nombre ni datos de contacto se han saltado.", "bad_dates": "{n} fila(s) sin una fecha de inicio válida se han saltado.",
           "bad_events": "{n} evento(s) sin una fecha de inicio válida se han saltado.",
           "template": "Columnas reconocidas como plantilla de {name}.", "by_title": "Columnas reconocidas por sus títulos.",
           "capped": "{n} dato(s) de contacto se han quitado: como mucho {max} correos, teléfonos, direcciones o webs por contacto.",
           "dropped": "{n} dato(s) (teléfonos, direcciones, correos o webs de más) no caben en la plantilla de Outlook: usa la de Google o la propia para conservarlos.",
           "bad_times": "{n} evento(s) con una hora que no se entiende han salido de día completo: revisa la columna de la hora.",
           "bad_ends": "{n} evento(s) con una hora de fin que no se entiende duran una hora.",
           "cancelled": "{n} evento(s) cancelados no se han incluido: al importar la plantilla volverían a tu calendario como si siguieran en pie.",
           "once": "{n} evento(s) con regla de repetición salen una sola vez.",
           "unused": "Columnas que no se han usado: {names}."},
    "en": {"contacts": "{n} contact(s).", "events": "{n} event(s).", "photos": "{n} contact photo(s) do not fit in a table and were not included.",
           "recurring": "{n} recurring event(s) come out once: the Google and Outlook templates do not support recurrence (in “Columns”, choose “Full (time zone, attendees, recurrence)”).",
           "skipped_rows": "{n} row(s) without a name or contact details were skipped.", "bad_dates": "{n} row(s) without a valid start date were skipped.",
           "bad_events": "{n} event(s) without a valid start date were skipped.",
           "template": "Columns recognised as the {name} template.", "by_title": "Columns recognised by their titles.",
           "capped": "{n} contact detail(s) were removed: at most {max} emails, phones, addresses or websites per contact.",
           "dropped": "{n} detail(s) (extra phones, addresses, emails or websites) do not fit the Outlook template: use the Google or own template to keep them.",
           "bad_times": "{n} event(s) with a time that could not be understood came out as all-day: check the time column.",
           "bad_ends": "{n} event(s) with an end time that could not be understood last one hour.",
           "cancelled": "{n} cancelled event(s) were not included: importing the template would bring them back to your calendar as if they were still on.",
           "once": "{n} event(s) with a recurrence rule come out once.",
           "unused": "Columns that were not used: {names}."},
}


TEMPLATE_NAMES = {"google": "Google", "outlook": "Outlook"}


def _t(ctx: ToolContext) -> dict:
    return NOTES.get(ctx.locale, NOTES["es"])


def _unused_note(t: dict, names: list[str]) -> list[str]:
    """Qué columnas con datos se han quedado fuera, para que nadie dé por pasado lo que no está en el resultado."""
    if not names:
        return []
    listed = ", ".join(f"«{n[:40]}»" for n in names[:8]) + ("…" if len(names) > 8 else "")
    return [t["unused"].format(names=listed)]


# --- Contactos ----------------------------------------------------------------------------------------------------------


@dataclass
class Contact:
    given: str = ""
    family: str = ""
    middle: str = ""
    prefix: str = ""
    suffix: str = ""
    full: str = ""
    nickname: str = ""
    org: str = ""
    department: str = ""
    title: str = ""
    birthday: str = ""  # AAAA-MM-DD, o --MM-DD si no se sabe el año
    note: str = ""
    categories: list[str] = field(default_factory=list)
    emails: list[tuple[str, str]] = field(default_factory=list)  # (tipo, valor)
    phones: list[tuple[str, str]] = field(default_factory=list)  # el tipo es uno de GOOGLE_LABEL o la etiqueta propia («Despacho»)
    addresses: list[tuple[str, dict]] = field(default_factory=list)  # (tipo, {street, city, region, code, country[, extended, pobox]})
    urls: list[str] = field(default_factory=list)
    events: list[tuple[str, str]] = field(default_factory=list)  # (etiqueta, fecha): aniversarios y otras fechas

    @property
    def name(self) -> str:
        return self.full or " ".join(p for p in (self.prefix, self.given, self.middle, self.family, self.suffix) if p) or self.org


KINDS = ("cell", "work", "home", "main", "pager", "other")
BARE_TYPES = {"cell", "mobile", "work", "home", "fax", "main", "pref", "voice", "internet", "pager", "car", "other", "msg",
              "x400", "dom", "intl", "postal", "parcel", "bbs", "modem", "isdn", "video"}
MAX_PER_KIND = 10  # correos, teléfonos, direcciones y webs por contacto: una tabla no crece sin límite (D-230)
MAX_CELLS = 5_000_000


def _kind(params: dict) -> str:
    listed = [t.strip() for v in params.get("TYPE", []) for t in str(v).split(",")]
    types = {t.lower() for t in listed}
    if "fax" in types:  # antes que lo demás: «TYPE=WORK,FAX» es un fax
        return "homefax" if "home" in types and "work" not in types else "fax"
    for t in KINDS:
        if t in types or (t == "cell" and "mobile" in types):
            return t
    # «TEL;X-Mamá:» es la etiqueta propia con la que exporta Android.
    return next((t[2:].strip() for t in listed if t[:2].lower() == "x-" and len(t) > 2 and t.lower() != "x-internet"), "other")


# Los tipos de iPhone que van como etiqueta («item1.X-ABLabel:_$!<HomeFAX>!$_»); cualquier otra etiqueta es del usuario.
APPLE_LABEL = {"iphone": "cell", "homefax": "homefax", "workfax": "fax", "otherfax": "fax"}


def _label_kind(label: str) -> str:
    """El tipo que dice una etiqueta de iPhone, de Google o escrita a mano; si no es ninguno conocido, la propia etiqueta."""
    text = re.sub(r"^_\$!<(.*)>!\$_$", r"\1", label.strip())
    key = text.lower().lstrip("* ")
    return APPLE_LABEL.get(key) or GOOGLE_TYPE.get(key) or text or "other"


def birthday(text: str, order: str = "dia_mes") -> str:
    """Un cumpleaños en AAAA-MM-DD, o en --MM-DD si no lleva año, que es lo que piden Google y vCard. «0/0/00» (el de Outlook sin
    rellenar) es ninguno, y el año 1604 es el que pone iPhone cuando no se sabe. Lo que no se entiende se devuelve tal cual."""
    v = text.strip()
    if not re.search(r"[1-9]", v):
        return ""
    if re.fullmatch(r"\d{8}T.*", v):
        v = v[:8]
    found, _ = parse_date(v, order, past=True)
    if found is None:
        m = re.fullmatch(r"--(\d\d)-?(\d\d)(?:T.*)?", v)
        if m:
            found, _ = parse_date(f"1604-{m[1]}-{m[2]}")
        else:  # «3 de abril» o «03/04», sin año (1604 es bisiesto: vale el 29 de febrero)
            found, _ = parse_date(f"{v}/1604" if re.fullmatch(r"\d{1,2}/\d{1,2}", v) else f"{v} 1604", order)
    if found is None:
        return v
    return f"--{found:%m-%d}" if found.year == 1604 else found.isoformat()


def _unescape(text: str) -> str:
    return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) in "nN" else m.group(1), text)


def _split(text: str, sep: str) -> list[str]:
    r"""Parte por `sep` sin escapar (`\;` o `\,` no parten) y quita los escapes de cada trozo."""
    parts, cur, i = [], [], 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            cur.append(text[i:i + 2])
            i += 2
            continue
        if ch == sep:
            parts.append(_unescape("".join(cur)))
            cur = []
        else:
            cur.append(ch)
        i += 1
    parts.append(_unescape("".join(cur)))
    return parts


def _logical_lines(text: str) -> list[str]:
    """Desdobla las líneas (RFC 6350 3.2) y junta los saltos suaves de quoted-printable de vCard 2.1 («=» al final)."""
    raw = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    qp = False
    for line in raw:
        if out and qp and out[-1].endswith("="):
            out[-1] = out[-1][:-1] + line
        elif out and line[:1] in (" ", "\t"):
            out[-1] += line[1:]
        else:
            out.append(line)
        head = out[-1].split(":", 1)[0].upper()
        qp = "QUOTED-PRINTABLE" in head
    return [ln for ln in out if ln.strip()]


def _parse_line(line: str) -> tuple[str, str, dict[str, list[str]], str] | None:
    """(grupo de Apple o "", propiedad, parámetros, valor)."""
    in_quotes = False
    for i, ch in enumerate(line):
        if ch == '"':
            in_quotes = not in_quotes
        elif ch == ":" and not in_quotes:
            head, value = line[:i], line[i + 1:]
            break
    else:
        return None
    pieces = head.split(";")
    group, _, name = pieces[0].strip().upper().rpartition(".")  # «item1.TEL» (grupos de Apple)
    params: dict[str, list[str]] = {}
    for piece in pieces[1:]:
        custom = re.fullmatch(r"X-CUSTOM\((?:[^()]*,)?([^(),]*)\)", piece.strip(), re.I)
        if custom:  # Samsung: «TEL;X-CUSTOM(CHARSET=UTF-8,ENCODING=QUOTED-PRINTABLE,=4F=66…):»
            label = _decode_value(custom[1], {"ENCODING": ["QUOTED-PRINTABLE"]})
            params.setdefault("TYPE", []).append("x-" + label.replace(",", " "))
        elif "=" in piece:
            key, val = piece.split("=", 1)
            params.setdefault(key.strip().upper(), []).extend(v.strip().strip('"') for v in val.split(","))
        elif piece.strip():
            # vCard 2.1: «TEL;CELL;WORK:…», parámetros sueltos que son tipos o la codificación.
            bare = piece.strip().lower()
            if bare in ("quoted-printable", "base64", "b", "8bit"):
                params.setdefault("ENCODING", []).append(bare.upper())
            elif bare in BARE_TYPES or bare.startswith("x-"):
                params.setdefault("TYPE", []).append(piece.strip())
    return group, name, params, value


def _decode_value(value: str, params: dict[str, list[str]]) -> str:
    import quopri

    encoding = {e.upper() for e in params.get("ENCODING", [])}
    if "QUOTED-PRINTABLE" in encoding:
        charset = (params.get("CHARSET") or ["utf-8"])[0]
        data = quopri.decodestring(value.encode("latin-1", "replace"))
        try:
            return data.decode(charset)
        except (LookupError, UnicodeDecodeError):
            try:
                return data.decode("utf-8")
            except UnicodeDecodeError:
                return data.decode("cp1252", "replace")
    return value


def read_vcf(raw: bytes) -> tuple[list[Contact], int]:
    """vCard 2.1, 3.0 y 4.0 con un lector propio (D-230): vobject partía el texto en cada coma sin escapar (FN, TITLE,
    NOTE…), y vCard 2.1 no escapa las comas; también perdía los tipos sueltos de 2.1 y los saltos de quoted-printable."""
    text, _ = decode(raw)
    contacts, photos = [], 0
    c: Contact | None = None
    depth = 0
    labels: dict[str, str] = {}  # grupo → etiqueta («item1.X-ABLabel:Despacho»)
    grouped: list[tuple[str, list, int]] = []  # (grupo, lista del contacto, posición) de lo que puede llevar etiqueta
    for line in _logical_lines(text):
        parsed = _parse_line(line)
        if parsed is None:
            continue
        group, key, params, value = parsed
        if key == "BEGIN" and value.strip().upper() == "VCARD":
            depth += 1
            if depth == 1:
                c = Contact()
                labels, grouped = {}, []
            continue
        if key == "END" and value.strip().upper() == "VCARD":
            depth = max(0, depth - 1)
            if depth == 0 and c is not None:
                for name, items, i in grouped:
                    if name in labels:
                        items[i] = (_label_kind(labels[name]), items[i][1])
                contacts.append(c)
                c = None
                if len(contacts) > MAX_ITEMS:
                    raise ToolError(ErrorCode.LIMIT_EXCEEDED, "agenda_too_many")
            continue
        if c is None or depth != 1:
            continue  # fuera de una tarjeta o dentro de un AGENT anidado
        if key == "PHOTO":
            photos += 1
            continue
        value = _decode_value(value, params).replace("\r\n", "\n")
        kind = _kind(params)
        if key == "N":
            parts = (_split(value, ";") + [""] * 5)[:5]
            c.family, c.given, c.middle, c.prefix, c.suffix = (p.strip() for p in parts)
        elif key == "FN":
            c.full = _unescape(value).strip()
        elif key == "NICKNAME":
            c.nickname = _unescape(value).strip()
        elif key == "ORG":
            # Empresa; departamento; sección…
            c.org, *units = (p.strip() for p in _split(value, ";"))
            c.department = ", ".join(u for u in units if u)
        elif key == "TITLE":
            c.title = _unescape(value).strip()
        elif key == "BDAY":
            c.birthday = birthday(_unescape(value))
        elif key in ("X-ABDATE", "ANNIVERSARY", "X-ANNIVERSARY") and value.strip():
            c.events.append(("Anniversary", birthday(_unescape(value))))
            grouped.append((group, c.events, len(c.events) - 1))
        elif key == "X-ABLABEL":
            labels[group] = _unescape(value)
        elif key == "NOTE":
            c.note = "\n".join(n for n in (c.note, _unescape(value).strip()) if n)
        elif key == "CATEGORIES":
            # «myContacts» es el grupo interno en el que Google mete a todos: no es una etiqueta del usuario.
            c.categories += [p.strip() for p in _split(value, ",") if p.strip() and p.strip().lower() != "mycontacts"]
        elif key == "EMAIL" and value.strip():
            c.emails.append((kind, _unescape(value).strip()))
            grouped.append((group, c.emails, len(c.emails) - 1))
        elif key == "TEL" and value.strip():
            c.phones.append((kind, _unescape(value).strip().removeprefix("tel:")))
            grouped.append((group, c.phones, len(c.phones) - 1))
        elif key == "ADR":
            parts = [p.strip() for p in (_split(value, ";") + [""] * 7)[:7]]
            adr = _address(parts[2], parts[3], parts[4], parts[5], parts[6], extended=parts[1], pobox=parts[0])
            if any(adr.values()):
                c.addresses.append((kind, adr))
                grouped.append((group, c.addresses, len(c.addresses) - 1))
        elif key == "URL" and value.strip():
            c.urls.append(_unescape(value).strip())
    if not contacts:
        raise ToolError(ErrorCode.CORRUPT_FILE, "agenda_empty")
    return contacts, photos


def _address(street: str = "", city: str = "", region: str = "", code: str = "", country: str = "", extended: str = "", pobox: str = "") -> dict:
    extra = {k: v for k, v in (("extended", extended), ("pobox", pobox)) if v}
    return {"street": street, "city": city, "region": region, "code": code, "country": country, **extra}


def full_street(a: dict) -> str:
    """La calle con el piso y el apartado de correos, para las tablas que no les dan columna."""
    return ", ".join(x for x in (a["street"], a.get("extended"), a.get("pobox")) if x)


def cap_entries(contacts: list[Contact]) -> int:
    """Como mucho MAX_PER_KIND correos, teléfonos, direcciones y webs por contacto; devuelve cuántos se han quitado."""
    dropped = 0
    for c in contacts:
        for attr in ("emails", "phones", "addresses", "urls", "events"):
            items = getattr(c, attr)
            if len(items) > MAX_PER_KIND:
                dropped += len(items) - MAX_PER_KIND
                setattr(c, attr, items[:MAX_PER_KIND])
    return dropped


def _s(value) -> str:
    if isinstance(value, list):
        return " ".join(_s(v) for v in value if v)
    return str(value).strip() if value is not None else ""


GOOGLE_LABEL = {"cell": "Mobile", "work": "Work", "home": "Home", "fax": "Work Fax", "homefax": "Home Fax", "main": "Main", "pager": "Pager",
                "other": "Other"}
GOOGLE_TYPE = {v.lower(): k for k, v in GOOGLE_LABEL.items()} | {
    "móvil": "cell", "celular": "cell", "trabajo": "work", "casa": "home", "particular": "home", "principal": "main", "otro": "other",
    "fax del trabajo": "fax", "fax de casa": "homefax", "fax": "fax", "busca": "pager"}


def _google_label(kind: str) -> str:
    return GOOGLE_LABEL.get(kind, kind)  # una etiqueta propia («Despacho») vale tal cual


PHONE_COLUMNS = ("Business Phone", "Business Phone 2", "Home Phone", "Home Phone 2", "Mobile Phone", "Car Phone",
                 "Business Fax", "Home Fax", "Other Fax", "Pager", "Other Phone", "Primary Phone")
PHONE_SLOTS = {"work": ("Business Phone", "Business Phone 2"), "home": ("Home Phone", "Home Phone 2"), "cell": ("Mobile Phone", "Car Phone"),
               "fax": ("Business Fax", "Other Fax", "Home Fax"), "homefax": ("Home Fax", "Other Fax", "Business Fax"), "pager": ("Pager",),
               "main": ("Primary Phone",), "other": ("Other Phone", "Primary Phone")}
OUTLOOK_PHONE_KIND = {"business phone": "work", "business phone 2": "work", "home phone": "home", "home phone 2": "home",
                      "mobile phone": "cell", "car phone": "cell", "business fax": "fax", "home fax": "homefax", "other fax": "fax",
                      "primary phone": "main", "company main phone": "main", "other phone": "other", "callback": "other",
                      "radio phone": "other", "pager": "pager"}


def _given(c: Contact) -> str:
    """El nombre de pila; si solo hay un nombre completo, ese, salvo que sea el de la empresa (una ficha de empresa del iPhone)."""
    return c.given or ("" if c.family or c.full == c.org else c.full)


def _is_anniversary(label: str) -> bool:
    return plain(label) in ("anniversary", "aniversario")


def contact_rows(contacts: list[Contact], template: str, locale: str, dropped: list[int] | None = None) -> list[list[str]]:
    """Filas de la tabla; `dropped[0]` suma los datos que no caben en la plantilla de Outlook."""
    dropped = dropped if dropped is not None else [0]
    if template == "google":
        n_mail = max((len(c.emails) for c in contacts), default=0) or 1
        n_tel = max((len(c.phones) for c in contacts), default=0) or 1
        n_adr = max((len(c.addresses) for c in contacts), default=0) or 1
        n_web = max((len(c.urls) for c in contacts), default=0) or 1
        n_event = max((len(c.events) for c in contacts), default=0)
        header = ["First Name", "Middle Name", "Last Name", "Name Prefix", "Name Suffix", "Nickname", "Organization Name",
                  "Organization Title", "Organization Department", "Birthday", "Notes", "Labels"]
        header += [f"E-mail {i} - {k}" for i in range(1, n_mail + 1) for k in ("Label", "Value")]
        header += [f"Phone {i} - {k}" for i in range(1, n_tel + 1) for k in ("Label", "Value")]
        header += [f"Address {i} - {k}" for i in range(1, n_adr + 1) for k in ("Label", "Street", "Extended Address", "City", "PO Box", "Region", "Postal Code", "Country")]
        header += [f"Website {i} - {k}" for i in range(1, n_web + 1) for k in ("Label", "Value")]
        header += [f"Event {i} - {k}" for i in range(1, n_event + 1) for k in ("Label", "Value")]
        if len(header) * (len(contacts) + 1) > MAX_CELLS:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "agenda_too_many")
        rows = [header]
        for c in contacts:
            groups = ["* starred" if g.lower() == "starred" else g for g in c.categories]
            row = [_given(c), c.middle, c.family, c.prefix, c.suffix, c.nickname, c.org, c.title, c.department, c.birthday, c.note,
                   " ::: ".join(groups + ["* myContacts"])]
            row += [x for i in range(n_mail) for x in ((_google_label(c.emails[i][0]), c.emails[i][1]) if i < len(c.emails) else ("", ""))]
            row += [x for i in range(n_tel) for x in ((_google_label(c.phones[i][0]), c.phones[i][1]) if i < len(c.phones) else ("", ""))]
            for i in range(n_adr):
                if i < len(c.addresses):
                    kind, a = c.addresses[i]
                    row += [_google_label(kind), a["street"], a.get("extended", ""), a["city"], a.get("pobox", ""), a["region"], a["code"], a["country"]]
                else:
                    row += [""] * 8
            row += [x for i in range(n_web) for x in (("Website", c.urls[i]) if i < len(c.urls) else ("", ""))]
            row += [x for i in range(n_event) for x in (c.events[i] if i < len(c.events) else ("", ""))]
            rows.append(row)
        return rows
    if template == "outlook":
        header = ["First Name", "Middle Name", "Last Name", "Title", "Suffix", "Nickname", "Company", "Department", "Job Title",
                  "E-mail Address", "E-mail 2 Address", "E-mail 3 Address", *PHONE_COLUMNS,
                  *(f"{p} {k}" for p in ("Home", "Business", "Other") for k in ("Street", "City", "State", "Postal Code", "Country/Region")),
                  "Web Page", "Birthday", "Anniversary", "Notes", "Categories"]
        rows = [header]
        for c in contacts:
            phones = dict.fromkeys(PHONE_COLUMNS, "")
            for kind, value in c.phones:
                # Cada tipo a sus columnas y, si están llenas, a las de «otro»; lo que no cabe se cuenta en la nota.
                slot = next((col for col in PHONE_SLOTS.get(kind, ()) + PHONE_SLOTS["other"] if not phones[col]), None)
                if slot is None:
                    dropped[0] += 1
                else:
                    phones[slot] = value
            places: dict[str, dict | None] = {"home": None, "work": None, "other": None}
            for kind, a in c.addresses:
                slot = next((k for k in ((kind,) if kind in places else ()) + ("other", "home", "work") if places[k] is None), None)
                if slot is None:
                    dropped[0] += 1
                else:
                    places[slot] = a
            dropped[0] += max(0, len(c.emails) - 3) + max(0, len(c.urls) - 1)
            emails = [v for _, v in c.emails][:3] + [""] * 3
            def adr(a):
                return [full_street(a), a["city"], a["region"], a["code"], a["country"]] if a else [""] * 5
            anniversary = next((d for label, d in c.events if _is_anniversary(label)), "")
            rows.append([_given(c), c.middle, c.family, c.prefix, c.suffix, c.nickname, c.org, c.department, c.title,
                         *emails[:3], *phones.values(), *adr(places["home"]), *adr(places["work"]), *adr(places["other"]),
                         c.urls[0] if c.urls else "", c.birthday, anniversary, c.note, ";".join(c.categories)])
        return rows
    es = locale == "es"
    header = (["Nombre completo", "Nombre", "Apellidos", "Empresa", "Departamento", "Cargo", "Correo electrónico", "Móvil", "Teléfono de casa",
               "Teléfono del trabajo", "Fax", "Otros teléfonos", "Dirección", "Web", "Cumpleaños", "Notas", "Grupos"] if es else
              ["Full name", "First name", "Last name", "Company", "Department", "Job title", "Email", "Mobile", "Home phone",
               "Work phone", "Fax", "Other phones", "Address", "Website", "Birthday", "Notes", "Groups"])
    rows = [header]
    for c in contacts:
        # Una columna por tipo: con todos los teléfonos en una celda no se sabía cuál era el móvil.
        phones = {k: "; ".join(v for kind, v in c.phones if kind in kinds) for k, kinds in
                  (("cell", ("cell",)), ("home", ("home",)), ("work", ("work",)), ("fax", ("fax", "homefax")))}
        rest = "; ".join(v for kind, v in c.phones if kind not in ("cell", "home", "work", "fax", "homefax"))
        rows.append([c.name, c.given, c.family, c.org, c.department, c.title, "; ".join(v for _, v in c.emails), *phones.values(), rest,
                     " | ".join(", ".join(x for x in (full_street(a), a["code"], a["city"], a["region"], a["country"]) if x) for _, a in c.addresses),
                     "; ".join(c.urls), c.birthday, c.note, "; ".join(c.categories)])
    return rows


# Lo que dice cada título de columna, ya sin tildes ni signos (`_title`). Primero los títulos exactos…
NAME_FIELDS = {
    "given": ("first name", "firstname", "given name", "nombre", "nombres", "nombre de pila"),
    "family": ("last name", "lastname", "family name", "surname", "apellidos", "apellido", "primer apellido", "apellido 1", "apellido1", "apellido paterno"),
    "family2": ("segundo apellido", "apellido 2", "apellido2", "apellido materno"),
    "middle": ("middle name", "additional name", "segundo nombre"),
    "full": ("full name", "name", "display name", "contact name", "contact", "customer name", "nombre completo", "nombre y apellidos",
             "nombre y apellido", "nombres y apellidos", "apellidos y nombre", "apellido y nombre", "apellidos nombre", "contacto",
             "persona de contacto", "nombre de contacto", "nombre del contacto", "nombre contacto", "cliente", "nombre del cliente",
             "nombre cliente", "alumno", "socio", "paciente"),
    "prefix": ("name prefix", "title", "tratamiento"), "suffix": ("name suffix", "suffix", "sufijo"), "nickname": ("nickname", "apodo", "alias"),
    "org": ("razon social", "nombre comercial", "organization 1 name"), "title": ("job title", "organization title", "organization 1 title"),
    "department": ("organization department", "organization 1 department"), "categories": ("group membership",),
}
TITLE_FIELD = {name: attr for attr, names in NAME_FIELDS.items() for name in names}
# …y después las palabras que llevan, en este orden: «Teléfono empresa» es un teléfono y «Correo de la empresa», un correo.
COMPANY = {"empresa", "compania", "organizacion", "company", "organization", "organisation", "entidad"}
WORK = COMPANY | {"trabajo", "oficina", "laboral", "profesional", "corporativo", "work", "business", "office"}
HOME = {"casa", "particular", "personal", "home"}
NOT_DATA = {"tipo", "type", "label", "mostrar", "display", "asistente", "assistant", "ext", "extension", "marca", "modelo", "phonetic", "yomi"}
FIELD_WORDS = (
    ("email", {"email", "emails", "mail", "mails", "correo", "correos"}),
    ("phone", {"telefono", "telefonos", "tel", "tels", "tlf", "tlfn", "tlfno", "tfno", "tfn", "telf", "telef", "fono", "movil", "moviles",
               "celular", "celulares", "cel", "fijo", "phone", "phones", "telephone", "mobile", "cell", "cellphone", "whatsapp", "fax", "pager"}),
    ("url", {"web", "website", "webpage", "url", "blog"}),
    ("birthday", {"cumpleanos", "nacimiento", "birthday", "birthdate", "birth", "dob"}),
    ("anniversary", {"aniversario", "anniversary"}),
    ("code", {"cp", "zip", "zipcode", "postcode", "postal"}),
    ("city", {"ciudad", "poblacion", "localidad", "municipio", "city", "town"}),
    ("country", {"pais", "country"}),
    ("region", {"provincia", "region", "comunidad", "province", "state"}),
    ("street", {"direccion", "direcciones", "domicilio", "calle", "address", "street"}),
    ("title", {"cargo", "puesto", "profesion", "ocupacion", "position"}),
    ("department", {"departamento", "department"}),
    ("org", COMPANY),
    ("note", {"nota", "notas", "observacion", "observaciones", "comentario", "comentarios", "note", "notes", "comment", "comments"}),
    ("categories", {"grupo", "grupos", "etiqueta", "etiquetas", "categoria", "categorias", "group", "groups", "labels", "tags", "categories"}),
)
ADDRESS_PARTS = ("street", "extended", "pobox", "city", "region", "code", "country")


def _title(header: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", plain(header)).strip()


def contact_field(header: str) -> tuple[str, str] | None:
    """(dato, tipo) de una columna por su título: «Tel. fijo» → ("phone", "home"); None si no se reconoce."""
    if header.strip().lower() in OUTLOOK_PHONE_KIND:
        return "phone", OUTLOOK_PHONE_KIND[header.strip().lower()]
    title = _title(header)
    if title in TITLE_FIELD:
        return TITLE_FIELD[title], ""
    if title == "c p":
        return "code", "other"
    words = set(title.split())
    if words & NOT_DATA or (words & {"nacimiento", "birth"} and words & {"lugar", "place", "ciudad", "city", "pais", "country", "year", "month", "day"}):
        return None
    kind = "work" if words & WORK else "home" if words & HOME else "other"
    if {"po", "box"} <= words or "apartado" in words:
        return "pobox", kind
    if "postal" in words and words & {"direccion", "address", "correo"}:
        return "street", kind
    name = next((f for f, known in FIELD_WORDS if words & known), None)
    if name == "phone":
        if "fax" in words:
            return name, "homefax" if kind == "home" else "fax"
        if words & {"movil", "moviles", "celular", "celulares", "cel", "mobile", "cell", "cellphone", "whatsapp"}:
            return name, "cell"
        if words & {"principal", "centralita", "main"}:
            return name, "main"
        return name, "pager" if "pager" in words else "home" if kind == "other" and "fijo" in words else kind
    if name == "email" and title == "e mail address":
        kind = "work"  # la primera de la plantilla de Outlook
    return (name, kind) if name else None


def _template_of(header: list[str]) -> str:
    h = {x.strip().lower() for x in header}
    if any(x.startswith(("e-mail 1 - value", "phone 1 - value")) for x in h):
        return "google"
    if "e-mail address" in h or {"first name", "last name"} <= h and h & {"mobile phone", "business phone"}:
        return "outlook"
    return "generico"


def _emails(value: str) -> list[str]:
    """Los correos de una celda: «ana@x.es; ana@y.es» y «Ana <ana@x.es>»."""
    return re.findall(r"[^\s<>;,|:]+@[^\s<>;,|]+", value) or [value]


def _phones(value: str) -> list[str]:
    """Los teléfonos de una celda. La barra, la coma y la «y» solo separan si a cada lado hay un número entero: «91/555 11 22» es uno."""
    out = []
    for piece in (p.strip() for p in re.split(r"[;|\n]|:::", value)):
        parts = [p.strip() for p in re.split(r"[/,]| [yo] ", piece)]
        out += parts if all(len(re.sub(r"\D", "", p)) >= 7 for p in parts) else [piece]
    # «600111222.0» es como guarda un teléfono un programa que lo tomó por un número con decimales.
    return [re.sub(r"^(\d{6,})\.0$", r"\1", p) for p in out if p]


def _google_columns(c: Contact, cell: dict[str, str]) -> None:
    """Las columnas numeradas de Google: «Phone 1 - Label» (antes de 2024, «Phone 1 - Type») y «Phone 1 - Value»."""
    for key, value in cell.items():
        if not value:
            continue
        m = re.fullmatch(r"(e-mail|phone|website|event) (\d+) - value", key)
        if m:
            entry = f"{m[1]} {m[2]}"
            kind = _label_kind(cell.get(f"{entry} - label") or cell.get(f"{entry} - type") or "")
            if m[1] == "event":
                c.events.append((kind if kind != "other" else "Anniversary", birthday(value)))
            else:
                target = {"e-mail": c.emails, "phone": c.phones}.get(m[1])
                values = [v.strip() for v in value.split(":::") if v.strip()]
                if target is None:
                    c.urls += values
                else:
                    target += [(kind, v) for v in values]
            continue
        m = re.fullmatch(r"address (\d+) - (street|formatted)", key)
        if m and (m[2] == "street" or not cell.get(f"address {m[1]} - street")):
            def part(name: str) -> str:
                return cell.get(f"address {m[1]} - {name}", "")

            whole = m[2] == "formatted" and not part("city")  # la dirección entera en un texto
            c.addresses.append((_label_kind(part("label") or part("type")),
                                _address(value) if whole else
                                _address(value if m[2] == "street" else "", part("city"), part("region"), part("postal code"), part("country"),
                                         part("extended address"), part("po box"))))


def contacts_from_csv(ctx: ToolContext, path: Path) -> tuple[list[Contact], str, int, list[str]]:
    """(contactos, plantilla, filas saltadas, columnas con datos que no se han usado)."""
    rows, _codec, _sep = read_csv(ctx, path, "auto")
    if not rows:
        raise ToolError(ErrorCode.CORRUPT_FILE, "agenda_empty")
    rows = rows[table_start(rows):]  # una lista de Excel suele llevar un título encima (D-380)
    header = [h.strip() for h in rows[0]]
    template = _template_of(header)
    fields = [contact_field(h) for h in header]
    named = {f[0] for f in fields if f}
    if "region" not in named and named & {"city", "code", "country"}:  # «Estado» solo es un sitio si hay más señas (no «Activo»)
        fields = [("region", "other") if f is None and _title(h) == "estado" else f for f, h in zip(fields, header)]
    if template == "google":
        fields = [None if re.search(r" \d+ - ", h.lower()) and not h.lower().startswith("organization") else f for f, h in zip(fields, header)]
    unused: dict[int, None] = {}
    english = template != "generico" or any(_title(h) in ("birthday", "birth date", "date of birth", "dob") for h in header)
    births = [i for i, f in enumerate(fields) if f and f[0] in ("birthday", "anniversary")]
    order = date_order((row[i] for row in rows[1:] for i in births if i < len(row)), "mes_dia" if english else "dia_mes")
    contacts, skipped = [], 0
    for row in rows[1:]:
        c = Contact()
        places: dict[str, dict] = {}
        family2 = ""
        for i, raw in enumerate(row[:len(header)]):
            value = unguard(raw.strip())
            if not value:
                continue
            if fields[i] is None:
                unused[i] = None
                continue
            attr, kind = fields[i]
            if attr == "email":
                c.emails += [(kind, v) for v in _emails(value)]
            elif attr == "phone":
                c.phones += [(kind, v) for v in _phones(value)]
            elif attr == "url":
                c.urls += [v for v in re.split(r"[;|\s]+", value) if v]
            elif attr in ADDRESS_PARTS:
                place = places.setdefault(kind, {})
                if attr == "street" and place.get("street"):
                    attr = "extended"  # «Dirección 2» o «Business Street 2»: el piso, la nave…
                place[attr] = f"{place[attr]}, {value}" if place.get(attr) else value
            elif attr == "categories":
                c.categories += [x.strip().removeprefix("* ") for x in re.split(r":::|;", value)
                                 if x.strip() and x.strip().lower() not in ("* mycontacts", "mycontacts")]
            elif attr == "birthday":
                c.birthday = birthday(value, order)
            elif attr == "anniversary":
                if birthday(value, order):
                    c.events.append(("Anniversary", birthday(value, order)))
            elif attr == "note":
                c.note = f"{c.note}\n{value}" if c.note else value
            elif attr == "family2":
                family2 = value
            elif attr == "full" and _title(header[i]).startswith("apellido") and value.count(",") == 1:
                c.family, c.given = (p.strip() for p in value.split(","))
            elif not getattr(c, attr):
                setattr(c, attr, value)
        c.family = " ".join(p for p in (c.family, family2) if p)
        if c.birthday and not re.fullmatch(r"(?:\d{4}|-)-\d\d-\d\d", c.birthday):
            # Una fecha que no se entiende haría que el móvil rechazara el cumpleaños: queda escrita en las notas.
            c.note, c.birthday = "\n".join(x for x in (c.note, f"{header[births[0]]}: {c.birthday}") if x), ""
        if set(places) == {"other"} and set(places["other"]) == {"street"} and "|" in places["other"]["street"]:
            c.addresses += [("other", _address(v.strip())) for v in places["other"]["street"].split("|") if v.strip()]  # la plantilla propia
        else:
            c.addresses += [(kind, _address(**place)) for kind, place in places.items()]
        if template == "google":
            _google_columns(c, {h.lower(): unguard(v.strip()) for h, v in zip(header, row)})
        if not (c.name or c.emails or c.phones):
            skipped += 1
            continue
        contacts.append(c)
        if len(contacts) > MAX_ITEMS:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "agenda_too_many")
    return contacts, template, skipped, [header[i] for i in sorted(unused) if header[i]] if template == "generico" else []


VCARD_TYPE = {"cell": ["CELL"], "work": ["WORK"], "home": ["HOME"], "fax": ["WORK", "FAX"], "homefax": ["HOME", "FAX"], "main": ["MAIN"],
              "pager": ["PAGER"], "other": ["OTHER"]}


def write_vcf(contacts: list[Contact]) -> bytes:
    import vobject

    out = []
    for c in contacts:
        card = vobject.vCard()
        items = 0

        def add(key: str, value, types: list[str] | None = None, label: str = ""):
            """Una propiedad con su tipo o, si la etiqueta es propia, como la escriben iPhone y Google: «item1.TEL» y «item1.X-ABLabel»."""
            nonlocal items
            line = card.add(key)
            line.value = value
            if types:
                line.type_param = types
            if label:
                items += 1
                line.group = f"item{items}"
                mark = card.add("x-ablabel")
                mark.value, mark.group = " ".join(label.split()), line.group

        def own(kind: str) -> str:
            return "" if kind in VCARD_TYPE else kind

        # Sin nombre y apellidos por separado, el nombre completo va como nombre: con «N» vacío, el móvil enseñaría una ficha sin nombre.
        add("n", vobject.vcard.Name(family=c.family, given=_given(c), additional=c.middle, prefix=c.prefix, suffix=c.suffix))
        add("fn", c.name or (c.emails[0][1] if c.emails else c.phones[0][1] if c.phones else "?"))
        if c.org and not (c.family or _given(c)):
            add("x-abshowas", "COMPANY")
        for attr, key in (("nickname", "nickname"), ("title", "title"), ("birthday", "bday"), ("note", "note")):
            if getattr(c, attr):
                add(key, getattr(c, attr))
        if c.org or c.department:
            add("org", [c.org, c.department] if c.department else [c.org])
        if c.categories:
            add("categories", c.categories)
        for kind, value in c.emails:
            add("email", value, ["INTERNET"] + (VCARD_TYPE[kind] if kind in ("work", "home") else []), own(kind))
        for kind, value in c.phones:
            add("tel", value, VCARD_TYPE.get(kind), own(kind))
        for kind, a in c.addresses:
            add("adr", vobject.vcard.Address(street=a["street"], city=a["city"], region=a["region"], code=a["code"], country=a["country"],
                                             box=a.get("pobox", ""), extended=a.get("extended", "")),
                VCARD_TYPE[kind] if kind in ("work", "home") else None, own(kind))
        for url in c.urls:
            add("url", url)
        for label, day in c.events:
            add("x-abdate", day, None, "_$!<Anniversary>!$_" if _is_anniversary(label) else label)
        out.append(card.serialize())
    return "".join(out).encode("utf-8")


# --- Calendarios -------------------------------------------------------------------------------------------------------


def declared_zone(raw: bytes) -> ZoneInfo | None:
    """La X-WR-TIMEZONE del archivo, la que ponen Google y Apple al exportar un calendario."""
    m = re.search(rb"^X-WR-TIMEZONE:([A-Za-z0-9_/+-]{1,40})\s*$", raw[:200_000], re.M)
    return zone_of(m.group(1).decode()) if m else None


def zone_of(name: str) -> ZoneInfo | None:
    """La zona horaria de un nombre de la IANA o de Windows («Romance Standard Time», el que escribe Outlook)."""
    from icalendar.timezone.windows_to_olson import WINDOWS_TO_OLSON

    # Windows tiene una sola zona para Madrid, París, Bruselas y Copenhague, con la misma hora: aquí se llama Madrid.
    name = "Europe/Madrid" if name == "Romance Standard Time" else WINDOWS_TO_OLSON.get(name, name)
    try:
        return ZoneInfo(name) if name else None
    except (ValueError, KeyError, OSError):
        return None


def calendar_zone(raw: bytes, choice: str):
    """La zona elegida o, con «calendario», la que declara el archivo o Madrid."""
    return ZoneInfo(choice) if choice != "calendario" else declared_zone(raw) or ZoneInfo("Europe/Madrid")


def read_ics(raw: bytes) -> list:
    import icalendar

    text, _ = decode(raw)
    try:
        calendars = icalendar.Calendar.from_ical(text, multiple=True)
    except Exception as exc:  # noqa: BLE001 - icalendar lanza ValueError o IndexError con un archivo mal formado
        raise ToolError(ErrorCode.CORRUPT_FILE, "iCalendar no válido") from exc
    events = [ev for cal in calendars for ev in cal.walk("VEVENT")]
    if len(events) > MAX_ITEMS:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, "agenda_too_many")
    if not events:
        raise ToolError(ErrorCode.CORRUPT_FILE, "agenda_empty")
    return events


def _value(ev, key: str):
    prop = ev.get(key)
    if isinstance(prop, list):  # repetida: vale la primera
        prop = prop[0] if prop else None
    try:
        return getattr(prop, "dt", None)
    except ValueError:  # BrokenCalendarProperty: una fecha que no existe (D-282)
        return None


def _span(ev) -> tuple[date, date] | None:
    """Principio y fin del evento, o None si su principio falta o no es una fecha. Un fin ilegible o anterior se ignora."""
    start, end = _value(ev, "DTSTART"), _value(ev, "DTEND")
    if not isinstance(start, date):
        return None
    if isinstance(start, datetime) and str(ev.get("X-MICROSOFT-CDO-ALLDAYEVENT", "")).upper() == "TRUE":
        start = start.date()  # Outlook y Exchange escriben así, de medianoche a medianoche, los de todo el día
    all_day = not isinstance(start, datetime)
    if all_day and isinstance(end, datetime):
        end = end.date()
    if not isinstance(end, date) or isinstance(end, datetime) == all_day:
        length = _value(ev, "DURATION")
        end = start + (length if isinstance(length, timedelta) else timedelta(days=1) if all_day else timedelta(0))
    return start, end


def _text(ev, key: str) -> str:
    value = ev.get(key)
    if value is None:
        return ""
    # Una propiedad repetida (CATEGORIES suele estarlo) llega como lista, y cada CATEGORIES lleva a su vez varias.
    values = [x for v in (value if isinstance(value, list) else [value]) for x in getattr(v, "cats", [v])]
    return ", ".join(str(v) for v in values).strip()


HTML_TAG = re.compile(r"</?(?:a|b|br|div|em|html|html-blob|i|li|ol|p|span|strong|u|ul)(?:\s[^<>]{0,2000})?/?>", re.I)


class _HtmlText(HTMLParser):
    """El texto de una descripción en HTML: un salto por párrafo o línea, un guion por punto de lista y los enlaces con su dirección."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.link: tuple[str, int] | None = None

    def handle_starttag(self, tag, attrs):
        if tag in ("br", "p", "div", "li"):
            self.out.append("\n" + ("- " if tag == "li" else ""))
        elif tag == "a":
            self.link = (dict(attrs).get("href") or "", len(self.out))

    def handle_endtag(self, tag):
        if tag in ("p", "div", "ul", "ol"):
            self.out.append("\n")
        elif tag == "a" and self.link:
            href, start = self.link
            text = "".join(self.out[start:]).strip()
            if href and href.removeprefix("mailto:") not in text and text not in href:
                self.out.append(f" ({href})")
            self.link = None

    def handle_data(self, data):
        self.out.append(data)


def _description(ev) -> str:
    """La descripción en texto: Google Calendar la guarda en HTML («<p>Orden del día</p><br>…»)."""
    text = _text(ev, "DESCRIPTION")
    if not HTML_TAG.search(text):
        return text
    parser = _HtmlText()
    parser.feed(text)
    parser.close()
    lines = [" ".join(line.split()) for line in "".join(parser.out).split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _zone_name(ev, start: datetime) -> str:
    """El nombre de la zona del evento: el de la IANA o, si el calendario trae una propia, el que ella misma se pone."""
    if start.tzinfo is None:
        return ""
    prop = ev.get("DTSTART")
    prop = prop[0] if isinstance(prop, list) else prop
    named = str(getattr(prop, "params", {}).get("TZID") or "").replace("\\", "")
    zone = zone_of(named)
    return zone.key if zone else named or "UTC"


def event_rows(events: list, template: str, locale: str, zone=None) -> tuple[list[list], int]:
    """`zone`: en las plantillas de Google y Outlook (que no llevan zona horaria) las horas se pasan a esa zona, la del
    calendario al que se importan; las horas «flotantes» (sin zona) se dejan como están (D-230). Con las columnas completas, la
    que declara el calendario, y solo para las horas en UTC: Google exporta así todos los eventos que no se repiten."""
    recurring = sum(1 for ev in events if ev.get("RRULE") is not None)
    if template in ("google", "outlook"):
        header = (["Subject", "Start Date", "Start Time", "End Date", "End Time", "All Day Event", "Description", "Location", "Private"]
                  if template == "google" else
                  ["Subject", "Start Date", "Start Time", "End Date", "End Time", "All day event", "Description", "Location", "Categories", "Private"])
        rows = [header]
        for ev in events:
            span = _span(ev)
            if span is None:
                continue
            start, end = span
            all_day = not isinstance(start, datetime)
            if all_day:
                # En iCalendar el fin de un día completo es el día siguiente; algunos programas repiten el mismo día.
                end = max(start, end - timedelta(days=1))
            if zone is not None and not all_day:
                start, end = (v.astimezone(zone) if isinstance(v, datetime) and v.tzinfo else v for v in (start, end))
            def d(v):
                return v.strftime("%m/%d/%Y")
            def h(v):
                return v.strftime("%I:%M %p") if isinstance(v, datetime) else ""
            row = [_text(ev, "SUMMARY"), d(start), "" if all_day else h(start), d(end), "" if all_day else h(end),
                   "True" if all_day else "False", _description(ev) if template == "outlook" else _text(ev, "DESCRIPTION"), _text(ev, "LOCATION")]
            if template == "outlook":
                row.append(_text(ev, "CATEGORIES"))
            row.append("True" if _text(ev, "CLASS").upper() in ("PRIVATE", "CONFIDENTIAL") else "False")
            rows.append(row)
        return rows, recurring
    es = locale == "es"
    header = (["Título", "Inicio", "Fin", "Todo el día", "Zona horaria", "Lugar", "Descripción", "Organizador", "Asistentes", "Estado",
               "Categorías", "Repetición", "UID"] if es else
              ["Title", "Start", "End", "All day", "Time zone", "Location", "Description", "Organizer", "Attendees", "Status",
               "Categories", "Recurrence", "UID"])
    rows = [header]
    for ev in events:
        span = _span(ev)
        if span is None:
            continue
        start, end = span
        all_day = not isinstance(start, datetime)
        tz = "" if all_day else _zone_name(ev, start)
        if all_day:
            end = max(start, end - timedelta(days=1))  # el último día, no el siguiente, que es como lo guarda iCalendar
        elif zone is not None and tz == "UTC":
            tz, start = zone.key, start.astimezone(zone)
        if not all_day and end.tzinfo and start.tzinfo:
            end = end.astimezone(start.tzinfo)  # un vuelo sale y llega en zonas distintas, y la fila solo dice una
        attendees = ev.get("ATTENDEE")
        attendees = attendees if isinstance(attendees, list) else [attendees] if attendees else []
        rrule = ev.get("RRULE")
        rows.append([_text(ev, "SUMMARY"), _cell(start), _cell(end), ("sí" if es else "yes") if all_day else ("no"), tz,
                     _text(ev, "LOCATION"), _description(ev), str(ev.get("ORGANIZER") or "").removeprefix("mailto:").removeprefix("MAILTO:"),
                     "; ".join(str(a).removeprefix("mailto:").removeprefix("MAILTO:") for a in attendees), _text(ev, "STATUS"),
                     _text(ev, "CATEGORIES"), rrule.to_ical().decode() if rrule is not None else "", _text(ev, "UID")])
    return rows, 0


def _cell(v: date) -> date | datetime:
    """Una fecha o una hora sin zona ni segundos: en Excel es una fecha de verdad (se filtra, se ordena y se resta)."""
    return v.replace(tzinfo=None, second=0, microsecond=0) if isinstance(v, datetime) else v


def _csv_text(v) -> str:
    if isinstance(v, datetime):
        return v.isoformat(sep=" ", timespec="minutes")
    return v.isoformat() if isinstance(v, date) else str(v)


# Los títulos de columna de una lista de eventos, sin tildes ni signos (`_title`) y por orden de preferencia.
EV_TITLES = {
    "summary": ("subject", "summary", "title", "titulo", "asunto", "evento", "nombre del evento", "nombre", "event", "event name", "name", "actividad",
                "cita", "tarea", "partido", "clase", "asignatura", "curso", "turno", "concepto"),
    "start_date": ("start date", "fecha de inicio", "fecha inicio", "fecha de comienzo", "fecha comienzo", "fecha inicial", "fecha del evento",
                   "fecha evento", "fecha y hora de inicio", "fecha y hora", "fecha hora", "fecha", "date", "start datetime", "start date time", "dia", "day"),
    "end_date": ("end date", "fecha de fin", "fecha fin", "fecha de finalizacion", "fecha finalizacion", "fecha final", "fecha y hora de fin",
                 "end datetime", "end date time"),
    "start_time": ("start time", "hora de inicio", "hora inicio", "hora de comienzo", "hora comienzo", "hora inicial", "hora de entrada", "hora entrada",
                   "hora", "horario", "horas", "time"),
    "end_time": ("end time", "hora de fin", "hora fin", "hora de finalizacion", "hora finalizacion", "hora final", "hora de salida", "hora salida"),
    "all_day": ("all day event", "all day", "todo el dia", "dia completo"),
    "location": ("location", "lugar", "ubicacion", "sitio", "place", "venue", "sala", "aula", "direccion", "address"),
    "description": ("description", "descripcion", "notas", "notes", "observaciones", "comentarios", "detalles", "detalle", "details", "comments"),
    "categories": ("categories", "categorias", "categoria", "category"),
    "private": ("private", "privado"), "zone": ("time zone", "timezone", "zona horaria"), "rule": ("recurrence", "repeticion", "rrule"),
}
# Títulos que unas hojas usan para la fecha y otras para la hora («Fecha;Inicio;Fin»): lo dicen sus propias celdas.
EITHER = {"start": ("start", "inicio", "comienzo", "empieza", "desde", "entrada", "from"),
          "end": ("end", "fin", "final", "finalizacion", "termina", "hasta", "salida", "to")}
YES = ("true", "si", "yes", "1", "x", "verdadero")


def event_columns(rows: list[list[str]]) -> dict[str, int]:
    """Qué columna es cada dato de una lista de eventos."""
    titles = [_title(h) for h in rows[0]]

    def pick(names) -> int | None:
        return next((titles.index(n) for n in names if n in titles), None)

    col = {key: i for key, names in EV_TITLES.items() if (i := pick(names)) is not None}
    for side, names in EITHER.items():
        for i in (i for n in names for i, title in enumerate(titles) if title == n):
            values = [row[i] for row in rows[1:200] if i < len(row) and row[i].strip()]
            hours = sum(1 for v in values if parse_time(v) is not None)
            col.setdefault(f"{side}_time" if values and hours * 2 > len(values) else f"{side}_date", i)
    if "summary" not in col and "start_date" in col:
        # Sin un título conocido («Grupo», «Película»…): la primera columna de texto que no es otra cosa, o la descripción.
        free = [i for i, title in enumerate(titles) if title and i not in col.values()]
        words = [i for i in free if any(re.search(r"[^\W\d_]{2}", row[i]) for row in rows[1:200] if i < len(row))]
        found = words[0] if words else col.get("description")
        if found is not None:
            col["summary"] = found
    return col


def events_from_csv(ctx: ToolContext, path: Path) -> tuple[bytes, list[str]]:
    """El calendario y sus notas."""
    import icalendar

    o, t = ctx.options, _t(ctx)
    rows, _codec, _sep = read_csv(ctx, path, "auto")
    if not rows:
        raise ToolError(ErrorCode.CORRUPT_FILE, "agenda_empty")
    rows = rows[table_start(rows):]  # una lista de Excel suele llevar un título encima (D-380)
    col = event_columns(rows)
    if "summary" not in col or "start_date" not in col:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "ics_no_columns")
    template = _template_of_events(rows[0])
    order = o.formato_fecha
    if order == "auto":
        dates = (row[col[k]] for row in rows[1:] for k in ("start_date", "end_date") if k in col and col[k] < len(row))
        order = date_order(dates, "mes_dia" if template else "dia_mes")
    cal = icalendar.Calendar()
    cal.add("prodid", "-//conversor//csv-a-ics//ES")
    cal.add("version", "2.0")
    added = bad = bad_times = bad_ends = rules = 0
    for row in rows[1:]:
        def get(key):
            i = col.get(key)
            return unguard(row[i].strip()) if i is not None and i < len(row) else ""

        tz = zone_of(get("zone")) or ZoneInfo(o.zona)
        start_d, start_t = parse_date(get("start_date"), order, tz)
        if start_d is None:
            bad += 1
            continue
        first, last = parse_time_range(get("start_time"))
        start_t = first or start_t
        if get("start_time") and first is None:
            bad_times += 1  # «por la mañana»: sale de día completo, y se avisa
        end_d, end_t = parse_date(get("end_date"), order, tz)
        end_t = parse_time(get("end_time")) or end_t or last
        all_day = plain(get("all_day")) in YES or start_t is None
        if not all_day and end_t is None and (get("end_time") or get("end_date") and end_d is None):
            bad_ends += 1
        ev = icalendar.Event()
        ev.add("uid", f"{uuid.uuid4()}@conversor")
        ev.add("dtstamp", datetime.now(ZoneInfo("UTC")))
        ev.add("summary", get("summary") or "(sin título)")
        if all_day:
            last_day = max(start_d, end_d or start_d)
            if last_day > start_d and end_t == time(0, 0):
                last_day -= timedelta(days=1)  # Outlook exporta «hasta las 12:00:00 AM» del día siguiente
            ev.add("dtstart", start_d)
            ev.add("dtend", last_day + timedelta(days=1))
        else:
            start = datetime.combine(start_d, start_t, tz)
            if end_t:
                end = datetime.combine(end_d or start_d, end_t, tz)
            elif end_d and end_d > start_d:
                end = datetime.combine(end_d, time(23, 59), tz)  # solo la fecha: hasta el final de ese día
            else:
                end = start + timedelta(hours=1)
            if end_t is not None and end < start and (end_d or start_d) == start_d:
                end += timedelta(days=1)  # «de 22:00 a 02:00» o «de 16:00 a 24:00»: acaba al día siguiente
            ev.add("dtstart", start)
            ev.add("dtend", end if end > start else start + timedelta(hours=1))
        for key, prop in (("location", "location"), ("description", "description")):
            if get(key) and col[key] != col["summary"]:
                ev.add(prop, get(key))
        if get("categories"):
            ev.add("categories", [c.strip() for c in re.split(r"[;,]", get("categories")) if c.strip()])
        if plain(get("private")) in YES:
            ev.add("class", "PRIVATE")
        rules += bool(get("rule"))
        cal.add_component(ev)
        added += 1
        if added > MAX_ITEMS:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "agenda_too_many")
    if not added:
        raise ToolError(ErrorCode.CORRUPT_FILE, "agenda_empty")
    cal.add_missing_timezones()
    unused = [] if template else [h.strip() for i, h in enumerate(rows[0]) if h.strip() and i not in col.values()
                                  and any(i < len(row) and row[i].strip() for row in rows[1:])]
    notes = [t["events"].format(n=added)]
    notes += [t[key].format(n=n) for key, n in (("bad_dates", bad), ("bad_times", bad_times), ("bad_ends", bad_ends), ("once", rules)) if n]
    return cal.to_ical(), notes + _unused_note(t, unused)


def _template_of_events(header: list[str]) -> bool:
    """La plantilla de Google Calendar o de Outlook en inglés, que lleva las fechas como mes/día."""
    return bool({"start date", "subject"} & {h.strip().lower() for h in header})


# --- Herramientas -----------------------------------------------------------------------------------------------------


def _xlsx(rows: list[list], dst: Path, title: str) -> None:
    import openpyxl
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook(write_only=True)
    ws = wb.create_sheet(_safe_sheet_title(title, set()))  # «:» o «?» del nombre del archivo no valen en una hoja
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(rows[0]))}{len(rows)}"
    for i in range(len(rows[0])):  # con el ancho de siempre, una fecha se vería como «#####»
        widest = max(max(map(len, _csv_text(row[i]).split("\n"))) for row in rows[:500])
        ws.column_dimensions[get_column_letter(i + 1)].width = max(8, min(60, widest) + 2)
    bold = Font(bold=True)
    for r, row in enumerate(rows):
        cells = []
        for value in row:
            if isinstance(value, date) and value.year >= 1900:
                cell = WriteOnlyCell(ws, value=value)
                cell.number_format = "yyyy-mm-dd hh:mm" if isinstance(value, datetime) else "yyyy-mm-dd"
                cells.append(cell)
                continue
            value = _csv_text(value)
            cell = WriteOnlyCell(ws, value=ILLEGAL_CHARACTERS_RE.sub("", value)[:32_767] if value != "" else None)
            if value != "":
                cell.data_type = "s"  # nada se convierte en fórmula
            if r == 0:
                cell.font = bold
            cells.append(cell)
        ws.append(cells)
    wb.save(dst)


def run(ctx: ToolContext) -> list[dict]:
    t = _t(ctx)
    o = ctx.options
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        if inp.path.stat().st_size > MAX_DATA_BYTES:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "file_mb:>25")
        notes: list[str] = []
        if ctx.tool in ("vcf-a-csv", "vcf-a-excel"):
            contacts, photos = read_vcf(inp.path.read_bytes())
            capped = cap_entries(contacts)
            dropped = [0]
            rows = contact_rows(contacts, o.plantilla, ctx.locale, dropped)
            notes.append(t["contacts"].format(n=len(contacts)))
            if photos:
                notes.append(t["photos"].format(n=photos))
            if capped:
                notes.append(t["capped"].format(n=capped, max=MAX_PER_KIND))
            if dropped[0]:
                notes.append(t["dropped"].format(n=dropped[0]))
        elif ctx.tool in ("ics-a-csv", "ics-a-excel"):
            raw = inp.path.read_bytes()
            events = read_ics(raw)
            importing = o.plantilla in ("google", "outlook")
            zone = calendar_zone(raw, o.zona) if importing else declared_zone(raw)
            cancelled = sum(1 for ev in events if _text(ev, "STATUS").upper() == "CANCELLED") if importing else 0
            if 0 < cancelled < len(events):
                events = [ev for ev in events if _text(ev, "STATUS").upper() != "CANCELLED"]
                notes.append(t["cancelled"].format(n=cancelled))
            rows, recurring = event_rows(events, o.plantilla, ctx.locale, zone)
            notes.insert(0, t["events"].format(n=len(rows) - 1))
            if len(rows) == 1:
                raise ToolError(ErrorCode.CORRUPT_FILE, "agenda_empty")
            if len(events) > len(rows) - 1:
                notes.append(t["bad_events"].format(n=len(events) - len(rows) + 1))
            if recurring:
                notes.append(t["recurring"].format(n=recurring))
        elif ctx.tool == "csv-a-vcf":
            contacts, template, skipped, unused = contacts_from_csv(ctx, inp.path)
            if not contacts:
                raise ToolError(ErrorCode.CORRUPT_FILE, "agenda_empty")
            data = write_vcf(contacts)
            notes = [t["contacts"].format(n=len(contacts)),
                     t["template"].format(name=TEMPLATE_NAMES[template]) if template in TEMPLATE_NAMES else t["by_title"]]
            if skipped:
                notes.append(t["skipped_rows"].format(n=skipped))
            notes += _unused_note(t, unused)
            name = derived_name(inp.name, "", "vcf")
            dst = ctx.output(name)
            dst.write_bytes(data)
            outputs.append({"path": str(dst), "name": name, "note": " ".join(notes)})
            continue
        else:  # csv-a-ics
            data, notes = events_from_csv(ctx, inp.path)
            name = derived_name(inp.name, "", "ics")
            dst = ctx.output(name)
            dst.write_bytes(data)
            outputs.append({"path": str(dst), "name": name, "note": " ".join(notes)})
            continue
        if ctx.tool.endswith("excel"):
            name = derived_name(inp.name, "", "xlsx")
            dst = ctx.output(name)
            _xlsx(rows, dst, Path(inp.name).stem or "datos")
        else:
            name = derived_name(inp.name, "", "csv")
            dst = ctx.output(name)
            guarded = ([guard_formula(_csv_text(v)) for v in row] for row in rows)
            notes += _write_csv(dst, guarded, ",", "utf-8-bom", ctx)
        outputs.append({"path": str(dst), "name": name, "note": " ".join(notes)})
    return with_batch_zip(ctx, outputs, f"{ctx.tool}.zip")

