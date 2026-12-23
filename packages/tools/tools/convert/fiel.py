"""El modo «Fiel al diseño»: la importación de PDF de LibreOffice, con lo que estropea al guardar en DOCX arreglado.

LibreOffice coloca cada línea en una caja y cada recuadro en una forma, y en pantalla queda bien, pero al guardar en DOCX:
- mide desde los márgenes lo que estaba medido desde el borde de la hoja, y todo sale corrido hacia la derecha y abajo;
- cada caja mide lo justo y ajusta el texto: con otra letra, la última palabra de la línea baja y desaparece;
- las formas rellenas van en VML, sin su orden, y tapan el texto que tenían encima.
En RTF no guarda el texto de las cajas (solo como rótulo de WordArt): sale del DOCX ya arreglado.
"""
from __future__ import annotations

import logging
import re
import zipfile
from pathlib import Path

from billiard.exceptions import SoftTimeLimitExceeded

from tools.base import ToolContext
from tools.convert.docling_util import libreoffice
from tools.convert.letras import FAMILIES

log = logging.getLogger("worker")

DOCX = "docx:MS Word 2007 XML"
MAX_XML = 200 * 1024 * 1024
EMU_PER_PT = 12700
ANCHOR = ("<wp:anchor ", "</wp:anchor>")
PICT = ("<w:pict>", "</w:pict>")
FALLBACK = "<mc:Fallback>"
EXTENT = re.compile(r'<wp:extent cx="(\d+)" cy="(\d+)"')
LEFT = re.compile(r"<wp:positionH [^<>]*><wp:posOffset>(-?\d+)<")
PAGE = re.compile(r'<w:pgSz [^<>]*?w:w="(\d+)" w:h="(\d+)"')
VML = re.compile(r'<v:(?:shape|rect) ([^<>]*)>')
ATTRIBUTE = re.compile(r'\b([\w:]{1,60})="([^"]*)"')
VML_STEP = re.compile(r"([a-z]+)([-\d, ]*)")
FONT = re.compile(r'(w:(?:ascii|hAnsi|eastAsia|cs)=")([^"]*)"')
BEHIND = 503_316_480  # el orden en VML de lo que va detrás del texto: este número, en negativo, más su puesto
FROM_PAGE = "mso-position-horizontal-relative:page;mso-position-vertical-relative:page;"
NAMED = {"black": "000000", "white": "ffffff"}


def _each(xml: str, tag: tuple[str, str], change) -> str:
    """Cambia cada bloque, de su etiqueta de apertura a la de cierre. Con `find`, y no con una expresión: si falta un cierre, se
    recorre una vez."""
    out, at = [], 0
    while (start := xml.find(tag[0], at)) >= 0 and (end := xml.find(tag[1], start)) >= 0:
        end += len(tag[1])
        out += [xml[at:start], change(xml[start:end], xml[max(0, start - len(FALLBACK)):start] == FALLBACK)]
        at = end
    return "".join([*out, xml[at:]])


def _known(match: re.Match) -> str:
    """El nombre que conoce Word de las letras libres con sus mismas medidas («Carlito» es Calibri)."""
    return f'{match[1]}{FAMILIES.get(re.sub(r"[^a-z]", "", match[2].lower()), match[2])}"'


def _color(value: str, opacity: str) -> str:
    color = NAMED.get(value, value.lstrip("#")[:6])
    color = color if re.fullmatch(r"[0-9a-fA-F]{6}", color) else "000000"
    try:
        share = float(opacity[:-1]) / 65536 if opacity.endswith("f") else float(opacity or 1)
    except ValueError:
        share = 1.0
    alpha = f'<a:alpha val="{round(share * 100_000)}"/>' if 0 <= share < 0.99 else ""
    return f'<a:solidFill><a:srgbClr val="{color.upper()}">{alpha}</a:srgbClr></a:solidFill>'


def _outline(path: str, side: int) -> str:
    """El trazado de una forma VML, en DrawingML. Sus números son de 16 bits: los de más de 32 767, en una hoja ancha, salen
    negativos."""
    out = []
    for step, numbers in VML_STEP.findall(path):
        values = [int(x) + (65536 if int(x) < 0 and int(x) + 65536 <= side + 100 else 0) for x in re.findall(r"-?\d+", numbers)]
        points = [f'<a:pt x="{x}" y="{y}"/>' for x, y in zip(values[::2], values[1::2], strict=False)]
        if step[0] == "m" and points:
            out.append(f"<a:moveTo>{points[0]}</a:moveTo>")
        elif step[0] == "l":
            out += [f"<a:lnTo>{p}</a:lnTo>" for p in points]
        elif step[0] == "c":
            out += [f"<a:cubicBezTo>{''.join(points[k:k + 3])}</a:cubicBezTo>" for k in range(0, len(points) - 2, 3)]
        if "x" in step and out:
            out.append("<a:close/>")
    return "".join(out)


