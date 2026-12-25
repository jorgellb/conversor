"""F6-I (7.13, D-224): contactos y calendarios. 16.5: VCF → CSV → VCF conserva los contactos."""
from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest

from core.errors import ToolError
from contexto import make_ctx, run  # noqa: F401  (fixture)

pytest.importorskip("vobject")
pytest.importorskip("icalendar")

VCF = """BEGIN:VCARD
VERSION:3.0
N:Núñez;María;José;Dra.;
FN:Dra. María José Núñez
ORG:Clínica Sol
TITLE:Pediatra
EMAIL;TYPE=INTERNET,WORK:maria@clinica.example
EMAIL;TYPE=INTERNET,HOME:mjn@correo.example
TEL;TYPE=CELL:+34 600 111 222
TEL;TYPE=WORK:910 000 000
ADR;TYPE=WORK:;;Calle Mayor 1;Madrid;Madrid;28013;España
BDAY:1980-04-03
NOTE:Llamar por la tarde
CATEGORIES:Médicos,Familia
END:VCARD
BEGIN:VCARD
VERSION:2.1
N:Smith;John
FN:John Smith
TEL;HOME:+1 555 0100
EMAIL:=40john@example.com
PHOTO;ENCODING=BASE64;TYPE=JPEG:/9j/4AAQ
END:VCARD
BEGIN:VCARD
VERSION:4.0
FN:=HYPERLINK("http://x","pulsa")
EMAIL:raro@example.com
END:VCARD
"""


