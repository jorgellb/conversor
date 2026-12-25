"""Los archivos de Office por dentro (OPC, ECMA-376 parte 2): un ZIP de partes unidas por relaciones.

Lo usan las herramientas de unir y dividir para llevar partes de un archivo a otro sin convertirlo: `Package` lee uno, `Bundle` es
el primero más lo que se le añade y `Fragment`, un trozo de uno.
"""
from __future__ import annotations

import hashlib
import posixpath
import re
import shutil
import zipfile
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from lxml import etree

from core.errors import ErrorCode, ToolError, file_detail

R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
RELS_TYPE = "application/vnd.openxmlformats-package.relationships+xml"


def parse(data: bytes):
    root = etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False, remove_blank_text=False))
    if root.getroottree().docinfo.internalDTD is not None:  # Office tampoco los abre, y sus abreviaturas se quedarían sin definir
        raise ValueError("con DTD")
    return root


def written(root) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


@dataclass
class Rel:
    kind: str
    type: str
    target: str  # parte del paquete, o la dirección si es de fuera
    external: bool

    @property
    def outside(self) -> bool:
        """Si no lleva a otra parte del archivo: una dirección, o un sitio del propio documento («#Hoja2!A1»)."""
        return self.external or self.target.startswith("#")


class Package:
    """Un archivo de Office abierto: sus partes, sus relaciones y sus tipos."""

    touched: tuple[str, ...] = ()  # las partes que se van a leer, además de la principal

    def __init__(self, path: Path, name: str):
        self.name = name
        try:
            self.zf = zipfile.ZipFile(path)
            self.names = set(self.zf.namelist())
            if self.zf.testzip():
                raise ValueError("parte dañada")
            types = parse(self.zf.read("[Content_Types].xml"))
            self.defaults = {e.get("Extension", "").lower(): e.get("ContentType", "") for e in types.iter(f"{{{TYPES}}}Default")}
            self.overrides = {e.get("PartName", "").lstrip("/"): e.get("ContentType", "") for e in types.iter(f"{{{TYPES}}}Override")}
            self.main = next(r.target for r in self.relations("").values() if r.kind == "officeDocument")
            self.rels = self.relations(self.main)
            self.document = parse(self.zf.read(self.main))
            for r in self.rels.values():  # ahora, que se sabe de qué archivo es la mala
                if r.kind in self.touched and r.target in self.names:
                    parse(self.zf.read(r.target))
            self.opened()
        except (KeyError, StopIteration, ValueError, etree.XMLSyntaxError, zipfile.BadZipFile) as exc:
            raise ToolError(ErrorCode.CORRUPT_FILE, file_detail("file_damaged", name)) from exc

    def opened(self) -> None:
        """Lo que mira cada formato al abrirlo; con ValueError, el archivo está dañado."""

    def relations(self, part: str) -> dict[str, Rel]:
        folder, base = posixpath.split(part)
        path = posixpath.join(folder, "_rels", f"{base}.rels")
        if path not in self.names:
            return {}
        found = {}
        for e in parse(self.zf.read(path)).iter(f"{{{RELS}}}Relationship"):
            target, external = e.get("Target", ""), e.get("TargetMode") == "External"
            if not external and not target.startswith("#"):
                # Desde la raíz: hay archivos con un «../» de más, que no sale de ella.
                target = posixpath.normpath(posixpath.join("/", folder, target)).lstrip("/")
            found[e.get("Id", "")] = Rel(e.get("Type", "").rsplit("/", 1)[-1], e.get("Type", ""), target, external)
        return found

    @cached_property
    def from_2007(self) -> bool:
        """Si lo guardó Office 2007, que en los gráficos no escribe lo que está apagado (`spell_out_chart`)."""
        app = "docProps/app.xml"
        return app in self.names and re.search(rb"<AppVersion>\s*12\.", self.zf.read(app)) is not None

    def type_of(self, part: str) -> str:
        return self.overrides.get(part) or self.defaults.get(part.rsplit(".", 1)[-1].lower(), "application/octet-stream")

    def part(self, kind: str) -> tuple[str, object] | None:
        """La parte única de ese tipo (estilos, listas, notas…), ya leída."""
        found = next((r.target for r in self.rels.values() if r.kind == kind and not r.external and r.target in self.names), None)
        return (found, parse(self.zf.read(found))) if found else None

    def root(self, kind: str):
        found = self.part(kind)
        return found[1] if found else None


