"""08 – Charts for the report (matplotlib, bundled with QGIS).

fig01 land-cover composition of the catchment per epoch
fig02 built-up share: whole catchment vs lake-to-lake corridor buffers
fig03 open-water share of the eight largest lakes, per epoch
fig04 lake-network schematic (which lake drains into which)
fig05 lake connections ranked by mean bottleneck score
fig06 what drives each field-check site (weighted criterion contributions)
fig07 sensitivity of the ranking to the weights
"""
import csv
import json
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

import config as C  # noqa: E402

T = C.TABLES
TEXT, TEXT2, GRID = "#191919", "#666666", "#e6e6e6"
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
LC = {"Water": "#2c7fb8", "Vegetation": "#3a8a3a", "Built-up": "#d7301f", "Open land": "#e9d8a6"}
plt.rcParams.update({
    "font.family": ["Helvetica", "DejaVu Sans"], "font.size": 9, "axes.edgecolor": "#bbbbbb", "axes.labelcolor": TEXT2,
    "xtick.color": TEXT2, "ytick.color": TEXT2, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "axes.axisbelow": True,
    "axes.titleweight": "bold", "axes.titlesize": 10.5, "axes.titlelocation": "left", "figure.dpi": 100,
})


def rows(name):
    return list(csv.DictReader(open(T / name)))


