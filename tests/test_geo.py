"""F6-H1 (7.13, D-220): GPX, KML, KMZ, GeoJSON, Shapefile y CSV. 16.5: GPX ↔ KML conserva puntos, alturas y horas."""
from __future__ import annotations

import importlib.util

import json
import shutil
import zipfile
from pathlib import Path

import pytest

from core.errors import ToolError
from contexto import make_ctx, run  # noqa: F401  (fixture)

pytest.importorskip("gpxpy")

GPX = """<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="prueba" xmlns="http://www.topografix.com/GPX/1/1">
  <wpt lat="40.4168" lon="-3.7038"><ele>657</ele><name>Sol</name><desc>Kilómetro cero</desc></wpt>
  <rte><name>Ruta corta</name><rtept lat="40.41" lon="-3.70"/><rtept lat="40.42" lon="-3.71"/></rte>
  <trk><name>Paseo por el Retiro</name>
    <trkseg>
      <trkpt lat="40.4150" lon="-3.6840"><ele>650.5</ele><time>2026-11-20T09:00:00Z</time></trkpt>
      <trkpt lat="40.4160" lon="-3.6830"><ele>651.0</ele><time>2026-11-20T09:01:00Z</time></trkpt>
      <trkpt lat="40.4170" lon="-3.6820"><ele>652.25</ele><time>2026-11-20T09:02:30Z</time></trkpt>
    </trkseg>
    <trkseg>
      <trkpt lat="40.4180" lon="-3.6810"><time>2026-11-20T09:10:00Z</time></trkpt>
      <trkpt lat="40.4190" lon="-3.6800"><time>2026-11-20T09:11:00Z</time></trkpt>
    </trkseg>
  </trk>
</gpx>
"""


