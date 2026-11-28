"""Small raster / vector helpers shared by the analysis scripts (GDAL + OGR + numpy)."""
import json
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr, osr

import config as C

gdal.UseExceptions()
ogr.UseExceptions()

SRS = osr.SpatialReference()
SRS.SetFromUserInput(C.CRS)
SRS.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
WGS = osr.SpatialReference()
WGS.ImportFromEPSG(4326)
WGS.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
TO_UTM = osr.CoordinateTransformation(WGS, SRS)
TO_WGS = osr.CoordinateTransformation(SRS, WGS)


# ------------------------------------------------------------------ rasters
class Grid:
    """Raster grid description (geotransform + shape) with cell <-> map helpers."""

    def __init__(self, gt, shape, proj):
        self.gt, self.shape, self.proj = gt, shape, proj

    @classmethod
    def of(cls, path):
        ds = gdal.Open(str(path))
        return cls(ds.GetGeoTransform(), (ds.RasterYSize, ds.RasterXSize), ds.GetProjection())

    def xy(self, r, c):
        g = self.gt
        return g[0] + (np.asarray(c) + 0.5) * g[1], g[3] + (np.asarray(r) + 0.5) * g[5]

    def rc(self, x, y):
        g = self.gt
        return int((y - g[3]) // g[5]), int((x - g[0]) // g[1])


def read(path, band=1):
    ds = gdal.Open(str(path))
    b = ds.GetRasterBand(band)
    a = b.ReadAsArray()
    return a, b.GetNoDataValue()


def write(path, arr, grid, nodata=None, dtype=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    dt = dtype or {np.dtype("uint8"): gdal.GDT_Byte, np.dtype("int16"): gdal.GDT_Int16,
                   np.dtype("int32"): gdal.GDT_Int32, np.dtype("float64"): gdal.GDT_Float32,
                   np.dtype("float32"): gdal.GDT_Float32, np.dtype("uint16"): gdal.GDT_UInt16,
                   np.dtype("bool"): gdal.GDT_Byte}[arr.dtype]
    drv = gdal.GetDriverByName("GTiff")
    ds = drv.Create(str(path), grid.shape[1], grid.shape[0], 1, dt,
                    ["COMPRESS=DEFLATE", "TILED=YES"])
    ds.SetGeoTransform(grid.gt)
    ds.SetProjection(grid.proj)
    b = ds.GetRasterBand(1)
    if nodata is not None:
        b.SetNoDataValue(nodata)
    b.WriteArray(arr.astype(np.uint8) if arr.dtype == bool else arr)
    ds.FlushCache()
    return path


def rasterize(layer_path, layer_name, grid, attr=None, all_touched=False, where=None):
    """Burn a vector layer onto `grid`; returns an int32 array (0 = background)."""
    drv = gdal.GetDriverByName("MEM")
    ds = drv.Create("", grid.shape[1], grid.shape[0], 1, gdal.GDT_Int32)
    ds.SetGeoTransform(grid.gt)
    ds.SetProjection(grid.proj)
    src = ogr.Open(str(layer_path))
    lyr = src.GetLayerByName(layer_name)
    if where:
        lyr.SetAttributeFilter(where)
    opts = ["ALL_TOUCHED=TRUE"] if all_touched else []
    if attr:
        gdal.RasterizeLayer(ds, [1], lyr, options=opts + [f"ATTRIBUTE={attr}"])
    else:
        gdal.RasterizeLayer(ds, [1], lyr, burn_values=[1], options=opts)
    return ds.GetRasterBand(1).ReadAsArray()


# ------------------------------------------------------------------ vectors
_OGR_T = {int: ogr.OFTInteger64, float: ogr.OFTReal, str: ogr.OFTString}


def write_layer(gpkg, name, geom_type, features, srs=SRS):
    """features: iterable of (ogr.Geometry, dict). Overwrites the layer."""
    features = list(features)
    gpkg = Path(gpkg)
    ds = ogr.Open(str(gpkg), 1) if gpkg.exists() else ogr.GetDriverByName("GPKG").CreateDataSource(str(gpkg))
    if ds.GetLayerByName(name):
        ds.DeleteLayer(name)
    lyr = ds.CreateLayer(name, srs, geom_type, ["OVERWRITE=YES"])
    if features:
        for k, v in features[0][1].items():
            t = _OGR_T.get(type(v), ogr.OFTReal)
            if isinstance(v, (np.integer,)):
                t = ogr.OFTInteger64
            lyr.CreateField(ogr.FieldDefn(k, t))
    defn = lyr.GetLayerDefn()
    lyr.StartTransaction()
    for g, props in features:
        f = ogr.Feature(defn)
        f.SetGeometry(g)
        for k, v in props.items():
            if v is None or (isinstance(v, float) and np.isnan(v)):
                continue
            f.SetField(k, v.item() if hasattr(v, "item") else v)
        lyr.CreateFeature(f)
    lyr.CommitTransaction()
    ds = None
    return name


def read_layer(gpkg, name, where=None):
    """Yield (geometry clone, attribute dict) for every feature."""
    ds = ogr.Open(str(gpkg))
    lyr = ds.GetLayerByName(name)
    if where:
        lyr.SetAttributeFilter(where)
    out = []
    for f in lyr:
        out.append((f.GetGeometryRef().Clone() if f.GetGeometryRef() else None, f.items()))
    return out


def line_from_cells(grid, cells):
    xs, ys = grid.xy(np.array([c[0] for c in cells]), np.array([c[1] for c in cells]))
    g = ogr.Geometry(ogr.wkbLineString)
    for x, y in zip(xs, ys):
        g.AddPoint_2D(float(x), float(y))
    return g


def point(x, y):
    g = ogr.Geometry(ogr.wkbPoint)
    g.AddPoint_2D(float(x), float(y))
    return g


# ------------------------------------------------------------------ OSM JSON -> OGR
def _ls(coords):
    g = ogr.Geometry(ogr.wkbLineString)
    for c in coords:
        g.AddPoint_2D(c["lon"], c["lat"])
    return g


def _poly_from_lines(lines):
    """Polygonize a set of (possibly fragmented) member ways."""
    mls = ogr.Geometry(ogr.wkbMultiLineString)
    for l in lines:
        mls.AddGeometry(l)
    polys = mls.UnaryUnion().Polygonize() if mls.GetGeometryCount() else None
    if polys is None or polys.IsEmpty():
        return None
    out = None
    for i in range(polys.GetGeometryCount()):
        p = polys.GetGeometryRef(i)
        out = p.Clone() if out is None else out.Union(p)
    return out


def osm_elements(path, kind):
    """Read an Overpass `out geom` JSON file and return a list of
    (ogr geometry in UTM, tags) of the requested kind ('polygon' or 'line')."""
    data = json.loads(Path(path).read_text())
    out = []
    for el in data["elements"]:
        tags = el.get("tags", {})
        geom = None
        if el["type"] == "way" and "geometry" in el:
            ls = _ls(el["geometry"])
            closed = el["nodes"][0] == el["nodes"][-1] and len(el["nodes"]) >= 4
            if kind == "polygon" and closed:
                ring = ogr.Geometry(ogr.wkbLinearRing)
                for c in el["geometry"]:
                    ring.AddPoint_2D(c["lon"], c["lat"])
                geom = ogr.Geometry(ogr.wkbPolygon)
                geom.AddGeometry(ring)
            elif kind == "line":
                geom = ls
        elif el["type"] == "relation" and kind == "polygon" and tags.get("type") in ("multipolygon", None):
            outers = [_ls(m["geometry"]) for m in el.get("members", []) if m.get("role") != "inner" and "geometry" in m]
            inners = [_ls(m["geometry"]) for m in el.get("members", []) if m.get("role") == "inner" and "geometry" in m]
            geom = _poly_from_lines(outers) if outers else None
            if geom is not None and inners:
                hole = _poly_from_lines(inners)
                if hole is not None:
                    geom = geom.Difference(hole)
        if geom is None or geom.IsEmpty():
            continue
        if not geom.IsValid():
            geom = geom.Buffer(0)
        geom.AssignSpatialReference(WGS)
        geom.Transform(TO_UTM)
        out.append((geom, tags, f"{el['type']}/{el['id']}"))
    return out


def finalize_gpkg(path=C.GPKG):
    """Checkpoint and leave the GeoPackage in rollback-journal mode so that the
    next process (e.g. QGIS opening many layers at once) never sees a stale WAL."""
    import sqlite3
    con = sqlite3.connect(str(path))
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.execute("PRAGMA journal_mode=DELETE")
    con.close()