def _write(tmp_path: Path, name: str, data: str | bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(data.encode() if isinstance(data, str) else data)
    return path


def _key(cards):
    return sorted((c.name, sorted(v for _, v in c.emails), sorted(v.replace(" ", "") for _, v in c.phones), c.org) for c in cards)


@pytest.mark.parametrize("template", ["google", "outlook", "generico"])
def test_vcf_csv_vcf_round_trip_keeps_contacts(make_ctx, tmp_path, template):
    from tools.utils.agenda import read_vcf

    src = _write(tmp_path, "agenda.vcf", VCF)
    out = run("vcf-a-csv", make_ctx("vcf-a-csv", [src], {"plantilla": template}))
    assert out[0]["name"] == "agenda.csv" and out[0]["note"].startswith("3 contacto(s).") and "1 foto(s)" in out[0]["note"]
    csv_path = _write(tmp_path, f"agenda-{template}.csv", Path(out[0]["path"]).read_bytes())
    back = run("csv-a-vcf", make_ctx("csv-a-vcf", [csv_path]))
    original, _ = read_vcf(src.read_bytes())
    rebuilt, _ = read_vcf(Path(back[0]["path"]).read_bytes())
    def norm(cards):  # la propia plantilla no guarda el tratamiento en el nombre completo ni el segundo nombre en Outlook
        return sorted((sorted(v for _, v in c.emails), sorted(v.replace(" ", "") for _, v in c.phones), c.org) for c in cards)
    assert norm(rebuilt) == norm(original)
    assert {c.family for c in rebuilt} >= {"Núñez", "Smith"} or template == "generico"


def test_el_csv_de_leer_se_abre_en_un_excel_en_espanol_y_las_plantillas_van_con_comas(make_ctx, tmp_path):
    """D-443: el separador es de las columnas propias; Google y Outlook solo importan un CSV con comas."""
    vcf, ics = _write(tmp_path, "a.vcf", VCF), _write(tmp_path, "c.ics", ICS)
    for tool, src, own, template in (("vcf-a-csv", vcf, "generico", "google"), ("ics-a-csv", ics, "completo", "outlook")):
        mine, theirs = (Path(run(tool, make_ctx(tool, [src], {"plantilla": p, "separador": "punto_y_coma"}))[0]["path"]).read_text("utf-8-sig")
                        .splitlines()[0] for p in (own, template))
        assert mine.count(";") > 5 and "," not in mine
        assert theirs.count(",") > 5 and ";" not in theirs
    # Y vuelve a vCard igual.
    out = run("vcf-a-csv", make_ctx("vcf-a-csv", [vcf], {"plantilla": "generico", "separador": "punto_y_coma"}))
    assert "3 contacto(s)" in run("csv-a-vcf", make_ctx("csv-a-vcf", [_write(tmp_path, "v.csv", Path(out[0]["path"]).read_bytes())]))[0]["note"]


def test_google_columns_and_formula_guard(make_ctx, tmp_path):
    out = run("vcf-a-csv", make_ctx("vcf-a-csv", [_write(tmp_path, "a.vcf", VCF)]))
    rows = list(csv.reader(io.StringIO(Path(out[0]["path"]).read_bytes().decode("utf-8-sig"))))
    head = rows[0]
    first = dict(zip(head, rows[1]))
    assert first["First Name"] == "María" and first["Last Name"] == "Núñez" and first["Organization Name"] == "Clínica Sol"
    assert first["E-mail 1 - Label"] == "Work" and first["Phone 1 - Label"] == "Mobile" and first["Address 1 - City"] == "Madrid"
    assert "Médicos ::: Familia ::: * myContacts" == first["Labels"]
    assert rows[3][0].startswith("'=HYPERLINK")


def test_vcf_to_excel_outlook(make_ctx, tmp_path):
    import openpyxl

    out = run("vcf-a-excel", make_ctx("vcf-a-excel", [_write(tmp_path, "a.vcf", VCF)], {"plantilla": "outlook"}))
    ws = openpyxl.load_workbook(out[0]["path"]).active
    header = [c.value for c in ws[1]]
    row = dict(zip(header, [c.value for c in ws[2]]))
    assert row["Mobile Phone"] == "+34 600 111 222" and row["Business Phone"] == "910 000 000" and row["Business City"] == "Madrid"
    assert ws["A4"].data_type == "s"


ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//prueba//ES
BEGIN:VTIMEZONE
TZID:Europe/Madrid
BEGIN:STANDARD
DTSTART:19701025T030000
TZOFFSETFROM:+0200
TZOFFSETTO:+0100
RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU
END:STANDARD
BEGIN:DAYLIGHT
DTSTART:19700329T020000
TZOFFSETFROM:+0100
TZOFFSETTO:+0200
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU
END:DAYLIGHT
END:VTIMEZONE
BEGIN:VEVENT
UID:1@prueba
DTSTAMP:20261120T090000Z
DTSTART;TZID=Europe/Madrid:20261125T103000
DTEND;TZID=Europe/Madrid:20261125T113000
SUMMARY:Reunión de equipo
LOCATION:Sala 2
DESCRIPTION:Orden del día\\, punto 1
RRULE:FREQ=WEEKLY;COUNT=4
END:VEVENT
BEGIN:VEVENT
UID:2@prueba
DTSTAMP:20261120T090000Z
DTSTART;VALUE=DATE:20261208
DTEND;VALUE=DATE:20261209
SUMMARY:Festivo
END:VEVENT
END:VCALENDAR
"""


def test_ics_to_csv_full_and_google(make_ctx, tmp_path):
    src = _write(tmp_path, "cal.ics", ICS)
    out = run("ics-a-csv", make_ctx("ics-a-csv", [src]))
    rows = list(csv.reader(io.StringIO(Path(out[0]["path"]).read_bytes().decode("utf-8-sig"))))
    assert rows[1][:5] == ["Reunión de equipo", "2026-11-25 10:30", "2026-11-25 11:30", "no", "Europe/Madrid"]
    assert rows[1][6] == "Orden del día, punto 1" and rows[1][11] == "FREQ=WEEKLY;COUNT=4"
    assert rows[2][1:4] == ["2026-12-08", "2026-12-08", "sí"]  # el último día, no el siguiente (así lo guarda iCalendar)
    out = run("ics-a-csv", make_ctx("ics-a-csv", [src], {"plantilla": "google"}))
    rows = list(csv.reader(io.StringIO(Path(out[0]["path"]).read_bytes().decode("utf-8-sig"))))
    assert rows[0][:6] == ["Subject", "Start Date", "Start Time", "End Date", "End Time", "All Day Event"]
    assert rows[1][1:6] == ["11/25/2026", "10:30 AM", "11/25/2026", "11:30 AM", "False"]
    assert rows[2][1:6] == ["12/08/2026", "", "12/08/2026", "", "True"] and "1 evento(s) que se repiten" in out[0]["note"]


def test_ics_with_broken_dates_skips_only_those_events(make_ctx, tmp_path):
    """Una fecha imposible tiraba la conversión entera (D-282)."""
    events = [
        "UID:1\r\nSUMMARY:Imposible\r\nDTSTART:20250-9-95T090000Z",
        "UID:2\r\nSUMMARY:Mismo día\r\nDTSTART;VALUE=DATE:20261208\r\nDTEND;VALUE=DATE:20261208",
        "UID:3\r\nSUMMARY:Fin ilegible\r\nDTSTART:20261209T100000\r\nDTEND:ayer\r\nDURATION:PT30M",
        "UID:4\r\nSUMMARY:Repetida\r\nDTSTART:20261210T100000\r\nDTSTART:20261211T100000",
    ]
    body = "".join(f"BEGIN:VEVENT\r\n{e}\r\nEND:VEVENT\r\n" for e in events)
    src = _write(tmp_path, "roto.ics", f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n{body}END:VCALENDAR\r\n")
    for template in ("completo", "google"):
        out = run("ics-a-csv", make_ctx("ics-a-csv", [src], {"plantilla": template}))
        rows = list(csv.reader(io.StringIO(Path(out[0]["path"]).read_bytes().decode("utf-8-sig"))))
        assert [r[0] for r in rows[1:]] == ["Mismo día", "Fin ilegible", "Repetida"]
        assert "1 evento(s) sin una fecha de inicio válida" in out[0]["note"]
        if template == "google":
            assert rows[1][1:4] == ["12/08/2026", "", "12/08/2026"] and rows[2][1:5] == ["12/09/2026", "10:00 AM", "12/09/2026", "10:30 AM"]
    only = _write(tmp_path, "nada.ics", f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\n{events[0]}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
    with pytest.raises(ToolError) as err:
        run("ics-a-csv", make_ctx("ics-a-csv", [only]))
    assert err.value.code == "CORRUPT_FILE"


def test_csv_to_ics_and_back(make_ctx, tmp_path):
    import icalendar

    csv_es = "Asunto;Fecha inicio;Hora inicio;Fecha fin;Hora fin;Lugar\nDentista;03/04/2026;9:30;;10:15;Calle Luna\nVacaciones;10/08/2026;;14/08/2026;;\n;sin fecha;;;;\n"
    out = run("csv-a-ics", make_ctx("csv-a-ics", [_write(tmp_path, "citas.csv", csv_es)]))
    cal = icalendar.Calendar.from_ical(Path(out[0]["path"]).read_bytes())
    events = list(cal.walk("VEVENT"))
    assert [str(e["SUMMARY"]) for e in events] == ["Dentista", "Vacaciones"] and cal.walk("VTIMEZONE")
    start = events[0]["DTSTART"].dt
    assert (start.month, start.day, start.hour, start.minute, str(start.tzinfo)) == (4, 3, 9, 30, "Europe/Madrid")
    assert events[0]["DTEND"].dt.minute == 15 and str(events[1]["DTEND"].dt) == "2026-08-15"
    assert "1 fila(s) sin una fecha de inicio válida" in out[0]["note"]
    google = "Subject,Start Date,Start Time,End Date,End Time,All Day Event\nCall,03/04/2026,02:00 PM,03/04/2026,03:00 PM,False\n"
    out = run("csv-a-ics", make_ctx("csv-a-ics", [_write(tmp_path, "g.csv", google)], {"zona": "America/New_York"}))
    ev = icalendar.Calendar.from_ical(Path(out[0]["path"]).read_bytes()).walk("VEVENT")[0]
    assert (ev["DTSTART"].dt.month, ev["DTSTART"].dt.day, ev["DTSTART"].dt.hour) == (3, 4, 14)


def test_errors(make_ctx, tmp_path):
    with pytest.raises(ToolError) as err:
        run("csv-a-ics", make_ctx("csv-a-ics", [_write(tmp_path, "x.csv", "a,b\n1,2\n")]))
    assert err.value.detail == "ics_no_columns"
    with pytest.raises(ToolError) as err:
        run("vcf-a-csv", make_ctx("vcf-a-csv", [_write(tmp_path, "v.vcf", "hola\n")]))
    assert err.value.code == "CORRUPT_FILE"
    with pytest.raises(ToolError) as err:
        run("ics-a-excel", make_ctx("ics-a-excel", [_write(tmp_path, "v.ics", "BEGIN:VCALENDAR\nVERSION:2.0\nEND:VCALENDAR\n")]))
    assert err.value.detail == "agenda_empty"


def test_never_creates_an_ai_client():
    from core.ai import is_excluded
    from core.registry import load_registry

    for slug in ("vcf-a-csv", "csv-a-vcf", "vcf-a-excel", "ics-a-csv", "csv-a-ics", "ics-a-excel"):
        spec = load_registry().require(slug)
        assert is_excluded(spec.slug_es, spec.category)


def test_recurring_note_names_the_option_as_the_form_shows_it():
    # El aviso de repeticiones remite a la opción «Columnas» con su etiqueta real (no a una «Completa» que no existe).
    from tools.utils.agenda import NOTES
    from tools.utils.specs import IcsOptions

    field = IcsOptions.model_fields["plantilla"].json_schema_extra
    label = field["x-labels"]["completo"]
    assert f"«{field['x-title']['es']}», elige «{label['es']}»" in NOTES["es"]["recurring"]
    assert f"“{field['x-title']['en']}”, choose “{label['en']}”" in NOTES["en"]["recurring"]


# --- Archivos como los que exportan los programas de verdad --------------------------------------------------------------


def _table(out: list[dict]) -> list[dict]:
    """Las filas de un CSV como {título: valor}, sin las celdas vacías."""
    rows = list(csv.reader(io.StringIO(Path(out[0]["path"]).read_bytes().decode("utf-8-sig"))))
    return [{h: v for h, v in zip(rows[0], row) if v} for row in rows[1:]]


IPHONE = """BEGIN:VCARD
VERSION:3.0
N:García;María;;;
FN:María García
ORG:Hospital La Paz;Pediatría
item1.EMAIL;type=INTERNET;type=pref:mj@correo.example
item1.X-ABLabel:Consulta
TEL;type=IPHONE;type=CELL;type=VOICE;type=pref:+34600112233
TEL;type=HOME;type=FAX:910000000
item2.TEL:911111111
item2.X-ABLabel:Despacho
item3.TEL:922222222
item3.X-ABLabel:_$!<Main>!$_
ADR;type=WORK:Apartado 123;Planta 2;Castellana 261;Madrid;;28046;España
BDAY;X-APPLE-OMIT-YEAR=1604;value=date:1604-12-25
item4.X-ABDATE;type=pref:2010-06-12
item4.X-ABLabel:_$!<Anniversary>!$_
CATEGORIES:myContacts,Familia
NOTE:Primera
NOTE:Segunda
END:VCARD
BEGIN:VCARD
VERSION:3.0
N:;;;;
FN:Iberdrola
ORG:Iberdrola;
X-ABShowAs:COMPANY
BDAY:19700131
END:VCARD
"""


def test_iphone_card_keeps_labels_department_box_and_dates(make_ctx, tmp_path):
    person, company = _table(run("vcf-a-csv", make_ctx("vcf-a-csv", [_write(tmp_path, "i.vcf", IPHONE)])))
    assert (person["Organization Name"], person["Organization Department"]) == ("Hospital La Paz", "Pediatría")
    assert [person[f"Phone {i} - Label"] for i in range(1, 5)] == ["Mobile", "Home Fax", "Despacho", "Main"]
    assert person["E-mail 1 - Label"] == "Consulta" and person["Notes"] == "Primera\nSegunda"
    assert (person["Address 1 - Street"], person["Address 1 - Extended Address"], person["Address 1 - PO Box"]) == ("Castellana 261", "Planta 2", "Apartado 123")
    assert person["Birthday"] == "--12-25"  # Google pide --MM-DD si no hay año; el 1604 de iPhone quiere decir eso
    assert (person["Event 1 - Label"], person["Event 1 - Value"]) == ("Anniversary", "2010-06-12")
    assert person["Labels"] == "Familia ::: * myContacts"
    assert "First Name" not in company and company["Organization Name"] == "Iberdrola" and company["Birthday"] == "1970-01-31"


@pytest.mark.parametrize("template", ["google", "generico"])
def test_labels_and_types_survive_the_trip_through_a_table(make_ctx, tmp_path, template):
    from tools.utils.agenda import read_vcf

    out = run("vcf-a-csv", make_ctx("vcf-a-csv", [_write(tmp_path, "i.vcf", IPHONE)], {"plantilla": template}))
    back = run("csv-a-vcf", make_ctx("csv-a-vcf", [_write(tmp_path, "i.csv", Path(out[0]["path"]).read_bytes())]))
    text = Path(back[0]["path"]).read_text()
    (person, company), _ = read_vcf(text.encode())
    assert person.phones[0] == ("cell", "+34600112233") and person.department == "Pediatría" and person.birthday == "--12-25"
    assert "X-ABSHOWAS:COMPANY" in text and company.given == ""
    if template == "google":
        assert ("homefax", "910000000") in person.phones and ("Despacho", "911111111") in person.phones and "item2.X-ABLABEL:Despacho" in text
        assert person.events == [("Anniversary", "2010-06-12")] and person.addresses[0][1]["pobox"] == "Apartado 123"


def test_own_table_says_which_phone_is_the_mobile(make_ctx, tmp_path):
    vcf = "BEGIN:VCARD\nVERSION:3.0\nFN:Ana\nTEL;TYPE=CELL:+34 600 111 222\nTEL;TYPE=CELL:+34 600 111 333\nTEL;TYPE=WORK:910 000 000\nEND:VCARD\n"
    row, = _table(run("vcf-a-csv", make_ctx("vcf-a-csv", [_write(tmp_path, "a.vcf", vcf)], {"plantilla": "generico"})))
    # Dos teléfonos con «+» en una celda no son una fórmula: sin apóstrofo delante.
    assert row["Móvil"] == "+34 600 111 222; +34 600 111 333" and row["Teléfono del trabajo"] == "910 000 000"


def test_android_notes_do_not_leave_carriage_returns(make_ctx, tmp_path):
    import openpyxl

    vcf = ("BEGIN:VCARD\r\nVERSION:2.1\r\nN:;Taller;;;\r\nTEL;X-Taller:955555555\r\n"
           "TEL;X-CUSTOM(CHARSET=UTF-8,ENCODING=QUOTED-PRINTABLE,=4E=C3=A1=75=74=69=63=6F):600\r\n"
           "NOTE;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:Uno=0D=0ADos\r\nEND:VCARD\r\n")
    out = run("vcf-a-excel", make_ctx("vcf-a-excel", [_write(tmp_path, "a.vcf", vcf)]))
    ws = openpyxl.load_workbook(out[0]["path"]).active
    row = {h.value: v.value for h, v in zip(ws[1], ws[2])}
    assert row["Notes"] == "Uno\nDos"  # el retorno de carro se veía en Excel como «_x000D_»
    assert (row["Phone 1 - Label"], row["Phone 2 - Label"]) == ("Taller", "Náutico")


def test_spanish_spreadsheet_of_contacts(make_ctx, tmp_path):
    from tools.utils.agenda import read_vcf

    sheet = ("Apellidos y nombre;Móvil;Tel. fijo;Tfno. empresa;E-mail;Domicilio;C.P.;Población;Provincia;F. nacimiento;Observaciones;DNI\n"
             "Núñez García, María;600 111 222 / 600 333 444;91/555 11 22;912223344;maria@x.example, m@y.example;C/ Mayor, 1;28013;Madrid;Madrid;"
             "03/04/80;Llamar;1234Z\nPérez, Juan;;;;juan@x.example;;;;;15/12/1975;;\n")
    out = run("csv-a-vcf", make_ctx("csv-a-vcf", [_write(tmp_path, "h.csv", sheet.encode("cp1252"))]))
    (maria, juan), _ = read_vcf(Path(out[0]["path"]).read_bytes())
    assert (maria.given, maria.family, maria.full) == ("María", "Núñez García", "María Núñez García")
    assert maria.phones == [("cell", "600 111 222"), ("cell", "600 333 444"), ("home", "91/555 11 22"), ("work", "912223344")]
    assert [v for _, v in maria.emails] == ["maria@x.example", "m@y.example"] and maria.note == "Llamar"
    assert maria.addresses[0][1] == {"street": "C/ Mayor, 1", "city": "Madrid", "region": "Madrid", "code": "28013", "country": ""}
    assert (maria.birthday, juan.birthday) == ("1980-04-03", "1975-12-15")
    assert "Columnas que no se han usado: «DNI»" in out[0]["note"]


def test_full_name_alone_is_not_an_empty_name(make_ctx, tmp_path):
    out = run("csv-a-vcf", make_ctx("csv-a-vcf", [_write(tmp_path, "h.csv", "Nombre completo;Teléfono\nMaría Núñez;600111222.0\n")]))
    text = Path(out[0]["path"]).read_text()
    assert "N:;María Núñez;;;" in text and "FN:María Núñez" in text and ":600111222\n" in text.replace("\r", "")


def test_google_and_outlook_exports_keep_types_and_dates(make_ctx, tmp_path):
    from tools.utils.agenda import read_vcf

    google = ("Name,Given Name,Family Name,Group Membership,E-mail 1 - Type,E-mail 1 - Value,Phone 1 - Type,Phone 1 - Value,Phone 2 - Type,"
              "Phone 2 - Value,Organization 1 - Name,Organization 1 - Department\n"
              "Ana Ruiz,Ana,Ruiz,* myContacts ::: Familia,* Home,ana@x.example,Mobile,600111222,Home Fax,911,Taller,Chapa\n")
    out = run("csv-a-vcf", make_ctx("csv-a-vcf", [_write(tmp_path, "g.csv", google)]))
    (ana,), _ = read_vcf(Path(out[0]["path"]).read_bytes())
    assert ana.phones == [("cell", "600111222"), ("homefax", "911")] and ana.emails == [("home", "ana@x.example")]
    assert (ana.org, ana.department, ana.categories) == ("Taller", "Chapa", ["Familia"])
    outlook = ('"First Name","Last Name","Company","Department","Business Street","Business Street 2","Business City","Mobile Phone",'
               '"Company Main Phone","Birthday","E-mail Address","E-mail Type","E-mail Display Name"\n'
               '"Juan","Pérez","ACME","Ventas","C/ Sol, 5","Planta 3","Madrid","600","900","0/0/00","juan@acme.example","SMTP","Juan (juan@acme.example)"\n'
               '"Eva","Gil","","","","","","601","","12/25/1980","eva@acme.example","SMTP",""\n')
    out = run("csv-a-vcf", make_ctx("csv-a-vcf", [_write(tmp_path, "o.csv", outlook)]))
    text = Path(out[0]["path"]).read_text()
    (juan, eva), _ = read_vcf(text.encode())
    assert "0/0/00" not in text and (juan.birthday, eva.birthday) == ("", "1980-12-25")  # el «0/0/00» de Outlook es ninguna fecha
    assert juan.department == "Ventas" and juan.addresses[0][1]["extended"] == "Planta 3" and ("main", "900") in juan.phones


GOOGLE_ICS = """BEGIN:VCALENDAR
VERSION:2.0
X-WR-TIMEZONE:Europe/Madrid
BEGIN:VEVENT
UID:1
SUMMARY:Reunión
DTSTART:20260610T073000Z
DTEND:20260610T083000Z
DESCRIPTION:<p>Orden del día:</p><ul><li>Uno&nbsp\\;y</li><li>Dos</li></ul><a href="https://e.example/d">Acta</a>
CATEGORIES:Trabajo
CATEGORIES:Cliente,VIP
STATUS:CONFIRMED
END:VEVENT
BEGIN:VEVENT
UID:2
SUMMARY:Vacaciones
DTSTART;VALUE=DATE:20260803
DTEND;VALUE=DATE:20260815
END:VEVENT
BEGIN:VEVENT
UID:3
SUMMARY:Anulada
DTSTART:20260611T070000Z
DTEND:20260611T080000Z
STATUS:CANCELLED
END:VEVENT
END:VCALENDAR
"""


def test_google_calendar_export_reads_like_the_calendar(make_ctx, tmp_path):
    src = _write(tmp_path, "g.ics", GOOGLE_ICS)
    out = run("ics-a-csv", make_ctx("ics-a-csv", [src]))
    meeting, holidays, _cancelled = _table(out)
    # Google exporta en UTC todo lo que no se repite: a las 9:30 de Madrid, no a las 7:30.
    assert (meeting["Inicio"], meeting["Fin"], meeting["Zona horaria"]) == ("2026-06-10 09:30", "2026-06-10 10:30", "Europe/Madrid")
    assert meeting["Categorías"] == "Trabajo, Cliente, VIP"  # salía «vCategory([vText(b'Trabajo')]…»
    assert meeting["Descripción"] == "Orden del día:\n\n- Uno y\n- Dos\nActa (https://e.example/d)"
    assert (holidays["Inicio"], holidays["Fin"]) == ("2026-08-03", "2026-08-14")
    back = Path(run("csv-a-ics", make_ctx("csv-a-ics", [_write(tmp_path, "g.csv", Path(out[0]["path"]).read_bytes())], {"zona": "America/Bogota"}))[0]["path"])
    text = back.read_text()
    assert "DTSTART;TZID=Europe/Madrid:20260610T093000" in text  # la hora, en la zona de su columna y no en la de la opción
    assert "DTEND;VALUE=DATE:20260815" in text  # cada ida y vuelta alargaba un día los eventos de día completo
    for template in ("google", "outlook"):
        out = run("ics-a-csv", make_ctx("ics-a-csv", [src], {"plantilla": template}))
        assert [r["Subject"] for r in _table(out)] == ["Reunión", "Vacaciones"] and "1 evento(s) cancelados" in out[0]["note"]


def test_outlook_time_zone_has_a_name(make_ctx, tmp_path):
    ics = ICS.replace("TZID=Europe/Madrid", 'TZID="Romance Standard Time"').replace("TZID:Europe/Madrid", "TZID:Romance Standard Time")
    row = _table(run("ics-a-csv", make_ctx("ics-a-csv", [_write(tmp_path, "o.ics", ics)])))[0]
    assert (row["Inicio"], row["Zona horaria"]) == ("2026-11-25 10:30", "Europe/Madrid")  # salía «<tzicalvtz 'Romance…'>»
    name = "(UTC+01:00) Brussels\\, Madrid"
    ics = ICS.replace("TZID=Europe/Madrid", 'TZID="(UTC+01:00) Brussels, Madrid"').replace("TZID:Europe/Madrid", f"TZID:{name}")
    row = _table(run("ics-a-csv", make_ctx("ics-a-csv", [_write(tmp_path, "o.ics", ics)])))[0]
    assert (row["Inicio"], row["Zona horaria"]) == ("2026-11-25 10:30", "(UTC+01:00) Brussels, Madrid")


def test_exchange_all_day_events(make_ctx, tmp_path):
    ics = ("BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:1\nSUMMARY:Feria\nDTSTART:20260803T000000\nDTEND:20260805T000000\n"
           "X-MICROSOFT-CDO-ALLDAYEVENT:TRUE\nEND:VEVENT\nEND:VCALENDAR\n")
    row, = _table(run("ics-a-csv", make_ctx("ics-a-csv", [_write(tmp_path, "x.ics", ics)])))
    assert (row["Inicio"], row["Fin"], row["Todo el día"]) == ("2026-08-03", "2026-08-04", "sí")


def test_events_in_excel_have_real_dates(make_ctx, tmp_path):
    import datetime as dt

    import openpyxl

    out = run("ics-a-excel", make_ctx("ics-a-excel", [_write(tmp_path, "g.ics", GOOGLE_ICS)]))
    ws = openpyxl.load_workbook(out[0]["path"]).active
    assert ws["B2"].value == dt.datetime(2026, 6, 10, 9, 30) and ws["C2"].value - ws["B2"].value == dt.timedelta(hours=1)
    assert ws["B3"].is_date and ws["B3"].number_format == "yyyy-mm-dd" and ws.auto_filter.ref == "A1:M4"
    assert ws.column_dimensions["B"].width >= 16  # más estrecha, Excel enseña «#####»


def _events(out: list[dict]) -> list[tuple]:
    import icalendar

    events = icalendar.Calendar.from_ical(Path(out[0]["path"]).read_bytes()).walk("VEVENT")
    return [(str(e["SUMMARY"]), str(e["DTSTART"].dt)[:16], str(e["DTEND"].dt)[:16]) for e in events]


@pytest.mark.parametrize("sheet,expected", [
    # Las columnas en inglés dicen mes/día, pero un 25 no puede ser un mes: antes «03/01» era en silencio el 1 de marzo.
    ("Subject,Start Date,Start Time,End Time\nA,25/12/2026,9:00,10:00\nB,03/01/2027,9:00,10:00\n",
     [("A", "2026-12-25 09:00", "2026-12-25 10:00"), ("B", "2027-01-03 09:00", "2027-01-03 10:00")]),
    ("Asunto;Fecha;Hora\nA;12/25/2026;9:00 AM\n", [("A", "2026-12-25 09:00", "2026-12-25 10:00")]),
    # Horas como se escriben en España, y «Inicio» y «Fin» que son horas porque ya hay una fecha.
    ("Actividad;Día;Inicio;Fin\nA;3 de abril de 2026;9:30 h;11h\nB;03-abr-26;17;24:00\nC;viernes, 3 de abril de 2026;5 pm;6 p. m.\n",
     [("A", "2026-04-03 09:30", "2026-04-03 11:00"), ("B", "2026-04-03 17:00", "2026-04-04 00:00"), ("C", "2026-04-03 17:00", "2026-04-03 18:00")]),
    ("Clase;Fecha;Horario\nA;2026/04/03;9:30-11:00\nB;2026/04/03;de 9 a 11\n",
     [("A", "2026-04-03 09:30", "2026-04-03 11:00"), ("B", "2026-04-03 09:00", "2026-04-03 11:00")]),
    ("Título;Inicio;Fin\nA;2026-04-03T07:30:00Z;2026-04-03T08:30:00Z\nB;03/04/2026 9:00;05/04/2026\n",
     [("A", "2026-04-03 09:30", "2026-04-03 10:30"), ("B", "2026-04-03 09:00", "2026-04-05 23:59")]),
    # Outlook en español, y su día completo, que llega hasta la medianoche del día siguiente.
    ("Asunto;Fecha de comienzo;Comienzo;Fecha de finalización;Finalización;Todo el día\nA;3/4/2026;0:00:00;4/4/2026;0:00:00;Verdadero\n"
     "B;3/4/2026;9:30:00;3/4/2026;10:30:00;Falso\n", [("A", "2026-04-03", "2026-04-04"), ("B", "2026-04-03 09:30", "2026-04-03 10:30")]),
    ("Grupo;Fecha;Hora\nLos Planetas;03/04/2026;22:00\n", [("Los Planetas", "2026-04-03 22:00", "2026-04-03 23:00")]),
])
def test_event_lists_as_people_write_them(make_ctx, tmp_path, sheet, expected):
    assert _events(run("csv-a-ics", make_ctx("csv-a-ics", [_write(tmp_path, "e.csv", sheet)]))) == expected


def test_event_list_says_what_it_leaves_out(make_ctx, tmp_path):
    sheet = "Título;Fecha;Hora;Hora fin;Profesor;Repetición\nA;03/04/2026;9:00;tarde;Eva;FREQ=WEEKLY\nB;pronto;9:00;;;\n"
    note = run("csv-a-ics", make_ctx("csv-a-ics", [_write(tmp_path, "e.csv", sheet)]))[0]["note"]
    assert "«Profesor»" in note and "1 evento(s) con una hora de fin que no se entiende" in note
    assert "1 evento(s) con regla de repetición" in note and "1 fila(s) sin una fecha" in note


@pytest.mark.parametrize("text,order,expected", [
    ("mar 03/04/2026", "dia_mes", "2026-04-03"), ("mar 3, 2026", "dia_mes", "2026-03-03"), ("4/3/2026 12:00:00 AM", "mes_dia", "2026-04-03"),
    ("31/02/2026", "dia_mes", "None"), ("20260403", "dia_mes", "2026-04-03"), ("202604031", "dia_mes", "None"), ("1604", "dia_mes", "None"),
    ("a" * 100_000, "dia_mes", "None"),
])
def test_dates_never_guess(text, order, expected):
    from tools.utils.fechas import parse_date

    assert str(parse_date(text, order)[0]) == expected
