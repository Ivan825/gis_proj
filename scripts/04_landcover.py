"""04 – Multi-temporal land cover from Landsat surface reflectance (RQ1).

Per epoch (2001, 2011, 2016, 2021, 2026):
  * scale Collection-2 SR and mask fill / cloud / cloud-shadow pixels with QA_PIXEL
  * indices: NDVI, MNDWI, NDBI and the SWIR ratio (SWIR1-SWIR2)/(SWIR1+SWIR2)
  * transparent four-class rule set (config.py): Water, Vegetation, Built-up, Open land
  * 3x3 majority filter to suppress salt-and-pepper noise
Calibration and validation (2021 epoch vs ESA WorldCover 2021, 10 m -> 30 m majority):
  * the catchment is divided into a 1 km checkerboard; points in "black" blocks
    calibrate the four thresholds (grid search, balanced accuracy), points in
    "white" blocks give an independent, spatially separated accuracy assessment
Across epochs:
  * urban land is treated as irreversible: a pixel mapped built-up in year t
    that is not built-up in every later epoch is re-labelled open land
    (typically fallow fields or cleared plots that later re-vegetate).
"""
import csv
import itertools
import json

import numpy as np
from osgeo import gdal

import config as C
import gisutil as U

YEARS = sorted(C.EPOCHS)
NAMES = C.LC_CLASSES
rng = np.random.default_rng(42)
# ESA WorldCover codes -> study classes
WC_MAP = {80: 1, 10: 2, 20: 2, 90: 2, 95: 2, 50: 3, 30: 4, 40: 4, 60: 4, 100: 4}


def load_epoch(year):
    d = C.RAW / "landsat" / str(year)
    b = {k: U.read(d / f"{k}.tif")[0] for k in C.BANDS}
    qa = b.pop("qa_pixel").astype(np.uint16)
    bad = (qa & (1 << 0)) | (qa & (1 << 1)) | (qa & (1 << 3)) | (qa & (1 << 4))
    sr = {k: np.where(v == 0, np.nan, v * C.SR_SCALE + C.SR_OFFSET) for k, v in b.items()}
    valid = (bad == 0) & np.isfinite(sr["red"])
    return sr, valid


def nd(a, b):
    with np.errstate(invalid="ignore", divide="ignore"):
        return (a - b) / (a + b)


def indices(sr):
    return {"ndvi": nd(sr["nir08"], sr["red"]), "mndwi": nd(sr["green"], sr["swir16"]),
            "ndbi": nd(sr["swir16"], sr["nir08"]), "swr": nd(sr["swir16"], sr["swir22"])}


def classify(ix, th, valid=None):
    cls = np.full(ix["ndvi"].shape, 4, np.uint8)
    cls[(ix["mndwi"] > th["t_mndwi_built"]) & (ix["swr"] < th["t_swir_built"])] = 3
    cls[ix["ndvi"] > th["t_veg"]] = 2
    cls[(ix["mndwi"] > th["t_water"]) & (ix["ndvi"] < 0.30)] = 1
    if valid is not None:
        cls[~valid] = 0
    return cls


def majority3(cls, ncls=4):
    p = np.pad(cls, 1, mode="edge")
    counts = np.zeros((ncls + 1,) + cls.shape, np.uint8)
    for dr in range(3):
        for dc in range(3):
            win = p[dr:dr + cls.shape[0], dc:dc + cls.shape[1]]
            for k in range(1, ncls + 1):
                counts[k] += win == k
    best = counts.argmax(0).astype(np.uint8)
    return np.where((counts.max(0) >= 5) & (cls > 0), best, cls)


def truecolour(sr, grid, path):
    rgb = np.stack([sr["red"], sr["green"], sr["blue"]])
    lo, hi = np.nanpercentile(rgb, 2), np.nanpercentile(rgb, 98)
    out = np.clip((rgb - lo) / (hi - lo) * 255, 1, 255)
    out = np.where(np.isfinite(out), out, 0).astype(np.uint8)
    ds = gdal.GetDriverByName("GTiff").Create(str(path), grid.shape[1], grid.shape[0], 3, gdal.GDT_Byte,
                                              ["COMPRESS=DEFLATE", "TILED=YES", "PHOTOMETRIC=RGB"])
    ds.SetGeoTransform(grid.gt)
    ds.SetProjection(grid.proj)
    for i in range(3):
        ds.GetRasterBand(i + 1).WriteArray(out[i])
        ds.GetRasterBand(i + 1).SetNoDataValue(0)
    ds = None


