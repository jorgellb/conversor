"""dxf-a-pdf (7.3, D-407): ezdxf con su backend SVG y el Chromium de `gotenberg` para pasar a PDF.

Nunca el backend PyMuPDF ni el extra `ezdxf[draw]`, que instalan PyMuPDF (AGPL, 11).
Sale una página del espacio modelo, ajustada al papel o a escala, y otra por cada presentación, en su papel y a su tamaño.
"""
from __future__ import annotations

import re
from collections import Counter
from copy import copy
from dataclasses import dataclass, field
from pathlib import Path

from core.errors import ErrorCode, ToolError
from tools.base import derived_name, ToolContext, with_batch_zip
from tools.office import gotenberg

PAPER_MM = {"A4": (210, 297), "A3": (297, 420), "A2": (420, 594), "A1": (594, 841), "A0": (841, 1189)}
UNIT_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "ft": 304.8}
INSUNITS = {1: "in", 2: "ft", 4: "mm", 5: "cm", 6: "m"}  # $INSUNITS del DXF
# El grosor de las líneas está pensado para el tamaño del original: en un plano encogido a un A4 lo taparían todo.
LINE_SCALE = {"A4": 0.5, "A3": 0.6, "A2": 0.75, "A1": 0.9, "A0": 1.0}
MAX_LAYOUTS = 50
BIG_BYTES = 3_000_000
MAX_PAPER_MM = 5000
CLASS = re.compile(r'(class="|(?<=[>}\s])\.)C(?=\d+[" ])')
MIN_CONTRAST = 2.0  # con el blanco del papel; el amarillo puro tiene 1,07 y no se ve
BROKEN = (ArithmeticError, AttributeError, LookupError, TypeError, ValueError)  # entidades con datos imposibles
AREAS = {"HATCH", "MPOLYGON", "SOLID", "TRACE", "3DFACE", "WIPEOUT", "IMAGE"}
WRITTEN = {"TEXT", "MTEXT", "ATTRIB", "ATTDEF"}
SOLIDS = {"3DSOLID", "BODY", "REGION", "SURFACE", "EXTRUDEDSURFACE", "LOFTEDSURFACE", "REVOLVEDSURFACE", "SWEPTSURFACE"}
LINKED = {"IMAGE", "PDFUNDERLAY", "DWFUNDERLAY", "DGNUNDERLAY"}
TEXTS = {
    "es": {"units": "El plano no dice en qué unidad está: para la escala se ha tomado {unit}. Si no es esa, elígela en «Unidad del plano».",
           "solids": "Los sólidos 3D no se dibujan: {n} en este plano.",
           "linked": "El plano enlaza archivos que no lleva dentro (imágenes, PDF u otros planos), así que no aparecen: {names}.",
           "views": "Las ventanas en perspectiva de las presentaciones no se dibujan: {n}.",
           "broken": "Elementos con datos incorrectos que no se han podido dibujar: {n}.",
           "unprinted": "No salen las capas que el plano marca como no imprimibles: {names}."},
    "en": {"units": "The drawing does not say which unit it uses: {unit} was assumed for the scale. If it is another one, choose it under “Drawing unit”.",
           "solids": "3D solids are not drawn: {n} in this drawing.",
           "linked": "The drawing links to files it does not contain (images, PDFs or other drawings), so they are missing: {names}.",
           "views": "Layout viewports in perspective are not drawn: {n}.",
           "broken": "Elements with wrong data that could not be drawn: {n}.",
           "unprinted": "Layers that the drawing marks as non-plotting are left out: {names}."},
}


@dataclass
class Sheet:
    """Una página: el dibujo en SVG y su tamaño en milímetros."""
    svg: str
    width: float
    height: float


@dataclass
class Seen:
    """Lo que tiene el plano y no se puede dibujar."""
    solids: int = 0
    views: int = 0
    broken: int = 0
    linked: Counter = field(default_factory=Counter)
    unprinted: set[str] = field(default_factory=set)


