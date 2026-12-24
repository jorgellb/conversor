"""Rutas y mapas (7.13, F6-H1, D-220): GPX, KML, KMZ, GeoJSON, Shapefile y CSV con coordenadas.

Todo pasa por un modelo propio (puntos, líneas con sus tramos y polígonos, con nombre, descripción, altura, hora y
atributos). GPX se lee con gpxpy (Apache-2.0) después de comprobarlo con defusedxml (sin entidades ni DTD, 16.4) y se
escribe con gpxpy; KML y GeoJSON se leen y escriben aquí. Las pistas con hora van a KML como `gx:Track`, que guarda la
hora de cada punto, para que GPX ↔ KML no pierda tiempos (16.5). Shapefile usa la GDAL de pyogrio en un proceso aparte (`ogr_shp.py`)
(nunca `osgeo` en el proceso, 11), que además lo pasa a WGS84 con su .prj.
"""
from __future__ import annotations

import json
import math
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from core.errors import ErrorCode, ToolError
from core.zipguard import check_zip
from tools.base import ToolContext, run_engine
from tools.pdf.common import with_batch_zip
from tools.utils.fechas import plain
from tools.utils.html_texto import html_text

MAX_BYTES = 25 * 1024 * 1024  # 50 MB de GPX llegaban a 1,7 GB en memoria (D-226)
MAX_POINTS = 1_000_000  # el mensaje geo_too_many_points de core/errors.py dice «1 millón»
MAX_MEMBER_BYTES = 500 * 1024 * 1024  # cada archivo de un Shapefile en el ZIP
MAX_DEPTH = 50
SHP_MAGIC = b"\x00\x00\x27\x0a"
KML_NS = "http://www.opengis.net/kml/2.2"
GX_NS = "http://www.google.com/kml/ext/2.2"
LINE_COLOR, FILL_COLOR = "ffd66f2f", "55d66f2f"  # aabbggrr: el azul #2F6FD6 de las líneas
# La extensión de los sensores en GPX: la versión 1 de Garmin, que es la que Strava dice que lee; no tiene potencia, que va
# suelta en <extensions>, como en los GPX de Strava.
TPX_NS = "http://www.garmin.com/xmlschemas/TrackPointExtension/v1"
SENSORS = ("atemp", "hr", "cad")  # en el orden de su esquema
SENSOR_TAGS = {"hr": "hr", "heartrate": "hr", "heart_rate": "hr", "cad": "cad", "cadence": "cad", "runcadence": "cad", "atemp": "atemp",
               "temp": "atemp", "temperature": "atemp", "power": "power", "watts": "power", "powerinwatts": "power"}
KML_SENSORS = {"hr": "heartrate", "cad": "cadence", "power": "power", "atemp": "temperature"}
JSON_SENSORS = {"hr": "heartRates", "cad": "cadences", "power": "watts", "atemp": "temperatures"}  # los nombres de togeojson
LAT_NAMES = ("lat", "latitude", "latitud", "y", "lat_dd")
LON_NAMES = ("lon", "lng", "long", "longitude", "longitud", "x", "lon_dd")
NAME_NAMES = ("name", "nombre", "title", "titulo", "título", "label", "etiqueta")
DESC_NAMES = ("description", "descripcion", "descripción", "desc", "notes", "notas")
# Campos que sirven de título cuando ninguno se llama «nombre»: el primero de la lista que aparezca en el nombre del campo.
TITLE_WORDS = ("nombre", "name", "titulo", "title", "rotulo", "etiqueta", "label", "toponim", "denominac", "lugar", "tienda", "cliente",
               "estacion", "municip", "localidad", "poblacion", "refcat")
# Datos de un GPX que no tienen sitio propio en KML ni en GeoJSON, con el título que se ve en Google Earth.
GPX_LABELS = {"es": {"sym": "Símbolo", "type": "Tipo", "cmt": "Comentario", "link": "Enlace"},
              "en": {"sym": "Symbol", "type": "Type", "cmt": "Comment", "link": "Link"}}
OLD_KEYS = {"sym": "simbolo", "type": "tipo", "cmt": "comentario"}  # los KML que ya se han convertido aquí

NOTES = {
    "es": {"summary": "{points} punto(s), {lines} línea(s) o pista(s) y {polygons} polígono(s).",
           "polygons_dropped": "{n} polígono(s) no se han incluido: GPX solo tiene puntos, rutas y pistas.",
           "bad_rows": "{n} fila(s) sin coordenadas válidas se han saltado.", "bad_coords": "{n} coordenada(s) fuera de rango se han descartado.",
           "columns": "Coordenadas de las columnas «{lat}» y «{lon}».", "column": "Coordenadas de la columna «{name}».", "empty": "No hay ninguna geometría.",
           "single": "{n} tramo(s) o ruta(s) de un solo punto no son una línea y se han dejado fuera.",
           "no_prj": "La capa no trae .prj: sus coordenadas se han tomado como WGS84 (latitud y longitud)."},
    "en": {"summary": "{points} point(s), {lines} line(s) or track(s) and {polygons} polygon(s).",
           "polygons_dropped": "{n} polygon(s) were not included: GPX only has points, routes and tracks.",
           "bad_rows": "{n} row(s) without valid coordinates were skipped.", "bad_coords": "{n} out-of-range coordinate(s) were discarded.",
           "columns": "Coordinates from the “{lat}” and “{lon}” columns.", "column": "Coordinates from the “{name}” column.", "empty": "There is no geometry.",
           "single": "{n} single-point segment(s) or route(s) are not a line and were left out.",
           "no_prj": "The layer has no .prj: its coordinates were taken as WGS84 (latitude and longitude)."},
}


@dataclass(slots=True)
class Pt:
    lon: float
    lat: float
    ele: float | None = None
    time: datetime | None = None
    sensors: dict | None = None  # pulso (hr), cadencia (cad), potencia (power) y temperatura (atemp)


@dataclass
class Feature:
    kind: str  # point, line, polygon
    parts: list[list[Pt]]  # point: [[pt]]; line: tramos; polygon: anillos (el primero, el exterior)
    name: str = ""
    desc: str = ""
    props: dict = field(default_factory=dict)
    # Nombre original de los campos de nombre y descripción («nombre», «Title»…): el GeoJSON de salida los conserva en
    # vez de renombrarlos a name y description (las columnas de un Shapefile no cambian al convertirlo, D-267).
    keys: tuple[str, str] = ("name", "description")
    group: int = 0  # los trozos de un mismo elemento (las islas de un municipio): al escribirlo vuelve a ser uno solo


def _grouped(features: list[Feature]) -> list[list[Feature]]:
    out: list[list[Feature]] = []
    for f in features:
        if f.group and out and out[-1][0].group == f.group:
            out[-1].append(f)
        else:
            out.append([f])
    return out


