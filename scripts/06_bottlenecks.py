"""06 – Weighted-overlay ranking of potential corridor bottlenecks (RQ3, RQ4).

Each 100 m corridor segment receives six criteria, each scaled to 0–1:

  builtup_now       built-up share of the NGT buffer in 2026
  builtup_gain      increase in built-up share 2001 -> 2026 (negative clipped to 0)
  crossings         road / rail crossings (major roads and rail = 1, minor = 0.4; saturates at 2)
  flow_importance   log contributing area, min-max scaled (how much runoff must pass)
  drain_mismatch    distance from the terrain path to the nearest mapped open drain,
                    0 at <= 30 m, 1 at >= 200 m (natural path not visible as an open channel)
  building_overlap  OSM building footprint cover of the buffer, 1 at >= 40 %

score = sum(weight_i * criterion_i)  (weights in config.py, sum to 1)

Outputs: segment scores and priority classes, field-check sites (greedy selection
of the highest-scoring segments >= SITE_MIN_SPACING apart), a per-connection
table (which lake links look most narrowed / obstructed), and a sensitivity test
of the ranking under alternative weightings.
"""
import csv
import json
from collections import defaultdict

import numpy as np
from osgeo import ogr

import config as C
import gisutil as U

CRIT = list(C.WEIGHTS)


def criteria(p, amin, amax):
    minor = p["n_cross"] - p["n_major_cross"] - p["n_rail_cross"]
    cross = min(1.0, (p["n_major_cross"] + p["n_rail_cross"] + 0.4 * minor) / 2)
    la = np.log10(max(p["area_km2"], 1e-3))
    return {
        "builtup_now": float(p["built_2026"]),
        "builtup_gain": float(np.clip(p["built_gain"], 0, 1)),
        "crossings": float(cross),
        "flow_importance": float((la - amin) / (amax - amin)),
        "drain_mismatch": float(np.clip((p["drain_dist_m"] - 30) / 170, 0, 1)),
        "building_overlap": float(np.clip(p["bldg_frac"] / 0.4, 0, 1)),
    }


def score(cr, w):
    return sum(w[k] * cr[k] for k in w)


def rankdata(a):
    a = np.asarray(a)
    order = a.argsort()
    r = np.empty(len(a))
    r[order] = np.arange(len(a))
    # average ties
    vals, inv, cnt = np.unique(a, return_inverse=True, return_counts=True)
    sums = np.bincount(inv, r)
    return (sums / cnt)[inv]


def spearman(a, b):
    ra, rb = rankdata(a), rankdata(b)
    return float(np.corrcoef(ra, rb)[0, 1])


def pick_sites(segs, scores, n, spacing):
    order = np.argsort(-np.asarray(scores))
    chosen = []
    for i in order:
        x, y = segs[i]["mid"]
        if all(np.hypot(x - segs[j]["mid"][0], y - segs[j]["mid"][1]) >= spacing for j in chosen):
            chosen.append(int(i))
        if len(chosen) == n:
            break
    return chosen


def driver_text(cr, w):
    labels = {"builtup_now": "corridor buffer largely built-up",
              "builtup_gain": "recent conversion to built-up",
              "crossings": "road/rail crossing(s)",
              "flow_importance": "large upstream area",
              "drain_mismatch": "no open drain mapped on the terrain path",
              "building_overlap": "buildings inside the buffer"}
    contrib = sorted(((w[k] * cr[k], k) for k in w), reverse=True)
    return "; ".join(labels[k] for v, k in contrib[:3] if v > 0.02)


def check_text(p, cr, roads):
    acts = []
    if cr["crossings"] >= 0.5:
        acts.append("inspect culvert / bridge opening under " + (roads or "the crossing road"))
    if cr["drain_mismatch"] >= 0.6:
        acts.append("confirm whether an open or covered drain carries flow here")
    if cr["builtup_now"] >= 0.75 or cr["building_overlap"] >= 0.5:
        acts.append("check for structures within the NGT buffer")
    if not acts:
        acts.append("visual check of channel width and continuity")
    return "; ".join(acts)