def _luminance(rgb: tuple[float, ...]) -> float:
    r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def on_paper(color: str) -> str:
    """El color de una línea o un texto, oscurecido lo justo para verse en papel blanco. El blanco pasa a negro."""
    rgb = tuple(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    if min(rgb) > 0.95:
        return "#000000" + color[7:]
    while 1.05 / (_luminance(rgb) + 0.05) < MIN_CONTRAST:
        rgb = tuple(c * 0.95 for c in rgb)
    return "#" + "".join(f"{round(c * 255):02x}" for c in rgb) + color[7:]


def read(path: Path):
    """El plano abierto. `recover` arregla errores de estructura, pero tarda el triple: en uno grande se prueba antes sin él."""
    import ezdxf
    from ezdxf import recover

    def plain():
        doc = ezdxf.readfile(str(path))
        return doc, doc.audit()

    def tolerant():
        return recover.readfile(str(path))

    # `recover` no conoce el DXF binario de la versión 14: ahí vale la lectura normal.
    ways = (plain, tolerant) if path.stat().st_size > BIG_BYTES else (tolerant, plain)
    failure: Exception | None = None
    for way in ways:
        try:
            doc, auditor = way()
        except (OSError, ezdxf.DXFError, ArithmeticError, AttributeError, LookupError, StopIteration, TypeError, ValueError) as exc:  # etiquetas rotas
            failure = failure or exc
            continue
        if not auditor.has_errors:
            return doc
    raise ToolError(ErrorCode.CORRUPT_FILE, "DXF ilegible") from failure


def _cut_short(path: Path) -> bool:
    """¿Le falta el final? Un DXF entero, de texto o binario, acaba en EOF."""
    with open(path, "rb") as f:
        f.seek(max(0, path.stat().st_size - 256))
        return b"EOF" not in f.read()


def flat_blocks(doc) -> None:
    """Muchos programas 2D escriben los bloques con escala 0 en Z: aplastarlos así no se puede calcular, y no cambia el dibujo."""
    for block in doc.blocks:
        for insert in block.query("INSERT"):
            for axis in ("xscale", "yscale", "zscale"):
                if insert.dxf.get(axis, 1) == 0:
                    insert.dxf.set(axis, 1)


def _painter(doc, backend, monocromo: bool, line_scale: float, seen: Seen):
    from ezdxf import bbox
    from ezdxf.addons.drawing import Frontend, RenderContext, config, properties

    white = {layer.dxf.name.lower() for layer in doc.layers if layer.dxf.hasattr("true_color")}
    unprinted = {layer.dxf.name.lower() for layer in doc.layers if not layer.dxf.get("plot", 1)}

    class Painter(Frontend):
        dark: list  # zonas rellenas de un color oscuro: encima, lo claro se lee
        over_dark = False

        def override_properties(self, entity, properties) -> None:
            kind = entity.dxftype()
            if kind != "INSERT" and properties.layer.lower() in unprinted:  # lo de dentro de un bloque tiene su propia capa
                properties.is_visible = False
                if properties.layer.lower() != "defpoints":  # la de los puntos de las cotas no se imprime nunca
                    seen.unprinted.add(properties.layer)
                return
            if kind in AREAS:
                if kind != "IMAGE" and len(self.dark) < 500 and on_paper(properties.color[:7]) == properties.color[:7]:
                    box = bbox.extents([entity], fast=True)
                    if box.has_data and (kind != "HATCH" or entity.dxf.solid_fill):
                        self.dark.append(box)
                return
            self.over_dark = False
            if self.dark and (kind in WRITTEN or on_paper(properties.color) != properties.color):
                box = bbox.extents([entity], fast=True)
                self.over_dark = box.has_data and any(area.inside(box.center) for area in self.dark)
            if not self.over_dark:
                properties.color = on_paper(properties.color)

        def draw_entity(self, entity, properties) -> None:
            kind = entity.dxftype()
            if kind in SOLIDS:
                seen.solids += 1
            elif kind in LINKED:
                definition = getattr(entity, "image_def", None) or getattr(entity, "get_underlay_def", lambda: None)()
                seen.linked[(definition.dxf.get("filename", "") if definition else "").replace("\\", "/").rsplit("/", 1)[-1]] += 1
            elif kind == "INSERT" and (block := entity.block()) is not None and block.block.dxf.get("flags", 0) & 4:
                seen.linked[(block.block.dxf.get("xref_path") or block.name).replace("\\", "/").rsplit("/", 1)[-1]] += 1
            try:
                super().draw_entity(entity, properties)
            except BROKEN:
                seen.broken += 1

        def set_background(self, color) -> None:
            super().set_background(color)
            # El color 7 es «negro sobre papel»; ezdxf toma por blanca la capa que falta o que no dice su color.
            properties.DEFAULT_LAYER_PROPERTIES.has_aci_color_7 = True
            for layer in self.ctx.layers.values():
                if layer.color[:7].lower() == "#ffffff" and layer.layer.lower() not in white:
                    layer.has_aci_color_7 = True

    # Las imágenes enlazadas no se buscan: ezdxf abriría la ruta que diga el plano, y es la de otro ordenador.
    cfg = config.Configuration(background_policy=config.BackgroundPolicy.WHITE, image_policy=config.ImagePolicy.RECT,
                               color_policy=config.ColorPolicy.BLACK if monocromo else config.ColorPolicy.COLOR,
                               lineweight_scaling=line_scale)
    painter = Painter(RenderContext(doc), backend, config=cfg)
    painter.dark = []
    write = painter.pipeline.draw_text

    def draw_text(text, transform, properties, *rest) -> None:
        """El color puesto dentro de un texto no pasa por `override_properties`."""
        if not painter.over_dark:
            properties = copy(properties)
            properties.color = on_paper(properties.color)
        write(text, transform, properties, *rest)

    painter.pipeline.draw_text = draw_text
    return painter


def windows(space) -> list:
    """Las ventanas gráficas de una presentación, sin la que representa el propio papel. Ni el número ni el estado que
    guardan los programas son de fiar: la del papel se conoce porque mira al mismo sitio y con el mismo tamaño que ocupa."""
    every = list(space.query("VIEWPORT"))
    paper = [vp for vp in every if abs(vp.dxf.view_height - vp.dxf.height) < 1e-6 * max(1.0, vp.dxf.height)
             and vp.dxf.center.vec2.isclose(vp.dxf.view_center_point, abs_tol=1e-3 * max(1.0, vp.dxf.height))]
    rest = [vp for vp in every if vp not in (paper or [vp for vp in every if vp.dxf.id == 1] or every[:1])]
    if all(vp.dxf.status == 0 for vp in rest):  # el programa no lo guarda: no es que estén todas apagadas
        for vp in rest:
            vp.dxf.status = 2
    return sorted((vp for vp in rest if vp.dxf.status > 0), key=lambda vp: vp.dxf.status)


def _draw(doc, space, o, line_scale: float, seen: Seen):
    """El espacio dibujado y lo que ocupa, o None si no tiene nada visible."""
    from ezdxf.addons.drawing import svg

    backend = svg.SVGBackend()
    painter = _painter(doc, backend, o.monocromo, line_scale, seen)
    painter.draw_layout(space, finalize=False, filter_func=lambda entity: entity.dxftype() != "VIEWPORT")
    for vp in windows(space) if space.name != "Model" else ():
        seen.views += not vp.is_top_view
        painter.draw_viewport(vp)
    painter.pipeline.finalize()
    box = backend.player().bbox()
    return (backend, box) if box.has_data and max(box.size.x, box.size.y) > 0 else None


def _paper(o, wide: bool) -> tuple[float, float]:
    w, h = PAPER_MM[o.papel]
    return (h, w) if o.orientacion == "horizontal" or (o.orientacion == "auto" and wide) else (w, h)


def _svg(backend, w: float, h: float, margin: float, box=None, scale: float | None = None) -> Sheet:
    from ezdxf.addons.drawing import layout

    page = layout.Page(w, h, layout.Units.mm, margins=layout.Margins.all(margin))
    settings = layout.Settings(fit_page=scale is None, scale=scale or 1)
    return Sheet(backend.get_string(page, settings=settings, render_box=box, xml_declaration=False), w, h)


def unit_of(doc, o) -> tuple[str, bool]:
    """La unidad del plano, y si la dice él o la persona."""
    if o.unidad != "auto":
        return o.unidad, True
    unit = INSUNITS.get(doc.header.get("$INSUNITS", 0))
    return (unit, True) if unit else ("mm" if doc.header.get("$MEASUREMENT", 1) else "in", False)


def model_sheet(doc, o, seen: Seen) -> Sheet | None:
    drawn = _draw(doc, doc.modelspace(), o, 1.0 if o.escala != "ajustar" else LINE_SCALE[o.papel], seen)
    if drawn is None:
        return None
    backend, box = drawn
    w, h = _paper(o, box.size.x >= box.size.y)
    if o.escala == "ajustar":
        return _svg(backend, w, h, o.margenes_mm)
    scale = UNIT_MM[unit_of(doc, o)[0]] / int(o.escala.split(":")[1])
    width, height = box.size.x * scale, box.size.y * scale
    # Lo que ocupa el dibujo cabe aunque pise los márgenes; lo que no cabe en el papel no se recorta sin decirlo.
    if width > w + 0.5 or height > h + 0.5:
        raise ToolError(ErrorCode.INVALID_OPTIONS, f"plan_scale:{o.escala}, {round(width)} × {round(height)} mm>{o.papel}")
    return _svg(backend, w, h, 0, scale=scale)


def layout_sheet(doc, layout, o, seen: Seen) -> Sheet | None:
    """Una presentación en su papel y a su tamaño; si el papel no cuadra con lo dibujado, ajustada."""
    from ezdxf.addons.drawing import layout as pages
    from ezdxf.math import BoundingBox2d

    drawn = _draw(doc, layout, o, 1.0, seen)
    if drawn is None:
        return None
    backend, box = drawn
    page = pages.Page.from_dxf_layout(layout)
    if not (10 < page.width < MAX_PAPER_MM and 10 < page.height < MAX_PAPER_MM):
        w, h = _paper(o, box.size.x >= box.size.y)
        return _svg(backend, w, h, o.margenes_mm)
    scale = layout.get_plot_unit_scale_factor()
    left, bottom = page.margins.left, page.margins.bottom
    if scale > 0 and layout.dxf.plot_rotation == 0:
        # El origen de la presentación es la esquina de la zona que se imprime, dentro de los márgenes.
        paper = BoundingBox2d([(-left / scale, -bottom / scale), ((page.width - left) / scale, (page.height - bottom) / scale)])
        slack = 0.01 * max(paper.size.x, paper.size.y)
        if (box.extmin.x > paper.extmin.x - slack and box.extmin.y > paper.extmin.y - slack
                and box.extmax.x < paper.extmax.x + slack and box.extmax.y < paper.extmax.y + slack):
            return _svg(backend, page.width, page.height, 0, box=paper, scale=scale)
    return _svg(backend, page.width, page.height, min(o.margenes_mm, page.width / 10, page.height / 10))


def sheets(path: Path, o) -> tuple[list[Sheet], Seen, str | None]:
    """Las páginas del plano, lo que falta y la unidad supuesta, si se ha tenido que suponer."""
    doc = read(path)
    flat_blocks(doc)
    seen = Seen()
    out: list[Sheet | None] = []
    try:
        if o.contenido != "presentaciones":
            out.append(model_sheet(doc, o, seen))
        if o.contenido != "modelo":
            names = [name for name in doc.layouts.names_in_taborder() if name != "Model"]
            out += [layout_sheet(doc, doc.layouts.get(name), o, seen) for name in names[:MAX_LAYOUTS]]
    except BROKEN as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "El plano no se puede dibujar") from exc
    done = [sheet for sheet in out if sheet]
    if not done and _cut_short(path):
        raise ToolError(ErrorCode.CORRUPT_FILE, "DXF cortado")
    if not done:
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "plan_no_layouts" if o.contenido == "presentaciones" else "plan_empty")
    unit, known = unit_of(doc, o)
    return done, seen, unit if o.escala != "ajustar" and o.contenido != "presentaciones" and not known else None