class Budget:
    def __init__(self):
        self.points = 0
        self.bad = 0
        self.single = 0  # tramos o rutas de un solo punto: no son una línea
        self.no_prj = False
        self.metres = False  # alguna coordenada es tan grande que está en metros (UTM u otra proyección) y no en grados

    def take(self, n: int = 1) -> None:
        self.points += n
        if self.points > MAX_POINTS:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "geo_too_many_points")


    def reject(self, lon: float, lat: float) -> None:
        self.bad += 1
        self.metres = self.metres or max(abs(lon), abs(lat)) > 1000


def _valid(lon: float, lat: float) -> bool:
    return math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90


def _read(path: Path) -> bytes:
    if path.stat().st_size > MAX_BYTES:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"geo_file_too_big:>{MAX_BYTES // 1048576}")
    return path.read_bytes()


def _safe_xml(raw: bytes):
    import defusedxml.ElementTree as DET
    from defusedxml import DefusedXmlException

    # Los TCX que devuelve Strava empiezan con espacios, y así la declaración <?xml …?> no es válida.
    raw = raw.removeprefix(b"\xef\xbb\xbf").lstrip()
    try:
        return DET.fromstring(raw, forbid_dtd=False, forbid_entities=True, forbid_external=True)
    except (DefusedXmlException, ValueError) as exc:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "xml_entities") from exc
    except SyntaxError as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "XML no válido") from exc


def _time(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        value = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    try:
        return value.astimezone(timezone.utc)  # GPX pide las horas en UTC: con «+02:00» algunos GPS las leen mal
    except (OverflowError, ValueError):
        return value


def _iso(value: datetime) -> str:
    try:
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except (OverflowError, ValueError):
        return value.replace(tzinfo=None).isoformat() + "Z"


# --- GPX --------------------------------------------------------------------------------------------------------------


def read_gpx(raw: bytes, budget: Budget) -> list[Feature]:
    import gpxpy
    import gpxpy.gpx

    _safe_xml(raw)  # entidades fuera antes de que gpxpy las vea
    # La codificación declarada (Latin-1 incluida) y el texto sin la declaración, para que no se lea dos veces.
    m = re.match(rb'\s*<\?xml[^>]*encoding=["\']([A-Za-z0-9._-]+)["\'][^>]*\?>', raw)
    try:
        text = raw.decode(m.group(1).decode() if m else "utf-8", errors="replace")
    except LookupError:
        text = raw.decode("utf-8", errors="replace")
    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text.lstrip("\ufeff"))
    try:
        gpx = gpxpy.parse(text)
    except (gpxpy.gpx.GPXException, ValueError) as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "GPX no válido") from exc

    def pt(p) -> Pt | None:
        if p.latitude is None or p.longitude is None or not _valid(p.longitude, p.latitude):
            budget.bad += 1
            return None
        budget.take()
        ele = p.elevation if p.elevation is not None and math.isfinite(p.elevation) else None
        return Pt(p.longitude, p.latitude, ele, p.time if p.time is None or p.time.tzinfo else p.time.replace(tzinfo=timezone.utc),
                  _sensors((el.tag, el.text) for ext in p.extensions for el in ext.iter()) if p.extensions else None)

    def extra(x) -> dict:
        found = (("sym", getattr(x, "symbol", None)), ("type", x.type), ("cmt", x.comment if x.description else None), ("link", x.link))
        return {k: v for k, v in found if v}

    features = []
    for w in gpx.waypoints:
        p = pt(w)
        if p:
            features.append(Feature("point", [[p]], w.name or "", w.description or w.comment or "", extra(w)))
    for r in gpx.routes:
        points = [p for p in (pt(x) for x in r.points) if p]
        if len(points) >= 2:
            features.append(Feature("line", [points], r.name or "", r.description or r.comment or "", {**extra(r), "gpx": "ruta"}))
        elif points:
            budget.single += 1
    for t in gpx.tracks:
        parts = [[p for p in (pt(x) for x in seg.points) if p] for seg in t.segments]
        budget.single += sum(1 for part in parts if len(part) == 1)
        parts = [part for part in parts if len(part) >= 2]
        if parts:
            features.append(Feature("line", parts, t.name or "", t.description or t.comment or "", extra(t)))
    named = [f for f in features if f.kind == "line"]
    if len(named) == 1 and not named[0].name:
        named[0].name = gpx.name or ""  # Garmin Connect y otros solo ponen el nombre en los metadatos
    return features


def _sensors(pairs) -> dict | None:
    """Los sensores de un punto entre pares (etiqueta, valor), se llamen como se llamen en cada programa."""
    out = {}
    for tag, value in pairs:
        key = SENSOR_TAGS.get(str(tag).rsplit("}", 1)[-1].lower())
        try:
            number = float(value) if key else 0.0
        except (TypeError, ValueError):
            continue
        if key and math.isfinite(number) and (number > 0 or key != "hr"):
            out[key] = round(number, 1) if key == "atemp" else round(number)
    return out or None


def sensor_extensions(sensors: dict) -> list:
    """Los sensores de un punto como elementos de <extensions> de un GPX."""
    import xml.etree.ElementTree as ET

    out = []
    if "power" in sensors:
        out.append(ET.Element("power"))
        out[0].text = str(sensors["power"])
    if any(k in sensors for k in SENSORS):
        ext = ET.Element(f"{{{TPX_NS}}}TrackPointExtension")
        for key in SENSORS:
            if key in sensors:
                ET.SubElement(ext, f"{{{TPX_NS}}}{key}").text = str(sensors[key])
        out.append(ext)
    return out


def _plain_text(f: Feature) -> str:
    """La descripción para un GPS, que no entiende HTML; sin ella, los datos del lugar, que en GPX no tienen otro sitio."""
    if f.desc:
        return _xml(html_text(f.desc))
    used = {"gpx", "gpx_tipo", "gx_media_links", *GPX_LABELS["es"], *OLD_KEYS.values()}
    return _xml("\n".join(f"{k}: {v}" for k, v in f.props.items() if k and k not in used and isinstance(v, str) and v.strip()))


def write_gpx(features: list[Feature], name: str) -> tuple[str, int]:
    import gpxpy.gpx

    gpx = gpxpy.gpx.GPX()
    gpx.name = _xml(name)
    gpx.creator = "conversor"
    dropped = 0
    lines = sum(1 for f in features if f.kind == "line")
    for f in features:
        def prop(key: str, f=f) -> str | None:
            return f.props.get(key) or f.props.get(OLD_KEYS.get(key, "")) or None

        if f.kind == "polygon":
            dropped += 1
            continue
        if f.kind == "point":
            p = f.parts[0][0]
            item = gpxpy.gpx.GPXWaypoint(p.lat, p.lon, elevation=p.ele, time=p.time, symbol=prop("sym"))
            gpx.waypoints.append(item)
        elif (f.props.get("gpx") or f.props.get("gpx_tipo")) == "ruta" and len(f.parts) == 1:
            item = gpxpy.gpx.GPXRoute()
            item.points = [gpxpy.gpx.GPXRoutePoint(p.lat, p.lon, elevation=p.ele, time=p.time) for p in f.parts[0]]
            gpx.routes.append(item)
        else:
            item = gpxpy.gpx.GPXTrack()
            for part in f.parts:
                seg = gpxpy.gpx.GPXTrackSegment()
                for p in part:
                    point = gpxpy.gpx.GPXTrackPoint(p.lat, p.lon, elevation=p.ele, time=p.time)
                    if p.sensors:
                        gpx.nsmap["gpxtpx"] = TPX_NS
                        point.extensions = sensor_extensions(p.sensors)
                    seg.points.append(point)
                item.segments.append(seg)
            gpx.tracks.append(item)
        # Un reloj o una aplicación enseña la pista por su nombre: sin él, el del archivo.
        item.name = f.name or (_xml(name) if f.kind == "line" and lines == 1 else None)
        item.description, item.comment = _plain_text(f) or None, prop("cmt")
        item.type, item.link = prop("type"), prop("link")
    return gpx.to_xml(version="1.1"), dropped


