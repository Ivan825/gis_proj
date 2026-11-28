"""02 – Terrain hydrology: depression filling, flow direction, flow accumulation,
catchment and drainage network.

QGIS Processing tools used
  * native:hillshade            – shaded relief for cartography
  * native:fillsinkswangliu     – Wang & Liu (2006) depression filling with a minimum
                                  slope, which also returns D8 flow directions
  * gdal:polygonize             – catchment raster -> polygon
Flow accumulation, catchment tracing and the channel network (with Strahler
order) are computed from the QGIS D8 flow-direction raster with numpy, following
O'Callaghan & Mark (1984) and Strahler (1957).
"""
from collections import defaultdict

import numpy as np
from osgeo import ogr

from qgis_env import processing
import config as C
import gisutil as U

DEM = C.RAW / "dem" / "copdem_glo30_utm.tif"
W = C.WORK
# native:fillsinkswangliu flow-direction code -> (d_row, d_col); 0=N, 1=NE, 2=E … 7=NW
D8 = {0: (-1, 0), 1: (-1, 1), 2: (0, 1), 3: (1, 1), 4: (1, 0), 5: (1, -1), 6: (0, -1), 7: (-1, -1)}
MIN_SLOPE_DEG = 0.01   # small enough not to distort the urban plateau, > 0 to avoid flats


def run_qgis():
    print("hillshade …")
    processing.run("native:hillshade", {"INPUT": str(DEM), "Z_FACTOR": 2, "AZIMUTH": 315,
                                        "V_ANGLE": 40, "OUTPUT": str(C.PROC / "hillshade.tif")})
    print("fill sinks (Wang & Liu) …")
    processing.run("native:fillsinkswangliu", {
        "INPUT": str(DEM), "BAND": 1, "MIN_SLOPE": MIN_SLOPE_DEG,
        "OUTPUT_FILLED_DEM": str(W / "dem_filled.tif"),
        "OUTPUT_FLOW_DIRECTIONS": str(W / "flowdir.tif")})


def downstream_index(fdir, shape):
    """Flat index of the D8 receiver of every cell (-1 where flow leaves the grid)."""
    rows, cols = np.indices(shape)
    dr = np.zeros(shape, int)
    dc = np.zeros(shape, int)
    valid = np.zeros(shape, bool)
    for code, (a, b) in D8.items():
        m = fdir == code
        dr[m], dc[m] = a, b
        valid |= m
    rr, cc = rows + dr, cols + dc
    ok = valid & (rr >= 0) & (rr < shape[0]) & (cc >= 0) & (cc < shape[1])
    return np.where(ok, rr * shape[1] + cc, -1).ravel()


def accumulate(filled, recv):
    """Number of cells draining through each cell (incl. itself).
    Cells are visited from highest to lowest filled elevation, so every donor is
    processed before its receiver (receivers are strictly lower after Wang & Liu)."""
    order = np.argsort(-np.nan_to_num(filled.ravel(), nan=-1e9), kind="stable")
    acc = np.ones(filled.size, np.float64)
    rv = recv.tolist()
    a = acc.tolist()
    for i in order.tolist():
        j = rv[i]
        if j >= 0:
            a[j] += a[i]
    return np.array(a).reshape(filled.shape), order


def upstream_mask(outlet, recv, order):
    """Cells whose flow path passes through `outlet` (processed low -> high)."""
    inside = np.zeros(recv.size, bool)
    inside[outlet] = True
    rv = recv.tolist()
    ins = inside.tolist()
    for i in order[::-1].tolist():
        j = rv[i]
        if j >= 0 and ins[j]:
            ins[i] = True
    return np.array(ins)


def lake_outlet(acc, grid):
    """Outlet of the system = the Varthur Lake cell (OSM polygon) with the largest
    flow accumulation, i.e. where the DEM says the lake spills."""
    lake = [g for g, t, _ in U.osm_elements(C.RAW / "osm" / "water.json", "polygon")
            if t.get("name") == C.OUTLET_LAKE_NAME]
    g = max(lake, key=lambda g: g.GetArea())
    tmp = W / "outlet_lake.gpkg"
    U.write_layer(tmp, "lake", ogr.wkbMultiPolygon, [(ogr.ForceToMultiPolygon(g), {"name": C.OUTLET_LAKE_NAME})])
    cells = np.flatnonzero(U.rasterize(tmp, "lake", grid).ravel() == 1)
    j = cells[np.argmax(acc.ravel()[cells])]
    r, c = divmod(int(j), grid.shape[1])
    x, y = grid.xy(r, c)
    return r, c, float(x), float(y)