def main():
    segs_raw = U.read_layer(C.GPKG, "segment_metrics")
    areas = [np.log10(max(p["area_km2"], 1e-3)) for _, p in segs_raw]
    amin, amax = min(areas), max(areas)
    segs = []
    for g, p in segs_raw:
        n = g.GetPointCount()
        segs.append({"g": g, "p": p, "cr": criteria(p, amin, amax), "mid": (g.GetX(n // 2), g.GetY(n // 2))})
    base = [score(s["cr"], C.WEIGHTS) for s in segs]
    q50, q75, q90 = np.percentile(base, [50, 75, 90])

    def pclass(v):
        return "Very high" if v >= q90 else "High" if v >= q75 else "Moderate" if v >= q50 else "Low"

    # crossing road names per segment
    cross_names = defaultdict(set)
    for _, p in U.read_layer(C.GPKG, "crossings"):
        if p["name"]:
            cross_names[p["seg_id"]].add(p["name"])
        elif p["type"] == "rail":
            cross_names[p["seg_id"]].add("railway line")
    corr = {p["corr_id"]: p for _, p in U.read_layer(C.GPKG, "corridors")}

    def conn_label(used_by):
        ids = [int(x) for x in str(used_by).split(",") if x]
        return " | ".join(f'{corr[i]["from_name"]} → {corr[i]["to_name"]}' for i in ids)

    feats = []
    for s, v in zip(segs, base):
        p, cr = s["p"], s["cr"]
        built_over = p["built_2026"] >= 0.75 and p["drain_dist_m"] >= 100
        kind = ("Potential break (built over, no open drain mapped)" if built_over else
                "Potential constriction (crossing in built-up reach)" if cr["crossings"] >= 0.5 and p["built_2026"] >= 0.5 else
                "Encroached buffer" if p["built_2026"] >= 0.5 else "Largely open")
        s["score"], s["class"], s["kind"] = v, pclass(v), kind
        rec = {"seg_id": p["seg_id"], "used_by": p["used_by"], "connection": conn_label(p["used_by"]),
               "score": round(v, 4), "priority": pclass(v), "conflict_type": kind}
        rec.update({f"c_{k}": round(cr[k], 3) for k in CRIT})
        rec.update({k: p[k] for k in ("strahler", "ngt_class", "buffer_m", "area_km2", "built_2001", "built_2026",
                                       "n_cross", "n_major_cross", "n_rail_cross", "bldg_frac", "drain_dist_m")})
        feats.append((s["g"], rec))
    U.write_layer(C.GPKG, "segment_scores", ogr.wkbLineString, feats)

    # ---------------- field-check sites
    chosen = pick_sites(segs, base, C.TOP_N_SITES, C.SITE_MIN_SPACING)
    site_feats, site_rows = [], []
    for rank, i in enumerate(chosen, 1):
        s = segs[i]
        p, cr = s["p"], s["cr"]
        x, y = s["mid"]
        lon, lat, _ = U.TO_WGS.TransformPoint(x, y)
        roads = ", ".join(sorted(cross_names.get(p["seg_id"], [])))
        rec = {"rank": rank, "seg_id": p["seg_id"], "score": round(s["score"], 3), "priority": s["class"],
               "conflict_type": s["kind"], "connection": conn_label(p["used_by"]),
               "lat": round(lat, 5), "lon": round(lon, 5), "upstream_km2": round(p["area_km2"], 2),
               "strahler": p["strahler"], "ngt_buffer_m": p["buffer_m"],
               "built_2001_pct": round(100 * p["built_2001"]), "built_2026_pct": round(100 * p["built_2026"]),
               "crossings": p["n_cross"], "crossing_roads": roads, "drain_dist_m": round(p["drain_dist_m"]),
               "bldg_cover_pct": round(100 * p["bldg_frac"]),
               "drivers": driver_text(cr, C.WEIGHTS), "field_check": check_text(p, cr, roads)}
        site_feats.append((U.point(x, y), rec))
        site_rows.append(rec)
    U.write_layer(C.GPKG, "field_check_sites", ogr.wkbPoint, site_feats)
    with open(C.TABLES / "field_check_sites.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(site_rows[0]))
        w.writeheader()
        w.writerows(site_rows)

    # ---------------- per-connection summary (RQ3)
    meta = json.loads((C.PROC / "corridor_segments.json").read_text())
    by_id = {s["p"]["seg_id"]: s for s in segs}
    conn_feats, conn_rows = [], []
    cgeom = {p["corr_id"]: g for g, p in U.read_layer(C.GPKG, "corridors")}
    for m in meta:
        ss = [by_id[i] for i in m["segments"] if i in by_id]
        if not ss:
            continue
        L = np.array([s["p"]["length_m"] for s in ss])
        wavg = lambda k: float(np.sum(L * np.array([s["p"][k] for s in ss])) / L.sum())
        sc = np.array([s["score"] for s in ss])
        c = corr[m["corr_id"]]
        o01, o26 = 1 - wavg("built_2001"), 1 - wavg("built_2026")
        rec = {"corr_id": m["corr_id"], "from_name": c["from_name"], "to_name": c["to_name"],
               "length_km": round(L.sum() / 1000, 2), "upstream_km2": c["end_area_km2"],
               "mean_score": round(float(np.sum(L * sc) / L.sum()), 3), "max_score": round(float(sc.max()), 3),
               "pct_high_or_very_high": round(100 * float(L[sc >= q75].sum() / L.sum()), 1),
               "built_2001_pct": round(100 * wavg("built_2001"), 1), "built_2026_pct": round(100 * wavg("built_2026"), 1),
               "open_2001_pct": round(100 * o01, 1), "open_2026_pct": round(100 * o26, 1),
               "narrowing_index": round((o01 - o26) / o01, 3) if o01 > 0 else 0.0,
               "crossings_per_km": round(sum(s["p"]["n_cross"] for s in ss) / (L.sum() / 1000), 2),
               "pct_no_open_drain": round(100 * float(L[np.array([s["p"]["drain_dist_m"] for s in ss]) >= 100].sum() / L.sum()), 1),
               "pct_potential_break": round(100 * float(L[np.array([s["kind"].startswith("Potential break") for s in ss])].sum() / L.sum()), 1)}
        conn_rows.append(rec)
    conn_rows.sort(key=lambda r: -r["mean_score"])
    for i, r in enumerate(conn_rows, 1):
        r["rank"] = i
        conn_feats.append((cgeom[r["corr_id"]], r))
    U.write_layer(C.GPKG, "connection_scores", ogr.wkbLineString, conn_feats)
    with open(C.TABLES / "connection_scores.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["rank"] + [k for k in conn_rows[0] if k != "rank"])
        w.writeheader()
        w.writerows(conn_rows)

    # ---------------- sensitivity of the ranking to the weights
    schemes = {"equal weights": {k: 1 / len(CRIT) for k in CRIT},
               "land-cover heavy": dict(builtup_now=.40, builtup_gain=.30, crossings=.10, flow_importance=.10, drain_mismatch=.05, building_overlap=.05),
               "infrastructure heavy": dict(builtup_now=.15, builtup_gain=.10, crossings=.35, flow_importance=.15, drain_mismatch=.10, building_overlap=.15)}
    for k in CRIT:
        w = {j: (C.WEIGHTS[j] if j != k else 0) for j in CRIT}
        t = sum(w.values())
        schemes[f"without {k}"] = {j: v / t for j, v in w.items()}
    base_sites = [segs[i]["mid"] for i in chosen]
    base_conn = {r["corr_id"]: r["mean_score"] for r in conn_rows}
    sens = []
    for name, w in schemes.items():
        sc = [score(s["cr"], w) for s in segs]
        alt = pick_sites(segs, sc, C.TOP_N_SITES, C.SITE_MIN_SPACING)
        alt_mid = [segs[i]["mid"] for i in alt]
        kept = sum(any(np.hypot(a[0] - b[0], a[1] - b[1]) < C.SITE_MIN_SPACING for b in alt_mid) for a in base_sites)
        sc_by = {s["p"]["seg_id"]: v for s, v in zip(segs, sc)}
        conn_alt = []
        for m in meta:
            ss = [by_id[i] for i in m["segments"] if i in by_id]
            if ss and m["corr_id"] in base_conn:
                L = np.array([s["p"]["length_m"] for s in ss])
                conn_alt.append((base_conn[m["corr_id"]], float(np.sum(L * np.array([sc_by[s["p"]["seg_id"]] for s in ss])) / L.sum())))
        sens.append({"scheme": name, "spearman_segments": round(spearman(base, sc), 3),
                     "spearman_connections": round(spearman([a for a, _ in conn_alt], [b for _, b in conn_alt]), 3),
                     "top_sites_retained": f"{kept}/{len(base_sites)}"})
    with open(C.TABLES / "weight_sensitivity.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(sens[0]))
        w.writeheader()
        w.writerows(sens)

    cls_len = defaultdict(float)
    kind_len = defaultdict(float)
    for s in segs:
        cls_len[s["class"]] += s["p"]["length_m"] / 1000
        kind_len[s["kind"]] += s["p"]["length_m"] / 1000
    summary = {"thresholds": {"p50": q50, "p75": q75, "p90": q90}, "length_km_by_priority": cls_len,
               "length_km_by_conflict_type": kind_len, "n_segments": len(segs)}
    (C.TABLES / "bottleneck_summary.json").write_text(json.dumps(summary, indent=1, default=float))
    print(json.dumps(summary, indent=1, default=float))
    for r in sens:
        print(r)


if __name__ == "__main__":
    main()
    U.finalize_gpkg()