@dataclass
class Theme:
    fonts: dict[str, str]
    colors: dict[str, str]


def theme_of(pkg: Package) -> Theme:
    root = pkg.root("theme")
    fonts: dict[str, str] = {}
    colors: dict[str, str] = {}
    if root is None:
        return Theme(fonts, colors)
    for which in ("major", "minor"):
        group = next(root.iter(f"{{{A}}}{which}Font"), None)
        for tag, names in (("latin", ("Ascii", "HAnsi")), ("ea", ("EastAsia",)), ("cs", ("Bidi",))):
            face = group.find(f"{{{A}}}{tag}") if group is not None else None
            for name in names:
                fonts[which + name] = face.get("typeface", "") if face is not None else ""
    for e in next(root.iter(f"{{{A}}}clrScheme"), ()):
        if len(e):
            colors[etree.QName(e).localname] = e[0].get("lastClr") or e[0].get("val") or ""
    for alias, name in (("tx1", "dk1"), ("bg1", "lt1"), ("tx2", "dk2"), ("bg2", "lt2")):
        colors[alias] = colors.get(name, "")
    return Theme(fonts, colors)


def untheme_drawing(root, own: Theme, base: Theme) -> None:
    """Los colores del tema de un dibujo o un gráfico, escritos con su valor: el archivo unido solo tiene un tema, el del primero."""
    if own.colors == base.colors:
        return
    for e in root.iter(f"{{{A}}}schemeClr"):
        if value := own.colors.get(e.get("val", "")):
            e.tag = f"{{{A}}}srgbClr"
            e.set("val", value)


C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
SHOWN = ("showLegendKey", "showVal", "showCatName", "showSerName", "showPercent", "showBubbleSize")
BARS, AXES = ("bar", "bar3D"), ("cat", "val", "date", "ser")
VARIED = (*BARS, "line", "line3D", "pie", "pie3D", "area", "area3D", "radar", "scatter", "bubble", "doughnut", "ofPie")
AFTER_TICKS = ("tickLblPos", "spPr", "txPr", "crossAx", "crosses", "crossesAt")
# Lo que un gráfico puede callar: el camino hasta el padre, el dato, su valor si no está y los hermanos que lo siguen (o, con «<»,
# los que lo preceden), porque el orden es obligatorio.
SILENT = [("chartSpace", "roundedCorners", "0", ("<", "date1904", "lang")), ("chart", "autoTitleDeleted", "0", ("<", "title")),
          ("chart", "plotVisOnly", "0", ("dispBlanksAs", "showDLblsOverMax", "extLst")), ("chart", "dispBlanksAs", "gap", ("showDLblsOverMax", "extLst")),
          ("title", "overlay", "0", ("spPr", "txPr", "extLst")), ("legend", "overlay", "0", ("spPr", "txPr", "extLst")),
          ("view3D", "rAngAx", "0", ("perspective", "extLst")), ("trendline", "dispRSqr", "0", ("dispEq", "trendlineLbl", "extLst")),
          ("trendline", "dispEq", "0", ("trendlineLbl", "extLst")), ("lineChart", "marker", "0", ("smooth", "axId", "extLst")),
          ("lineChart/ser", "smooth", "0", ("extLst",)), ("scatterChart/ser", "smooth", "0", ("extLst",)),
          ("bubbleChart/ser", "bubble3D", "0", ("extLst",)), ("surfaceChart", "wireframe", "0", ("<",)), ("surface3DChart", "wireframe", "0", ("<",)),
          *[(f"{kind}Chart/ser", "invertIfNegative", "0", ("<", "idx", "order", "tx", "spPr")) for kind in (*BARS, "bubble")],
          *[(f"{kind}Chart", "varyColors", "0", ("<", "barDir", "grouping", "radarStyle", "scatterStyle", "ofPieType")) for kind in VARIED],
          *[(f"{kind}Ax", "delete", "0", ("<", "axId", "scaling")) for kind in AXES],
          *[(f"{kind}Ax", "majorTickMark", "out", ("minorTickMark", *AFTER_TICKS)) for kind in AXES],
          *[(f"{kind}Ax", "minorTickMark", "none", AFTER_TICKS) for kind in AXES],
          *[(f"{kind}Ax", "auto", "0", ("lblAlgn", "lblOffset", "baseTimeUnit", "majorUnit", "majorTimeUnit", "minorUnit", "minorTimeUnit",
                                        "tickLblSkip", "tickMarkSkip", "noMultiLvlLbl", "extLst")) for kind in ("cat", "date")],
          ("catAx", "noMultiLvlLbl", "0", ("extLst",)),
          *[(owner, name, "0", (*SHOWN[n + 1:], "separator", "showLeaderLines", "leaderLines", "extLst"))
            for owner in ("dLbls", "dLbl") for n, name in enumerate(SHOWN)]]


