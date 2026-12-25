"""Actividades deportivas (7.13, F6-H2, D-223): tcx-a-gpx, fit-a-gpx y fit-a-csv.

- TCX (Garmin Training Center) se lee aquí con defusedxml: actividades con sus vueltas y pistas, y recorridos (Courses).
- FIT (Garmin, Wahoo, Coros, Suunto…) se lee con fitparse (MIT): los mensajes `record` traen la posición en semicírculos,
  la altura, la frecuencia cardiaca, la cadencia, la potencia y la temperatura.
- El GPX lleva la frecuencia cardiaca, la cadencia y la temperatura en la extensión TrackPointExtension v1 de Garmin, y la
  potencia, que esa extensión no tiene, en <power>: así los escribe Strava y así dice que los lee (`geo.sensor_extensions`).
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from core.errors import ErrorCode, ToolError
from tools.base import ToolContext
from tools.pdf.common import with_batch_zip
from tools.utils.datos import SEPARATOR
from tools.utils.geo import TPX_NS, _safe_xml, _sensors, _time, _valid, _xml, sensor_extensions

MAX_BYTES = 50 * 1024 * 1024
MAX_POINTS = 2_000_000  # el mensaje sport_too_many_points de core/errors.py dice «2 millones»
TCX_NS = "http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2"
SEMICIRCLE = 180 / 2**31

NOTES = {
    "es": {"summary": "{tracks} pista(s) con {points} punto(s).", "no_gps": "{n} punto(s) sin posición GPS (en cinta o en interior) se han dejado fuera.",
           "waypoints": "{n} punto(s) del recorrido (avisos de giro, avituallamientos…) como puntos de interés.",
           "rows": "{n} registro(s) con {cols} columnas.", "empty": "La actividad no tiene puntos con posición."},
    "en": {"summary": "{tracks} track(s) with {points} point(s).", "no_gps": "{n} point(s) without a GPS position (treadmill or indoor) were left out.",
           "waypoints": "{n} course point(s) (turns, food, water…) as waypoints.",
           "rows": "{n} record(s) with {cols} columns.", "empty": "The activity has no points with a position."},
}


@dataclass
class Point:
    lat: float
    lon: float
    ele: float | None = None
    time: datetime | None = None
    sensors: dict = field(default_factory=dict)


@dataclass
class Track:
    name: str
    kind: str
    segments: list[list[Point]]
    desc: str = ""
    waypoints: list[tuple] = field(default_factory=list)  # (Point, nombre, tipo, notas) de los avisos de un recorrido


def _read(path: Path) -> bytes:
    if path.stat().st_size > MAX_BYTES:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"geo_file_too_big:>{MAX_BYTES // 1048576}")
    return path.read_bytes()


def _float(text: str | None) -> float | None:
    try:
        value = float(text) if text is not None else None
    except ValueError:
        return None
    return value if value is None or value == value and abs(value) != float("inf") else None


# --- TCX --------------------------------------------------------------------------------------------------------------


def read_tcx(raw: bytes) -> tuple[list[Track], int]:
    root = _safe_xml(raw)
    if not root.tag.endswith("TrainingCenterDatabase"):
        raise ToolError(ErrorCode.CORRUPT_FILE, "TCX no válido")

    def q(tag: str) -> str:
        return f"{{{TCX_NS}}}{tag}"

    tracks, no_gps, total = [], 0, 0

    def points(track_el) -> list[Point]:
        nonlocal no_gps, total
        out = []
        for tp in track_el.findall(q("Trackpoint")):
            lat = _float(tp.findtext(f"{q('Position')}/{q('LatitudeDegrees')}"))
            lon = _float(tp.findtext(f"{q('Position')}/{q('LongitudeDegrees')}"))
            if lat is None or lon is None or not _valid(lon, lat):
                no_gps += 1
                continue
            total += 1
            if total > MAX_POINTS:
                raise ToolError(ErrorCode.LIMIT_EXCEEDED, "sport_too_many_points")
            # La cadencia de una carrera va en la extensión (RunCadence), no en Cadence, que es la de la bicicleta.
            pairs = [("hr", tp.findtext(f"{q('HeartRateBpm')}/{q('Value')}")), *((e.tag, e.text) for e in tp.iter())]
            sensors = _sensors((tag, text) for tag, text in pairs if text) or {}
            out.append(Point(lat, lon, _float(tp.findtext(q("AltitudeMeters"))), _time(tp.findtext(q("Time"))), sensors))
        return out

    for activity in root.iter(q("Activity")):
        segments = [p for p in (points(t) for lap in activity.findall(q("Lap")) for t in lap.findall(q("Track"))) if len(p) >= 2]
        if segments:
            started = activity.findtext(q("Id")) or ""
            tracks.append(Track(f"{activity.get('Sport', '')} {started}".strip(), activity.get("Sport", ""), segments, activity.findtext(q("Notes")) or ""))
    for course in root.iter(q("Course")):
        segments = [p for p in (points(t) for t in course.findall(q("Track"))) if len(p) >= 2]
        if segments:
            track = Track(course.findtext(q("Name")) or "", "", segments, course.findtext(q("Notes")) or "")
            for cp in course.findall(q("CoursePoint")):
                lat = _float(cp.findtext(f"{q('Position')}/{q('LatitudeDegrees')}"))
                lon = _float(cp.findtext(f"{q('Position')}/{q('LongitudeDegrees')}"))
                if lat is not None and lon is not None and _valid(lon, lat):
                    where = Point(lat, lon, _float(cp.findtext(q("AltitudeMeters"))), _time(cp.findtext(q("Time"))))
                    track.waypoints.append((where, *(cp.findtext(q(tag)) or "" for tag in ("Name", "PointType", "Notes"))))
            tracks.append(track)
    return tracks, no_gps


# --- FIT --------------------------------------------------------------------------------------------------------------


def fit_records(raw: bytes, sport: list[str] | None = None) -> list[dict]:
    """Los mensajes `record` de un FIT como diccionarios (sin los campos desconocidos); en `sport`, el deporte que diga."""
    from fitparse import FitFile
    from fitparse.utils import FitParseError

    try:
        fit = FitFile(io.BytesIO(raw), check_crc=True)
        rows = []
        for message in fit.get_messages(["record", "sport", "session"]):
            if message.name != "record":
                value = message.get_value("sport")
                if sport is not None and isinstance(value, str) and value not in ("generic", "all"):
                    sport.append(value)
                continue
            row = {}
            for f in message.fields:
                if f.name.startswith("unknown") or f.value is None:
                    continue
                row[f.name] = f.value
            if row:
                rows.append(row)
                if len(rows) > MAX_POINTS:
                    raise ToolError(ErrorCode.LIMIT_EXCEEDED, "sport_too_many_points")
        return rows
    except ToolError:
        raise
    except (FitParseError, ValueError, KeyError, IndexError, TypeError, EOFError) as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "FIT no válido") from exc


def fit_track(raw: bytes) -> tuple[list[Track], int]:
    points, no_gps, sport = [], 0, []
    for row in fit_records(raw, sport):
        lat, lon = row.get("position_lat"), row.get("position_long")
        if not isinstance(lat, int) or not isinstance(lon, int):
            no_gps += 1
            continue
        lat, lon = lat * SEMICIRCLE, lon * SEMICIRCLE
        if not _valid(lon, lat):
            no_gps += 1
            continue
        ele = row.get("enhanced_altitude", row.get("altitude"))
        when = row.get("timestamp")
        if isinstance(when, datetime) and when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        sensors = _sensors((k, row[k]) for k in ("heart_rate", "cadence", "power", "temperature") if isinstance(row.get(k), (int, float))) or {}
        points.append(Point(lat, lon, round(float(ele), 2) if isinstance(ele, (int, float)) else None, when if isinstance(when, datetime) else None, sensors))
    if len(points) < 2:
        return [], no_gps
    # Como en un TCX, el deporte y la fecha; sin deporte, el nombre del archivo.
    kind = sport[0] if sport else ""
    started = points[0].time.strftime("%Y-%m-%dT%H:%M:%SZ") if points[0].time else ""
    return [Track(f"{kind.replace('_', ' ').capitalize()} {started}".strip() if kind else "", kind, [points])], no_gps


def fit_csv(raw: bytes, sep: str = ",") -> tuple[bytes, int, int]:
    """Cada registro en una fila, con la posición en grados; columnas en el orden en que aparecen. Con «;», los decimales van con
    coma: un Excel en español lee «1.5» como el 1 de mayo (D-437)."""
    rows = fit_records(raw)
    columns: dict[str, None] = {}
    for row in rows:
        for k in row:
            columns.setdefault(k, None)
    header = list(columns)
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, delimiter=sep, lineterminator="\r\n")
    writer.writerow(header)
    for row in rows:
        out = []
        for k in header:
            v = row.get(k)
            if k in ("position_lat", "position_long") and isinstance(v, int):
                v = round(v * SEMICIRCLE, 7)
            if isinstance(v, float):
                v = round(v, 7)  # 650.2 y no 650.2000000000000455
                if sep == ";":
                    v = str(v).replace(".", ",")
            if isinstance(v, datetime):
                v = (v if v.tzinfo else v.replace(tzinfo=timezone.utc)).isoformat().replace("+00:00", "Z")
            out.append("" if v is None else v)
        writer.writerow(out)
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8"), len(rows), len(header)


# --- GPX con extensiones ----------------------------------------------------------------------------------------------


def write_gpx(tracks: list[Track], name: str, unnamed: str = "") -> bytes:
    """`unnamed`: el nombre de las pistas que no lo traen (los relojes y las aplicaciones las enseñan por él)."""
    import gpxpy.gpx

    gpx = gpxpy.gpx.GPX()
    gpx.name = name
    gpx.creator = "conversor"
    gpx.nsmap["gpxtpx"] = TPX_NS
    for t in tracks:
        track = gpxpy.gpx.GPXTrack(name=_xml(t.name or unnamed) or None, description=_xml(t.desc) or None)
        track.type = _xml(t.kind) or None
        for p, title, kind, notes in t.waypoints:
            gpx.waypoints.append(gpxpy.gpx.GPXWaypoint(p.lat, p.lon, elevation=p.ele, time=p.time, name=_xml(title) or None,
                                                       symbol=_xml(kind) or None, type=_xml(kind) or None, description=_xml(notes) or None))
        for seg in t.segments:
            segment = gpxpy.gpx.GPXTrackSegment()
            for p in seg:
                point = gpxpy.gpx.GPXTrackPoint(p.lat, p.lon, elevation=p.ele, time=p.time)
                if p.sensors:
                    point.extensions = sensor_extensions(p.sensors)
                segment.points.append(point)
            track.segments.append(segment)
        gpx.tracks.append(track)
    return gpx.to_xml(version="1.1").encode("utf-8")


def run(ctx: ToolContext) -> list[dict]:
    t = NOTES.get(ctx.locale, NOTES["es"])
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        stem = Path(inp.name).stem or "actividad"
        raw = _read(inp.path)
        if ctx.tool == "fit-a-csv":
            data, rows, cols = fit_csv(raw, SEPARATOR[ctx.options.separador])
            name, notes = f"{stem}.csv", [t["rows"].format(n=rows, cols=cols)]
        else:
            tracks, no_gps = read_tcx(raw) if ctx.tool == "tcx-a-gpx" else fit_track(raw)
            if not tracks:
                raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "geo_empty")
            points = sum(len(s) for tr in tracks for s in tr.segments)
            notes = [t["summary"].format(tracks=len(tracks), points=points)]
            if no_gps:
                notes.append(t["no_gps"].format(n=no_gps))
            if waypoints := sum(len(tr.waypoints) for tr in tracks):
                notes.append(t["waypoints"].format(n=waypoints))
            data, name = write_gpx(tracks, stem, stem), f"{stem}.gpx"
        dst = ctx.output(name)
        dst.write_bytes(data)
        outputs.append({"path": str(dst), "name": name, "note": " ".join(notes)})
    return with_batch_zip(ctx, outputs, f"{ctx.tool}.zip")