# --- KML --------------------------------------------------------------------------------------------------------------


def _q(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


def _coords(text: str, budget: Budget) -> list[Pt]:
    out = []
    for item in (text or "").split():
        parts = item.split(",")
        try:
            lon, lat = float(parts[0]), float(parts[1])
            ele = float(parts[2]) if len(parts) > 2 and parts[2] else None
        except (ValueError, IndexError):
            budget.bad += 1
            continue
        if not _valid(lon, lat):
            budget.reject(lon, lat)
            continue
        budget.take()
        out.append(Pt(lon, lat, ele if ele is not None and math.isfinite(ele) else None))
    return out


def _no_flat_zero(el, pts: list[Pt]) -> list[Pt]:
    """Sin altura si todas son 0: My Maps y Google Earth escriben «,0» en lo que va pegado al suelo, donde KML no la usa."""
    mode = next((c.text for c in el if c.tag.endswith("}altitudeMode")), "") or ""
    if "absolute" not in mode and all(not p.ele for p in pts):
        for p in pts:
            p.ele = None
    return pts


def _geometries(el, budget: Budget, depth: int = 0) -> list[tuple[str, list[list[Pt]]]]:
    """(tipo, partes) de cada geometría de un Placemark, también dentro de MultiGeometry y gx:MultiTrack."""
    local = el.tag.rsplit("}", 1)[-1]
    if local in ("MultiGeometry", "MultiTrack"):
        if depth > MAX_DEPTH:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "data_too_deep")
        out = []
        for child in el:
            out += _geometries(child, budget, depth + 1)
        return out
    if local == "Point":
        pts = _no_flat_zero(el, _coords(el.findtext(_q(KML_NS, "coordinates")) or "", budget)[:1])
        return [("point", [pts[:1]])] if pts else []
    if local in ("LineString", "LinearRing"):
        pts = _no_flat_zero(el, _coords(el.findtext(_q(KML_NS, "coordinates")) or "", budget))
        return [("line", [pts])] if len(pts) >= 2 else []
    if local == "Polygon":
        rings = []
        for boundary in ("outerBoundaryIs", "innerBoundaryIs"):
            for b in el.findall(_q(KML_NS, boundary)):
                ring = _coords(b.findtext(f"{_q(KML_NS, 'LinearRing')}/{_q(KML_NS, 'coordinates')}") or "", budget)
                if len(ring) >= 4:
                    rings.append(ring)
        return [("polygon", rings)] if rings else []
    if local == "Track":
        whens = [_time(w.text) for w in el.findall(_q(KML_NS, "when"))]
        arrays = {a.get("name"): [v.text for v in a if v.tag.endswith("}value")] for a in el.iter(_q(GX_NS, "SimpleArrayData"))}
        pts = []
        for i, c in enumerate(el.findall(_q(GX_NS, "coord"))):
            parts = (c.text or "").split()
            try:
                lon, lat = float(parts[0]), float(parts[1])
                ele = float(parts[2]) if len(parts) > 2 else None
                ele = ele if ele is not None and math.isfinite(ele) else None
            except (ValueError, IndexError):
                budget.bad += 1
                continue
            if not _valid(lon, lat):
                budget.reject(lon, lat)
                continue
            budget.take()
            sensors = _sensors((k, v[i]) for k, v in arrays.items() if i < len(v)) if arrays else None
            pts.append(Pt(lon, lat, ele, whens[i] if i < len(whens) else None, sensors))
        return [("line", [_no_flat_zero(el, pts)])] if len(pts) >= 2 else []
    return []


def read_kml(raw: bytes, budget: Budget) -> list[Feature]:
    root = _safe_xml(raw)
    if not root.tag.endswith("kml") and root.tag.rsplit("}", 1)[-1] not in ("Document", "Folder", "Placemark"):
        raise ToolError(ErrorCode.CORRUPT_FILE, "KML no válido")
    # KML 2.0/2.1 usan otro espacio de nombres: se lee igual con el de 2.2.
    for el in root.iter():
        if el.tag.startswith("{http://earth.google.com/kml/") or (isinstance(el.tag, str) and not el.tag.startswith("{")):
            el.tag = "{" + KML_NS + "}" + el.tag.rsplit("}", 1)[-1]  # KML 2.0/2.1 o sin espacio de nombres
    features = []
    for pm in root.iter(_q(KML_NS, "Placemark")):
        name = (pm.findtext(_q(KML_NS, "name")) or "").strip()
        desc = (pm.findtext(_q(KML_NS, "description")) or "").strip()
        props = {}
        for data in pm.iter(_q(KML_NS, "Data")):
            if data.get("name") == "gpx_tipo":
                props["gpx"] = data.findtext(_q(KML_NS, "value")) or ""
                continue
            props[data.get("name", "")] = data.findtext(_q(KML_NS, "value")) or ""
        for data in pm.iter(_q(KML_NS, "SimpleData")):
            props[data.get("name", "")] = data.text or ""
        when = _time(pm.findtext(f"{_q(KML_NS, 'TimeStamp')}/{_q(KML_NS, 'when')}") or pm.findtext(f"{_q(KML_NS, 'TimeSpan')}/{_q(KML_NS, 'begin')}"))
        geoms = []
        for child in pm:
            geoms += _geometries(child, budget)
        lines = [parts for kind, parts in geoms if kind == "line"]
        if lines and all(k == "line" for k, _ in geoms):
            features.append(Feature("line", [p for parts in lines for p in parts], name, desc, props))
            continue
        for kind, parts in geoms:
            if kind == "point" and when:
                parts[0][0].time = when
            features.append(Feature(kind, parts, name, desc, dict(props)))
    if not features and next(root.iter(_q(KML_NS, "NetworkLink")), None) is not None:
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "kml_network_link")  # solo una dirección de Internet, sin el mapa
    return features


def _kml_coords(points: list[Pt]) -> str:
    return " ".join(f"{p.lon:.7f},{p.lat:.7f}" + (f",{p.ele:.2f}" if p.ele is not None else "") for p in points)


