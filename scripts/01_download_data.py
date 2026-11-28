"""01 – Download and clip all source data.

Sources (all open, no login required):
  * Copernicus DEM GLO-30 (AWS open data bucket)
  * Landsat Collection 2 Level-2 surface reflectance (Microsoft Planetary Computer STAC)
  * ESA WorldCover 2021 10 m (Planetary Computer) – used only for accuracy assessment
  * Sentinel-2 L2A true-colour 10 m (Planetary Computer) – used for field-check chips
  * OpenStreetMap lakes, waterways, roads, railways, buildings (Overpass API)

Rasters are streamed with GDAL /vsicurl/ so only the study window is fetched.
Run with the Python interpreter that ships with QGIS (see run_all.sh).
"""
import json
import time
import urllib.parse
import urllib.request

from osgeo import gdal

import config as C

gdal.UseExceptions()
gdal.SetConfigOption("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
gdal.SetConfigOption("GDAL_HTTP_MAX_RETRY", "5")
gdal.SetConfigOption("GDAL_HTTP_RETRY_DELAY", "3")

STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
TOKEN_URL = "https://planetarycomputer.microsoft.com/api/sas/v1/token/{}"
UA = {"User-Agent": "gis-student-project/1.0"}
A = C.AOI_WGS84
TE = [A["xmin"], A["ymin"], A["xmax"], A["ymax"]]


def http_json(url, body=None):
    data = json.dumps(body).encode() if body is not None else None
    hdr = dict(UA, **({"Content-Type": "application/json"} if body else {}))
    req = urllib.request.Request(url, data=data, headers=hdr)
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def pc_token(collection):
    return http_json(TOKEN_URL.format(collection))["token"]


def warp(src, dst, res=C.PIXEL, resample="near", dtype=None):
    opts = gdal.WarpOptions(
        dstSRS=C.CRS, outputBounds=TE, outputBoundsSRS="EPSG:4326",
        xRes=res, yRes=res, targetAlignedPixels=True, resampleAlg=resample,
        outputType=dtype or gdal.GDT_Unknown,
        creationOptions=["COMPRESS=DEFLATE", "TILED=YES", "PREDICTOR=2"],
    )
    gdal.Warp(str(dst), src, options=opts)


# ---------------------------------------------------------------- DEM
def get_dem():
    out = C.RAW / "dem" / "copdem_glo30_utm.tif"
    if out.exists():
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    tile = "Copernicus_DSM_COG_10_N12_00_E077_00_DEM"
    local = out.parent / f"{tile}.tif"
    url = str(local) if local.exists() else \
        f"/vsicurl/https://copernicus-dem-30m.s3.amazonaws.com/{tile}/{tile}.tif"
    warp(url, out, resample="bilinear", dtype=gdal.GDT_Float32)
    print("DEM ->", out)


# ---------------------------------------------------------------- Landsat
def get_landsat():
    tok = pc_token("landsat-c2-l2")
    for year, scene in C.EPOCHS.items():
        d = C.RAW / "landsat" / str(year)
        d.mkdir(parents=True, exist_ok=True)
        item = http_json(f"{STAC}/collections/landsat-c2-l2/items/{scene}")
        for b in C.BANDS:
            out = d / f"{b}.tif"
            if out.exists():
                continue
            href = item["assets"][b]["href"] + "?" + tok
            warp("/vsicurl/" + href, out, resample="near")
            print(year, b, "->", out)
        (d / "metadata.json").write_text(json.dumps(item["properties"], indent=1))


# ---------------------------------------------------------------- WorldCover
def get_worldcover():
    out = C.RAW / "worldcover" / "esa_worldcover_2021_30m_mode.tif"
    if out.exists():
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    tok = pc_token("esa-worldcover")
    fc = http_json(f"{STAC}/search", {"collections": ["esa-worldcover"], "bbox": TE,
                                      "datetime": "2021-01-01/2021-12-31"})
    hrefs = ["/vsicurl/" + f["assets"]["map"]["href"] + "?" + tok for f in fc["features"]]
    # Mode resampling to the 30 m Landsat grid = majority class per Landsat pixel
    warp(hrefs, out, resample="mode")
    print("WorldCover ->", out)


# ---------------------------------------------------------------- Sentinel-2
def get_sentinel2():
    out = C.RAW / "sentinel2" / "s2_truecolour_10m.tif"
    if out.exists():
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    tok = pc_token("sentinel-2-l2a")
    body = {"collections": ["sentinel-2-l2a"], "bbox": [77.55, 12.85, 77.78, 13.00],
            "datetime": "2026-01-01/2026-04-30",
            "query": {"eo:cloud_cover": {"lt": 2}}, "limit": 50}
    feats = http_json(f"{STAC}/search", body)["features"]
    # choose the clearest scene of the tile covering the lake system
    feats = [f for f in feats if f["properties"].get("s2:mgrs_tile") == "43PGQ"] or feats
    f = sorted(feats, key=lambda f: f["properties"]["eo:cloud_cover"])[0]
    href = "/vsicurl/" + f["assets"]["visual"]["href"] + "?" + tok
    warp(href, out, res=10, resample="near")
    (out.parent / "metadata.json").write_text(json.dumps({"id": f["id"], **f["properties"]}, indent=1))
    print("Sentinel-2", f["id"], "->", out)


# ---------------------------------------------------------------- OSM
OVERPASS = "https://overpass-api.de/api/interpreter"
BB = f"{A['ymin']},{A['xmin']},{A['ymax']},{A['xmax']}"
OSM_QUERIES = {
    "water": f"(nwr[natural=water]({BB});nwr[landuse=reservoir]({BB});nwr[natural=wetland]({BB});nwr[water]({BB}););",
    "waterways": f"(way[waterway]({BB}););",
    "roads": f'(way[highway~"^(motorway|trunk|primary|secondary|tertiary|motorway_link|trunk_link|primary_link|secondary_link|tertiary_link|residential|unclassified)$"]({BB}););',
    "railways": f'(way[railway~"^(rail|subway|light_rail)$"]({BB}););',
}


def overpass(name, body, retries=6):
    out = C.RAW / "osm" / f"{name}.json"
    if out.exists() and out.stat().st_size > 1000:
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    q = f"[out:json][timeout:600];{body}out geom;"
    wait = 15
    for _ in range(retries):
        try:
            data = urllib.parse.urlencode({"data": q}).encode()
            req = urllib.request.Request(OVERPASS, data=data, headers=UA)
            with urllib.request.urlopen(req, timeout=900) as r:
                out.write_bytes(r.read())
            print("OSM", name, "->", out)
            return out
        except Exception as e:  # server busy -> exponential back-off
            print("Overpass busy:", e, "retrying in", wait, "s")
            time.sleep(wait)
            wait *= 2
    raise RuntimeError(f"Overpass failed for {name}")


def get_osm():
    for k, v in OSM_QUERIES.items():
        overpass(k, v)


if __name__ == "__main__":
    get_dem()
    get_landsat()
    get_worldcover()
    get_sentinel2()
    get_osm()
    # OSM buildings are fetched later, only around the corridors (06_conflicts.py)