def to_html(done: list[Sheet]) -> str:
    """Una hoja HTML por página, cada una con su tamaño de papel y con sus estilos: ezdxf los llama C1, C2… en todas."""
    if len(done) == 1:
        css = f"@page{{size:{done[0].width}mm {done[0].height}mm;margin:0}}#p0{{width:{done[0].width}mm;height:{done[0].height}mm}}"
    else:
        css = "".join(f"@page p{n}{{size:{s.width}mm {s.height}mm;margin:0}}#p{n}{{page:p{n};width:{s.width}mm;height:{s.height}mm}}"
                      for n, s in enumerate(done))
    body = "".join(f'<div id="p{n}">{re.sub(CLASS, f"\\g<1>p{n}C", s.svg)}</div>' for n, s in enumerate(done))
    return (f'<!doctype html><html><head><meta charset="utf-8"><style>{css}html,body{{margin:0}}'
            f"div{{overflow:hidden;break-after:page}}div:last-child{{break-after:auto}}svg{{display:block;width:100%;height:100%}}</style></head>"
            f"<body>{body}</body></html>")


def _some(names: list[str]) -> str:
    return ", ".join(names[:5]) + ("…" if len(names) > 5 else "")


def dxf_pdf(ctx: ToolContext, path: Path, dst: Path, o) -> str | None:
    """El plano en un PDF y lo que hay que saber de él (también lo usa dwg-a-pdf, F7-E, cuya imagen no lleva pikepdf)."""
    done, seen, assumed = sheets(path, o)
    if len(done) > ctx.plan.pdf_pages:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"pdf_pages:{len(done)}>{ctx.plan.pdf_pages}")
    fields = gotenberg.page_fields("A4", "vertical", 0, True, False, "print", tamano_css=True)
    dst.write_bytes(gotenberg.chromium_html_files(ctx.settings.GOTENBERG_URL, [("index.html", to_html(done).encode("utf-8"), "text/html")], fields))
    t = TEXTS.get(ctx.locale, TEXTS["es"])
    notes = [t["units"].format(unit=assumed)] if assumed else []
    if seen.linked:
        names = [name for name in seen.linked if name]
        notes.append(t["linked"].format(names=_some(names) if names else sum(seen.linked.values())))
    if seen.solids:
        notes.append(t["solids"].format(n=seen.solids))
    if seen.views:
        notes.append(t["views"].format(n=seen.views))
    if seen.broken:
        notes.append(t["broken"].format(n=seen.broken))
    if seen.unprinted:
        notes.append(t["unprinted"].format(names=_some(sorted(seen.unprinted))))
    return " ".join(notes) or None


def run(ctx: ToolContext) -> list[dict]:
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        name = derived_name(inp.name, "", "pdf")
        dst = ctx.output(name)
        note = dxf_pdf(ctx, inp.path, dst, ctx.options)
        outputs.append({"path": str(dst), "name": name} | ({"note": note} if note else {}))
    return with_batch_zip(ctx, outputs, "planos-pdf.zip")
