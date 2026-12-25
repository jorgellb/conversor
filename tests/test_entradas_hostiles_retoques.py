"""Los retoques de un libro de Excel y de un documento reconocido no se eternizan con un archivo hecho a mala idea: un XLSX de
50 KB con etiquetas sin cerrar ocupaba un proceso hasta su límite de 900 s. Se mide CPU, no reloj, y se corta a los pocos
segundos para que un fallo no bloquee la batería."""
from __future__ import annotations

import gc
import signal
import time
from pathlib import Path

import pytest
from billiard.exceptions import SoftTimeLimitExceeded

from tools.numeros import parse_amount
from tools.office import preparar, preparar_ods

SIZE = 200_000
LIMIT = 1.5  # segundos de CPU; lo normal son centésimas


class TooSlow(BaseException):
    """Hereda de BaseException para que no se la trague un `except Exception`."""


def cpu(work) -> float:
    """CPU que gasta `work`; si pasa del límite, se corta (las expresiones regulares atienden señales). Sin el recolector de
    basura: en la suite entera recorre un proceso de varios gigas, con parte en el disco, y eso no es cosa de `work`."""
    def stop(*_):
        raise TooSlow

    gc.disable()
    before = signal.signal(signal.SIGVTALRM, stop)
    signal.setitimer(signal.ITIMER_VIRTUAL, 2 * LIMIT)
    start = time.process_time()
    try:
        work()
    except TooSlow:
        pass
    except Exception:  # noqa: BLE001 - un XML sin pies ni cabeza puede dar error; aquí importa cuánto tarda
        pass
    finally:
        signal.setitimer(signal.ITIMER_VIRTUAL, 0)
        signal.signal(signal.SIGVTALRM, before)
        gc.enable()
    return time.process_time() - start


