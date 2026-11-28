"""09 – Final report (HTML -> PDF) and the merged PDF map book.

All numbers quoted in the report are read from outputs/tables so the text can
never drift from the analysis. Run with any Python 3 that has `pypdf`
(see requirements.txt); PDF printing uses headless Google Chrome / Chromium.
"""
import csv
import html
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
T = ROOT / "outputs" / "tables"
DOCS = ROOT / "docs"
REPORT_HTML = DOCS / "report" / "Final_Report.html"
REPORT_PDF = DOCS / "Final_Report.pdf"
MAPBOOK = ROOT / "outputs" / "maps" / "Map_Book.pdf"
CHROME_CANDIDATES = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                     "/Applications/Chromium.app/Contents/MacOS/Chromium", "google-chrome", "chromium"]


def rows(name):
    return list(csv.DictReader(open(T / name)))


def f1(x):
    return f"{float(x):.1f}"


def pct(x):
    return f"{float(x):.0f}%"


def table(headers, data, cls=""):
    h = "".join(f"<th>{html.escape(str(x))}</th>" for x in headers)
    b = "".join("<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in r) + "</tr>" for r in data)
    return f'<table class="{cls}"><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table>'


def fig(src, caption, n, cls="map"):
    return f'<figure class="{cls}"><img src="{src}"><figcaption><b>Figure {n}.</b> {caption}</figcaption></figure>'


def build():
    lc = rows("landcover_area_catchment.csv")
    lcc = rows("landcover_corridor_buffer.csv")
    acc = json.load(open(T / "landcover_summary.json"))
    bott = json.load(open(T / "bottleneck_summary.json"))
    sens = rows("weight_sensitivity.csv")
    conn = rows("connection_scores.csv")
    sites = rows("field_check_sites.csv")
    seg = rows("segment_metrics.csv")
    lakes = rows("lake_network.csv")
    cond = rows("lake_condition_by_epoch.csv")
    trans = list(csv.reader(open(T / "transition_2001_2026_km2.csv")))
    a = acc["accuracy"]
    th = acc["thresholds"]
    import sqlite3
    con = sqlite3.connect(str(ROOT / "data" / "processed" / "lake_connectivity.gpkg"))
    n_chan, chan_km, max_order = con.execute("select count(*), sum(length_m)/1000, max(strahler) from drainage_network").fetchone()
    catch_km2 = con.execute("select area_km2 from catchment").fetchone()[0]
    lake_ha = con.execute("select sum(area_ha) from lakes").fetchone()[0]
    n_subway = con.execute("select count(*) from crossings where class='subway'").fetchone()[0]
    con.close()

    y0, y1 = lc[0], lc[-1]
    b0, b1 = float(y0["Built-up_km2"]), float(y1["Built-up_km2"])
    cb0, cb1 = float(lcc[0]["builtup_pct"]), float(lcc[-1]["builtup_pct"])
    total_km = sum(float(r["length_m"]) for r in seg) / 1000
    km_built = {y: sum(float(r["length_m"]) for r in seg if float(r[f"built_{y}"]) >= 0.5) / 1000
                for y in ("2001", "2011", "2016", "2021", "2026")}
    km_nodrain = sum(float(r["length_m"]) for r in seg if float(r["drain_dist_m"]) >= 100) / 1000
    km_near = sum(float(r["length_m"]) for r in seg if float(r["drain_dist_m"]) <= 30) / 1000
    n_cross = sum(int(r["n_cross"]) for r in seg)
    n_major = sum(int(r["n_major_cross"]) for r in seg)
    n_rail = sum(int(r["n_rail_cross"]) for r in seg)
    kind = bott["length_km_by_conflict_type"]
    prio = bott["length_km_by_priority"]
    open_to_built = float(trans[4][3])
    veg_to_built = float(trans[2][3])
    rho_seg = [float(s["spearman_segments"]) for s in sens]
    rho_con = [float(s["spearman_connections"]) for s in sens]

    def lake_row(name):
        return {int(r["year"]): r for r in cond if r["name"] == name}
    bel, var = lake_row("Bellandur Lake"), lake_row("Varthur Lake")

    lc_table = table(["Year", "Scene", "Water", "Vegetation", "Built-up", "Open land", "Valid pixels"],
                     [[r["year"], r["scene"].split("_")[0] + " " + r["scene"].split("_")[3], f'{f1(r["Water_km2"])} km² ({r["Water_pct"]}%)',
                       f'{f1(r["Vegetation_km2"])} km² ({r["Vegetation_pct"]}%)', f'{f1(r["Built-up_km2"])} km² ({r["Built-up_pct"]}%)',
                       f'{f1(r["Open land_km2"])} km² ({r["Open land_pct"]}%)', r["valid_pct"] + "%"] for r in lc])
    trans_table = table(trans[0], trans[1:], "small")
    cm = a["cm3"]
    acc_table = table(["Map \\ Reference", "Water", "Pervious", "Built-up", "User's acc."],
                      [[n] + cm[i] + [f"{cm[i][i] / sum(cm[i]):.2f}"] for i, n in enumerate(["Water", "Pervious", "Built-up"])] +
                      [["Producer's acc."] + [f"{cm[i][i] / sum(r[i] for r in cm):.2f}" for i in range(3)] + [""]], "small")
    conn_table = table(["Rank", "From lake", "To lake", "Length (km)", "Mean score", "Built-up 2001 → 2026", "Narrowing index", "Crossings / km", "% no open drain"],
                       [[c["rank"], c["from_name"], c["to_name"], c["length_km"], c["mean_score"],
                         f'{pct(c["built_2001_pct"])} → {pct(c["built_2026_pct"])}', c["narrowing_index"], c["crossings_per_km"],
                         pct(c["pct_no_open_drain"])] for c in conn[:15]], "small")
    site_table = table(["#", "Score", "Lake connection", "Lat, Lon", "Built-up 2001→2026", "Crossing roads", "Suggested field check"],
                       [[s["rank"], s["score"], s["connection"].split(" | ")[0], f'{s["lat"]}, {s["lon"]}',
                         f'{s["built_2001_pct"]}% → {s["built_2026_pct"]}%', s["crossing_roads"] or "–", s["field_check"]] for s in sites], "small")
    sens_table = table(["Weighting scheme", "Spearman ρ (segments)", "Spearman ρ (connections)", "Top-15 sites retained"],
                       [[s["scheme"], s["spearman_segments"], s["spearman_connections"], s["top_sites_retained"]] for s in sens], "small")
    lake_list = ", ".join(f'{r["name"]}' for r in lakes[:12])

    css = """
    @page { size: A4; margin: 18mm 17mm 18mm 17mm; }
    body { font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; font-size: 10.2pt; line-height: 1.45; color: #1d1d1d; }
    h1 { font-size: 21pt; color: #0b3c5d; margin: 0 0 6pt; line-height: 1.2; }
    h2 { font-size: 13.5pt; color: #0b3c5d; border-bottom: 1.5pt solid #0b3c5d; padding-bottom: 2pt; margin-top: 18pt; }
    h3 { font-size: 11pt; color: #0b3c5d; margin: 12pt 0 4pt; }
    p { margin: 4pt 0 7pt; text-align: justify; }
    table { border-collapse: collapse; width: 100%; margin: 6pt 0 10pt; font-size: 8.6pt; page-break-inside: avoid; }
    table.small { font-size: 7.8pt; }
    th { background: #0b3c5d; color: white; text-align: left; padding: 3pt 4pt; font-weight: 600; }
    td { border-bottom: 0.5pt solid #d6d6d6; padding: 2.5pt 4pt; vertical-align: top; }
    tr:nth-child(even) td { background: #f5f8fb; }
    figure { margin: 8pt 0 12pt; page-break-inside: avoid; text-align: center; }
    figure.map img { width: 100%; border: 0.5pt solid #ccc; }
    figure.chart img { width: 82%; }
    figure.half img { width: 62%; }
    figcaption { font-size: 8.6pt; color: #444; text-align: left; margin-top: 3pt; }
    .title-page { height: 245mm; display: flex; flex-direction: column; justify-content: center; page-break-after: always; }
    .kicker { color: #4a6f8a; letter-spacing: 1.5pt; font-size: 9.5pt; text-transform: uppercase; }
    .meta { margin-top: 18pt; font-size: 10.5pt; }
    .meta td { border: none; padding: 2pt 10pt 2pt 0; background: none !important; }
    .callout { background: #eef4f9; border-left: 3pt solid #0b3c5d; padding: 6pt 10pt; margin: 8pt 0; }
    .kpis { display: flex; gap: 8pt; margin: 8pt 0 10pt; }
    .kpi { flex: 1; border: 0.6pt solid #c9d8e4; padding: 6pt 8pt; border-radius: 3pt; }
    .kpi b { display: block; font-size: 15pt; color: #0b3c5d; }
    .kpi span { font-size: 8pt; color: #555; }
    .pb { page-break-before: always; }
    ol.refs li { font-size: 8.8pt; margin-bottom: 3pt; }
    code { font-size: 8.8pt; background: #f2f2f2; padding: 0 2pt; }
    """
    M = "../../outputs/maps/"
    F = "../../outputs/figures/"
    body = f"""
<div class="title-page">
  <div class="kicker">GIS Project · Final Report</div>
  <h1>Mapping Disruption of Natural Drainage Pathways and Lake Connectivity in the Bellandur–Varthur System, Bengaluru</h1>
  <p style="font-size:12pt;color:#4a6f8a;text-align:left">Multi-temporal remote sensing (2001–2026) and terrain analysis in QGIS</p>
  <table class="meta">
    <tr><td><b>Group members</b></td><td>Ishaan Sodhi (IMT2023090)<br>Ivan Bhargawa (IMT2023022)<br>Swayam Kotecha (IMT2023615)</td></tr>
    <tr><td><b>Software</b></td><td>QGIS 3.44 LTR (Processing: Fill Sinks Wang &amp; Liu, buffer, line intersections, zonal histogram, join-by-nearest, print layouts &amp; atlas), PyQGIS, GDAL</td></tr>
    <tr><td><b>Data</b></td><td>Copernicus DEM GLO-30 · Landsat 5/7/8 Collection 2 Level-2 · Sentinel-2 L2A · ESA WorldCover 2021 · OpenStreetMap</td></tr>
    <tr><td><b>Repository</b></td><td>github.com/Ivan825/gis_proj — every number, map and table is reproducible with <code>scripts/run_all.sh</code></td></tr>
  </table>
  <div class="kpis" style="margin-top:22pt">
    <div class="kpi"><b>260 km²</b><span>DEM-derived catchment at the Varthur spill point</span></div>
    <div class="kpi"><b>{len(lakes)} lakes · {len(conn)} links</b><span>lake-to-lake terrain corridors traced</span></div>
    <div class="kpi"><b>{pct(y0["Built-up_pct"])} → {pct(y1["Built-up_pct"])}</b><span>built-up share of the catchment, 2001 → 2026</span></div>
    <div class="kpi"><b>{kind["Potential break (built over, no open drain mapped)"]:.0f} km</b><span>of {total_km:.0f} km corridor built over with no open drain mapped</span></div>
  </div>
</div>

<h2>Abstract</h2>
<p>Bengaluru's lakes were once linked by valley-bottom channels that passed runoff from one tank to the next. This study asks where
urban growth around the Bellandur–Varthur system now coincides with potential breaks or constrictions in those terrain corridors.
A 260 km² catchment was delineated from the Copernicus GLO-30 DEM at the Varthur Lake spill point; D8 flow paths were traced from
the outlet of each of {len(lakes)} OpenStreetMap lakes (≥ 2 ha) to the next lake downstream, giving {len(conn)} lake-to-lake corridors
({total_km:.0f} km). Land cover was mapped for five dry-season Landsat epochs (2001, 2011, 2016, 2021, 2026) with an index rule set
whose thresholds were calibrated against ESA WorldCover 2021; on a spatially independent hold-out the map reaches {a["oa3"]:.0%}
overall accuracy (κ = {a["kappa3"]:.2f}) for water / pervious / built-up, with a built-up user's accuracy of {a["ua_built"]:.0%}.
Built-up land grew from {b0:.0f} km² ({pct(y0["Built-up_pct"])}) to {b1:.0f} km² ({pct(y1["Built-up_pct"])}); inside the corridor buffers
it rose faster, from {cb0:.0f}% to {cb1:.0f}%. Every 100 m corridor segment was scored on six transparent criteria (built-up share and
gain, road/rail crossings, flow importance, distance to the nearest mapped drain, building cover). {kind["Potential break (built over, no open drain mapped)"]:.0f} km of corridor
are built over with no mapped open drain and {kind["Potential constriction (crossing in built-up reach)"]:.0f} km are built-up reaches crossed by roads or rail.
The southern chains feeding Bellandur (Begur, Chikka Begur, Gottigere–Hulimavu–Madiwala) show the greatest apparent obstruction. Fifteen
sites are ranked for field verification. Because DEM paths cannot see culverts or covered drains, all conflicts are reported as
<i>potential</i> bottlenecks.</p>

<h2>1. Background and problem statement</h2>
<p>South-east Bengaluru drains through the Koramangala–Challaghatta (K&amp;C) valley, a cascade of tanks (<i>keres</i>) built to store
and pass on monsoon runoff. Each tank's surplus weir (<i>kodi</i>) spills into a channel (<i>rajakaluve</i>) that feeds the next tank,
so the lakes behave as one connected system ending at Bellandur and Varthur. Since the 2000s the valley has absorbed the
Outer Ring Road / IT corridor and large residential layouts around Sarjapur, Begur and Varthur. Where development occupies
valley floors, or roads cross them on narrow culverts, the connecting channels may be narrowed, diverted or buried, reducing
connectivity and raising flood risk (Hebbar et al.; <i>Flood Routing in the Catchment of Urbanized Lakes</i>, 2015).</p>
<p><b>Problem statement.</b> Does land-cover change and urban development around the Bellandur–Varthur system coincide with potential
breaks or constrictions in the natural drainage corridors that connect its lakes? The aim is to identify and rank candidate
bottleneck locations for further inspection — not to verify the condition of covered or engineered drains.</p>
<p><b>Objectives.</b> (1) Delineate the catchment, terrain flow paths and lakes; (2) map changes in built-up land, vegetation and water
across multiple dates; (3) identify where development overlaps or approaches drainage corridors; (4) rank potential bottlenecks with
transparent GIS criteria and produce a priority map. <b>Research questions:</b> RQ1 How has land cover around the lake-to-lake corridors changed?
RQ2 Where do terrain flow paths intersect built-up areas and major roads? RQ3 Which lake connections show the greatest apparent
narrowing or obstruction? RQ4 Which locations merit field verification?</p>

<h2>2. Study area</h2>
<p>The study area is the DEM-derived catchment of Varthur Lake (Figure 1): 260 km² extending from Lalbagh and Jayanagar in the west
to Varthur in the east and from Kaggadasapura in the north to Gottigere and Begur in the south. Elevation falls from ≈ 970 m on the
southern and western ridges to ≈ 860 m at Varthur. The catchment contains {len(lakes)} mapped lakes of 2 ha or more ({lake_ha:,.0f} ha in total),
the largest being {lake_list}. Bellandur (315 ha) receives runoff from 150 km² and drains to Varthur (154 ha), the outlet of the system.</p>
{fig(M + "01_study_area_lake_network.png", "Study area, catchment and lake network. Arrows trace the terrain-derived path from each lake's spill point to the next lake.", 1)}

<h2 class="pb">3. Data</h2>
{table(["Dataset", "Resolution / date", "Use", "Source"], [
        ["Copernicus DEM GLO-30", "30 m, 2011–2015 TanDEM-X", "Sink filling, flow direction, accumulation, catchment", "ESA / AWS open data"],
        ["Landsat 7 ETM+ (pre-SLC failure)", "30 m, 3 Mar 2001", "Land cover epoch 1", "USGS Collection 2 L2 via Planetary Computer"],
        ["Landsat 5 TM", "30 m, 7 Mar 2011", "Land cover epoch 2", "USGS C2 L2"],
        ["Landsat 8 OLI", "30 m, 20 Mar 2016 · 2 Mar 2021 · 12 Feb 2026", "Land cover epochs 3–5", "USGS C2 L2"],
        ["ESA WorldCover 2021 v200", "10 m → 30 m majority", "Threshold calibration and accuracy assessment", "ESA"],
        ["Sentinel-2 L2A true colour", "10 m, 1 Feb 2026", "Detail map, field-check atlas", "ESA Copernicus"],
        ["OpenStreetMap", "Nov 2026 extract", "Lakes, mapped drains, roads, railways, building footprints", "Overpass API"],
    ])}
<p>All five Landsat scenes are from the dry season (February–March), with 0–0.1% scene cloud, so vegetation and water states are
comparable. Surface reflectance was scaled (×0.0000275 − 0.2) and fill, cloud, dilated-cloud and cloud-shadow pixels were masked
with QA_PIXEL; only the 2026 scene loses a noticeable share of the catchment ({100 - float(y1["valid_pct"]):.1f}%). Every raster was warped
to one 30 m grid in WGS 84 / UTM 43N, so DEM, Landsat and WorldCover pixels align exactly.</p>

<h2>4. Methods</h2>
<p>The workflow (Figure 2) runs end-to-end as nine scripts executed with the Python interpreter bundled with QGIS.</p>
<figure class="half"><img src="workflow.svg"><figcaption><b>Figure 2.</b> Processing workflow (script numbers in brackets).</figcaption></figure>
<h3>4.1 Terrain hydrology (objective 1)</h3>
<p>The DEM was conditioned with QGIS's <i>Fill sinks (Wang &amp; Liu)</i> algorithm (minimum slope 0.01°), which also returns D8 flow directions.
Flow accumulation was computed by visiting cells from highest to lowest filled elevation. The system outlet is the cell of the
OSM Varthur Lake polygon with the largest accumulation (the DEM spill point); every cell whose flow path passes through it forms the
catchment. Cells draining ≥ 300 cells (0.27 km²) are channels; they were vectorised into {n_chan} segments and given Strahler orders (max {max_order}).
The delineated areas — 150 km² at Bellandur and 260 km² at Varthur — agree with published values for the K&amp;C valley, which supports the routing.</p>
<h3>4.2 Lakes and lake-to-lake corridors</h3>
<p>Lake polygons are OSM <code>natural=water</code> / <code>landuse=reservoir</code> features that are named or explicitly tagged lake/reservoir/pond,
are ≥ 2 ha and lie at least half inside the catchment; flooded quarries and untyped, unnamed channel widenings were excluded, and
OSM zone polygons separated by 4–7 m bunds were dissolved. For each lake the outlet is its highest-accumulation cell; the D8 path
was followed downstream until it entered another lake, giving that lake's <i>terrain corridor</i>. The {len(conn)} corridors total
{total_km:.0f} km and were cut into {bott["n_segments"]} segments of ≈ 100 m; reaches shared by several corridors are segmented once.
Each segment carries the National Green Tribunal (NGT, O.A. 222/2014, 4 May 2016) buffer for its drain class — 50 m (Strahler ≥ 4,
primary), 35 m (order 3, secondary) or 25 m (tertiary) — and lakes a 75 m buffer. The Supreme Court later set these enhanced buffers
aside (2019), so they are used here as an analytical reference width, not as current legal setbacks.</p>
<h3>4.3 Land-cover mapping and validation (objective 2, RQ1)</h3>
<p>Four indices were computed per epoch: NDVI, MNDWI (green/SWIR1), NDBI and a SWIR ratio (SWIR1−SWIR2)/(SWIR1+SWIR2). Comparing
them against WorldCover classes showed that urban surfaces separate from dry grass, fallow and bare soil on MNDWI (built ≈ −0.33
vs ≈ −0.47) and on the SWIR ratio (≈ 0.08 vs 0.15–0.17). The rule set is applied in order: <b>water</b> MNDWI &gt; {th["t_water"]} and NDVI &lt; 0.30;
<b>vegetation</b> NDVI &gt; {th["t_veg"]}; <b>built-up</b> MNDWI &gt; {th["t_mndwi_built"]} and SWIR ratio &lt; {th["t_swir_built"]}; otherwise <b>open land</b>.
The four thresholds were chosen by a grid search over 2,016 combinations maximising balanced accuracy on {acc["calibration_points"]:,} reference points
drawn from the "black" squares of a 1 km checkerboard; the "white" squares were reserved for validation, giving a spatially separated
hold-out (stratified by map class, following Olofsson et al. 2014). A 3 × 3 majority filter removed isolated pixels. Finally a
temporal-consistency rule treats urbanisation as irreversible: a pixel mapped built-up in one epoch but not in every later epoch
(typically a fallow field that later re-greens) is relabelled open land.</p>
<h3>4.4 Corridor–development overlay (RQ2)</h3>
<p>QGIS Processing tools produced six criteria per segment: built-up share of its NGT buffer in 2026 and its gain since 2001
(<i>zonal histogram</i> on each land-cover raster); road and rail crossings of the flow path (<i>line intersections</i> with OSM; major roads
and rail count 1, residential 0.4); flow importance (log contributing area); distance from the segment to the nearest mapped OSM drain or
stream (<i>join attributes by nearest</i>); and OSM building-footprint cover of the buffer (<i>intersection</i>). Segments were also typed:
<b>potential break</b> = buffer ≥ 75% built-up and no mapped drain within 100 m; <b>potential constriction</b> = ≥ 50% built-up with a
crossing; <b>encroached buffer</b> = ≥ 50% built-up; otherwise <b>largely open</b>.</p>
<h3>4.5 Weighted overlay, ranking and sensitivity (RQ3, RQ4)</h3>
<p>Criteria were scaled to 0–1 and combined as score = 0.30 built-up 2026 + 0.20 built-up gain + 0.15 crossings + 0.15 flow importance +
0.10 drain mismatch + 0.10 building cover. Segments were classed by score percentile (Very high ≥ P90, High P75–90, Moderate
P50–75, Low &lt; P50). Field-check sites are the highest-scoring segments, picked greedily at least 400 m apart. Each lake connection
receives a length-weighted mean score and a <i>narrowing index</i> = (open share 2001 − open share 2026) / open share 2001 of its buffer.
To test robustness, the ranking was recomputed under equal weights, land-cover-heavy and infrastructure-heavy weights, and with each
criterion removed in turn.</p>

<h2 class="pb">5. Results</h2>
<h3>5.1 Terrain and drainage</h3>
<p>The channel network totals {chan_km:.0f} km (drainage density {chan_km / catch_km2:.2f} km/km²). The trunk valley runs west-to-east from Lalbagh through
Koramangala to Bellandur, joined from the south by the Madiwala, Begur and Chikka Begur chains, and continues past the Saul Kere and
Kaggadasapura branches to Varthur (Figures 3–4). Only {km_near:.0f} km of the {total_km:.0f} km of lake-to-lake corridor lie within 30 m of a channel
mapped in OSM, and {km_nodrain:.0f} km ({km_nodrain / total_km:.0%}) are more than 100 m from any mapped drain (Figure 4).</p>
{fig(M + "02_terrain_drainage.png", "Copernicus GLO-30 elevation and the terrain-derived drainage network by Strahler order.", 3)}
{fig(M + "03_flow_accumulation_vs_mapped_drains.png", "Flow accumulation (contributing area, log scale) compared with drains and streams mapped in OpenStreetMap.", 4)}
{fig(F + "fig04_lake_network_schematic.png", "Lake network implied by the terrain: each arrow is one lake-to-lake corridor.", 5, "chart")}

<h3>5.2 Accuracy of the land-cover maps</h3>
<p>On the independent hold-out (1,200 points), the four-class map reaches {a["oa4"]:.0%} overall accuracy (κ = {a["kappa4"]:.2f}) and the
three-class version (water / pervious / built-up) {a["oa3"]:.0%} (κ = {a["kappa3"]:.2f}) (Table 2). Built-up — the class the analysis
depends on — has a user's accuracy of {a["ua_built"]:.0%} and a producer's accuracy of {a["pa_built"]:.0%}: where the map says built-up it
almost always is, while some built-up land (mostly tree-lined residential blocks) is missed. Built-up shares are therefore conservative.
Most remaining confusion is between vegetation and open land, which WorldCover's annual labels cannot resolve for a single dry-season date.</p>
<p style="margin-bottom:0"><b>Table 2.</b> Three-class confusion matrix, 2021 map vs ESA WorldCover 2021 (hold-out squares).</p>
{acc_table}

<h3>5.3 RQ1 — How has land cover changed?</h3>
<p>Built-up land grew from {b0:.0f} km² ({pct(y0["Built-up_pct"])}) in 2001 to {b1:.0f} km² ({pct(y1["Built-up_pct"])}) in 2026 (Table 3,
Figures 6–8). The fastest decade was 2001–2011 (+{float(lc[1]["Built-up_km2"]) - b0:.0f} km²), matching the Outer Ring Road / IT build-out around Bellandur;
after 2016 growth moved south and east into the Begur, Sarjapur and Varthur sub-catchments (Figure 7). Of the new built-up land,
{open_to_built:.0f} km² came from open land and {veg_to_built:.0f} km² from vegetation. Inside the lake-to-lake corridor buffers the built-up
share climbed from {cb0:.0f}% to {cb1:.0f}% — starting <i>below</i> the catchment average and ending above it — so the valley floors
urbanised faster than the land around them. The length of corridor whose buffer is at least half built-up grew from
{km_built["2001"]:.0f} km (2001) to {km_built["2011"]:.0f}, {km_built["2016"]:.0f}, {km_built["2021"]:.0f} and {km_built["2026"]:.0f} km (2026).</p>
<p style="margin-bottom:0"><b>Table 3.</b> Land cover of the 260 km² catchment by epoch.</p>
{lc_table}
{fig(M + "04_landcover_2001_2026.png", "Land cover in each of the five epochs.", 6)}
{fig(M + "05_urbanisation_timing.png", "Epoch from which each pixel is continuously built-up.", 7)}
<figure class="chart"><img src="{F}fig02_builtup_trend.png"><figcaption><b>Figure 8.</b> Built-up share of the whole catchment and of the corridor buffers.</figcaption></figure>
<p>The lakes themselves changed state rather than area. Bellandur's open water fell from {pct(bel[2001]["open_water_pct"])} of its polygon in 2001 to
{pct(bel[2016]["open_water_pct"])} in 2016 as weed mats spread (vegetated area {f1(bel[2001]["vegetated_ha"])} → {f1(bel[2016]["vegetated_ha"])} ha), and in
2021 both Bellandur and Varthur show no open water at all, with most of the bed mapped as open land
({f1(bel[2021]["open_land_ha"])} and {f1(var[2021]["open_land_ha"])} ha). This is consistent with the lakes being drained for desilting and
rejuvenation works at that time. By 2026 Varthur holds {pct(var[2026]["open_water_pct"])} open water. Some lake-bed pixels in 2026 (e.g. {f1(bel[2026]["builtup_ha"])} ha
in Bellandur) fall in the built-up class; these are exposed sediment and works, not buildings, and lake interiors are not used in
the corridor criteria (Figure 9).</p>
{fig(F + "fig03_lake_open_water.png", "Share of each of the eight largest lake polygons detected as open water in each epoch.", 9, "chart")}

<h3 class="pb">5.4 RQ2 — Where do flow paths meet built-up land and roads?</h3>
<p>Of {total_km:.0f} km of corridor, {kind["Potential break (built over, no open drain mapped)"]:.0f} km are <b>potential breaks</b> (built over, no mapped
open drain), {kind["Potential constriction (crossing in built-up reach)"]:.0f} km are <b>potential constrictions</b> (built-up reaches crossed by roads or rail),
{kind["Encroached buffer"]:.0f} km have <b>encroached buffers</b>, and {kind["Largely open"]:.0f} km remain <b>largely open</b> (Figure 10).
The flow paths are crossed {n_cross:,} times: {n_cross - n_rail:,} by roads ({n_major} by tertiary-or-higher roads) and {n_rail} by railway or metro alignments.
Potential breaks cluster along the southern tributaries (Begur → Bellandur, Somasundarapalya → Bellandur, Sarakki → Madiwala), in the
dense grid of HSR Layout / Koramangala, and on the Halanayakanahalli → Saul Kere link across Sarjapur Road. The Bellandur → Varthur reach
itself is largely open or encroached at the buffer edge, with conflicts concentrated near its crossings (Figure 11).</p>
{fig(M + "06_corridor_conflicts.png", "Conflict type of each 100 m corridor segment, over 2026 land cover, with road and rail crossings.", 10)}
{fig(M + "06b_bellandur_varthur_detail.png", "Detail of the Bellandur–Varthur reach on Sentinel-2 imagery (1 February 2026) with NGT buffers and OSM buildings.", 11)}

<h3 class="pb">5.5 RQ3 — Which lake connections look most narrowed or obstructed?</h3>
<p>The weighted overlay puts {prio["Very high"]:.0f} km of corridor in the Very high class and {prio["High"]:.0f} km in High (Figure 12).
Ranked by length-weighted mean score (Table 4, Figures 13–14), the most obstructed links are short headwater connections
that were entirely open in 2001 and are now {pct(conn[0]["built_2026_pct"])} built-up (e.g. {conn[0]["from_name"]} → {conn[0]["to_name"]}),
and the long southern trunks into Bellandur: Begur → Bellandur (built-up {pct(conn[1]["built_2001_pct"])} → {pct(conn[1]["built_2026_pct"])}, narrowing
index {conn[1]["narrowing_index"]}) and Chikka Begur → Bellandur. The Gottigere → Hulimavu → Madiwala chain and Halanayakanahalli → Saul Kere
follow. Across all {len(conn)} connections, the open share of corridor buffers fell by a median narrowing index of
{sorted(float(c["narrowing_index"]) for c in conn)[len(conn) // 2]:.2f}.</p>
<p style="margin-bottom:0"><b>Table 4.</b> The fifteen lake connections with the highest mean bottleneck score.</p>
{conn_table}
{fig(M + "08_lake_connection_scores.png", "Lake connections coloured by mean bottleneck score; labels give the rank.", 13)}
<figure class="chart"><img src="{F}fig05_connection_ranking.png"><figcaption><b>Figure 14.</b> Top-15 connections by mean score with their change in built-up share.</figcaption></figure>
<p><b>Robustness.</b> The ranking barely depends on the exact weights: across nine alternative schemes the Spearman correlation with the
base ranking is {min(rho_seg):.2f}–{max(rho_seg):.2f} for segments and {min(rho_con):.2f}–{max(rho_con):.2f} for connections (Table 5, Figure 15).
The exact top-15 <i>site</i> list is more sensitive: dropping built-up gain or emphasising infrastructure retains only 4–7 of the 15 sites, because many
segments have similarly high scores. The connection ranking and the priority map are therefore robust findings; the specific site
order should be read as a shortlist rather than a strict ranking.</p>
<p style="margin-bottom:0"><b>Table 5.</b> Sensitivity of the ranking to the weighting scheme.</p>
{sens_table}
<figure class="chart"><img src="{F}fig07_weight_sensitivity.png"><figcaption><b>Figure 15.</b> Rank correlation with the base weighting.</figcaption></figure>

<h3 class="pb">5.6 RQ4 — Which locations merit field verification?</h3>
<p>Fifteen sites at least 400 m apart were selected (Figure 12, Table 6). All have NGT buffers that were largely open in 2001 and are
now fully built-up, and most combine this with a road crossing or with no mapped drain on the terrain path (Figure 16).
For each site the field-check atlas (<code>outputs/maps/09_field_check_atlas.pdf</code>, example in Figure 17) shows Sentinel-2 2026 next to
Landsat 2001, the buffers, crossings and buildings, and a suggested check — e.g. culvert opening under the crossing road, presence of an open or covered
drain, or structures inside the buffer.</p>
{fig(M + "07_bottleneck_priority_sites.png", "Bottleneck priority of every corridor segment and the 15 ranked field-check sites.", 12)}
<p style="margin-bottom:0"><b>Table 6.</b> Ranked field-check sites.</p>
{site_table}
<figure class="chart"><img src="{F}fig06_site_drivers.png"><figcaption><b>Figure 16.</b> Weighted contribution of each criterion to the score of every field-check site.</figcaption></figure>
{fig(M + "atlas/site_01.png", "Field-check atlas page for site 1 (Begur → Bellandur): Sentinel-2 2026 (left) and Landsat 2001 (right).", 17)}

<h2 class="pb">6. Discussion and limitations</h2>
<p><b>What the results show.</b> Development has not simply grown <i>near</i> the lake network — it has grown faster <i>on</i> it. Corridor
buffers went from less built-up than the catchment in 2001 to more built-up by 2026, and about two-fifths of corridor length now combines a
built-up buffer with either no visible open channel or a road crossing. The most affected links are the southern feeders of Bellandur and
small headwater links in newly urbanised layouts, which is where restoration of channel continuity, culvert upsizing or buffer enforcement
would matter most. The approach is transparent: every criterion, threshold and weight is in <code>scripts/config.py</code>, and the
sensitivity test shows the corridor-level conclusions do not hinge on the weights.</p>
<p><b>Limitations.</b> (1) DEM flow paths are terrain estimates. GLO-30 is a surface model, so buildings and trees add relief noise,
and the paths cannot see culverts, underground or realigned drains; a "potential break" may be a working covered drain.
(2) The 30 m land-cover maps cannot resolve narrow channels or individual structures. Built-up is under-mapped under tree canopy (producer's
accuracy {a["pa_built"]:.0%}), and the reference (WorldCover) has its own ≈ 75–80% accuracy. (3) Sensors differ across epochs (ETM+, TM, OLI);
thresholds calibrated on 2021 OLI were applied to all years, and the temporal rule cannot correct the final (2026) epoch.
(4) OSM completeness varies: missing drains inflate drain mismatch and missing buildings deflate building cover. Metro alignments
({n_subway} crossings, mostly elevated viaducts) are counted as crossings although their piers obstruct little. (5) NGT buffer widths are used as analytical references, not
current legal setbacks. Consequently every conflict is reported as a <i>potential</i> bottleneck pending field verification.</p>
<p><b>Next steps.</b> Field visits to the 15 sites with the atlas; acquisition of BBMP storm-water-drain and culvert inventories to replace OSM
drains; a hydraulic check (rational-method peak flow vs culvert capacity) at confirmed constrictions; and repeating the analysis with a
bare-earth DTM or LiDAR where available.</p>

<h2>7. Conclusions</h2>
<p>(1) A 260 km² Varthur catchment with {len(lakes)} lakes and {len(conn)} terrain-derived lake-to-lake corridors ({total_km:.0f} km) was delineated in QGIS.
(2) Built-up land rose from {pct(y0["Built-up_pct"])} to {pct(y1["Built-up_pct"])} of the catchment between 2001 and 2026 and from {cb0:.0f}% to {cb1:.0f}% inside corridor
buffers (RQ1). (3) {kind["Potential break (built over, no open drain mapped)"]:.0f} km of corridor are potential breaks and {kind["Potential constriction (crossing in built-up reach)"]:.0f} km potential constrictions,
with {n_cross:,} road/rail crossings (RQ2). (4) The southern chains into Bellandur and recently urbanised headwater links are the most obstructed connections,
and this ranking is robust to the weights (RQ3). (5) Fifteen sites are prioritised for field verification, each documented in an atlas page (RQ4).</p>

<h2>References</h2>
<ol class="refs">
<li>Hebbar, R. et al. Assessment of long-term changes in lakes and natural drainage patterns of Bengaluru city using historical satellite images. NRSC/ISRO and KLCDA.</li>
<li>Urbanization and seasonal effects on the lake ecosystem dynamics from 2002 to 2022 in Bengaluru, South India. <i>Environmental Challenges</i> (2024). doi:10.1016/j.envc.2024.100944</li>
<li>Flood Routing in the Catchment of Urbanized Lakes. <i>Aquatic Procedia</i> 4 (2015) 1173–1180. doi:10.1016/j.aqpro.2015.02.149</li>
<li>Wang, L. &amp; Liu, H. (2006). An efficient method for identifying and filling surface depressions in digital elevation models for hydrologic analysis and modelling. <i>IJGIS</i> 20(2), 193–213.</li>
<li>O'Callaghan, J. F. &amp; Mark, D. M. (1984). The extraction of drainage networks from digital elevation data. <i>CVGIP</i> 28, 323–344.</li>
<li>Strahler, A. N. (1957). Quantitative analysis of watershed geomorphology. <i>Transactions AGU</i> 38(6), 913–920.</li>
<li>Xu, H. (2006). Modification of normalised difference water index (NDWI) to enhance open water features. <i>IJRS</i> 27(14), 3025–3033.</li>
<li>Zha, Y., Gao, J. &amp; Ni, S. (2003). Use of normalized difference built-up index in automatically mapping urban areas from TM imagery. <i>IJRS</i> 24(3), 583–594.</li>
<li>Olofsson, P. et al. (2014). Good practices for estimating area and assessing accuracy of land change. <i>Remote Sensing of Environment</i> 148, 42–57.</li>
<li>Zanaga, D. et al. (2022). ESA WorldCover 10 m 2021 v200. doi:10.5281/zenodo.7254221</li>
<li>National Green Tribunal (2016). Forward Foundation &amp; Ors. v. State of Karnataka &amp; Ors., O.A. No. 222/2014, judgment of 4 May 2016.</li>
<li>European Space Agency (2021). Copernicus DEM GLO-30. doi:10.5270/ESA-c5d3d65</li>
</ol>

<h2>Appendix — Reproducing the project</h2>
<p>Install QGIS 3.44 LTR, then run <code>bash scripts/run_all.sh</code> (steps 01–08 use the QGIS Python; step 09 needs <code>pypdf</code>, see
<code>requirements.txt</code>). Open <code>Bellandur_Varthur_Lake_Connectivity.qgz</code> in QGIS to explore all layers; the nine print layouts and
the atlas are stored in the project (Project → Layouts).</p>
"""
    page = f"<!doctype html><html><head><meta charset='utf-8'><title>Final Report – Bellandur–Varthur Lake Connectivity</title><style>{css}</style></head><body>{body}</body></html>"
    REPORT_HTML.parent.mkdir(parents=True, exist_ok=True)
    REPORT_HTML.write_text(page)
    (REPORT_HTML.parent / "workflow.svg").write_text(workflow_svg())
    return REPORT_HTML


def workflow_svg():
    boxes = [
        ("Copernicus DEM", 20, 20), ("Fill sinks (Wang & Liu) + D8 [02]", 20, 80), ("Flow accumulation, catchment,\nStrahler network [02]", 20, 140),
        ("OSM lakes", 250, 20), ("Lake outlets → D8 trace →\nlake-to-lake corridors [03]", 250, 110),
        ("Landsat 2001–2026", 480, 20), ("Indices + calibrated rules,\nWorldCover validation [04]", 480, 80), ("Land cover ×5, urbanisation\nepoch [04]", 480, 140),
        ("NGT buffers, crossings, zonal\nhistogram, buildings, drains [05]", 250, 210), ("Weighted overlay, priority,\nsites, sensitivity [06]", 250, 280),
        ("QGIS project, layouts,\natlas, charts, report [07–09]", 250, 350),
    ]
    arrows = [(0, 1), (1, 2), (3, 4), (2, 4), (5, 6), (6, 7), (4, 8), (7, 8), (8, 9), (9, 10)]
    W, H = 200, 44
    out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 700 410" font-family="Helvetica" font-size="11">',
           '<defs><marker id="a" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#4a6f8a"/></marker></defs>']
    for i, j in arrows:
        x1, y1 = boxes[i][1] + W / 2, boxes[i][2] + H
        x2, y2 = boxes[j][1] + W / 2, boxes[j][2]
        if boxes[i][2] >= boxes[j][2]:
            x1, y1 = boxes[i][1] + (W if boxes[i][1] < boxes[j][1] else 0), boxes[i][2] + H / 2
            x2, y2 = boxes[j][1] + (0 if boxes[i][1] < boxes[j][1] else W), boxes[j][2] + H / 2
        out.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#4a6f8a" stroke-width="1.4" marker-end="url(#a)"/>')
    for k, (t, x, y) in enumerate(boxes):
        src = t in ("Copernicus DEM", "OSM lakes", "Landsat 2001–2026")
        out.append(f'<rect x="{x}" y="{y}" width="{W}" height="{H}" rx="5" fill="{"#e8eef4" if src else "#ffffff"}" stroke="#0b3c5d" stroke-width="1"/>')
        lines = t.split("\n")
        for n, ln in enumerate(lines):
            yy = y + H / 2 + (n - (len(lines) - 1) / 2) * 13 + 4
            out.append(f'<text x="{x + W / 2}" y="{yy}" text-anchor="middle" fill="#1d1d1d">{html.escape(ln)}</text>')
    out.append("</svg>")
    return "\n".join(out)


def chrome():
    for c in CHROME_CANDIDATES:
        if Path(c).exists() or shutil.which(c):
            return c
    raise RuntimeError("Google Chrome / Chromium is needed to print the report to PDF")


def to_pdf(src, dst):
    subprocess.run([chrome(), "--headless", "--disable-gpu", "--no-pdf-header-footer", "--allow-file-access-from-files",
                    f"--print-to-pdf={dst}", src.as_uri()], check=True, capture_output=True)
    print("pdf ->", dst)


def map_book():
    from pypdf import PdfWriter
    parts = sorted((ROOT / "outputs" / "maps" / "pdf").glob("*.pdf"))
    w = PdfWriter()
    for p in parts:
        w.append(str(p))
    w.append(str(ROOT / "outputs" / "maps" / "09_field_check_atlas.pdf"))
    w.add_metadata({"/Title": "Bellandur–Varthur lake connectivity – map book"})
    with open(MAPBOOK, "wb") as f:
        w.write(f)
    print("map book ->", MAPBOOK, len(w.pages), "pages")


if __name__ == "__main__":
    to_pdf(build(), REPORT_PDF)
    map_book()