def _drawing(pict: str, number: int) -> str:
    """Una forma en VML, que Word pinta sin orden, como la forma moderna que sí lo tiene; vacío si no se entiende."""
    shape = VML.search(pict)
    if not shape:
        return ""
    values = dict(ATTRIBUTE.findall(shape[1]))
    style = dict(x.split(":", 1) for x in values.get("style", "").split(";") if ":" in x)
    fill, stroke = (dict(ATTRIBUTE.findall(m[1])) if (m := re.search(rf"<v:{name} ([^<>]*)>", pict)) else {} for name in ("fill", "stroke"))
    try:
        left, top, wide, high = (round(float(style[k].removesuffix("pt")) * EMU_PER_PT) for k in ("margin-left", "margin-top", "width", "height"))
        width, height = (int(x) for x in values["coordsize"].split(","))
        weight = stroke.get("weight", "0.75pt")
        weight = round(float(weight.removesuffix("pt")) * (EMU_PER_PT if weight.endswith("pt") else 1))  # sin unidad, son EMU
    except (KeyError, ValueError):
        return ""
    outline = _outline(values.get("path", ""), max(width, height))
    if not outline or "rotation" in style or "flip" in style or wide < 0 or high < 0:
        return ""
    inside = _color(values.get("fillcolor", "white"), fill.get("opacity", "")) if values.get("filled") != "f" else "<a:noFill/>"
    line = f'<a:ln w="{weight}">{_color(stroke.get("color", "black"), stroke.get("opacity", ""))}</a:ln>' if values.get("stroked") != "f" else "<a:ln><a:noFill/></a:ln>"
    return (f'<w:drawing><wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="0" behindDoc="0" locked="0" layoutInCell="0" allowOverlap="1">'
            f'<wp:simplePos x="0" y="0"/><wp:positionH relativeFrom="page"><wp:posOffset>{left}</wp:posOffset></wp:positionH>'
            f'<wp:positionV relativeFrom="page"><wp:posOffset>{top}</wp:posOffset></wp:positionV><wp:extent cx="{wide}" cy="{high}"/><wp:effectExtent l="0" t="0" r="0" b="0"/>'
            f'<wp:wrapNone/><wp:docPr id="{number}" name="Forma {number}"/><a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            f'<a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"><wps:wsp><wps:cNvSpPr/><wps:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{wide}" cy="{high}"/></a:xfrm>'
            f'<a:custGeom><a:avLst/><a:gdLst/><a:ahLst/><a:rect l="0" t="0" r="r" b="b"/><a:pathLst><a:path w="{width}" h="{height}">{outline}</a:path></a:pathLst></a:custGeom>'
            f'{inside}{line}</wps:spPr><wps:bodyPr/></wps:wsp></a:graphicData></a:graphic></wp:anchor></w:drawing>')