def save(fig, name):
    fig.savefig(C.FIGS / f"{name}.png", dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("figure", name)


def fig_landcover():
    r = rows("landcover_area_catchment.csv")
    years = [x["year"] for x in r]
    fig, ax = plt.subplots(figsize=(7.2, 3.3))
    left = np.zeros(len(r))
    for cls in ("Built-up", "Open land", "Vegetation", "Water"):
        v = np.array([float(x[f"{cls}_pct"]) for x in r])
        ax.barh(years, v, left=left, color=LC[cls], edgecolor="white", linewidth=1.5, height=0.62, label=cls)
        for i, (l, w) in enumerate(zip(left, v)):
            if w >= 6:
                ax.text(l + w / 2, i, f"{w:.0f}%", ha="center", va="center", fontsize=8,
                        color="white" if cls in ("Built-up", "Vegetation") else TEXT)
        left += v
    ax.set_xlim(0, 100)
    ax.invert_yaxis()
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("share of the 260 km² catchment (%)")
    ax.set_title("Land cover of the Varthur catchment, 2001–2026")
    ax.legend(ncol=4, frameon=False, loc="lower left", bbox_to_anchor=(0, -0.38), fontsize=8)
    save(fig, "fig01_landcover_composition")


def fig_builtup_trend():
    a = rows("landcover_area_catchment.csv")
    b = rows("landcover_corridor_buffer.csv")
    yrs = [int(x["year"]) for x in a]
    s1 = [float(x["Built-up_pct"]) for x in a]
    s2 = [float(x["builtup_pct"]) for x in b]
    fig, ax = plt.subplots(figsize=(6.4, 3.4))
    for s, c, lab in ((s1, SERIES[0], "Whole catchment"), (s2, SERIES[1], "Lake-to-lake corridor buffers")):
        ax.plot(yrs, s, color=c, lw=2, marker="o", ms=5.5, mec="white", mew=1.2, label=lab)
        up = 7 if c == SERIES[1] else -7
        ax.annotate(f"{s[-1]:.0f}%", (yrs[-1], s[-1]), xytext=(8, up), textcoords="offset points",
                    va="center", fontsize=8, color=TEXT)
        ax.annotate(f"{s[0]:.0f}%", (yrs[0], s[0]), xytext=(-9, 0), textcoords="offset points",
                    va="center", ha="right", fontsize=8, color=TEXT)
    ax.set_xticks(yrs)
    ax.set_ylim(0, 70)
    ax.set_xlim(1999, 2027)
    ax.set_ylabel("built-up share (%)")
    ax.set_title("Corridor buffers urbanised faster than the catchment as a whole")
    ax.legend(frameon=False, loc="upper left", fontsize=8)
    save(fig, "fig02_builtup_trend")


def fig_lakes():
    r = rows("lake_condition_by_epoch.csv")
    by = defaultdict(list)
    area = {}
    for x in r:
        by[x["name"]].append((int(x["year"]), float(x["open_water_pct"]), float(x["vegetated_ha"]) / float(x["osm_area_ha"]) * 100))
        area[x["name"]] = float(x["osm_area_ha"])
    top = sorted(area, key=lambda k: -area[k])[:8]
    fig, axs = plt.subplots(2, 4, figsize=(9, 4.2), sharex=True, sharey=True)
    for ax, name in zip(axs.ravel(), top):
        d = sorted(by[name])
        y = [p[0] for p in d]
        ax.bar(y, [p[1] for p in d], width=3.2, color=SERIES[0], label="open water")
        ax.set_title(f"{name.replace(' Lake', '')} ({area[name]:.0f} ha)", fontsize=8.5)
        ax.set_ylim(0, 100)
        ax.set_xticks([2001, 2011, 2016, 2021, 2026], ["01", "11", "16", "21", "26"])
        ax.grid(axis="x", visible=False)
    fig.supylabel("open water detected (% of lake polygon)", fontsize=8.5, color=TEXT2)
    fig.suptitle("Open-water share of the eight largest lakes (dry season)", x=0.01, ha="left",
                 fontweight="bold", fontsize=10.5)
    fig.tight_layout()
    save(fig, "fig03_lake_open_water")


def fig_network():
    """Tree of lakes draining to Varthur: x = number of lakes to the outlet."""
    r = rows("lake_network.csv")
    nodes = {int(x["lake_id"]): x for x in r}
    children = defaultdict(list)
    for i, x in nodes.items():
        t = int(x["drains_to_id"])
        if t:
            children[t].append(i)
    root = [i for i, x in nodes.items() if int(x["drains_to_id"]) == 0 and children.get(i)][0]
    pos, leaf = {}, [0]

    def place(n, depth):
        kids = sorted(children.get(n, []), key=lambda k: -float(nodes[k]["outlet_area_km2"] or 0))
        if not kids:
            pos[n] = (depth, leaf[0])
            leaf[0] += 1
        else:
            ys = [place(k, depth + 1)[1] for k in kids]
            pos[n] = (depth, float(np.mean(ys)))
        return pos[n]
    place(root, 0)
    fig, ax = plt.subplots(figsize=(10, 12))
    for n, (x, y) in pos.items():
        t = int(nodes[n]["drains_to_id"])
        if t in pos:
            x2, y2 = pos[t]
            ax.annotate("", xy=(-x2, y2), xytext=(-x, y),
                        arrowprops=dict(arrowstyle="-|>", color="#8aa9c9", lw=1.1, shrinkA=6, shrinkB=6,
                                        connectionstyle="angle,angleA=0,angleB=90,rad=4"))
    for n, (x, y) in pos.items():
        a = float(nodes[n]["area_ha"])
        ax.scatter(-x, y, s=12 + a * 1.4, color="#74b9e8", edgecolor="#08519c", lw=0.8, zorder=3)
        ax.text(-x, y + 0.28, nodes[n]["name"].replace(" Lake", ""), ha="center", va="bottom", fontsize=6.8, color=TEXT,
                bbox=dict(boxstyle="square,pad=0.05", fc="white", ec="none", alpha=0.85))
    ax.set_axis_off()
    ax.set_title("Terrain-derived lake network of the Varthur catchment (circle size proportional to lake area)\n"
                 "each arrow = one lake-to-lake corridor; columns = number of lakes between a lake and Varthur",
                 fontsize=9.5)
    save(fig, "fig04_lake_network_schematic")


def fig_connections():
    r = rows("connection_scores.csv")[:15][::-1]
    fig, ax = plt.subplots(figsize=(7.2, 5))
    lab = [f'{x["from_name"].replace(" Lake", "")} → {x["to_name"].replace(" Lake", "")}' for x in r]
    v = [float(x["mean_score"]) for x in r]
    ax.barh(lab, v, color=SERIES[1], height=0.62)
    for i, x in enumerate(r):
        ax.text(float(x["mean_score"]) + 0.005, i, f'built {float(x["built_2001_pct"]):.0f}% → {float(x["built_2026_pct"]):.0f}%',
                va="center", fontsize=7.2, color=TEXT2)
    ax.set_xlim(0, 0.85)
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", labelsize=7.8)
    ax.set_xlabel("length-weighted mean bottleneck score (0–1)")
    ax.set_title("Lake connections with the greatest apparent obstruction (top 15 of 52)")
    save(fig, "fig05_connection_ranking")


def fig_drivers():
    r = rows("field_check_sites.csv")
    seg = {x["seg_id"]: x for x in rows("segment_metrics.csv")}
    import sqlite3
    con = sqlite3.connect(str(C.GPKG))
    crit = list(C.WEIGHTS)
    q = con.execute(f"select seg_id, {', '.join('c_' + k for k in crit)} from segment_scores").fetchall()
    cr = {str(row[0]): row[1:] for row in q}
    names = {"builtup_now": "Built-up 2026", "builtup_gain": "Built-up gain", "crossings": "Road/rail crossings",
             "flow_importance": "Flow importance", "drain_mismatch": "No mapped drain", "building_overlap": "Building overlap"}
    fig, ax = plt.subplots(figsize=(7.4, 4.8))
    labels = [f'#{x["rank"]}  {x["connection"].split(" | ")[0].replace(" Lake", "")}' for x in r][::-1]
    left = np.zeros(len(r))
    for j, k in enumerate(crit):
        v = np.array([C.WEIGHTS[k] * cr[x["seg_id"]][j] for x in r][::-1])
        ax.barh(labels, v, left=left, color=SERIES[j], edgecolor="white", linewidth=1.2, height=0.65, label=names[k])
        left += v
    ax.set_xlim(0, 1)
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", labelsize=7.6)
    ax.set_xlabel("weighted contribution to bottleneck score")
    ax.set_title("What makes each field-check site a priority")
    ax.legend(ncol=3, frameon=False, fontsize=7.6, loc="lower left", bbox_to_anchor=(0, -0.27))
    save(fig, "fig06_site_drivers")


def fig_sensitivity():
    r = rows("weight_sensitivity.csv")[::-1]
    fig, ax = plt.subplots(figsize=(6.8, 3.6))
    y = np.arange(len(r))
    ax.barh(y - 0.17, [float(x["spearman_segments"]) for x in r], height=0.32, color=SERIES[0], label="segment scores")
    ax.barh(y + 0.17, [float(x["spearman_connections"]) for x in r], height=0.32, color=SERIES[2], label="connection ranking")
    for i, x in enumerate(r):
        ax.text(1.005, i, f'top sites kept {x["top_sites_retained"]}', va="center", fontsize=7.2, color=TEXT2)
    ax.set_yticks(y, [x["scheme"] for x in r], fontsize=7.8)
    ax.set_xlim(0.8, 1.13)
    ax.set_xticks([0.8, 0.85, 0.9, 0.95, 1.0])
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("Spearman rank correlation with the base weighting")
    ax.set_title("Ranking is robust to the choice of weights")
    ax.legend(frameon=False, fontsize=7.6, loc="lower left", bbox_to_anchor=(0, -0.32), ncol=2)
    save(fig, "fig07_weight_sensitivity")


if __name__ == "__main__":
    fig_landcover()
    fig_builtup_trend()
    fig_lakes()
    fig_network()
    fig_connections()
    fig_drivers()
    fig_sensitivity()