def catchment_polygon(mask, grid):
    path = W / "catchment.tif"
    U.write(path, mask.astype(np.uint8), grid, nodata=0)
    poly = W / "catchment_poly.gpkg"
    processing.run("gdal:polygonize", {"INPUT": str(path), "BAND": 1, "FIELD": "dn",
                                       "EIGHT_CONNECTEDNESS": False, "OUTPUT": str(poly)})
    ds = ogr.Open(str(poly))
    geoms = [f.GetGeometryRef().Clone() for f in ds.GetLayer(0) if f.GetField("dn") == 1]
    g = max(geoms, key=lambda g: g.GetArea())
    # drop interior pinholes of a single pixel
    clean = ogr.Geometry(ogr.wkbPolygon)
    clean.AddGeometry(g.GetGeometryRef(0))
    return clean


def stream_network(acc, recv, mask, grid):
    shape = acc.shape
    flat_acc = acc.ravel()
    is_st = (acc >= C.STREAM_THRESHOLD_CELLS).ravel() & mask.ravel()
    st = np.flatnonzero(is_st)
    ups = defaultdict(list)
    for i in st:
        j = recv[i]
        if j >= 0 and is_st[j]:
            ups[j].append(i)
    order = {}
    for i in st[np.argsort(flat_acc[st])]:          # accumulation grows downstream
        u = [order[k] for k in ups.get(i, [])]
        if not u:
            order[i] = 1
        else:
            m = max(u)
            order[i] = m + 1 if u.count(m) >= 2 else m
    starts = [i for i in st if len(ups.get(i, [])) != 1 or order[i] != order[ups[i][0]]]
    start_set = set(starts)
    segs = []
    seg_of = {}
    for s in starts:
        cells = [s]
        j = recv[s]
        while j >= 0 and is_st[j]:
            cells.append(j)                 # include next cell so segments connect
            if j in start_set:
                break
            j = recv[j]
        seg_of[s] = len(segs)
        segs.append(cells)
    feats = []
    for k, cells in enumerate(segs):
        if len(cells) < 2:
            continue
        g = U.line_from_cells(grid, [divmod(i, shape[1]) for i in cells])
        o = order[cells[0]]
        a = float(flat_acc[cells[-1]])
        feats.append((g, {"seg_id": k, "strahler": int(o),
                          "down_seg": int(seg_of.get(cells[-1], -1)),
                          "acc_cells": a, "area_km2": round(a * C.PIXEL ** 2 / 1e6, 3),
                          "length_m": round(g.Length(), 1),
                          "ngt_class": "primary" if o >= 4 else "secondary" if o == 3 else "tertiary"}))
    order_r = np.zeros(acc.size, np.uint8)
    for i, o in order.items():
        order_r[i] = o
    return feats, order_r.reshape(shape)


def main():
    run_qgis()
    grid = U.Grid.of(W / "flowdir.tif")
    filled, nd = U.read(W / "dem_filled.tif")
    filled = filled.astype("float64")
    if nd is not None:
        filled[filled == nd] = np.nan
    fdir = U.read(W / "flowdir.tif")[0].astype(int)
    recv = downstream_index(fdir, fdir.shape)
    print("flow accumulation …")
    acc, order = accumulate(filled, recv)
    U.write(W / "acc.tif", acc.astype("float32"), grid)

    r, c, x, y = lake_outlet(acc, grid)
    print(f"outlet snapped to row {r} col {c}: {acc[r, c]:.0f} cells")
    mask = upstream_mask(r * grid.shape[1] + c, recv, order).reshape(grid.shape)
    cpoly = catchment_polygon(mask, grid)
    area = mask.sum() * C.PIXEL ** 2 / 1e6
    print(f"catchment area {area:.1f} km²")
    U.write_layer(C.GPKG, "catchment", ogr.wkbMultiPolygon,
                  [(ogr.ForceToMultiPolygon(cpoly), {"name": "Varthur lake catchment (Koramangala–Challaghatta valley)",
                                                      "area_km2": round(area, 2)})])
    U.write_layer(C.GPKG, "outlet", ogr.wkbPoint,
                  [(U.point(x, y), {"name": "Varthur Lake outlet (DEM spill point)", "acc_cells": float(acc[r, c])})])

    np.save(W / "recv.npy", recv)
    feats, order_r = stream_network(acc, recv, mask, grid)
    U.write_layer(C.GPKG, "drainage_network", ogr.wkbLineString, feats)
    print(f"{len(feats)} channel segments, max Strahler order {order_r.max()}")

    U.write(C.PROC / "flow_accumulation_log10.tif",
            np.where(mask, np.log10(acc * C.PIXEL ** 2 / 1e6), np.nan).astype("float32"), grid, nodata=np.nan)
    U.write(C.PROC / "strahler_order.tif", order_r, grid, nodata=0)
    U.write(C.PROC / "catchment_mask.tif", mask.astype("uint8"), grid, nodata=0)
    dem = U.read(DEM)[0]
    U.write(C.PROC / "dem_catchment.tif", np.where(mask, dem, np.nan).astype("float32"), grid, nodata=np.nan)


if __name__ == "__main__":
    main()
    U.finalize_gpkg()