def tidy(xml: str, for_rtf: bool = False) -> str:
    """El `document.xml` que guarda LibreOffice al importar un PDF, con cada cosa en su sitio y el texto encima. `for_rtf`:
    las formas siguen en VML, que es lo que LibreOffice sabe llevar después al RTF."""
    count = 100_000  # los números que ha puesto LibreOffice empiezan en 1

    def modern(pict: str, copy: bool) -> str:
        nonlocal count
        if copy:
            return pict  # la copia para Word 2007 de algo que ya va en el formato moderno
        count += 1
        if for_rtf:
            return pict.replace('style="position:absolute;', f'style="position:absolute;z-index:{count - 100_000 - BEHIND};{FROM_PAGE}', 1).replace('<w10:wrap type="square"/>', '<w10:wrap type="none"/>', 1)
        drawing = _drawing(pict, count)
        return f'<mc:AlternateContent><mc:Choice Requires="wps">{drawing}</mc:Choice><mc:Fallback>{pict}</mc:Fallback></mc:AlternateContent>' if drawing else pict

    xml = _each(xml, PICT, modern)
    # El orden del PDF se ha perdido: lo grande, detrás de lo pequeño, que es como se dibuja un fondo, una foto y una raya; y
    # entre dos fondos de página, la foto encima del color.
    page, area = min(((int(w) * EMU_PER_PT // 20, int(w) * int(h) * (EMU_PER_PT // 20) ** 2) for w, h in PAGE.findall(xml)), default=(0, 0))
    keys = []

    def measure(box: str, _copy: bool) -> str:
        if "<wps:txbx>" not in box:
            size = EXTENT.search(box)
            own = int(size[1]) * int(size[2]) if size else 0
            keys.append((-min(own, 0.9 * area) if area else -own, "<pic:pic" in box))
        return ""

    _each(xml, ANCHOR, measure)
    order = [0] * len(keys)
    for rank, i in enumerate(sorted(range(len(keys)), key=keys.__getitem__)):
        order[i] = rank + 2
    shapes, texts = iter(order), len(keys) + 2

    def place(box: str, _copy: bool) -> str:
        nonlocal texts
        is_text = "<wps:txbx>" in box
        if is_text:
            texts += 1
        box = re.sub(r'relativeHeight="\d+" behindDoc="\d"', f'relativeHeight="{texts if is_text else next(shapes)}" behindDoc="0"', box, count=1)
        box = box.replace('<wp:positionH relativeFrom="column">', '<wp:positionH relativeFrom="page">', 1)
        box = box.replace('<wp:positionV relativeFrom="paragraph">', '<wp:positionV relativeFrom="page">', 1)
        box = re.sub(r"<wp:wrap(?:Square|TopAndBottom) [^<>]*/>", "<wp:wrapNone/>", box, count=1)
        size, left = EXTENT.search(box), LEFT.search(box)
        if is_text and size and left and " rot=" not in box:
            own = int(size[1])
            wide = min(int(own * 1.15) + 6 * EMU_PER_PT, max(own, page - int(left[1])))  # es transparente y no se sale de la hoja
            box = re.sub(r'(<(?:wp:extent|a:ext) cx=")\d+"', rf'\g<1>{wide}"', box)
            box = box.replace('<wps:bodyPr wrap="square"', '<wps:bodyPr wrap="none"', 1)
        return box

    return FONT.sub(_known, _each(xml, ANCHOR, place))


def tidy_docx(path: Path, for_rtf: bool = False) -> Path:
    """El DOCX arreglado, en el mismo archivo; si no se puede, se queda como lo ha dado LibreOffice."""
    part = "word/document.xml"
    out = path.with_name(f"{path.stem}-fiel.docx")
    try:
        with zipfile.ZipFile(path) as zf:
            if zf.getinfo(part).file_size > MAX_XML:
                return path
            fixed = tidy(zf.read(part).decode("utf-8"), for_rtf)
            with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as target:
                for info in zf.infolist():
                    target.writestr(info, fixed.encode("utf-8") if info.filename == part else zf.read(info), compress_type=info.compress_type)
        out.replace(path)
    except SoftTimeLimitExceeded:
        raise
    except Exception as exc:  # noqa: BLE001 - un retoque que falla no puede dejar sin documento
        log.warning("Modo fiel sin retocar: %s", type(exc).__name__)
        out.unlink(missing_ok=True)
    return path


def tidy_rtf(path: Path) -> Path:
    """LibreOffice no apunta en el RTF que las cajas son transparentes ni que se miden desde el borde de la hoja."""
    data = path.read_bytes()
    data = data.replace(b"{\\sp{\\sn posrelh}{\\sv 3}}", b"{\\sp{\\sn posrelh}{\\sv 1}}{\\sp{\\sn posrelv}{\\sv 1}}")
    data = data.replace(b"{\\*\\shpinst\\shpwr", b"{\\*\\shpinst\\shpbxpage\\shpbypage\\shpwr")  # las imágenes
    path.write_bytes(data.replace(b"{\\shptxt", b"{\\sp{\\sn fFilled}{\\sv 0}}{\\shptxt"))
    return path


def faithful(ctx: ToolContext, src: Path, target: str) -> Path:
    """El PDF importado por LibreOffice Writer, en DOCX, ODT o RTF."""
    if target == "odt":
        return libreoffice(ctx, src, "odt", "writer_pdf_import")
    docx = tidy_docx(libreoffice(ctx, src, DOCX, "writer_pdf_import"), target == "rtf")
    return docx if target == "docx" else tidy_rtf(libreoffice(ctx, docx, target))