def spell_out_chart(root) -> None:
    """Escribe en un gráfico de Office 2007 lo que calla. Según la norma, casi todo lo que falta vale «sí», y los programas lo toman
    como «no» solo si el archivo es de 2007: dentro de otro más nuevo, cada barra salía con su serie, su categoría y su valor
    encima, y las negativas, hacia arriba."""
    def tag(name: str) -> str:
        return f"{{{C}}}{name}"

    def local(e) -> str:
        return etree.QName(e).localname if isinstance(e.tag, str) else ""

    for path, name, value, beside in SILENT:
        owners = root.iter(tag(path)) if "/" not in path else root.iterfind(".//" + "/".join(tag(n) for n in path.split("/")))
        for owner in list(owners):
            if owner.find(tag(name)) is not None or (name in SHOWN and owner.find(tag("delete")) is not None):
                continue
            if beside[0] == "<":
                at = max((i + 1 for i, e in enumerate(owner) if local(e) in beside), default=0)
            else:
                at = next((i for i, e in enumerate(owner) if local(e) in beside), len(owner))
            owner.insert(at, etree.Element(tag(name), val=value))


class Bundle:
    """Un archivo con lo que se le va añadiendo de otros. Las partes que no se tocan se copian tal cual al guardar."""

    def __init__(self, base: Package):
        self.base = base
        self.changed: dict[str, bytes | Path] = {}  # lo que se reescribe, o el archivo donde está si es grande
        self.dropped: set[str] = set()
        self.copied: dict[str, tuple[Package, str]] = {}  # parte nueva → de qué archivo y qué parte
        self.types: dict[str, str] = {}
        self.rels: dict[str, dict[str, Rel]] = {base.main: dict(base.rels)}
        self.used_names: set[str] = {n.lower() for n in base.names}
        self.media: dict[tuple[str, bytes], str] = {}
        if any(r.kind == "origin" for r in base.relations("").values()):  # firmado: con algo añadido, la firma ya no vale
            self.rels[""] = {i: r for i, r in base.relations("").items() if r.kind != "origin"}
            self.dropped = {n for n in base.names if n.startswith("_xmlsignatures/")}
        for name in base.names:
            if (kind := base.type_of(name)).startswith("image/"):
                self.media[kind, hashlib.sha256(base.zf.read(name)).digest()] = name

    def new_name(self, part: str, k: int) -> str:
        folder, name = posixpath.split(part)
        n = k
        while (new := posixpath.join(folder, f"d{n}_{name}")).lower() in self.used_names:
            n += 1000
        self.used_names.add(new.lower())
        return new

    def add_rel(self, owner: str, r: Rel) -> str:
        rels = self.rels.setdefault(owner, {})
        if known := next((i for i, x in rels.items() if x == r), None):
            return known
        n = len(rels) + 1
        while f"rId{n}" in rels:
            n += 1
        rels[f"rId{n}"] = r
        return f"rId{n}"

    def edited(self, pkg: Package, part: str, kind: str) -> bytes | Path | None:
        """La parte copiada, si hay que cambiarle algo."""
        return None

    def wanted(self, pkg: Package, part: str, r: Rel) -> bool:
        """Si lo que cuelga de una parte se lleva con ella."""
        return True

    def outside(self, pkg: Package, target: str) -> str:
        """El destino de un enlace, si hay que cambiarlo."""
        return target

    def copy(self, pkg: Package, part: str, k: int, done: dict[str, str]) -> str:
        """Copia una parte y todo lo que cuelga de ella; una imagen igual a otra que ya está no se repite."""
        if part in done:
            return done[part]
        kind = pkg.type_of(part)
        if kind.startswith("image/"):
            key = (kind, hashlib.sha256(pkg.zf.read(part)).digest())
            if key in self.media:
                done[part] = self.media[key]
                return done[part]
        new = done[part] = self.new_name(part, k)
        self.types[new] = kind
        self.copied[new] = (pkg, part)
        if kind.startswith("image/"):
            self.media[key] = new
        rels = {}
        for rid, r in pkg.relations(part).items():
            if (r.outside or r.target in pkg.names) and self.wanted(pkg, part, r):
                rels[rid] = Rel(r.kind, r.type, self.outside(pkg, r.target) if r.outside else self.copy(pkg, r.target, k, done), r.external)
        if rels:
            self.rels[new] = rels
        if (data := self.edited(pkg, part, kind)) is not None:
            self.changed[new] = data
        return new

    def save(self, dst: Path) -> None:
        base = self.base
        types = etree.Element(f"{{{TYPES}}}Types", nsmap={None: TYPES})
        for ext, kind in {**base.defaults, "rels": RELS_TYPE}.items():
            etree.SubElement(types, f"{{{TYPES}}}Default", Extension=ext, ContentType=kind)
        for part, kind in {**base.overrides, **{p: t for p, t in self.types.items() if base.defaults.get(p.rsplit(".", 1)[-1].lower()) != t}}.items():
            if part not in self.dropped and (part in base.names or part in self.changed or part in self.copied):  # hay libros que declaran partes que no tienen
                etree.SubElement(types, f"{{{TYPES}}}Override", PartName=f"/{part}", ContentType=kind)
        ready = {"[Content_Types].xml": written(types), **self.changed}
        for owner, rels in self.rels.items():
            folder, name = posixpath.split(owner)
            root = etree.Element(f"{{{RELS}}}Relationships", nsmap={None: RELS})
            for rid, r in rels.items():
                target = r.target if r.outside else posixpath.relpath(r.target, folder or ".")
                e = etree.SubElement(root, f"{{{RELS}}}Relationship", Id=rid, Type=r.type, Target=target)
                if r.external:
                    e.set("TargetMode", "External")
            path = posixpath.join(folder, "_rels", f"{name}.rels")
            if rels or path in base.names:
                ready[path] = written(root)
        with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED) as out:
            out.writestr("[Content_Types].xml", ready.pop("[Content_Types].xml"))
            sources = {i.filename: (base, i.filename) for i in base.zf.infolist() if not i.is_dir() and i.filename != "[Content_Types].xml"} | self.copied
            for name, (pkg, part) in sources.items():
                if name not in ready and name not in self.dropped:
                    with pkg.zf.open(part) as source, out.open(name, "w", force_zip64=True) as target:
                        shutil.copyfileobj(source, target, 1 << 20)
            for name, data in ready.items():
                if name in self.dropped:
                    continue
                if isinstance(data, Path):
                    out.write(data, name)
                else:
                    out.writestr(name, data)