def _kml_color(props: dict, color: str, opacity: str, default: float) -> str:
    """Un color de simplestyle («#ff8800» y su opacidad, los de geojson.io) como lo escribe KML (aabbggrr)."""
    m = re.fullmatch(r"#?([0-9a-f]{3}|[0-9a-f]{6})", str(props.get(color) or "").strip().lower())
    if not m:
        return ""
    code = m.group(1) if len(m.group(1)) == 6 else "".join(c * 2 for c in m.group(1))
    alpha = props.get(opacity)
    alpha = min(1.0, max(0.0, alpha)) if isinstance(alpha, (int, float)) and math.isfinite(alpha) else default
    return f"{round(alpha * 255):02x}{code[4:]}{code[2:4]}{code[:2]}"


def _own_style(pm, f: Feature) -> set[str]:
    """El estilo propio de un lugar que trae sus colores; devuelve las propiedades que ya no hace falta repetir."""
    import xml.etree.ElementTree as ET

    if f.kind == "point":
        color = _kml_color(f.props, "marker-color", "", 1.0)
        if not color:
            return set()
        icon = ET.SubElement(ET.SubElement(pm, _q(KML_NS, "Style")), _q(KML_NS, "IconStyle"))
        ET.SubElement(icon, _q(KML_NS, "color")).text = color
        # Una chincheta blanca, que toma el color; la de siempre es amarilla y lo mezclaría.
        ET.SubElement(ET.SubElement(icon, _q(KML_NS, "Icon")), _q(KML_NS, "href")).text = "http://maps.google.com/mapfiles/kml/paddle/wht-blank.png"
        return {"marker-color", "marker-size", "marker-symbol"}
    stroke, fill = _kml_color(f.props, "stroke", "stroke-opacity", 1.0), _kml_color(f.props, "fill", "fill-opacity", 0.33)
    if not stroke and not fill:
        return set()
    style = ET.SubElement(pm, _q(KML_NS, "Style"))
    line = ET.SubElement(style, _q(KML_NS, "LineStyle"))
    ET.SubElement(line, _q(KML_NS, "color")).text = stroke or LINE_COLOR
    width = f.props.get("stroke-width")
    ET.SubElement(line, _q(KML_NS, "width")).text = f"{width:g}" if isinstance(width, (int, float)) and 0 < width < 100 else "3"
    ET.SubElement(ET.SubElement(style, _q(KML_NS, "PolyStyle")), _q(KML_NS, "color")).text = fill or FILL_COLOR
    return {"stroke", "stroke-width", "stroke-opacity", "fill", "fill-opacity"}


def _titles(features: list[Feature], name: str) -> None:
    """Un título para lo que no lo tiene: sin él, Google Earth enseña una lista de lugares en blanco."""
    lines = [f for f in features if f.kind == "line"]
    if len(lines) == 1 and not lines[0].name and "gpx" not in lines[0].props:
        lines[0].name = name
    if any(f.name for f in features):
        return
    keys = [k for k in dict.fromkeys(k for f in features for k in f.props) if k and k not in GPX_LABELS["es"] and k != "gpx"]
    texts = [k for k in keys if any(isinstance(v, str) and re.search(r"[^\W\d]", v) for v in (f.props.get(k) for f in features[:200]))]
    key = next((k for word in TITLE_WORDS for k in keys if word in plain(k)), None) or next(iter(texts), None)
    for f in features if key else ():
        value = f.props.get(key)
        f.name = str(value)[:200] if value is not None and not isinstance(value, (dict, list)) else ""


def write_kml(features: list[Feature], name: str, locale: str = "es") -> bytes:
    import xml.etree.ElementTree as ET

    _titles(features, name)
    labels = GPX_LABELS.get(locale, GPX_LABELS["es"])

    ET.register_namespace("", KML_NS)
    ET.register_namespace("gx", GX_NS)
    kml = ET.Element(_q(KML_NS, "kml"))
    doc = ET.SubElement(kml, _q(KML_NS, "Document"))
    ET.SubElement(doc, _q(KML_NS, "name")).text = _xml(name)
    style = ET.SubElement(doc, _q(KML_NS, "Style"), id="linea")
    line = ET.SubElement(style, _q(KML_NS, "LineStyle"))
    ET.SubElement(line, _q(KML_NS, "color")).text = LINE_COLOR
    ET.SubElement(line, _q(KML_NS, "width")).text = "3"
    poly = ET.SubElement(style, _q(KML_NS, "PolyStyle"))
    ET.SubElement(poly, _q(KML_NS, "color")).text = FILL_COLOR
    sensors = [k for k in KML_SENSORS if any(p.sensors and k in p.sensors for f in features if f.kind == "line" for part in f.parts for p in part)]
    if sensors:
        schema = ET.SubElement(doc, _q(KML_NS, "Schema"), id="sensores")
        for k in sensors:
            ET.SubElement(schema, _q(GX_NS, "SimpleArrayField"), name=KML_SENSORS[k], type="float" if k == "atemp" else "int")
    places = []  # cada punto, un lugar; las líneas y polígonos de un mismo elemento, uno solo con todos
    for group in _grouped(features):
        places += [[f] for f in group if f.kind == "point"]
        places += [rest] if (rest := [f for f in group if f.kind != "point"]) else []
    for group in places:
        f = group[0]
        pm = ET.SubElement(doc, _q(KML_NS, "Placemark"))
        if f.name:
            ET.SubElement(pm, _q(KML_NS, "name")).text = _xml(f.name)
        if f.desc:
            ET.SubElement(pm, _q(KML_NS, "description")).text = _xml(f.desc)
        # El orden de KML: la hora, el estilo, los datos y la geometría.
        if f.kind == "point" and f.parts[0][0].time:
            ET.SubElement(ET.SubElement(pm, _q(KML_NS, "TimeStamp")), _q(KML_NS, "when")).text = _iso(f.parts[0][0].time)
        shown = _own_style(pm, f)
        if not shown and f.kind != "point":
            ET.SubElement(pm, _q(KML_NS, "styleUrl")).text = "#linea"
        props = {k: v for k, v in f.props.items() if k and v not in (None, "") and k != "gpx" and k not in shown}
        if f.props.get("gpx") == "ruta":
            props["gpx_tipo"] = "ruta"  # para que vuelva a GPX como ruta y no como pista
        if props:
            ext = ET.SubElement(pm, _q(KML_NS, "ExtendedData"))
            for k, v in props.items():
                data = ET.SubElement(ext, _q(KML_NS, "Data"), name=_xml(str(k))[:200])
                if k in labels:
                    ET.SubElement(data, _q(KML_NS, "displayName")).text = labels[k]
                ET.SubElement(data, _q(KML_NS, "value")).text = _xml(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
        if f.kind == "point":
            ET.SubElement(ET.SubElement(pm, _q(KML_NS, "Point")), _q(KML_NS, "coordinates")).text = _kml_coords(f.parts[0][:1])
            continue
        lines = [part for g in group if g.kind == "line" for part in g.parts]
        polygons = [g.parts for g in group if g.kind == "polygon"]
        parent = pm if len(lines) + len(polygons) == 1 else ET.SubElement(pm, _q(KML_NS, "MultiGeometry"))
        for rings in polygons:
            pg = ET.SubElement(parent, _q(KML_NS, "Polygon"))
            for i, ring in enumerate(rings):
                b = ET.SubElement(pg, _q(KML_NS, "outerBoundaryIs" if i == 0 else "innerBoundaryIs"))
                lr = ET.SubElement(b, _q(KML_NS, "LinearRing"))
                ET.SubElement(lr, _q(KML_NS, "coordinates")).text = _kml_coords(ring)
        for part in lines:
            if all(p.time for p in part):
                # gx:Track guarda la hora de cada punto (Google Earth la usa para reproducir la ruta).
                track = ET.SubElement(parent, _q(GX_NS, "Track"))
                ET.SubElement(track, _q(KML_NS, "altitudeMode")).text = "clampToGround"
                for p in part:
                    ET.SubElement(track, _q(KML_NS, "when")).text = _iso(p.time)
                for p in part:
                    # Sin altura, dos valores: un 0 inventado volvería a GPX como altura 0.
                    ET.SubElement(track, _q(GX_NS, "coord")).text = f"{p.lon:.7f} {p.lat:.7f}" + (f" {p.ele:.2f}" if p.ele is not None else "")
                own = [k for k in sensors if any(p.sensors and k in p.sensors for p in part)]
                if own:
                    ext = ET.SubElement(ET.SubElement(track, _q(KML_NS, "ExtendedData")), _q(KML_NS, "SchemaData"), schemaUrl="#sensores")
                    for k in own:
                        array = ET.SubElement(ext, _q(GX_NS, "SimpleArrayData"), name=KML_SENSORS[k])
                        for p in part:
                            ET.SubElement(array, _q(GX_NS, "value")).text = str((p.sensors or {}).get(k, ""))
            else:
                ls = ET.SubElement(parent, _q(KML_NS, "LineString"))
                ET.SubElement(ls, _q(KML_NS, "tessellate")).text = "1"
                ET.SubElement(ls, _q(KML_NS, "coordinates")).text = _kml_coords(part)
    ET.indent(kml)
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(kml, encoding="utf-8") + b"\n"


_XML_BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]")


