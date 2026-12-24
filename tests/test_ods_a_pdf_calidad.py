"""Un ODS sale en el PDF como en el Calc de quien lo hizo: con sus números y fechas, y sin columnas en hojas sueltas."""
from __future__ import annotations

import datetime as dt
import re
import shutil
import zipfile
from pathlib import Path

import pytest
from openpyxl import Workbook
from contexto import make_ctx  # noqa: F401  (fixture)

from tools.office.preparar_ods import prepare_ods

needs_soffice = pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice no instalado")

STYLES = """<office:document-styles><office:styles><style:default-style style:family="table-cell"><style:text-properties fo:language="{lang}" fo:country="{country}"/>
</style:default-style><number:number-style style:name="N4"><number:number number:decimal-places="2" number:grouping="true"/></number:number-style>
<style:style style:name="Default" style:family="table-cell"/></office:styles><office:automatic-styles><style:page-layout style:name="pm1">
<style:page-layout-properties style:writing-mode="lr-tb"{page}/><style:header-style/></style:page-layout></office:automatic-styles>
<office:master-styles><style:master-page style:name="Default" style:page-layout-name="pm1"><style:header><text:p>Pág.</text:p></style:header></style:master-page>
</office:master-styles></office:document-styles>"""
CONTENT = """<office:document-content><office:automatic-styles><style:style style:name="co1" style:family="table-column">
<style:table-column-properties style:column-width="3cm"/></style:style><style:style style:name="co2" style:family="table-column">
<style:table-column-properties fo:break-before="page" style:column-width="3cm"/></style:style>
<style:style style:name="ta1" style:family="table" style:master-page-name="Default"><style:table-properties table:display="true"/></style:style>
<number:date-style style:name="N36" number:automatic-order="true"><number:day/></number:date-style>
<number:date-style style:name="N37" number:language="fr" number:country="FR"><number:day/></number:date-style></office:automatic-styles>
<office:body><office:spreadsheet>{tables}{after}</office:spreadsheet></office:body></office:document-content>"""
SETTINGS = """<config:config-item-map-entry><config:config-item-map-named config:name="Tables"><config:config-item-map-entry config:name="{name}">
<config:config-item config:name="HorizontalSplitMode" config:type="short">{mode}</config:config-item><config:config-item config:name="VerticalSplitMode" config:type="short">{mode}</config:config-item>
<config:config-item config:name="HorizontalSplitPosition" config:type="int">{cols}</config:config-item><config:config-item config:name="VerticalSplitPosition" config:type="int">{rows}</config:config-item>
</config:config-item-map-entry></config:config-item-map-named></config:config-item-map-entry>"""


def _table(columns: int = 12, name: str = "Hoja1", attrs: str = "", cols: str | None = None) -> str:
    row = "<table:table-row>" + "<table:table-cell><text:p>dato</text:p></table:table-cell>" * columns + '<table:table-cell table:number-columns-repeated="1000"/></table:table-row>'
    cols = cols if cols is not None else f'<table:table-column table:style-name="co1" table:number-columns-repeated="{columns}"/>'
    return f'<table:table table:name="{name}" table:style-name="ta1"{attrs}>{cols}{row * 4}</table:table>'


def _ods(path: Path, tables: str, after: str = "", settings: str = "", page: str = "", lang: str = "es", country: str = "ES") -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
        zf.writestr("styles.xml", STYLES.format(page=page, lang=lang, country=country))
        zf.writestr("content.xml", CONTENT.format(tables=tables, after=after))
        zf.writestr("settings.xml", settings)
        zf.writestr("Object 1/content.xml", '<number:number-style style:name="N1"></number:number-style>')
    return path


@pytest.fixture
def prepare(tmp_path):
    def go(tables: str, fit: bool = True, paged: bool = True, locale: str = "es", **kw) -> tuple[str, str, zipfile.ZipFile]:
        out = prepare_ods(_ods(tmp_path / "a.ods", tables, **kw), tmp_path / "b.ods", locale, fit, paged)
        zf = zipfile.ZipFile(out)
        return zf.read("content.xml").decode(), zf.read("styles.xml").decode(), zf

    return go


def _tag(xml: str, start: str) -> str:
    return re.search(rf"<{start}[^<>]*>", xml)[0]


def test_formats_use_the_documents_language(prepare):
    content, styles, zf = prepare(_table(2), lang="es", country="MX")
    assert 'number:language="es" number:country="MX"' in _tag(content, 'number:date-style style:name="N36"')
    assert 'number:language="fr"' in _tag(content, 'number:date-style style:name="N37"') and "MX" not in _tag(content, 'number:date-style style:name="N37"')
    assert 'number:country="MX"' in _tag(styles, 'number:number-style style:name="N4"')
    assert 'style:data-style-name="ConversorGeneral"' in _tag(styles, 'style:style style:name="Default"')
    assert 'number:country="MX"' in zf.read("Object 1/content.xml").decode()  # los ejes de un gráfico
    assert 'number:country="DE"' in prepare(_table(2), locale="en", lang="de", country="DE")[1]
    assert 'number:country="ES"' in prepare(_table(2), lang="zxx", country="none")[1]  # no dice ninguno
    assert 'number:country="ES"' not in prepare(_table(2), locale="en", lang="zxx", country="none")[1]