def _write(tmp_path: Path, name: str, data: str | bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(data.encode() if isinstance(data, str) else data)
    return path


def _copy(tmp_path: Path, out: list[dict], i: int = 0) -> Path:
    dst = tmp_path / out[i]["name"]
    shutil.copyfile(out[i]["path"], dst)
    return dst


def test_gpx_kml_gpx_round_trip_keeps_points_elevation_and_times(make_ctx, tmp_path):
    import gpxpy

    kml_out = run("gpx-a-kml", make_ctx("gpx-a-kml", [_write(tmp_path, "paseo.gpx", GPX)]))
    kml = _copy(tmp_path, kml_out)
    text = kml.read_text()
    assert kml_out[0]["name"] == "paseo.kml" and "<gx:Track>" in text and "<name>Sol</name>" in text
    assert kml_out[0]["note"].startswith("1 punto(s), 2 línea(s) o pista(s) y 0 polígono(s)")
    back = run("kml-a-gpx", make_ctx("kml-a-gpx", [kml]))
    gpx = gpxpy.parse(Path(back[0]["path"]).read_text())
    original = gpxpy.parse(GPX)
    assert [(w.name, round(w.latitude, 6), round(w.longitude, 6), w.elevation) for w in gpx.waypoints] == [("Sol", 40.4168, -3.7038, 657.0)]
    track = next(t for t in gpx.tracks if t.name == "Paseo por el Retiro")
    for seg_a, seg_b in zip(original.tracks[0].segments, track.segments):
        assert [(round(p.latitude, 6), round(p.longitude, 6), p.time) for p in seg_a.points] == \
               [(round(p.latitude, 6), round(p.longitude, 6), p.time) for p in seg_b.points]
    assert [p.elevation for p in track.segments[0].points] == [650.5, 651.0, 652.25]
    assert len(gpx.routes) == 1 or any(t.name == "Ruta corta" for t in gpx.tracks)


def test_gpx_to_geojson_and_geojson_to_kml(make_ctx, tmp_path):
    out = run("gpx-a-geojson", make_ctx("gpx-a-geojson", [_write(tmp_path, "paseo.gpx", GPX)]))
    data = json.loads(Path(out[0]["path"]).read_text())
    kinds = [f["geometry"]["type"] for f in data["features"]]
    assert kinds == ["Point", "LineString", "MultiLineString"]
    track = data["features"][2]
    assert track["properties"]["name"] == "Paseo por el Retiro" and track["properties"]["coordTimes"][0][0] == "2026-11-20T09:00:00Z"
    assert track["geometry"]["coordinates"][0][0] == [-3.684, 40.415, 650.5]
    poly = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "Parcela", "uso": "huerta", "superficie": 120},
         "geometry": {"type": "Polygon", "coordinates": [[[-3.7, 40.4], [-3.69, 40.4], [-3.69, 40.41], [-3.7, 40.4]]]}},
        {"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [500, 40]}}]}
    out = run("geojson-a-kml", make_ctx("geojson-a-kml", [_write(tmp_path, "parcelas.geojson", json.dumps(poly))]))
    text = Path(out[0]["path"]).read_text()
    assert "<Polygon>" in text and '<Data name="uso">' in text and "1 coordenada(s) fuera de rango" in out[0]["note"]


def test_kml_polygons_are_dropped_from_gpx_and_kmz(make_ctx, tmp_path):
    kml = ('<?xml version="1.0"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document><Folder>'
           '<Placemark><name>Zona</name><Polygon><outerBoundaryIs><LinearRing><coordinates>-3.7,40.4 -3.69,40.4 -3.69,40.41 -3.7,40.4'
           '</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark>'
           '<Placemark><name>Casa</name><Point><coordinates>-3.7,40.4,10</coordinates></Point></Placemark>'
           '<Placemark><MultiGeometry><LineString><coordinates>-3.7,40.4 -3.6,40.5</coordinates></LineString>'
           '<LineString><coordinates>-3.6,40.5 -3.5,40.6</coordinates></LineString></MultiGeometry></Placemark>'
           '</Folder></Document></kml>')
    out = run("kml-a-gpx", make_ctx("kml-a-gpx", [_write(tmp_path, "zonas.kml", kml)]))
    assert "1 polígono(s) no se han incluido" in out[0]["note"]
    import gpxpy

    gpx = gpxpy.parse(Path(out[0]["path"]).read_text())
    assert gpx.waypoints[0].name == "Casa" and len(gpx.tracks[0].segments) == 2
    kmz = tmp_path / "zonas.kmz"
    with zipfile.ZipFile(kmz, "w") as zf:
        zf.writestr("doc.kml", kml)
        zf.writestr("files/icono.png", b"\x89PNG")
    out = run("kmz-a-gpx", make_ctx("kmz-a-gpx", [kmz]))
    assert out[0]["name"] == "zonas.gpx"


def test_csv_to_kml_detects_columns_and_decimal_comma(make_ctx, tmp_path):
    csv = "nombre;latitud;longitud;teléfono\nBar Pepe;40,4168;-3,7038;600111222\nSin sitio;;\nLejos;95;0\n"
    out = run("csv-a-kml", make_ctx("csv-a-kml", [_write(tmp_path, "bares.csv", csv.encode("cp1252"))]))
    text = Path(out[0]["path"]).read_text()
    assert "<name>Bar Pepe</name>" in text and "-3.7038000,40.4168000" in text and '<Data name="teléfono">' in text
    assert "2 fila(s) sin coordenadas válidas" in out[0]["note"] and "«latitud» y «longitud»" in out[0]["note"]
    with pytest.raises(ToolError) as err:
        run("csv-a-kml", make_ctx("csv-a-kml", [_write(tmp_path, "otros.csv", "a,b\n1,2\n")]))
    assert err.value.detail == "geo_no_columns"
    out = run("csv-a-kml", make_ctx("csv-a-kml", [_write(tmp_path, "otros.csv", "a,b\n40,-3\n")],
                                    {"columna_latitud": "A", "columna_longitud": "b"}))
    assert "-3.0000000,40.0000000" in Path(out[0]["path"]).read_text()


@pytest.mark.parametrize("tool,name,data", [
    ("gpx-a-kml", "xxe.gpx", '<?xml version="1.0"?><!DOCTYPE g [<!ENTITY x SYSTEM "file:///etc/hostname">]><gpx>&x;</gpx>'),
    ("kml-a-gpx", "bomba.kml", '<?xml version="1.0"?><!DOCTYPE k [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><kml>&b;</kml>'),
])
def test_xml_entities_rejected(make_ctx, tmp_path, tool, name, data):
    with pytest.raises(ToolError) as err:
        run(tool, make_ctx(tool, [_write(tmp_path, name, data)]))
    assert err.value.detail == "xml_entities"


def test_empty_and_point_limit(make_ctx, tmp_path, monkeypatch):
    from tools.utils import geo

    with pytest.raises(ToolError) as err:
        run("geojson-a-kml", make_ctx("geojson-a-kml", [_write(tmp_path, "v.geojson", '{"type": "FeatureCollection", "features": []}')]))
    assert err.value.detail == "geo_empty"
    monkeypatch.setattr(geo, "MAX_POINTS", 3)
    with pytest.raises(ToolError) as err:
        run("gpx-a-kml", make_ctx("gpx-a-kml", [_write(tmp_path, "p.gpx", GPX)]))
    assert err.value.detail == "geo_too_many_points"


def test_shapefile_zip_needs_its_parts(make_ctx, tmp_path):
    bad = tmp_path / "capa.zip"
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("capa.shp", b"x")
    with pytest.raises(ToolError) as err:
        run("shp-a-geojson", make_ctx("shp-a-geojson", [bad]))
    assert err.value.detail == "shp_incomplete"


@pytest.mark.skipif(importlib.util.find_spec("pyogrio") is None, reason="sin pyogrio (extra utils)")
def test_shapefile_with_pyogrio(make_ctx, tmp_path):
    import struct

    import numpy as np
    from pyogrio import raw

    # (-3,7, 40,4) en ETRS89 / UTM 30N (EPSG:25830), calculado con gdaltransform: la herramienta tiene que devolverlo a
    # WGS 84 y conservar la columna «nombre» tal cual (D-267).
    wkb = struct.pack("<BIdd", 1, 1, 440598.078851381, 4472390.03101414)
    raw.write(str(tmp_path / "pts.shp"), np.array([wkb], dtype=object), [np.array(["A"], dtype=object)], fields=["nombre"],
              driver="ESRI Shapefile", crs="EPSG:25830", geometry_type="Point", encoding="UTF-8")
    packed = tmp_path / "puntos.zip"
    with zipfile.ZipFile(packed, "w") as zf:
        for ext in ("shp", "shx", "dbf", "prj"):
            zf.write(tmp_path / f"pts.{ext}", f"datos/pts.{ext}")
    out = run("shp-a-geojson", make_ctx("shp-a-geojson", [packed]))
    data = json.loads(Path(out[0]["path"]).read_text())
    lon, lat = data["features"][0]["geometry"]["coordinates"][:2]
    assert abs(lon + 3.7) < 1e-5 and abs(lat - 40.4) < 1e-5 and data["features"][0]["properties"]["nombre"] == "A"
    out = run("shp-a-kml", make_ctx("shp-a-kml", [packed]))
    assert out[0]["name"] == "pts.kml"


# --- Revisión de F6-H1 (D-226) -----------------------------------------------------------------------------------------


def test_disguised_vrt_in_a_shapefile_zip_is_refused(make_ctx, tmp_path):
    vrt = b'<OGRVRTDataSource><OGRVRTLayer name="x"><SrcDataSource>CSV:/etc/passwd</SrcDataSource></OGRVRTLayer></OGRVRTDataSource>'
    packed = tmp_path / "trampa.zip"
    with zipfile.ZipFile(packed, "w") as zf:
        zf.writestr("pts.shp", vrt)
        zf.writestr("pts.shx", b"\x00\x00\x27\x0a" + bytes(96))
        zf.writestr("pts.dbf", b"\x03" + bytes(40))
    with pytest.raises(ToolError) as err:
        run("shp-a-geojson", make_ctx("shp-a-geojson", [packed]))
    assert err.value.detail == "shp_not_shapefile"


def test_round_trip_keeps_missing_elevation_routes_and_waypoint_symbols(make_ctx, tmp_path):
    import gpxpy

    gpx = ('<?xml version="1.0" encoding="ISO-8859-1"?><gpx version="1.1" creator="x" xmlns="http://www.topografix.com/GPX/1/1">'
           '<wpt lat="40" lon="-3"><name>Peña</name><sym>Flag</sym><type>Cumbre</type></wpt>'
           '<rte><name>Ruta</name><rtept lat="40.1" lon="-3.1"/><rtept lat="40.2" lon="-3.2"/></rte>'
           '<trk><trkseg><trkpt lat="40.3" lon="-3.3"><time>2026-11-20T09:00:00Z</time></trkpt>'
           '<trkpt lat="40.4" lon="-3.4"><time>2026-11-20T09:01:00Z</time></trkpt></trkseg>'
           '<trkseg><trkpt lat="41" lon="-4"/></trkseg></trk></gpx>').encode("latin-1")
    kml_out = run("gpx-a-kml", make_ctx("gpx-a-kml", [_write(tmp_path, "r.gpx", gpx)]))
    assert "1 tramo(s) o ruta(s) de un solo punto" in kml_out[0]["note"]
    back = gpxpy.parse(Path(run("kml-a-gpx", make_ctx("kml-a-gpx", [_copy(tmp_path, kml_out)]))[0]["path"]).read_text())
    wpt = back.waypoints[0]
    assert (wpt.name, wpt.symbol, wpt.type) == ("Peña", "Flag", "Cumbre")
    assert [r.name for r in back.routes] == ["Ruta"]
    assert [p.elevation for p in back.tracks[0].segments[0].points] == [None, None]


def test_kml_without_namespace_nan_and_uppercase_names(make_ctx, tmp_path):
    kml = "<kml><Document><Placemark><name>A</name><Point><coordinates>-3,40</coordinates></Point></Placemark></Document></kml>"
    out = run("kml-a-gpx", make_ctx("kml-a-gpx", [_write(tmp_path, "s.kml", kml)]))
    assert out[0]["note"].startswith("1 punto(s)")
    with pytest.raises(ToolError) as err:
        run("geojson-a-kml", make_ctx("geojson-a-kml", [_write(tmp_path, "n.geojson", '{"type":"Point","coordinates":[NaN, 1]}')]))
    assert err.value.code == "CORRUPT_FILE"
    upper = json.dumps({"type": "Feature", "properties": {"NOMBRE": "Parcela 7"}, "geometry": {"type": "Point", "coordinates": [-3, 40]}})
    text = Path(run("geojson-a-kml", make_ctx("geojson-a-kml", [_write(tmp_path, "u.geojson", upper)]))[0]["path"]).read_text()
    assert "<name>Parcela 7</name>" in text


def test_csv_rows_with_extra_fields_are_skipped(make_ctx, tmp_path):
    out = run("csv-a-kml", make_ctx("csv-a-kml", [_write(tmp_path, "c.csv", "nombre,lat,lon\nA,40,1,-3,2\nB,41,-3\n")]))
    assert out[0]["note"].startswith("1 punto(s)") and "1 fila(s) sin coordenadas" in out[0]["note"]


def test_kml_line_color_is_the_blue_in_aabbggrr_order(make_ctx, tmp_path):
    # KML guarda los colores al revés (aabbggrr): «ff2f6fd6» salía naranja (#D66F2F) en Google Earth.
    text = Path(run("gpx-a-kml", make_ctx("gpx-a-kml", [_write(tmp_path, "p.gpx", GPX)]))[0]["path"]).read_text()
    assert "<color>ffd66f2f</color>" in text and "<color>55d66f2f</color>" in text


def test_size_and_points_messages_follow_the_limits(monkeypatch, make_ctx, tmp_path):
    from core.errors import message
    from tools.utils import deportes, geo

    monkeypatch.setattr(geo, "MAX_BYTES", 1048576)
    with pytest.raises(ToolError) as err:
        geo._read(_write(tmp_path, "grande.gpx", b" " * 1048577))
    assert err.value.code == "LIMIT_EXCEEDED"
    assert message("LIMIT_EXCEEDED", "es", err.value.detail) == "El archivo pasa de 1 MB, el máximo para esta herramienta."
    monkeypatch.undo()
    assert geo.MAX_BYTES == 25 * 1048576 and deportes.MAX_BYTES == 50 * 1048576
    assert geo.MAX_POINTS == 1_000_000 and "1 millón" in message("LIMIT_EXCEEDED", "es", "geo_too_many_points")
    assert deportes.MAX_POINTS == 2_000_000 and "2 millones" in message("LIMIT_EXCEEDED", "es", "sport_too_many_points")
    assert "1 million" in message("LIMIT_EXCEEDED", "en", "geo_too_many_points")


# --- Archivos como los de Garmin, My Maps, QGIS o una hoja de cálculo --------------------------------------------------

GARMIN = """<?xml version="1.0" encoding="UTF-8"?>
<gpx creator="Garmin Connect" version="1.1" xmlns:ns3="http://www.garmin.com/xmlschemas/TrackPointExtension/v1" xmlns="http://www.topografix.com/GPX/1/1">
  <metadata><name>Vuelta al pantano</name></metadata>
  <wpt lat="40.1" lon="-3.1"><name>Fuente</name><cmt>Agua fría</cmt><desc>Mana todo el año</desc><link href="https://e.example/1.jpg"/><sym>Drinking Water</sym></wpt>
  <trk><type>cycling</type><trkseg>
    <trkpt lat="40.1" lon="-3.1"><time>2026-05-01T08:00:00Z</time><extensions><power>210</power><ns3:TrackPointExtension><ns3:atemp>21.0</ns3:atemp><ns3:hr>120</ns3:hr><ns3:cad>85</ns3:cad></ns3:TrackPointExtension></extensions></trkpt>
    <trkpt lat="40.2" lon="-3.2"><time>2026-05-01T08:00:01Z</time><extensions><ns3:TrackPointExtension><ns3:hr>121</ns3:hr></ns3:TrackPointExtension></extensions></trkpt>
  </trkseg></trk></gpx>"""


def _text(out: list[dict]) -> str:
    return Path(out[0]["path"]).read_text()


def test_gpx_sensors_and_names_survive_kml_and_geojson(make_ctx, tmp_path):
    kml_out = run("gpx-a-kml", make_ctx("gpx-a-kml", [_write(tmp_path, "actividad.gpx", GARMIN)]))
    kml = _text(kml_out)
    # El título que se ve en Google Earth va en displayName; el dato conserva su nombre de GPX.
    assert "<name>Vuelta al pantano</name>" in kml and '<Data name="sym">' in kml and "<displayName>Símbolo</displayName>" in kml
    assert "https://e.example/1.jpg" in kml and '<gx:SimpleArrayData name="heartrate">' in kml
    back = _text(run("kml-a-gpx", make_ctx("kml-a-gpx", [_copy(tmp_path, kml_out)])))
    for piece in ("<gpxtpx:atemp>21.0</gpxtpx:atemp>", "<gpxtpx:hr>121</gpxtpx:hr>", "<gpxtpx:cad>85</gpxtpx:cad>", "<power>210</power>",
                  "<sym>Drinking Water</sym>", '<link href="https://e.example/1.jpg">', "<cmt>Agua fría</cmt>"):
        assert piece in back
    out = run("gpx-a-geojson", make_ctx("gpx-a-geojson", [_write(tmp_path, "actividad.gpx", GARMIN)]))
    point, track = json.loads(_text(out))["features"]
    assert point["properties"]["sym"] == "Drinking Water" and track["properties"]["type"] == "cycling"  # «simbolo» y «tipo», también en inglés
    assert (track["properties"]["heartRates"], track["properties"]["watts"]) == ([120, 121], [210, None])
    kml = _text(run("geojson-a-kml", make_ctx("geojson-a-kml", [_copy(tmp_path, out)])))
    assert '<gx:SimpleArrayData name="heartrate">' in kml and '<Data name="heartRates">' not in kml


def test_my_maps_kml_becomes_a_usable_gpx(make_ctx, tmp_path):
    import gpxpy

    kml = """<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2" xmlns:gx="http://www.google.com/kml/ext/2.2"><Document><Folder>
      <Placemark><name>Albergue</name><description><![CDATA[<img src="https://e.example/x.jpg" height="200" /><br><br>Tel: 948 76 00 00<br>Cierra a las 22:00 &amp; abre a las 8]]></description>
        <Point><coordinates> -1.3195,43.0092,0 </coordinates></Point></Placemark>
      <Placemark><name>Tienda</name><ExtendedData><Data name="Teléfono"><value>600111222</value></Data><Data name="Horario"><value>9 a 14</value></Data></ExtendedData>
        <TimeSpan><begin>2026-05-01T10:00:00+02:00</begin></TimeSpan><Point><altitudeMode>absolute</altitudeMode><coordinates>-1.4,43,0</coordinates></Point></Placemark>
      <Placemark><LineString><tessellate>1</tessellate><coordinates> -1.3195,43.0092,0 -1.33,43.00,0 </coordinates></LineString></Placemark></Folder></Document></kml>"""
    text = _text(run("kml-a-gpx", make_ctx("kml-a-gpx", [_write(tmp_path, "Etapa 1.kml", kml)])))
    gpx = gpxpy.parse(text)
    hostel, shop = gpx.waypoints
    assert hostel.description == "Tel: 948 76 00 00\nCierra a las 22:00 & abre a las 8"  # un GPS enseñaría las etiquetas
    assert hostel.elevation is None and shop.elevation == 0  # el «,0» de lo pegado al suelo no es una altura
    assert shop.description == "Teléfono: 600111222\nHorario: 9 a 14" and "<time>2026-05-01T08:00:00Z</time>" in text
    track = gpx.tracks[0]
    assert track.name == "Etapa 1" and [p.elevation for p in track.segments[0].points] == [None, None]


def test_kmz_with_only_a_network_link_says_so(make_ctx, tmp_path):
    kmz = tmp_path / "mapa.kmz"
    with zipfile.ZipFile(kmz, "w") as zf:
        zf.writestr("doc.kml", '<kml xmlns="http://www.opengis.net/kml/2.2"><Document><NetworkLink><Link><href>http://e.example/kml</href></Link></NetworkLink></Document></kml>')
    with pytest.raises(ToolError) as err:
        run("kmz-a-gpx", make_ctx("kmz-a-gpx", [kmz]))
    assert err.value.detail == "kml_network_link"


SQUARE = [[-3.7, 40.0], [-3.6, 40.0], [-3.6, 40.1], [-3.7, 40.0]]


def test_a_multipolygon_is_one_element_with_its_colours_and_title(make_ctx, tmp_path):
    from tools.utils import geo

    data = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"HABIT": 100, "NAMEUNIT": "Santander", "stroke": "#ff8800", "stroke-width": 4, "fill": "#0f0", "fill-opacity": 0.5},
         "geometry": {"type": "MultiPolygon", "coordinates": [[SQUARE], [[[x + 1, y] for x, y in SQUARE]]]}},
        {"type": "Feature", "properties": {"HABIT": 7, "NAMEUNIT": "Reinosa"}, "geometry": {"type": "Polygon", "coordinates": [SQUARE]}}]}
    raw = json.dumps(data).encode()
    back = json.loads(geo.write_geojson(geo.read_geojson(raw, geo.Budget())))
    # Un Shapefile a GeoJSON partía el municipio en dos y sus habitantes contaban doble.
    assert [(f["properties"]["HABIT"], f["geometry"]["type"]) for f in back["features"]] == [(100, "MultiPolygon"), (7, "Polygon")]
    out = run("geojson-a-kml", make_ctx("geojson-a-kml", [_write(tmp_path, "m.geojson", raw)]))
    kml = _text(out)
    assert kml.count("<Placemark>") == 2 and kml.count("<Polygon>") == 3 and "2 polígono(s)" in out[0]["note"]
    assert "<name>Santander</name>" in kml and "<name>Reinosa</name>" in kml
    assert "<color>ff0088ff</color>" in kml and "<color>8000ff00</color>" in kml and "stroke" not in kml