def _xml(text: str) -> str:
    return _XML_BAD.sub("", text)


# --- GeoJSON ------------------------------------------------------------------------------------------------------------


def _gj_pt(c, budget: Budget) -> Pt | None:
    try:
        lon, lat = float(c[0]), float(c[1])
        ele = float(c[2]) if len(c) > 2 and c[2] is not None else None
    except (TypeError, ValueError, IndexError):
        budget.bad += 1
        return None
    ele = ele if ele is not None and math.isfinite(ele) else None
    if not _valid(lon, lat):
        budget.reject(lon, lat)
        return None
    budget.take()
    return Pt(lon, lat, ele)


def read_geojson(raw: bytes, budget: Budget) -> list[Feature]:
    def no_constants(name):
        raise ValueError(name)  # NaN e Infinity no son JSON válido

    try:
        data = json.loads(raw.decode("utf-8-sig"), parse_constant=no_constants)
    except (ValueError, RecursionError) as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "GeoJSON no válido") from exc
    items = data.get("features") if isinstance(data, dict) and data.get("type") == "FeatureCollection" else [data]
    if not isinstance(items, list):
        raise ToolError(ErrorCode.CORRUPT_FILE, "GeoJSON no válido")
    features = []

    def geometry(geom, props: dict) -> None:
        if not isinstance(geom, dict):
            return
        kind, c = geom.get("type"), geom.get("coordinates")
        lower = {str(k).lower(): k for k in props}
        name_key = next((lower[k] for k in ("name", "nombre", "title", "titulo", "título") if k in lower and props[lower[k]]), None)
        desc_key = next((lower[k] for k in ("description", "descripcion", "descripción", "desc") if k in lower and props[lower[k]]), None)
        name = str(props[name_key]) if name_key else ""
        desc = str(props[desc_key]) if desc_key else ""
        # Los datos de cada punto, como los escribe togeojson: sueltos o, en su versión nueva, en coordinateProperties.
        by_point = props.get("coordinateProperties") if isinstance(props.get("coordinateProperties"), dict) else {}
        times = props.get("coordTimes") or by_point.get("times")
        arrays = {k: v for k, v in ((k, props.get(n) or by_point.get(n) or (by_point.get("heart") if k == "hr" else None))
                                    for k, n in JSON_SENSORS.items()) if isinstance(v, list)} if kind in ("LineString", "MultiLineString") else {}
        used = {name_key, desc_key, "coordTimes", "time", *(("coordinateProperties",) if by_point else ()), *(JSON_SENSORS[k] for k in arrays)}
        rest = {k: v for k, v in props.items() if k not in used}
        try:
            if kind == "Point":
                p = _gj_pt(c, budget)
                if p:
                    p.time = _time(props.get("time")) if isinstance(props.get("time"), str) else None
                    features.append(Feature("point", [[p]], name, desc, rest))
            elif kind == "MultiPoint":
                for item in c:
                    p = _gj_pt(item, budget)
                    if p:
                        features.append(Feature("point", [[p]], name, desc, dict(rest)))
            elif kind in ("LineString", "MultiLineString"):
                lines = [c] if kind == "LineString" else c
                time_lists = [times] if kind == "LineString" else (times or [])
                multi = kind == "MultiLineString"
                parts = []
                for i, line in enumerate(lines):
                    pts = []
                    own = {k: (v[i] if i < len(v) and isinstance(v[i], list) else []) if multi else v for k, v in arrays.items()}
                    for j, item in enumerate(line):
                        p = _gj_pt(item, budget)
                        if p:
                            tl = time_lists[i] if i < len(time_lists) and isinstance(time_lists[i], list) else []
                            p.time = _time(tl[j]) if j < len(tl) and isinstance(tl[j], str) else None
                            p.sensors = _sensors((k, v[j]) for k, v in own.items() if j < len(v)) if own else None
                            pts.append(p)
                    if len(pts) >= 2:
                        parts.append(pts)
                if parts:
                    features.append(Feature("line", parts, name, desc, rest))
            elif kind in ("Polygon", "MultiPolygon"):
                for polygon in ([c] if kind == "Polygon" else c):
                    rings = [[p for p in (_gj_pt(item, budget) for item in ring) if p] for ring in polygon]
                    rings = [r for r in rings if len(r) >= 4]
                    if rings:
                        features.append(Feature("polygon", rings, name, desc, dict(rest)))
            elif kind == "GeometryCollection":
                for g in geom.get("geometries") or []:
                    geometry(g, props)
        except TypeError as exc:
            raise ToolError(ErrorCode.CORRUPT_FILE, "GeoJSON no válido") from exc

    for n, item in enumerate(items, 1):
        start = len(features)
        props = item.get("properties") if isinstance(item, dict) and isinstance(item.get("properties"), dict) else {}
        if isinstance(item, dict) and item.get("type") == "Feature":
            geometry(item.get("geometry"), props)
        else:
            geometry(item, {})
        lower = {str(k).lower(): k for k in props}
        name_key = next((lower[k] for k in ("name", "nombre", "title", "titulo", "título") if k in lower and props[lower[k]]), "name")
        desc_key = next((lower[k] for k in ("description", "descripcion", "descripción", "desc") if k in lower and props[lower[k]]),
                        "description")
        for f in features[start:]:
            f.keys = (str(name_key), str(desc_key))
            f.group = n if len(features) - start > 1 else 0
    return features


