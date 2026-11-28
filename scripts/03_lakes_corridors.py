"""03 – Lakes and terrain-derived lake-to-lake corridors.

1. Lake polygons are taken from OpenStreetMap (natural=water / landuse=reservoir),
   cleaned, merged where parts overlap, and kept if >= MIN_LAKE_HA and inside the
   Varthur catchment.
2. Each lake's outlet is the lake cell with the largest flow accumulation.
3. From every outlet the D8 path (GRASS r.watershed drainage) is followed
   downstream until it enters the next lake. That path is the lake's *natural
   terrain corridor* to its receiving lake.
4. Corridors are cut into SEGMENT_LENGTH analysis segments. Reaches shared by
   several connections are segmented once, and each connection keeps the list of
   segments it uses.
"""
import json

import numpy as np
from osgeo import ogr

import config as C
import gisutil as U

W = C.WORK
LAKE_WATER_TAGS = {None, "lake", "reservoir", "pond", "lagoon", "basin", "oxbow", "lake;pond"}
EXCLUDE_WATER = {"wastewater", "river", "canal", "stream", "swimming_pool", "fountain",
                 "moat", "ditch", "drain", "reflecting_pool", "pool"}


def lake_candidates():
    feats = U.osm_elements(C.RAW / "osm" / "water.json", "polygon")
    lakes, wetlands = [], []
    for g, t, oid in feats:
        w = t.get("water")
        if t.get("leisure") == "swimming_pool" or t.get("amenity") or w in EXCLUDE_WATER:
            continue
        if "quarry" in " ".join(map(str, t.values())).lower():   # flooded quarry pits are not tanks
            continue
        if t.get("natural") == "wetland":
            wetlands.append((g, t, oid))
        elif (t.get("natural") == "water" and w in LAKE_WATER_TAGS) or t.get("landuse") == "reservoir":
            # untyped, unnamed water polygons are mostly widened channel reaches or
            # ponds, not lakes: require a name or an explicit lake/reservoir/pond tag
            if w is None and t.get("landuse") != "reservoir" and not (t.get("name") or t.get("name:en")):
                continue
            lakes.append((g, t, oid))
    return lakes, wetlands


def merge_overlapping(items):
    """Union polygons that overlap (OSM often maps a lake as several parts)."""
    items = sorted(items, key=lambda x: -x[0].GetArea())
    merged = []
    for g, t, oid in items:
        for m in merged:
            if m["geom"].Intersects(g) and m["geom"].Intersection(g).GetArea() > 0.05 * g.GetArea():
                m["geom"] = m["geom"].Union(g)
                m["osm_ids"].append(oid)
                if not m["name"] and t.get("name"):
                    m["name"] = t.get("name")
                break
        else:
            merged.append({"geom": g.Clone(), "name": t.get("name") or t.get("name:en"), "osm_ids": [oid]})
    return merged