class Fragment(Bundle):
    """Un trozo de un archivo (dividir): solo las partes a las que se llega desde lo elegido. Lo demás no viaja, ni escondido."""

    def __init__(self, base: Package):
        self.base = base
        self.changed: dict[str, bytes | Path] = {}
        self.copied: dict[str, tuple[Package, str]] = {}
        self.types: dict[str, str] = {}
        self.dropped: set[str] = set()
        self.rels: dict[str, dict[str, Rel]] = {}

    def keeps(self, owner: str, r: Rel) -> bool:
        """Si lo que cuelga de esa parte va en el trozo. La miniatura es de la primera página, y una firma ya no valdría."""
        return r.outside or (r.target in self.base.names and (owner != "" or r.kind not in ("thumbnail", "origin")))

    def owned(self, part: str) -> dict[str, Rel]:
        """Lo que cuelga de una parte en el archivo entero."""
        return self.base.relations(part)

    def visit(self, part: str) -> None:
        """Lo que hay que cambiarle a una parte que va en el trozo."""

    def gather(self) -> None:
        reached, waiting = set(), ["", self.base.main]
        while waiting:
            part = waiting.pop()
            if part in reached:
                continue
            reached.add(part)
            self.rels[part] = {i: r for i, r in self.owned(part).items() if self.keeps(part, r)}
            waiting += [r.target for r in self.rels[part].values() if not r.outside]
            self.visit(part)
        folders = [posixpath.split(part) for part in reached if self.rels[part]]
        keep = reached | {posixpath.join(folder, "_rels", f"{name}.rels") for folder, name in folders}
        self.dropped = {n for n in self.base.names if n not in keep and n != "[Content_Types].xml"}