def write_geojson(features: list[Feature]) -> bytes:
    out = []
    for group in _grouped(features):
        f = group[0]

        def c(p: Pt) -> list:
            return [round(p.lon, 7), round(p.lat, 7)] + ([round(p.ele, 2)] if p.ele is not None else [])

        props = {**({f.keys[0]: f.name} if f.name else {}), **({f.keys[1]: f.desc} if f.desc else {}),
                 **{k: v for k, v in f.props.items() if k != "gpx"}}
        if f.kind == "point":
            p = f.parts[0][0]
            geom = {"type": "Point", "coordinates": c(p)}
            if p.time:
                props["time"] = _iso(p.time)
        elif f.kind == "line":
            lines = [[c(p) for p in part] for part in f.parts]
            geom = {"type": "LineString", "coordinates": lines[0]} if len(lines) == 1 else {"type": "MultiLineString", "coordinates": lines}
            if any(p.time for part in f.parts for p in part):
                times = [[_iso(p.time) if p.time else None for p in part] for part in f.parts]
                props["coordTimes"] = times[0] if len(times) == 1 else times
            for k, key in JSON_SENSORS.items():
                if any(p.sensors and k in p.sensors for part in f.parts for p in part):
                    values = [[(p.sensors or {}).get(k) for p in part] for part in f.parts]
                    props[key] = values[0] if len(values) == 1 else values
        else:
            geom = {"type": "Polygon", "coordinates": [[c(p) for p in ring] for ring in f.parts]}
        if len(group) > 1:
            shapes = [{"point": lambda g: ("Point", c(g.parts[0][0])), "line": lambda g: ("MultiLineString", [[c(p) for p in part] for part in g.parts]),
                       "polygon": lambda g: ("Polygon", [[c(p) for p in ring] for ring in g.parts])}[g.kind](g) for g in group]
            kinds = {kind for kind, _ in shapes}
            geom = ({"type": f"Multi{kinds.pop()}", "coordinates": [v for _, v in shapes]} if kinds in ({"Point"}, {"Polygon"}) else
                    {"type": "GeometryCollection", "geometries": [{"type": kind, "coordinates": v} for kind, v in shapes]})
        out.append({"type": "Feature", "geometry": geom, "properties": props})
    return (json.dumps({"type": "FeatureCollection", "features": out}, ensure_ascii=False, separators=(",", ":"),
                       allow_nan=False) + "\n").encode("utf-8")


# --- CSV y Shapefile ---------------------------------------------------------------------------------------------------


LAT_WORDS = {"lat", "latitud", "latitude", "latitudes", "coordy", "ycoord"}
LON_WORDS = {"lon", "lng", "long", "longitud", "longitude", "longitudes", "coordx", "xcoord"}
PAIR_TITLES = {"coordenadas", "coordinates", "coords", "coord", "coordenada", "latlng", "latlon", "latlong", "lonlat", "lnglat", "gps", "geo", "geopoint", "ubicacion",
               "location", "position", "posicion", "geolocalizacion", "wkt", "geom", "geometry", "geometria", "thegeom", "point", "punto"}
ELE_WORDS = {"ele", "elevation", "elevacion", "altitud", "altitude", "cota"}
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
PAIR = re.compile(r"\(?\s*([+-]?\d{1,3}(?:\.\d+)?)\s*[,;\s]\s*([+-]?\d{1,3}(?:\.\d+)?)(?:[,;\s]+[+-]?\d+(?:\.\d+)?)?\s*\)?")
PAIR_COMMAS = re.compile(r"\(?\s*([+-]?\d{1,3},\d+)\s*(?:[;/|]|,\s|\s)\s*([+-]?\d{1,3},\d+)\s*\)?")  # «40,4168, -3,7038»
WKT = re.compile(r"(?:SRID=4326;\s*)?(MULTI)?(POINT|LINESTRING|POLYGON)(?:\s*(?:ZM?|M))?\s*(\(.*\))", re.I | re.S)


def _column(header: list[str], names: tuple[str, ...], chosen: str) -> int | None:
    lowered = [h.strip().lower() for h in header]
    if chosen:
        return lowered.index(chosen.strip().lower()) if chosen.strip().lower() in lowered else None
    return next((i for i, h in enumerate(lowered) if h in names), None)


def _axis_column(header: list[str], names: tuple[str, ...], words: set[str], chosen: str) -> int | None:
    """La columna de un eje: por su nombre exacto o por una de sus palabras («Latitud (°)», «GPS Latitude», «coord_y»)."""
    found = _column(header, names, chosen)
    if found is not None or chosen:
        return found
    split = [re.findall(r"[a-z]+", plain(h)) for h in header]
    return next((i for i, ws in enumerate(split) if words & set(ws)), None) or next(
        (i for i, ws in enumerate(split) if "".join(ws) in words or any(w in "".join(ws) for w in words if len(w) >= 7)), None)


def _degrees(text: str) -> float | None:
    """Grados decimales de «40,4168», «40.4168° N», «40° 25' 0.5\" N» o «3º42'13\"O»; None si no es una coordenada."""
    text = plain(text.replace("º", "°").replace("°", " ")[:60])
    numbers = NUMBER.findall(text)
    rest = re.sub(r"deg|[\s'\"′″’”´`:+-]", "", NUMBER.sub("", text))
    if not 1 <= len(numbers) <= 3 or rest not in ("", "n", "s", "e", "w", "o", "norte", "sur", "este", "oeste", "north", "south", "east", "west"):
        return None
    values = [float(n.replace(",", ".")) for n in numbers]
    if any(v >= 60 for v in values[1:]) or any(not v.is_integer() for v in values[:-1]):
        return None
    value = sum(v / 60**i for i, v in enumerate(values))
    return -value if text.lstrip().startswith("-") or rest[:1] in ("s", "w") or rest in ("o", "oeste") else value


def _pair(text: str, lon_first: bool) -> tuple[float, float] | None:
    """(longitud, latitud) de una celda con las dos: «40.4168, -3.7038», «40,4168; -3,7038» o «40°25'0\"N 3°42'14\"W»."""
    text = text.strip()[:120]
    m = PAIR.fullmatch(text) or PAIR_COMMAS.fullmatch(text)
    halves = m.groups() if m else next((h for h in (re.split(sep, text) for sep in (r"(?<=[NSns])[\s,;]+", r"\s*[;/|]\s*", r",\s+")) if len(h) == 2), None)
    values = [_degrees(h) for h in halves] if halves else [None]
    if None in values:
        return None
    first, second = values
    return (first, second) if lon_first or abs(first) > 90 >= abs(second) else (second, first)


