"""Los gráficos de Office 2007 callan lo que está apagado: al unirlos con archivos más nuevos hay que escribirlo (D-481)."""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

import docx
import openpyxl
import pytest
from contexto import make_ctx, run  # noqa: F401  (fixture)
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import parse_xml
from lxml import etree
from openpyxl.chart import BarChart, Reference

from tools.office.opc import spell_out_chart

pptx = pytest.importorskip("pptx")
from pptx.chart.data import CategoryChartData  # noqa: E402
from pptx.enum.chart import XL_CHART_TYPE  # noqa: E402
from pptx.util import Inches  # noqa: E402

C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
TYPE = "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"
# Como lo guarda PowerPoint 2007: solo dice que se ven los valores.
OLD_CHART = f"""<c:chartSpace xmlns:c="{C}"><c:lang val="es-ES"/><c:chart><c:title><c:layout/></c:title><c:plotArea><c:layout/>
<c:barChart><c:barDir val="col"/><c:grouping val="clustered"/><c:ser><c:idx val="0"/><c:order val="0"/>
<c:dLbls><c:dLbl><c:idx val="1"/><c:delete val="1"/></c:dLbl><c:showVal val="1"/></c:dLbls>
<c:cat><c:strLit><c:ptCount val="1"/><c:pt idx="0"><c:v>a</c:v></c:pt></c:strLit></c:cat>
<c:val><c:numLit><c:ptCount val="1"/><c:pt idx="0"><c:v>-3</c:v></c:pt></c:numLit></c:val></c:ser><c:axId val="1"/><c:axId val="2"/></c:barChart>
<c:catAx><c:axId val="1"/><c:scaling><c:orientation val="minMax"/></c:scaling><c:axPos val="b"/><c:tickLblPos val="nextTo"/><c:crossAx val="2"/>
<c:crosses val="autoZero"/><c:lblAlgn val="ctr"/></c:catAx>
<c:valAx><c:axId val="2"/><c:scaling/><c:axPos val="l"/><c:crossAx val="1"/></c:valAx></c:plotArea>
<c:legend><c:legendPos val="r"/></c:legend><c:plotVisOnly val="1"/></c:chart></c:chartSpace>"""


def _said(root, path: str) -> dict[str, str]:
    """Los datos sueltos de un elemento, en su orden."""
    return {etree.QName(e).localname: e.get("val") for e in root.find(".//" + "/".join(f"{{{C}}}{n}" for n in path.split("/"))) if e.get("val")}


def test_what_an_old_chart_does_not_say_is_no():
    root = etree.fromstring(OLD_CHART)
    spell_out_chart(root)
    assert list(_said(root, "ser/dLbls").items()) == [("showLegendKey", "0"), ("showVal", "1"), ("showCatName", "0"), ("showSerName", "0"),
                                                      ("showPercent", "0"), ("showBubbleSize", "0")]
    assert _said(root, "dLbl") == {"idx": "1", "delete": "1"}, "una etiqueta quitada no dice nada más"
    assert list(_said(root, "barChart/ser").items()) == [("idx", "0"), ("order", "0"), ("invertIfNegative", "0")]
    assert _said(root, "barChart")["varyColors"] == "0"
    assert list(_said(root, "catAx")) == ["axId", "delete", "axPos", "majorTickMark", "minorTickMark", "tickLblPos", "crossAx", "crosses",
                                          "auto", "lblAlgn", "noMultiLvlLbl"]
    assert _said(root, "chart") == {"autoTitleDeleted": "0", "plotVisOnly": "1", "dispBlanksAs": "gap"}
    assert _said(root, "title") == {"overlay": "0"} and _said(root, "legend") == {"legendPos": "r", "overlay": "0"}
    once = etree.tostring(root)
    spell_out_chart(root)
    assert etree.tostring(root) == once, "lo que ya está dicho no se toca"


def _patched(path: Path, version: str, silent: bool) -> Path:
    """El mismo archivo guardado por otra versión de Office y, si calla, con el gráfico de 2007."""
    with zipfile.ZipFile(path) as zf:
        parts = {i.filename: zf.read(i) for i in zf.infolist()}
    app = parts["docProps/app.xml"].decode()
    parts["docProps/app.xml"] = re.sub(r"<AppVersion>[^<]*", f"<AppVersion>{version}", app).encode()
    for name in [n for n in parts if re.search(r"/charts/chart\w*\.xml$", n) and silent]:
        parts[name] = re.sub(rb"<(?:c:)?(?:showLegendKey|showCatName|showSerName|showPercent|showBubbleSize|invertIfNegative) val=\"0\"/>", b"", parts[name])
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as out:
        for name, data in parts.items():
            out.writestr(name, data)
    return path


def _word(path: Path) -> Path:
    d = docx.Document()
    part = Part(PackURI("/word/charts/chart1.xml"), TYPE, OLD_CHART.encode(), d.part.package)
    rid = d.part.relate_to(part, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart")
    d.add_paragraph().add_run()._r.append(parse_xml(
        '<w:drawing xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"><wp:inline><wp:extent cx="3000000" cy="2000000"/>'
        f'<wp:docPr id="1" name="Gráfico"/><a:graphic><a:graphicData uri="{C}"><c:chart xmlns:c="{C}" '
        f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:id="{rid}"/></a:graphicData></a:graphic></wp:inline></w:drawing>'))
    d.save(path)
    return path


def _excel(path: Path) -> Path:
    book = openpyxl.Workbook()
    for row in (["mes", "total"], ["ene", -1], ["feb", 2]):
        book.active.append(row)
    chart = BarChart()
    chart.add_data(Reference(book.active, min_col=2, min_row=1, max_row=3), titles_from_data=True)
    chart.dataLabels = openpyxl.chart.label.DataLabelList(showVal=True)
    book.active.add_chart(chart, "D2")
    book.save(path)
    return path


def _powerpoint(path: Path) -> Path:
    d = pptx.Presentation()
    data = CategoryChartData()
    data.categories = ["ene", "feb"]
    data.add_series("total", (-1, 2))
    chart = d.slides.add_slide(d.slide_layouts[6]).shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, 0, 0, Inches(5), Inches(4), data).chart
    chart.plots[0].has_data_labels = True
    d.save(path)
    return path


@pytest.mark.parametrize(("slug", "ext", "make"), [("unir-word", "docx", _word), ("unir-excel", "xlsx", _excel), ("unir-powerpoint", "pptx", _powerpoint)])
@pytest.mark.parametrize("version", ["12.0000", "16.0300"])
def test_the_chart_of_an_old_file_joined_to_a_new_one(make_ctx, tmp_path, slug, ext, make, version):  # noqa: F811
    a, b = _patched(make(tmp_path / f"a.{ext}"), "16.0300", False), _patched(make(tmp_path / f"b.{ext}"), version, True)
    [out] = run(slug, make_ctx(slug, [a, b], {}))
    with zipfile.ZipFile(out["path"]) as zf:
        charts = [etree.fromstring(zf.read(n)) for n in zf.namelist() if re.search(r"/charts/[^/]+\.xml$", n)]
    assert len(charts) == 2
    silent = sum(c.find(f".//{{{C}}}ser/{{{C}}}invertIfNegative") is None for c in charts)
    # El del primer archivo también calla, y ese no se toca.
    assert silent == (1 if version.startswith("12") else 2), "solo se completa el de 2007: en uno más nuevo, callar quiere decir otra cosa"
