"""05 – Overlay of terrain corridors with development (RQ2).

QGIS Processing tools used
  * native:buffer (data-defined NGT distance, flat caps) – corridor protection zones
  * native:lineintersections – road / rail crossings of the flow paths
  * native:zonalhistogram    – land-cover composition of every segment buffer, per epoch
  * native:intersection      – OSM building footprints inside the buffers
  * native:joinbynearest     – distance from the terrain path to the nearest mapped drain
Result: one row of criteria per 100 m corridor segment (layer `segment_metrics`).
"""
import csv
import json
import time
import urllib.parse
import urllib.request
from collections import defaultdict

from osgeo import ogr
from qgis.core import QgsProperty

from qgis_env import processing
import config as C
import gisutil as U

W = C.WORK
YEARS = sorted(C.EPOCHS)
G = str(C.GPKG)


def lyr(name):
    return f"{G}|layername={name}"


def run(alg, params):
    return processing.run(alg, params)["OUTPUT"]


# ------------------------------------------------------------ OSM support layers
def osm_support_layers():
    catch = U.read_layer(C.GPKG, "catchment")[0][0]
    zone = catch.Buffer(1500)
    major = {"motorway", "trunk", "primary", "secondary", "tertiary", "motorway_link",
             "trunk_link", "primary_link", "secondary_link", "tertiary_link"}
    roads = []
    for g, t, oid in U.osm_elements(C.RAW / "osm" / "roads.json", "line"):
        if g.Intersects(zone):
            h = t.get("highway", "")
            base = h.replace("_link", "")
            roads.append((g, {"osm_id": oid, "highway": h, "name": t.get("name", ""),
                              "road_class": "major" if h in major else "minor",
                              "rank": {"motorway": 5, "trunk": 5, "primary": 4, "secondary": 3,
                                       "tertiary": 2}.get(base, 1)}))
    U.write_layer(C.GPKG, "roads", ogr.wkbLineString, roads)
    rails = [(g, {"osm_id": oid, "railway": t.get("railway", ""), "name": t.get("name", "")})
             for g, t, oid in U.osm_elements(C.RAW / "osm" / "railways.json", "line") if g.Intersects(zone)]
    U.write_layer(C.GPKG, "railways", ogr.wkbLineString, rails)
    ww = [(g, {"osm_id": oid, "waterway": t.get("waterway", ""), "name": t.get("name", ""),
               "tunnel": t.get("tunnel", t.get("covered", ""))})
          for g, t, oid in U.osm_elements(C.RAW / "osm" / "waterways.json", "line")
          if g.Intersects(zone) and t.get("waterway") in ("drain", "stream", "canal", "river", "ditch", "brook")]
    U.write_layer(C.GPKG, "osm_waterways", ogr.wkbLineString, ww)
    print(f"roads {len(roads)}, railways {len(rails)}, mapped waterways {len(ww)}")


def fetch_buildings():
    """OSM buildings within 120 m of any corridor (Overpass 'around' a polyline)."""
    out = C.RAW / "osm" / "buildings_corridors.json"
    if not (out.exists() and out.stat().st_size > 1000):
        parts = []
        for g, p in U.read_layer(C.GPKG, "corridors"):
            s = g.Simplify(20)
            s.Transform(U.TO_WGS)
            pts = ",".join(f"{s.GetY(i):.6f},{s.GetX(i):.6f}" for i in range(s.GetPointCount()))
            parts.append(f"way[building](around:120,{pts});")
        q = "[out:json][timeout:600];(" + "".join(parts) + ");out geom;"
        wait = 15
        for _ in range(6):
            try:
                req = urllib.request.Request("https://overpass-api.de/api/interpreter",
                                             data=urllib.parse.urlencode({"data": q}).encode(),
                                             headers={"User-Agent": "gis-student-project/1.0"})
                with urllib.request.urlopen(req, timeout=900) as r:
                    out.write_bytes(r.read())
                break
            except Exception as e:
                print("Overpass busy:", e)
                time.sleep(wait)
                wait *= 2
    feats = [(ogr.ForceToMultiPolygon(g), {"osm_id": oid, "building": t.get("building", "")})
             for g, t, oid in U.osm_elements(out, "polygon")]
    U.write_layer(C.GPKG, "buildings", ogr.wkbMultiPolygon, feats)
    print(f"{len(feats)} OSM building footprints near corridors")