def _wkt(text: str, budget: Budget) -> list[tuple[str, list[list[Pt]]]]:
    """Las geometrías de una celda WKT («POINT (-3.7 40.4)»), que es como exporta a CSV Google My Maps, y PostGIS y QGIS."""
    m = WKT.fullmatch(text.strip())
    if not m:
        return []
    kind = {"POINT": "point", "LINESTRING": "line", "POLYGON": "polygon"}[m.group(2).upper()]

    def points(chunk: str) -> list[Pt]:
        return _coords(" ".join(",".join(c.split()[:3]) for c in chunk.strip("() \n").split(",")), budget)

    body = m.group(3).strip()
    if kind == "polygon":
        polygons = re.split(r"\)\s*\)\s*,\s*\(\s*\(", body) if m.group(1) else [body]
        rings = [[r for r in (points(c) for c in re.split(r"\)\s*,\s*\(", p)) if len(r) >= 4] for p in polygons]
        return [("polygon", r) for r in rings if r]
    chunks = [points(c) for c in re.split(r"\)\s*,\s*\(", body)]
    if kind == "point":
        return [("point", [[p]]) for c in chunks for p in c]
    lines = [c for c in chunks if len(c) >= 2]
    return [("line", lines)] if lines else []


def read_csv_points(ctx: ToolContext, path: Path, budget: Budget) -> tuple[list[Feature], list[str]]:
    from tools.utils.datos import read_csv, table_start

    t = NOTES.get(ctx.locale, NOTES["es"])
    o = ctx.options
    rows, _codec, _sep = read_csv(ctx, path, "auto")
    if not rows:
        raise ToolError(ErrorCode.CORRUPT_FILE, "CSV vacío")
    rows = rows[table_start(rows):]
    seen: dict[str, int] = {}
    header = []
    for h in rows[0]:  # dos columnas «Teléfono»: la segunda no pisa a la primera
        seen[h] = seen.get(h, 0) + 1
        header.append(f"{h} {seen[h]}" if h and seen[h] > 1 else h)
    lat_i = _axis_column(header, LAT_NAMES, LAT_WORDS, o.columna_latitud)
    lon_i = _axis_column(header, LON_NAMES, LON_WORDS, o.columna_longitud)
    both = lat_i if lat_i is not None and lat_i == lon_i else None
    if both is None and (lat_i is None or lon_i is None) and not (o.columna_latitud or o.columna_longitud):
        # Latitud y longitud en una sola celda: por el título o porque todas las celdas de la columna son un par con decimales.
        def cells(i: int) -> list[str]:
            return [r[i].strip() for r in rows[1:200] if i < len(r) and r[i].strip()][:20]

        both = next((i for i, h in enumerate(header) if "".join(re.findall(r"[a-z]+", plain(h))) in PAIR_TITLES
                     and any(_pair(c, False) or WKT.fullmatch(c) for c in cells(i))), None)
        if both is None:
            both = next((i for i in range(len(header)) if cells(i) and all(WKT.fullmatch(c) or (len(c) <= 120 and len(re.findall(r"\.\d{3,}", c)) == 2 and PAIR.fullmatch(c))
                                                                           for c in cells(i))), None)
    if both is None and (lat_i is None or lon_i is None):
        raise ToolError(ErrorCode.INVALID_OPTIONS, "geo_no_columns")
    where = (both,) if both is not None else (lat_i, lon_i)
    lon_first = both is not None and re.search(r"lo?ng?\w*[\W_]*lat", plain(header[both][:100])) is not None
    name_i, desc_i = _column(header, NAME_NAMES, ""), _column(header, DESC_NAMES, "")
    ele_i = next((i for i, h in enumerate(header) if i not in where and ELE_WORDS & set(re.findall(r"[a-z]+", plain(h)))), None)
    features, bad = [], 0
    for row in rows[1:]:
        while len(row) > len(header) and not row[-1].strip():
            row = row[:-1]
        if len(row) > len(header):
            bad += 1  # más campos que el encabezado: la coma decimal sin comillas descoloca las columnas
            continue
        cell = [row[i] if i < len(row) else "" for i in where]
        geoms = _wkt(cell[0], budget) if both is not None else []
        if not geoms:
            lon, lat = (_pair(cell[0], lon_first) or (None, None)) if both is not None else (_degrees(cell[1]), _degrees(cell[0]))
            if lon is None or lat is None or not _valid(lon, lat):
                budget.metres = budget.metres or max(abs(lon or 0), abs(lat or 0)) > 1000
                bad += 1
                continue
            budget.take()
            ele = _degrees(row[ele_i]) if ele_i is not None and ele_i < len(row) else None
            geoms = [("point", [[Pt(lon, lat, ele)]])]
        props = {header[i]: v for i, v in enumerate(row) if i not in (*where, name_i, desc_i) and v}
        for kind, parts in geoms:
            features.append(Feature(kind, parts, row[name_i] if name_i is not None and name_i < len(row) else "",
                                    row[desc_i] if desc_i is not None and desc_i < len(row) else "", dict(props)))
    notes = [t["column"].format(name=header[both]) if both is not None else t["columns"].format(lat=header[lat_i], lon=header[lon_i])]
    if bad:
        notes.append(t["bad_rows"].format(n=bad))
    return features, notes


def read_kmz(path: Path, budget: Budget) -> list[Feature]:
    check_zip(path)
    try:
        return _read_kmz(path, budget)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError) as exc:  # CRC, cifrado o método no admitido
        raise ToolError(ErrorCode.CORRUPT_FILE, "kmz") from exc


def _read_kmz(path: Path, budget: Budget) -> list[Feature]:
    with zipfile.ZipFile(path) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".kml") and ".." not in n]
        if not names:
            raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "kmz_no_kml")
        main = "doc.kml" if "doc.kml" in names else next(n for n in names if n.count("/") == min(x.count("/") for x in names))
        info = zf.getinfo(main)
        if info.file_size > MAX_BYTES:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"geo_file_too_big:>{MAX_BYTES // 1048576}")
        return read_kml(zf.read(info), budget)