def test_wide_sheets_fit_and_the_others_are_not_touched(prepare):
    content, styles, _ = prepare(_table(12) + _table(3, "Hoja2"))
    first, second = re.findall(r"<table:table [^<>]*>", content)
    assert 'table:style-name="ConversorAjuste0"' in first and 'table:style-name="ta1"' in second
    assert 'style:master-page-name="ConversorAjuste0"' in _tag(content, 'style:style style:family="table" style:name="ConversorAjuste0"')
    layout = re.findall(r"<style:page-layout-properties[^<>]*>", styles)
    assert len(layout) == 2 and "scale-to" not in layout[0]
    assert 'style:scale-to-X="1"' in layout[1] and 'style:print-orientation="landscape"' in layout[1] and 'fo:page-width="841.90pt"' in layout[1]
    assert styles.count("Pág.") == 2 and 'style:page-layout-name="ConversorAjuste0"' in styles
    assert 'style:scale-to-X="2"' in prepare(_table(20))[1]


@pytest.mark.parametrize("own", [
    {"page": ' style:scale-to="80%"'}, {"page": ' style:scale-to-pages="1"'}, {"page": ' style:scale-to-X="1"'}, {"fit": False}, {"paged": False},
    {"tables": _table(12, cols='<table:table-column table:style-name="co1"/><table:table-column table:style-name="co2" table:number-columns-repeated="11"/>')},
    {"tables": _table(12, attrs=' table:print-ranges="Hoja1.A1:Hoja1.C4"')},
])
def test_the_sheets_own_page_setup_is_kept(prepare, own):
    content, styles, _ = prepare(**{"tables": _table(12), **own})
    assert "ConversorAjuste" not in content + styles


def test_frozen_and_filtered_headers_are_repeated(prepare):
    frozen = SETTINGS.format(name="Hoja1", mode=2, cols=2, rows=1)
    content, _, _ = prepare(_table(20), settings=frozen)
    assert content.count("<table:table-header-rows>") == 1 and content.index("<table:table-header-rows><table:table-row>") < content.index("</table:table-header-rows>")
    header = re.search(r"<table:table-header-columns>(.*?)</table:table-header-columns>(.*?)<table:table-header-rows>", content, re.S)
    assert 'number-columns-repeated="2"' in header[1] and 'number-columns-repeated="18"' in header[2]  # el tramo de 20 se parte en dos
    database = '<table:database-ranges><table:database-range table:name="x" table:target-range-address="Hoja1.A2:Hoja1.T4"{}/></table:database-ranges>'
    content, _, _ = prepare(_table(20), after=database.format(""))
    assert content.index("</table:table-row>") < content.index("<table:table-header-rows>")
    for nothing in ({"settings": SETTINGS.format(name="Hoja1", mode=1, cols=2, rows=1)}, {"settings": SETTINGS.format(name="Otra", mode=2, cols=2, rows=1)},
                    {"after": database.format(' table:contains-header="false"')}, {"settings": frozen, "paged": False}):
        assert "table-header" not in prepare(_table(20), **nothing)[0]
    own = _table(20).replace("<table:table-row>", "<table:table-header-rows><table:table-row>", 1).replace("</table:table-row>", "</table:table-row></table:table-header-rows>", 1)
    assert prepare(own, settings=frozen)[0].count("<table:table-header-rows>") == 1


def test_a_strange_file_is_converted_as_before(tmp_path):
    src = tmp_path / "raro.ods"
    with zipfile.ZipFile(src, "w") as zf:
        zf.writestr("content.xml", b"\xff\xfe")
    assert prepare_ods(src, tmp_path / "b.ods", "es", True) == src


@needs_soffice
def test_a_real_calc_sheet(make_ctx, tmp_path):  # noqa: F811
    """Con LibreOffice de verdad, que en el worker arranca en inglés como el de Gotenberg."""
    import pypdfium2 as pdfium

    from tools.office.hojas import libreoffice

    book = tmp_path / "ventas.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append([f"Columna {n}" for n in range(1, 15)])
    for _ in range(120):
        ws.append([dt.date(2026, 12, 5), 1234.5, 1234.5, *["dato"] * 10, "última"])
    for row in ws.iter_rows(min_row=2):
        row[0].number_format, row[1].number_format = "dd/mm/yyyy", '#,##0.00 "€"'
    ws.auto_filter.ref = "A1:N121"
    ws.column_dimensions["A"].width = ws.column_dimensions["B"].width = 14
    wb.save(book)
    ctx = make_ctx("ods-a-pdf", [book])
    ctx.work.mkdir(parents=True, exist_ok=True)
    made = libreoffice(ctx, book, "ods:calc8")
    src = tmp_path / "calc.ods"  # el idioma, como lo deja un Calc en español
    with zipfile.ZipFile(made) as zf, zipfile.ZipFile(src, "w") as out:
        for info in zf.infolist():
            data = zf.read(info)
            if info.filename == "styles.xml":
                data = re.sub(rb'fo:language="\w+" fo:country="\w+"', b'fo:language="es" fo:country="ES"', data)
            out.writestr(info, data)
    doc = pdfium.PdfDocument(libreoffice(ctx, prepare_ods(src, ctx.work / "listo.ods", "es", True), "pdf"))
    texts = [page.get_textpage().get_text_range() for page in doc]
    assert len(doc) > 1 and all("Columna 1" in t and "Columna 14" in t and "última" in t for t in texts)
    assert "05/12/2026" in texts[0] and "1.234,50 €" in texts[0] and "1234,5" in texts[0]