# ------------------------------------------------------------ overlay
def main():
    osm_support_layers()
    fetch_buildings()

    # NGT buffer around every segment, distance taken from the segment's drain class
    buf = run("native:buffer", {"INPUT": lyr("corridor_segments"),
                                "DISTANCE": QgsProperty.fromField("buffer_m"),
                                "SEGMENTS": 8, "END_CAP_STYLE": 1, "JOIN_STYLE": 0,
                                "DISSOLVE": False,
                                "OUTPUT": f"ogr:dbname='{G}' table=\"segment_buffers\" (geom)"})
    run("native:buffer", {"INPUT": lyr("corridors"),
                          "DISTANCE": QgsProperty.fromExpression(
                              "CASE WHEN \"ngt_class\"='primary' THEN 50 WHEN \"ngt_class\"='secondary' THEN 35 ELSE 25 END"),
                          "SEGMENTS": 8, "END_CAP_STYLE": 0, "DISSOLVE": True,
                          "OUTPUT": f"ogr:dbname='{G}' table=\"corridor_buffer\" (geom)"})
    run("native:buffer", {"INPUT": lyr("lakes"), "DISTANCE": C.NGT_BUFFER["lake"], "SEGMENTS": 8,
                          "DISSOLVE": False, "OUTPUT": f"ogr:dbname='{G}' table=\"lake_buffer\" (geom)"})

    # --- crossings of flow paths by roads and railways
    cross = defaultdict(lambda: {"n": 0, "major": 0, "rail": 0, "max_rank": 0})
    cross_feats = []
    for src, kind in (("roads", "road"), ("railways", "rail")):
        res = processing.run("native:lineintersections", {
            "INPUT": lyr("corridor_segments"), "INTERSECT": lyr(src),
            "INPUT_FIELDS": ["seg_id", "corr_id"], "INTERSECT_FIELDS": ["osm_id", "name"] + (["highway", "rank"] if kind == "road" else ["railway"]),
            "OUTPUT": "memory:"})["OUTPUT"]
        seen = set()
        for f in res.getFeatures():
            key = (f["seg_id"], f["osm_id"])
            if key in seen:
                continue
            seen.add(key)
            c = cross[f["seg_id"]]
            c["n"] += 1
            rank = 5 if kind == "rail" else int(f["rank"] or 1)
            c["max_rank"] = max(c["max_rank"], rank)
            if kind == "rail":
                c["rail"] += 1
            elif rank >= 2:
                c["major"] += 1
            p = f.geometry().asPoint()
            cross_feats.append((U.point(p.x(), p.y()), {
                "seg_id": int(f["seg_id"]), "corr_id": int(f["corr_id"]), "type": kind,
                "class": f["highway"] if kind == "road" else f["railway"], "name": f["name"] or "",
                "osm_id": f["osm_id"]}))
    U.write_layer(C.GPKG, "crossings", ogr.wkbPoint, cross_feats)
    print(f"{len(cross_feats)} road/rail crossings of terrain corridors")

    # --- land-cover composition of each buffer, per epoch
    lc_frac = defaultdict(dict)
    for y in YEARS:
        res = processing.run("native:zonalhistogram", {
            "INPUT_RASTER": str(C.PROC / f"landcover_{y}.tif"), "RASTER_BAND": 1,
            "INPUT_VECTOR": lyr("segment_buffers"), "COLUMN_PREFIX": "h_", "OUTPUT": "memory:"})["OUTPUT"]
        names = [f.name() for f in res.fields()]
        for f in res.getFeatures():
            h = {k: (f[f"h_{k}"] if f"h_{k}" in names else 0) or 0 for k in (1, 2, 3, 4)}
            tot = sum(h.values()) or 1
            lc_frac[f["seg_id"]][y] = {"water": h[1] / tot, "veg": h[2] / tot,
                                       "built": h[3] / tot, "bare": h[4] / tot, "n": tot}

    # --- buildings inside buffers
    bld_area = defaultdict(float)
    res = processing.run("native:intersection", {"INPUT": lyr("segment_buffers"), "OVERLAY": lyr("buildings"),
                                                 "INPUT_FIELDS": ["seg_id"], "OVERLAY_FIELDS": ["osm_id"],
                                                 "OUTPUT": "memory:"})["OUTPUT"]
    for f in res.getFeatures():
        bld_area[f["seg_id"]] += f.geometry().area()

    # --- distance from segment midpoint to nearest mapped open drain / stream
    mids = []
    for g, p in U.read_layer(C.GPKG, "corridor_segments"):
        n = g.GetPointCount()
        mids.append((U.point(g.GetX(n // 2), g.GetY(n // 2)), {"seg_id": p["seg_id"]}))
    U.write_layer(C.GPKG, "segment_midpoints", ogr.wkbPoint, mids)
    res = processing.run("native:joinbynearest", {"INPUT": lyr("segment_midpoints"), "INPUT_2": lyr("osm_waterways"),
                                                  "FIELDS_TO_COPY": ["waterway"], "DISCARD_NONMATCHING": False,
                                                  "PREFIX": "nn_", "NEIGHBORS": 1, "MAX_DISTANCE": None,
                                                  "OUTPUT": "memory:"})["OUTPUT"]
    drain_dist = {f["seg_id"]: (f["distance"] if f["distance"] is not None else 9999) for f in res.getFeatures()}

    # --- assemble
    buf_area = {p["seg_id"]: g.GetArea() for g, p in U.read_layer(C.GPKG, "segment_buffers")}
    feats, rows = [], []
    y0, y1 = YEARS[0], YEARS[-1]
    for g, p in U.read_layer(C.GPKG, "corridor_segments"):
        s = p["seg_id"]
        fr = lc_frac.get(s, {})
        c = cross.get(s, {"n": 0, "major": 0, "rail": 0, "max_rank": 0})
        rec = {k: p[k] for k in ("seg_id", "corr_id", "used_by", "strahler", "ngt_class", "buffer_m", "area_km2", "length_m")}
        for y in YEARS:
            rec[f"built_{y}"] = round(fr.get(y, {}).get("built", 0), 3)
        rec["open_2001"] = round(1 - fr.get(y0, {}).get("built", 0), 3)
        rec["open_2026"] = round(1 - fr.get(y1, {}).get("built", 0), 3)
        rec["veg_2026"] = round(fr.get(y1, {}).get("veg", 0), 3)
        rec["water_2026"] = round(fr.get(y1, {}).get("water", 0), 3)
        rec["built_gain"] = round(rec[f"built_{y1}"] - rec[f"built_{y0}"], 3)
        rec["n_cross"] = c["n"]
        rec["n_major_cross"] = c["major"]
        rec["n_rail_cross"] = c["rail"]
        rec["max_cross_rank"] = c["max_rank"]
        rec["bldg_frac"] = round(min(bld_area.get(s, 0) / max(buf_area.get(s, 1), 1), 1), 3)
        rec["drain_dist_m"] = round(drain_dist.get(s, 9999), 1)
        feats.append((g, rec))
        rows.append(rec)
    U.write_layer(C.GPKG, "segment_metrics", ogr.wkbLineString, feats)
    with open(C.TABLES / "segment_metrics.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    # corridor-level land cover per epoch (dissolved buffer, RQ1 for corridors)
    corr_lc = []
    for y in YEARS:
        res = processing.run("native:zonalhistogram", {
            "INPUT_RASTER": str(C.PROC / f"landcover_{y}.tif"), "RASTER_BAND": 1,
            "INPUT_VECTOR": lyr("corridor_buffer"), "COLUMN_PREFIX": "h_", "OUTPUT": "memory:"})["OUTPUT"]
        names = [f.name() for f in res.fields()]
        tot = {k: 0 for k in (1, 2, 3, 4)}
        for f in res.getFeatures():
            for k in tot:
                tot[k] += (f[f"h_{k}"] if f"h_{k}" in names else 0) or 0
        n = sum(tot.values()) or 1
        corr_lc.append({"year": y, "water_pct": round(100 * tot[1] / n, 1), "vegetation_pct": round(100 * tot[2] / n, 1),
                        "builtup_pct": round(100 * tot[3] / n, 1), "open_land_pct": round(100 * tot[4] / n, 1),
                        "area_km2": round(n * C.PIXEL ** 2 / 1e6, 2)})
    with open(C.TABLES / "landcover_corridor_buffer.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(corr_lc[0]))
        w.writeheader()
        w.writerows(corr_lc)
    print("corridor buffer land cover:", json.dumps(corr_lc))


if __name__ == "__main__":
    main()
    U.finalize_gpkg()