# ------------------------------------------------------------------ calibration / validation
def reference(grid):
    wc = U.read(C.RAW / "worldcover" / "esa_worldcover_2021_30m_mode.tif")[0]
    ref = np.zeros(wc.shape, np.uint8)
    for k, v in WC_MAP.items():
        ref[wc == k] = v
    r, c = np.indices(grid.shape)
    block = ((r // 33) + (c // 33)) % 2          # ~1 km checkerboard
    return ref, block


def stratified(pool_mask, labels, per_class):
    out = []
    for k in (1, 2, 3, 4):
        idx = np.flatnonzero(pool_mask.ravel() & (labels.ravel() == k))
        if idx.size:
            out.append(rng.choice(idx, size=min(per_class, idx.size), replace=False))
    return np.concatenate(out)


def calibrate(ix, valid, mask, ref, block):
    pool = mask & valid & (ref > 0) & (block == 0)
    s = stratified(pool, ref, 2000)                      # balanced by reference class
    f = {k: v.ravel()[s] for k, v in ix.items()}
    y = ref.ravel()[s]
    best, rows = None, []
    for tw, tv, tm, ts in itertools.product(C.GRID_T_WATER, C.GRID_T_VEG, C.GRID_T_MNDWI_BUILT, C.GRID_T_SWIR_BUILT):
        th = dict(t_water=tw, t_veg=tv, t_mndwi_built=tm, t_swir_built=ts)
        p = classify(f, th)
        bacc = np.mean([(p[y == k] == k).mean() for k in (1, 2, 3, 4)])
        rows.append((bacc, th))
        if best is None or bacc > best[0]:
            best = (bacc, th)
    print(f"calibration: {len(rows)} threshold sets, best balanced accuracy {best[0]:.3f} -> {best[1]}")
    return best[1], best[0], int(s.size)


def confusion(pred, ref, idx, k):
    cm = np.zeros((k, k), int)
    for p, r in zip(pred.ravel()[idx], ref.ravel()[idx]):
        cm[p - 1, r - 1] += 1
    return cm


def kappa(cm):
    n = cm.sum()
    po = np.trace(cm) / n
    pe = (cm.sum(0) * cm.sum(1)).sum() / n ** 2
    return po, (po - pe) / (1 - pe)


def write_cm(w, title, cm, labels):
    oa, kap = kappa(cm)
    w.writerow([title])
    w.writerow(["map \\ reference"] + labels + ["user_accuracy"])
    for i, l in enumerate(labels):
        w.writerow([l] + list(cm[i]) + [round(cm[i, i] / max(cm[i].sum(), 1), 3)])
    w.writerow(["producer_accuracy"] + [round(cm[i, i] / max(cm[:, i].sum(), 1), 3) for i in range(len(labels))])
    w.writerow(["overall_accuracy", round(oa, 3), "kappa", round(kap, 3), "n", int(cm.sum())])
    w.writerow([])
    return oa, kap


def validate(lc, mask, ref, block):
    pool = mask & (ref > 0) & (lc > 0) & (block == 1)
    s = stratified(pool, lc, 300)                        # stratified by *map* class (Olofsson et al. 2014)
    cm4 = confusion(lc, ref, s, 4)
    coll = np.array([0, 1, 2, 3, 2], np.uint8)           # 3-class: water / built-up / pervious (veg+open)
    lc3, ref3 = coll[lc], coll[ref]
    lc3 = np.where(lc3 == 2, 2, lc3)
    # reorder so that 1=water, 2=pervious, 3=built
    s3 = stratified(pool, lc3, 400)
    cm3 = confusion(lc3, ref3, s3, 3)
    with open(C.TABLES / "accuracy_2021_vs_worldcover.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Independent hold-out (white blocks of a 1 km checkerboard); reference = ESA WorldCover 2021"])
        oa4, k4 = write_cm(w, "Four classes", cm4, [NAMES[k] for k in (1, 2, 3, 4)])
        oa3, k3 = write_cm(w, "Three classes (vegetation + open land = pervious)", cm3, ["Water", "Pervious", "Built-up"])
    print(f"hold-out accuracy: 4-class OA {oa4:.3f} kappa {k4:.3f}; 3-class OA {oa3:.3f} kappa {k3:.3f}")
    return {"oa4": oa4, "kappa4": k4, "oa3": oa3, "kappa3": k3, "cm4": cm4.tolist(), "cm3": cm3.tolist(),
            "ua_built": cm3[2, 2] / cm3[2].sum(), "pa_built": cm3[2, 2] / cm3[:, 2].sum()}


# ------------------------------------------------------------------ main
def main():
    grid = U.Grid.of(C.RAW / "landsat" / str(YEARS[0]) / "red.tif")
    mask = U.read(C.PROC / "catchment_mask.tif")[0] == 1
    assert mask.shape == grid.shape, "Landsat and DEM grids must align"
    ref, block = reference(grid)

    sr21, v21 = load_epoch(2021)
    th, bacc, ncal = calibrate(indices(sr21), v21, mask, ref, block)

    raw, idx_stats = {}, {}
    for y in YEARS:
        sr, valid = load_epoch(y)
        ix = indices(sr)
        raw[y] = majority3(classify(ix, th, valid))
        truecolour(sr, grid, C.PROC / f"truecolour_{y}.tif")
        m = mask & valid
        idx_stats[y] = {k: round(float(np.nanmean(v[m])), 4) for k, v in ix.items()}
        idx_stats[y]["valid_pct"] = round(float(100 * m.sum() / mask.sum()), 2)
        print(y, idx_stats[y])

    final = {}
    for i, y in enumerate(YEARS):
        lc = raw[y].copy()
        persist = np.logical_and.reduce([(raw[t] == 3) | (raw[t] == 0) for t in YEARS[i:]])
        lc[(raw[y] == 3) & ~persist] = 4
        final[y] = lc
        U.write(C.PROC / f"landcover_{y}.tif", lc, grid, nodata=0)

    urb = np.zeros(grid.shape, np.uint16)
    for y in reversed(YEARS):
        urb[final[y] == 3] = y
    urb[~mask] = 0
    U.write(C.PROC / "urbanisation_epoch.tif", urb, grid, nodata=0)

    px_km2 = C.PIXEL ** 2 / 1e6
    with open(C.TABLES / "landcover_area_catchment.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["year", "scene", "valid_pct"] + [f"{NAMES[k]}_km2" for k in NAMES] + [f"{NAMES[k]}_pct" for k in NAMES])
        for y in YEARS:
            a = [(final[y][mask] == k).sum() * px_km2 for k in NAMES]
            tot = sum(a)
            w.writerow([y, C.EPOCHS[y], idx_stats[y]["valid_pct"]] + [round(v, 2) for v in a] + [round(100 * v / tot, 1) for v in a])

    y0, y1 = YEARS[0], YEARS[-1]
    with open(C.TABLES / f"transition_{y0}_{y1}_km2.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow([f"{y0} \\ {y1}"] + [NAMES[k] for k in NAMES])
        for a in NAMES:
            w.writerow([NAMES[a]] + [round(((final[y0] == a) & (final[y1] == b) & mask).sum() * px_km2, 2) for b in NAMES])

    lake_r = U.rasterize(C.GPKG, "lakes", grid, attr="lake_id")
    lakes = {p["lake_id"]: p for _, p in U.read_layer(C.GPKG, "lakes")}
    ha = C.PIXEL ** 2 / 1e4
    with open(C.TABLES / "lake_condition_by_epoch.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["lake_id", "name", "osm_area_ha", "year", "open_water_ha", "vegetated_ha",
                    "builtup_ha", "open_land_ha", "open_water_pct"])
        for lid, p in lakes.items():
            m = lake_r == lid
            tot = max(m.sum() * ha, 1e-9)
            for y in YEARS:
                lc = final[y][m]
                v = [(lc == k).sum() * ha for k in (1, 2, 3, 4)]
                w.writerow([lid, p["name"], p["area_ha"], y] + [round(x, 2) for x in v] + [round(100 * v[0] / tot, 1)])

    acc = validate(final[2021], mask, ref, block)
    summary = {"thresholds": th, "calibration_balanced_accuracy": round(bacc, 3), "calibration_points": ncal,
               "indices": idx_stats, "accuracy": acc}
    (C.TABLES / "landcover_summary.json").write_text(json.dumps(summary, indent=1, default=float))


if __name__ == "__main__":
    main()