@pytest.mark.parametrize("sheet,places", [
    ("Tienda;Latitud (°);Longitud (°);Teléfono\nCentro;40,4168;-3,7038;600\nNorte;40.47;-3.68;;;\n", ["Centro -3.7038000,40.4168000", "Norte -3.6800000,40.4700000"]),
    ("Nombre;Coordenadas\nCentro;40.4168, -3.7038\nNorte;40,47, -3,68\n", ["Centro -3.7038000,40.4168000", "Norte -3.6800000,40.4700000"]),
    ('WKT,nombre\n"POINT (-3.7038 40.4168)",Centro\n"LINESTRING (-3.7 40.4, -3.6 40.5)",Camino\n',
     ["Centro -3.7038000,40.4168000", "Camino -3.7000000,40.4000000 -3.6000000,40.5000000"]),
    ("Lugar;Lat.;Long.\nA;40° 25' 0.5\" N;3° 42' 13.7\" O\nB;40º28'12N;3º40'48W\nC;40.4168 N;3.7038 W\n",
     ["A -3.7038056,40.4168056", "B -3.6800000,40.4700000", "C -3.7038000,40.4168000"]),
    ("id,GPSLatitude,GPSLongitude,nombre_estacion\n1,40.1,-3.1,Atocha\n", ["Atocha -3.1000000,40.1000000"]),
    ("Punto;lon,lat\nA;-3.7038 40.4168\n", ["A -3.7038000,40.4168000"]),
])
def test_csv_coordinates_as_people_have_them(make_ctx, tmp_path, sheet, places):
    import re

    text = _text(run("csv-a-kml", make_ctx("csv-a-kml", [_write(tmp_path, "sitios.csv", sheet)])))
    found = re.findall(r"<Placemark>\s*<name>(.*?)</name>.*?<coordinates>(.*?)</coordinates>", text, re.S)
    assert [f"{name} {coords}" for name, coords in found] == places