def shapefiles(ctx: ToolContext, path: Path, n: int) -> list[tuple[str, Path]]:
    """Las capas (.shp con su .shx y .dbf) de un ZIP, copiadas con nombres seguros en el directorio del trabajo."""
    check_zip(path)
    out = ctx.work / f"shp-{n}"
    out.mkdir(parents=True, exist_ok=True)
    layers: list[tuple[str, Path]] = []
    with zipfile.ZipFile(path) as zf:
        members = {m.filename.replace("\\", "/"): m for m in zf.infolist() if not m.is_dir() and ".." not in m.filename}
        stems = sorted({k.rsplit(".", 1)[0] for k in members if k.lower().endswith(".shp")})
        for i, stem in enumerate(stems[:20]):
            for ext in ("shp", "shx", "dbf", "prj", "cpg"):
                member = next((k for k in members if k.rsplit(".", 1)[0] == stem and k.lower().endswith("." + ext)), None)
                if member is not None:
                    _copy_member(zf, members[member], out / f"capa{i}.{ext}")
            shp, shx, dbf = (out / f"capa{i}.{e}" for e in ("shp", "shx", "dbf"))
            if shx.exists() and dbf.exists():
                # Un Shapefile de verdad (los bytes 00 00 27 0A y una tabla dBASE): un VRT o un GML disfrazado de .shp
                # haría que GDAL leyera otros archivos o saliera a la red (D-226).
                if shp.read_bytes()[:4] != SHP_MAGIC or shx.read_bytes()[:4] != SHP_MAGIC or dbf.read_bytes()[:1] not in (b"\x03", b"\x83", b"\x8b", b"\x30", b"\x31", b"\xf5"):
                    raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "shp_not_shapefile")
                if not (out / f"capa{i}.cpg").exists() and _is_utf8(dbf):
                    (out / f"capa{i}.cpg").write_text("UTF-8")
                layers.append((_xml(Path(stem).name), shp))
    if not layers:
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "shp_incomplete")
    return layers


def _is_utf8(dbf: Path) -> bool:
    """Si los textos de una tabla sin .cpg están en UTF-8: es fácil dejárselo fuera del ZIP, y GDAL los tomaría por Latin-1
    («AlcorcÃ³n»). Un texto en Latin-1 con tildes no es UTF-8 válido; los cortados por el ancho del campo no cuentan."""
    data = dbf.read_bytes()
    start = int.from_bytes(data[8:10], "little")
    good = bad = 0
    for run_ in re.findall(rb"[\x80-\xff]+", data[start:start + 20_000_000]):
        try:
            run_.decode("utf-8")
            good += 1
        except UnicodeDecodeError:
            bad += 1
    return good > 20 * bad


def _copy_member(zf: zipfile.ZipFile, info: zipfile.ZipInfo, dst: Path) -> None:
    """Copia por tramos con tope por archivo (el ZIP ya pasó check_zip)."""
    total = 0
    try:
        with zf.open(info) as src, open(dst, "wb") as out:
            while chunk := src.read(1 << 20):
                total += len(chunk)
                if total > MAX_MEMBER_BYTES:
                    raise ToolError(ErrorCode.LIMIT_EXCEEDED, "Archivo del Shapefile de más de 500 MB")
                out.write(chunk)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "zip") from exc


def read_shapefile(ctx: ToolContext, shp: Path, budget: Budget) -> list[Feature]:
    # GDAL de pyogrio en un proceso aparte (ogr_shp.py, con python -I): nunca dentro del worker (D-220). La de Debian
    # (gdal-bin) traía libx265 por libheif1, prohibida en 11 (D-267). Sin .prj, se toman como WGS84 (con nota).
    import importlib.util
    import sys

    if importlib.util.find_spec("pyogrio") is None:
        raise ToolError(ErrorCode.ENGINE_FAILED, "pyogrio no está instalado")
    dst = shp.with_suffix(".geojson")
    flags = [] if shp.with_suffix(".prj").exists() else ["--sin-prj"]
    if flags:
        budget.no_prj = True
    script = Path(__file__).with_name("ogr_shp.py")
    run_engine([sys.executable, "-I", str(script), str(shp.name), str(dst.name), *flags], cwd=shp.parent, timeout=300,
               mem_mb=1024, extra_env={"GDAL_HTTP_TIMEOUT": "1", "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": "none"})
    if dst.exists() and dst.stat().st_size > 4 * MAX_BYTES:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, "data_output_too_big")
    if not dst.exists():
        raise ToolError(ErrorCode.CORRUPT_FILE, "Shapefile ilegible")
    return read_geojson(dst.read_bytes(), budget)


# --- Herramienta ------------------------------------------------------------------------------------------------------

READERS = {"gpx-a-kml": "gpx", "gpx-a-geojson": "gpx", "kml-a-gpx": "kml", "kmz-a-gpx": "kmz", "geojson-a-kml": "geojson",
           "shp-a-geojson": "shp", "shp-a-kml": "shp", "csv-a-kml": "csv"}
TARGETS = {"gpx-a-kml": "kml", "gpx-a-geojson": "geojson", "kml-a-gpx": "gpx", "kmz-a-gpx": "gpx", "geojson-a-kml": "kml",
           "shp-a-geojson": "geojson", "shp-a-kml": "kml", "csv-a-kml": "kml"}


def _summary(t: dict, features: list[Feature]) -> str:
    # Un municipio con dos islas es un polígono, no dos; los puntos salen cada uno por su lado.
    count = {k: len({(k != "point" and f.group) or -i for i, f in enumerate(features, 1) if f.kind == k}) for k in ("point", "line", "polygon")}
    return t["summary"].format(points=count["point"], lines=count["line"], polygons=count["polygon"])


def _write(ctx: ToolContext, features: list[Feature], target: str, stem: str, notes: list[str], metres: bool = False) -> dict:
    t = NOTES.get(ctx.locale, NOTES["es"])
    if not features:
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "geo_metres" if metres else "geo_empty")
    if target == "gpx":
        text, dropped = write_gpx(features, stem)
        data = text.encode("utf-8")
        if dropped:
            notes.append(t["polygons_dropped"].format(n=dropped))
    elif target == "kml":
        data = write_kml(features, stem, ctx.locale)
    else:
        data = write_geojson(features)
    name = f"{stem}.{target}"
    dst = ctx.output(name)
    dst.write_bytes(data)
    return {"path": str(dst), "name": name, "note": " ".join([_summary(t, features), *notes])}


def run(ctx: ToolContext) -> list[dict]:
    t = NOTES.get(ctx.locale, NOTES["es"])
    source, target = READERS[ctx.tool], TARGETS[ctx.tool]
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        budget = Budget()
        stem = Path(inp.name).stem or "mapa"
        notes: list[str] = []
        if source == "shp":
            for layer, shp in shapefiles(ctx, inp.path, n):
                budget = Budget()
                features = read_shapefile(ctx, shp, budget)
                layer_notes = ([t["no_prj"]] if budget.no_prj else []) + ([t["bad_coords"].format(n=budget.bad)] if budget.bad else [])
                outputs.append(_write(ctx, features, target, layer if layer else stem, layer_notes, budget.metres))
            continue
        if source == "gpx":
            features = read_gpx(_read(inp.path), budget)
        elif source == "kml":
            features = read_kml(_read(inp.path), budget)
        elif source == "kmz":
            features = read_kmz(inp.path, budget)
        elif source == "geojson":
            features = read_geojson(_read(inp.path), budget)
        else:
            features, notes = read_csv_points(ctx, inp.path, budget)
        if budget.bad:
            notes.append(t["bad_coords"].format(n=budget.bad))
        if budget.single:
            notes.append(t["single"].format(n=budget.single))
        outputs.append(_write(ctx, features, target, stem, notes, budget.metres))
    return with_batch_zip(ctx, outputs, f"{ctx.tool}.zip")