def many(piece: str) -> str:
    return piece * (SIZE // len(piece))


def sheet(head: str = "", cells: str = "", tail: str = "") -> bytes:
    return f'<worksheet xmlns="x">{head}<sheetData>{cells}</sheetData>{tail}</worksheet>'.encode()


STYLES = {
    "numFmts sin cerrar": many("<numFmts "), "numFmts abiertos": many("<numFmts>"), "cellXfs sin cerrar": many("<cellXfs>"),
    "cellStyleXfs sin cerrar": many("<cellStyleXfs a='1'>"), "comillas": many('<numFmt "'), "comillas mezcladas": many("<numFmt \"'"), "prefijo": "<" + many("a"),
    "corchetes": f'<numFmt formatCode="{many("[$")}"/>', "corchetes con guion": f'<numFmt formatCode="{many("[$-")}"/>',
    "cifras": f'<numFmt formatCode="[$-{many("0")}"/>', "espacios": f'<numFmt formatCode="0"{many(" ")}/>', "atributos": f'<numFmt formatCode="0"{many(" formatCode")}/>',
}


@pytest.mark.parametrize("name", STYLES)
def test_styles_in_linear_time(name):
    assert cpu(lambda: preparar.localize_styles(f"<styleSheet>{STYLES[name]}")) < LIMIT
    assert cpu(lambda: preparar.localize_chart(f"<c:chart>{STYLES[name]}{many('<c:formatCode>')}")) < LIMIT


SHEETS = {
    "colBreaks sin cerrar": sheet(tail=many("<colBreaks>")), "pageSetup con comillas": sheet(tail=many('<pageSetup "')), "sheetPr con comillas": sheet(head=many('<sheetPr "')),
    "vistas": sheet(tail=many("</customSheetViews")), "celdas sin referencia": sheet(cells=many('<c a="1" ')), "celda con mil referencias": sheet(cells=f"<c {many(chr(114) + '=' + chr(34) + 'A1' + chr(34) + ' ')}/>"),
    "columnas": sheet(head=many('<col min="1" max="16384" width="9"/>')), "pageSetup con espacios": sheet(tail=f'<pageSetup orientation="portrait"{many(" ")}/>'),
}


@pytest.mark.parametrize("name", SHEETS)
def test_sheets_in_linear_time(name):
    assert cpu(lambda: preparar.fit_sheet(SHEETS[name])) < LIMIT


TITLES = {
    "paneles": sheet(head=many("<pane ")), "vistas abiertas": sheet(head=many('<sheetView topLeftCell="A1">')), "filas sin número": sheet(cells=many("<row >")),
    "filtros": sheet(tail=many("<autoFilter ")), "panel enorme": sheet(head=f'<sheetView/><pane state="frozen" ySplit="{"9" * 300}" xSplit="{"9" * 300}"/>'),
}


@pytest.mark.parametrize("name", TITLES)
def test_titles_in_linear_time(name):
    assert cpu(lambda: preparar.sheet_titles(TITLES[name], None)) < LIMIT
    assert cpu(lambda: preparar._with_titles(many("<sheets>") + "</sheets>", {0: ("a", preparar.Titles((1, 1)))})) < LIMIT
    assert cpu(lambda: preparar._with_page_size("<w:document>" + many("<w:sectPr>"))) < LIMIT


def ods(head: str = "", rows: str = "<table:table-row/>", tail: str = "") -> str:
    return f'<office:spreadsheet><table:table table:name="a">{head}{rows}</table:table>{tail}</office:spreadsheet>'


ODS = {
    "tablas sin cerrar": "<office:spreadsheet>" + many('<table:table table:name="a">'), "estilos sin cerrar": many('<style:style style:family="table">') + ods(),
    "tablas": "<office:spreadsheet>" + many('<table:table table:name="a"><table:table-row/></table:table>'), "columnas": ods(many("<table:table-column/>")),
    "columnas con espacios": ods("<table:table-column" + many(" ")), "celdas": ods(rows="<table:table-row>" + many("<table:table-cell>")),
    "filas": ods(rows=many("<table:table-row>")), "dibujos": ods(tail=many('table:end-cell-address="')), "intervalos": ods(tail=many("<table:database-range ")),
    "zonas": ods().replace('name="a"', f'name="a" table:print-ranges="{many(".A1:")}"'), "repetidas": ods(f'<table:table-column table:number-columns-repeated="{"9" * 40}"/>'),
}


@pytest.mark.parametrize("name", ODS)
def test_ods_in_linear_time(name):
    styles = "<office:styles>" + many('<style:page-layout style:name="a">') + many("<number:date-style ")
    settings = many('<config:config-item-map-entry config:name="a">')
    assert cpu(lambda: preparar_ods.fit_pages(ODS[name], styles, settings, True)) < LIMIT
    assert cpu(lambda: preparar_ods.localize(styles, ("es", "ES"))) < LIMIT
    assert cpu(lambda: preparar_ods.language(many('<style:default-style style:family="table-cell"'), "es")) < LIMIT
    assert cpu(lambda: preparar_ods._general("<office:styles>" + many("<style:style "), ("es", "ES"))) < LIMIT


@pytest.mark.parametrize("drawing", ["<oneCellAnchor><col>1<", "<oneCellAnchor", "<oneCellAnchor>", "<to>  ", "<oneCellAnchor><col>1</col><ext a='1' ",
                                     '<xdr:oneCellAnchor><xdr:col>7</xdr:col><xdr:ext cx="99"/></xdr:oneCellAnchor>'])
def test_drawings_in_linear_time(drawing):
    columns = preparar.Columns(many('<col min="1" max="1" width="9"/><col min="9" max="9" width="9"/>'))
    assert cpu(lambda: preparar._drawing_edge(preparar._anchors(many(drawing)), columns)) < LIMIT


def test_a_drawing_shared_by_many_sheets_is_read_once(tmp_path, monkeypatch):
    import zipfile

    rel = "http://schemas.openxmlformats.org/package/2006/relationships"
    with zipfile.ZipFile(tmp_path / "a.xlsx", "w") as zf:
        zf.writestr("xl/workbook.xml", '<workbook xmlns:r="r">' + "".join(f'<sheet r:id="i{n}"/>' for n in range(9)) + "</workbook>")
        zf.writestr("xl/_rels/workbook.xml.rels", f'<Relationships xmlns="{rel}">' + "".join(
            f'<Relationship Id="i{n}" Type="t/worksheet" Target="worksheets/s{n}.xml"/>' for n in range(9)) + "</Relationships>")
        for n in range(9):
            zf.writestr(f"xl/worksheets/s{n}.xml", sheet(cells='<row><c r="B1"/></row>'))
            zf.writestr(f"xl/worksheets/_rels/s{n}.xml.rels", f'<Relationships xmlns="{rel}"><Relationship Id="d" Type="t/drawing" Target="../drawings/d.xml"/></Relationships>')
        zf.writestr("xl/drawings/d.xml", "<wsDr><twoCellAnchor><to><col>60</col></to></twoCellAnchor></wsDr>")
    read, real = [], preparar._anchors
    monkeypatch.setattr(preparar, "_anchors", lambda xml: read.append(1) or real(xml))
    out = preparar.prepare_xlsx(tmp_path / "a.xlsx", tmp_path / "b.xlsx", "es", True)
    with zipfile.ZipFile(out) as zf:
        assert len(read) == 1 and all(b'fitToWidth="3"' in zf.read(f"xl/worksheets/s{n}.xml") for n in range(9))


# --- Textos largos de un PDF ---

LONG = [many("."), many(". "), many(" "), many("1"), many("1 "), many("1."), many("a"), many("a1"), "a" + many(".") + "w", "1" + many(" ") + "x", "(" + many(" ") + "x",
        "a" + many(" ") + "x", "a " + many("1") + "x", "€" + many(" ") + "x", many("Infraestructura")]


@pytest.mark.parametrize("n", range(len(LONG)))
def test_long_texts_in_linear_time(n):
    pytest.importorskip("docling_core")
    from docling_core.types.doc import BoundingBox, DoclingDocument, ProvenanceItem, Size, TableCell, TableData

    from tools.convert.documento_docx import AMOUNT, index_entry
    from tools.convert.estructura import join_split_words
    from tools.convert.oficina import _totals

    text = LONG[n]
    assert cpu(lambda: [parse_amount(text, "es"), parse_amount(text, "en")]) < LIMIT
    assert cpu(lambda: [AMOUNT.match(text), index_entry(text), index_entry(text, table=True)]) < LIMIT
    doc = DoclingDocument(name="p")
    doc.add_page(page_no=1, size=Size(width=595, height=842))

    def prov(top):
        return ProvenanceItem(page_no=1, bbox=BoundingBox(l=50, t=top, r=500, b=top + 10), charspan=(0, 1))

    cells = [TableCell(text=text, start_row_offset_idx=0, end_row_offset_idx=1, start_col_offset_idx=c, end_col_offset_idx=c + 1,
                       bbox=BoundingBox(l=50 + 200 * c, t=100, r=150 + 200 * c, b=110)) for c in range(2)]
    table = doc.add_table(TableData(num_rows=1, num_cols=2, table_cells=cells), prov=prov(100))
    doc.add_text("text", text, prov=prov(115))

    class NoLetters:
        def lines(self, *_):
            return []

    assert cpu(lambda: [_totals(table, doc, "es"), join_split_words(doc, NoLetters())]) < LIMIT


def test_index_rows_are_still_read():
    pytest.importorskip("docling_core")
    from tools.convert.documento_docx import index_entry

    assert index_entry("1.1. Principales conclusiones" + "." * 60 + "3") == ("1.1. Principales conclusiones", "3")
    assert index_entry("Prólogo ........ xii") == ("Prólogo", "xii") and index_entry("Anexo ·········· 128") == ("Anexo", "128")
    assert index_entry("Resultados 7", table=True) == ("Resultados", "7") and index_entry("Resultados ... 7", table=True) == ("Resultados", "7")
    assert index_entry("Resultados 7") is None and index_entry("Continuará....") is None and index_entry("........ 7") is None and index_entry("Año 2025 12345") is None


# --- El límite de tiempo ---


def test_the_time_limit_is_not_swallowed(tmp_path, monkeypatch):
    """Celery corta el trabajo con una excepción que hereda de Exception: si un «sigue como estaba» se la queda, el trabajo
    continúa hasta que lo matan."""
    import zipfile

    def stop(*_, **__):
        raise SoftTimeLimitExceeded

    with zipfile.ZipFile(tmp_path / "a.xlsx", "w") as zf:
        zf.writestr("xl/styles.xml", "<styleSheet/>")
        zf.writestr("word/charts/chart1.xml", "<c/>")
    monkeypatch.setattr(preparar, "localize_styles", stop)
    monkeypatch.setattr(preparar, "localize_chart", stop)
    with pytest.raises(SoftTimeLimitExceeded):
        preparar.prepare_xlsx(tmp_path / "a.xlsx", tmp_path / "b.xlsx", "es", True)
    with pytest.raises(SoftTimeLimitExceeded):
        preparar.prepare_charts(tmp_path / "a.xlsx", tmp_path / "b.docx", "es")


def test_the_time_limit_reaches_the_document_fixes(tmp_path, monkeypatch):
    pytest.importorskip("docling_core")
    pdfium = pytest.importorskip("pypdfium2")
    import pikepdf
    from docling_core.types.doc import DoclingDocument

    from tools.convert import enderezar, estructura

    def stop(*_, **__):
        raise SoftTimeLimitExceeded

    src: Path = tmp_path / "a.pdf"
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(595, 842))
    pdf.save(src)
    monkeypatch.setattr(estructura, "separate_blocks", stop)
    with pytest.raises(SoftTimeLimitExceeded):
        estructura.improve(DoclingDocument(name="p"), src)
    monkeypatch.setattr(pdfium, "PdfDocument", stop)
    with pytest.raises(SoftTimeLimitExceeded):
        enderezar.straighten(src, tmp_path)