def main():
    catch = U.read_layer(C.GPKG, "catchment")[0][0]
    lakes, wetlands = lake_candidates()
    merged = merge_overlapping(lakes)
    kept = []
    for m in merged:
        g = m["geom"].Buffer(10).Buffer(-10)    # close 4–7 m gaps between OSM lake zones
        m["geom"] = g
        a_ha = g.GetArea() / 1e4
        if a_ha < C.MIN_LAKE_HA:
            continue
        inside = g.Intersection(catch).GetArea() / g.GetArea() if g.Intersects(catch) else 0
        if inside < 0.5:
            continue
        kept.append(dict(m, area_ha=round(a_ha, 2)))
    kept.sort(key=lambda m: -m["area_ha"])
    for i, m in enumerate(kept, 1):
        m["lake_id"] = i
        if not m["name"]:
            m["name"] = f"Unnamed lake {i}"
    print(f"{len(kept)} lakes >= {C.MIN_LAKE_HA} ha in catchment")
    U.write_layer(C.GPKG, "lakes", ogr.wkbMultiPolygon, [
        (ogr.ForceToMultiPolygon(m["geom"]), {"lake_id": m["lake_id"], "name": m["name"],
                                              "area_ha": m["area_ha"], "osm_ids": ";".join(m["osm_ids"])})
        for m in kept])
    U.write_layer(C.GPKG, "wetlands", ogr.wkbMultiPolygon, [
        (ogr.ForceToMultiPolygon(g), {"name": t.get("name", ""), "osm_id": oid})
        for g, t, oid in wetlands if g.Intersects(catch)])

    # ---------------------------------------------------------------- tracing
    grid = U.Grid.of(W / "acc.tif")
    acc = np.abs(U.read(W / "acc.tif")[0].astype("float64"))
    mask = U.read(C.PROC / "catchment_mask.tif")[0] == 1
    order = U.read(C.PROC / "strahler_order.tif")[0]
    recv = np.load(W / "recv.npy")
    lake_r = U.rasterize(C.GPKG, "lakes", grid, attr="lake_id").ravel()
    ncol = acc.shape[1]
    fa, fm, fo = acc.ravel(), mask.ravel(), order.ravel()

    names = {m["lake_id"]: m["name"] for m in kept}
    outlets, corridors = [], []
    for m in kept:
        lid = m["lake_id"]
        cells = np.flatnonzero(lake_r == lid)
        if cells.size == 0:
            continue
        out = cells[np.argmax(fa[cells])]
        path, j, to_lake = [], recv[out], 0
        while j >= 0 and fm[j]:
            path.append(j)
            if lake_r[j] not in (0, lid):
                to_lake = int(lake_r[j])
                break
            j = recv[j]
            if len(path) > 5000:
                break
        x, y = grid.xy(*divmod(out, ncol))
        outlets.append((U.point(x, y), {"lake_id": lid, "name": m["name"], "acc_cells": float(fa[out]),
                                         "area_km2": round(fa[out] * C.PIXEL ** 2 / 1e6, 3),
                                         "to_lake": to_lake}))
        m["to_lake"] = to_lake
        if len(path) < 1:
            continue
        cells_path = [out] + path   # start at the outlet cell so the line touches the lake
        corridors.append({"from": lid, "to": to_lake, "cells": cells_path})

    U.write_layer(C.GPKG, "lake_outlets", ogr.wkbPoint, outlets)

    # ---------------------------------------------------------------- corridors & segments
    seg_len_cells = None
    cell_seg = {}         # flat cell index -> segment id (first corridor to claim it)
    segments = []         # list of dicts
    corr_feats, corr_meta = [], []
    for k, cor in enumerate(corridors, 1):
        cells = cor["cells"]
        rc = [divmod(i, ncol) for i in cells]
        g = U.line_from_cells(grid, rc)
        max_o = int(max(fo[i] for i in cells))
        o_cls = "primary" if max_o >= 4 else "secondary" if max_o == 3 else "tertiary"
        props = {"corr_id": k, "from_lake": cor["from"], "to_lake": cor["to"],
                 "from_name": names[cor["from"]],
                 "to_name": names.get(cor["to"], "Leaves catchment (Varthur outflow)"),
                 "length_m": round(g.Length(), 1), "max_strahler": max_o, "ngt_class": o_cls,
                 "end_area_km2": round(fa[cells[-1]] * C.PIXEL ** 2 / 1e6, 3)}
        corr_feats.append((g, props))
        # walk the path, cutting a new segment every SEGMENT_LENGTH m, re-using shared reaches
        seg_ids, cur, cur_len = [], [], 0.0
        prev_xy = None
        for i in cells:
            if lake_r[i] == cor["to"] and cor["to"]:
                cur.append(i)
                break
            if i in cell_seg:                 # reach already segmented by another corridor
                if len(cur) >= 2:
                    segments.append({"cells": cur, "corr": k}); [cell_seg.setdefault(c, len(segments) - 1) for c in cur]
                    seg_ids.append(len(segments) - 1)
                cur, cur_len = [], 0.0
                if cell_seg[i] not in seg_ids:
                    seg_ids.append(cell_seg[i])
                prev_xy = None
                continue
            xy = grid.xy(*divmod(i, ncol))
            if prev_xy is not None:
                cur_len += float(np.hypot(xy[0] - prev_xy[0], xy[1] - prev_xy[1]))
            cur.append(i)
            prev_xy = xy
            if cur_len >= C.SEGMENT_LENGTH:
                segments.append({"cells": cur, "corr": k})
                for c in cur[:-1]:
                    cell_seg.setdefault(c, len(segments) - 1)
                seg_ids.append(len(segments) - 1)
                cur, cur_len = [cur[-1]], 0.0
        if len(cur) >= 2:
            segments.append({"cells": cur, "corr": k})
            for c in cur:
                cell_seg.setdefault(c, len(segments) - 1)
            seg_ids.append(len(segments) - 1)
        corr_meta.append({"corr_id": k, "segments": seg_ids})

    U.write_layer(C.GPKG, "corridors", ogr.wkbLineString, corr_feats)

    seg_feats = []
    for sid, s in enumerate(segments):
        cells = s["cells"]
        g = U.line_from_cells(grid, [divmod(i, ncol) for i in cells])
        o = int(max(fo[i] for i in cells))
        cls = "primary" if o >= 4 else "secondary" if o == 3 else "tertiary"
        users = [cm["corr_id"] for cm in corr_meta if sid in cm["segments"]]
        seg_feats.append((g, {"seg_id": sid, "corr_id": s["corr"], "used_by": ",".join(map(str, users)),
                              "strahler": o, "ngt_class": cls, "buffer_m": C.NGT_BUFFER[cls],
                              "acc_cells": float(max(fa[i] for i in cells)),
                              "area_km2": round(float(max(fa[i] for i in cells)) * C.PIXEL ** 2 / 1e6, 3),
                              "length_m": round(g.Length(), 1)}))
    U.write_layer(C.GPKG, "corridor_segments", ogr.wkbLineString, seg_feats)
    (C.PROC / "corridor_segments.json").write_text(json.dumps(corr_meta))
    print(f"{len(corridors)} lake-to-lake corridors, {len(seg_feats)} analysis segments")

    # lake network table
    rows = ["lake_id,name,area_ha,outlet_area_km2,drains_to_id,drains_to_name"]
    oa = {p["lake_id"]: p["area_km2"] for _, p in outlets}
    for m in kept:
        t = m.get("to_lake", 0)
        rows.append(f'{m["lake_id"]},"{m["name"]}",{m["area_ha"]},{oa.get(m["lake_id"], "")},{t},"{names.get(t, "outflow / none")}"')
    (C.TABLES / "lake_network.csv").write_text("\n".join(rows) + "\n")


if __name__ == "__main__":
    main()
    U.finalize_gpkg()