def test_csv_keeps_both_columns_with_the_same_title(make_ctx, tmp_path):
    text = _text(run("csv-a-kml", make_ctx("csv-a-kml", [_write(tmp_path, "c.csv", "Nombre;Lat;Lng;Teléfono;Teléfono\nA;40.1;-3.1;600;700\n")])))
    assert '<Data name="Teléfono">' in text and '<Data name="Teléfono 2">' in text


@pytest.mark.parametrize("text,expected", [
    ("40,4168", 40.4168), ("-3.7038°", -3.7038), ("3° 42' O", -3.7), ("40 30 S", -40.5), ("40° 75'", None), ("40.5 30", None), ("1.234,5", None),
    ("C/ Mayor 3", None), ("", None),
])
def test_degrees(text, expected):
    from tools.utils.geo import _degrees

    assert _degrees(text) == (None if expected is None else pytest.approx(expected))


def test_coordinates_in_metres_are_explained(make_ctx, tmp_path):
    utm = {"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [440598, 4472390]}}
    for tool, name, data in (("geojson-a-kml", "u.geojson", json.dumps(utm)), ("csv-a-kml", "u.csv", "Punto;X;Y\nA;440598,07;4472390,03\n")):
        with pytest.raises(ToolError) as err:
            run(tool, make_ctx(tool, [_write(tmp_path, name, data)]))
        assert err.value.detail == "geo_metres"


@pytest.mark.skipif(importlib.util.find_spec("pyogrio") is None, reason="sin pyogrio (extra utils)")
def test_shapefile_without_prj_or_cpg(make_ctx, tmp_path):
    import struct

    import numpy as np
    from pyogrio import raw

    wkb = struct.pack("<BIdd", 1, 1, 440598.078851381, 4472390.03101414)
    for encoding in ("UTF-8", "ISO-8859-1"):
        raw.write(str(tmp_path / "pts.shp"), np.array([wkb], dtype=object), [np.array(["Alcorcón"], dtype=object)], fields=["nombre"],
                  driver="ESRI Shapefile", crs="EPSG:25830", geometry_type="Point", encoding=encoding)
        packed = tmp_path / "puntos.zip"
        with zipfile.ZipFile(packed, "w") as zf:
            for ext in ("shp", "shx", "dbf", "prj"):  # sin el .cpg, que es el que dice la codificación
                zf.write(tmp_path / f"pts.{ext}", f"pts.{ext}")
        data = json.loads(_text(run("shp-a-geojson", make_ctx("shp-a-geojson", [packed]))))
        assert data["features"][0]["properties"]["nombre"] == "Alcorcón"
    with zipfile.ZipFile(packed, "w") as zf:
        for ext in ("shp", "shx", "dbf"):
            zf.write(tmp_path / f"pts.{ext}", f"pts.{ext}")
    with pytest.raises(ToolError) as err:  # era un «el motor ha fallado»
        run("shp-a-kml", make_ctx("shp-a-kml", [packed]))
    assert err.value.detail == "geo_metres"


def test_long_cells_are_read_in_linear_time(make_ctx, tmp_path):
    import time

    gap = " " * 100_000
    sheet = f"Nombre;Coordenadas;lo{'_' * 100_000}\nA;40.4168, -3.7038;x\nB;40.4168{gap}x;y\nC;POINT{gap}x;1.1234{gap}2.1234x\n"
    start = time.monotonic()
    out = run("csv-a-kml", make_ctx("csv-a-kml", [_write(tmp_path, "c.csv", sheet)]))
    assert "2 fila(s) sin coordenadas" in out[0]["note"] and time.monotonic() - start < 5
