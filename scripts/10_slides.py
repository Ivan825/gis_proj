"""10 – Presentation deck (16:9 PowerPoint) built from the project outputs.

Needs python-pptx (requirements.txt). Numbers are read from outputs/tables.
"""
import csv
import json
import shutil
import subprocess
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Inches, Pt

ROOT = Path(__file__).resolve().parents[1]
T = ROOT / "outputs" / "tables"
MAPS = ROOT / "outputs" / "maps"
FIGS = ROOT / "outputs" / "figures"
OUT = ROOT / "docs" / "Presentation.pptx"
NAVY = RGBColor(0x0B, 0x3C, 0x5D)
GREY = RGBColor(0x55, 0x55, 0x55)
W, H = Inches(13.333), Inches(7.5)


def rows(n):
    return list(csv.DictReader(open(T / n)))


def workflow_png():
    """Rasterise the report's workflow SVG with headless Chrome."""
    svg = ROOT / "docs" / "report" / "workflow.svg"
    png = FIGS / "workflow.png"
    chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    if svg.exists() and Path(chrome).exists():
        html = svg.with_suffix(".html")
        html.write_text(f"<html><body style='margin:0;background:white'><img src='{svg.name}' style='width:1400px'></body></html>")
        subprocess.run([chrome, "--headless", "--disable-gpu", "--hide-scrollbars", f"--screenshot={png}",
                        "--window-size=1400,820", html.as_uri()], check=True, capture_output=True)
        html.unlink()
    return png


class Deck:
    def __init__(self):
        self.p = Presentation()
        self.p.slide_width, self.p.slide_height = W, H
        self.blank = self.p.slide_layouts[6]
        self.n = 0

    def _text(self, s, txt, x, y, w, h, size=18, bold=False, color=None, align=None):
        tb = s.shapes.add_textbox(x, y, w, h)
        tf = tb.text_frame
        tf.word_wrap = True
        for i, line in enumerate(txt if isinstance(txt, list) else [txt]):
            para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            run = para.add_run()
            run.text = line
            run.font.size = Pt(size)
            run.font.bold = bold
            run.font.name = "Helvetica"
            run.font.color.rgb = color or RGBColor(0x1D, 0x1D, 0x1D)
            para.space_after = Pt(6)
            if align:
                para.alignment = align
        return tb

    def slide(self, title, subtitle=None):
        s = self.p.slides.add_slide(self.blank)
        self.n += 1
        bar = s.shapes.add_shape(1, 0, 0, W, Inches(0.95))
        bar.fill.solid()
        bar.fill.fore_color.rgb = NAVY
        bar.line.fill.background()
        self._text(s, title, Inches(0.45), Inches(0.12), Inches(12.4), Inches(0.6), 24, True, RGBColor(255, 255, 255))
        if subtitle:
            self._text(s, subtitle, Inches(0.45), Inches(0.98), Inches(12.4), Inches(0.4), 13, False, GREY)
        self._text(s, f"Bellandur–Varthur lake connectivity · {self.n}", Inches(0.45), Inches(7.08), Inches(8), Inches(0.3), 9, False, GREY)
        return s

    def image(self, s, path, x, y, max_w, max_h):
        from PIL import Image
        with Image.open(path) as im:
            iw, ih = im.size
        scale = min(max_w / iw, max_h / ih)
        w, h = int(iw * scale), int(ih * scale)
        s.shapes.add_picture(str(path), x + (max_w - w) // 2, y, Emu(w), Emu(h))

    def bullets(self, s, items, x, y, w, h, size=16):
        return self._text(s, ["• " + i for i in items], x, y, w, h, size)


def main():
    lc = rows("landcover_area_catchment.csv")
    lcc = rows("landcover_corridor_buffer.csv")
    conn = rows("connection_scores.csv")
    sites = rows("field_check_sites.csv")
    acc = json.load(open(T / "landcover_summary.json"))["accuracy"]
    bott = json.load(open(T / "bottleneck_summary.json"))
    kind = bott["length_km_by_conflict_type"]
    seg = rows("segment_metrics.csv")
    total_km = sum(float(r["length_m"]) for r in seg) / 1000
    d = Deck()
    full_w, body_y, body_h = Inches(12.4), Inches(1.4), Inches(5.6)

    # 1 title
    s = d.p.slides.add_slide(d.blank)
    d.n += 1
    bg = s.shapes.add_shape(1, 0, 0, W, H)
    bg.fill.solid()
    bg.fill.fore_color.rgb = NAVY
    bg.line.fill.background()
    d._text(s, "GIS PROJECT", Inches(0.8), Inches(1.5), Inches(11), Inches(0.5), 14, False, RGBColor(0xA9, 0xC6, 0xDD))
    d._text(s, "Mapping Disruption of Natural Drainage Pathways and Lake Connectivity in the Bellandur–Varthur System, Bengaluru",
            Inches(0.8), Inches(2.0), Inches(11.5), Inches(2.0), 34, True, RGBColor(255, 255, 255))
    d._text(s, "Multi-temporal remote sensing (2001–2026) and terrain analysis in QGIS", Inches(0.8), Inches(4.1), Inches(11), Inches(0.5),
            18, False, RGBColor(0xD6, 0xE6, 0xF2))
    d._text(s, ["Ishaan Sodhi (IMT2023090)  ·  Ivan Bhargawa (IMT2023022)  ·  Swayam Kotecha (IMT2023615)"],
            Inches(0.8), Inches(5.4), Inches(11.5), Inches(0.5), 15, False, RGBColor(255, 255, 255))

    # 2 problem
    s = d.slide("Problem and research questions")
    d.bullets(s, ["Bengaluru's tanks were linked by valley channels (rajakaluves) that passed runoff lake to lake.",
                  "Urban growth, roads and layouts can narrow, divert or bury those channels.",
                  "Aim: find where development coincides with potential breaks or constrictions in the terrain corridors "
                  "connecting the Bellandur–Varthur lakes, and rank them for field checks."],
              Inches(0.5), Inches(1.4), Inches(6.2), Inches(5), 17)
    d._text(s, ["RQ1  How has land cover around lake-to-lake corridors changed?",
                "RQ2  Where do terrain flow paths intersect built-up areas and roads?",
                "RQ3  Which lake connections look most narrowed or obstructed?",
                "RQ4  Which locations merit field verification?"], Inches(7.0), Inches(1.5), Inches(5.9), Inches(4.5), 17, True, NAVY)

    # 3 study area
    s = d.slide("Study area: 260 km² Varthur catchment, 53 lakes, 52 terrain corridors",
                "Catchment delineated from Copernicus GLO-30 at the Varthur Lake spill point")
    d.image(s, MAPS / "01_study_area_lake_network.png", Inches(0.45), Inches(1.4), full_w, body_h)

    # 4 data & workflow
    s = d.slide("Data and workflow — all processing in QGIS 3.44 (PyQGIS)")
    d.bullets(s, ["Copernicus DEM GLO-30 (30 m)", "Landsat 7/5/8 C2 L2: 2001, 2011, 2016, 2021, 2026 (Feb–Mar)",
                  "ESA WorldCover 2021 (calibration + accuracy)", "Sentinel-2 10 m (2026) for detail & atlas",
                  "OpenStreetMap lakes, drains, roads, rail, buildings"], Inches(0.5), Inches(1.4), Inches(4.6), Inches(5), 15)
    wf = workflow_png()
    if wf.exists():
        d.image(s, wf, Inches(5.2), Inches(1.4), Inches(7.8), Inches(5.4))

    # 5 hydrology
    s = d.slide("Terrain hydrology", "Wang & Liu sink filling → D8 → flow accumulation; 530 channel segments, Strahler order ≤ 5")
    d.image(s, MAPS / "02_terrain_drainage.png", Inches(0.3), Inches(1.45), Inches(6.35), body_h)
    d.image(s, MAPS / "03_flow_accumulation_vs_mapped_drains.png", Inches(6.7), Inches(1.45), Inches(6.35), body_h)

    # 6 land cover + accuracy
    s = d.slide("RQ1 · Land cover 2001–2026",
                f'Hold-out accuracy vs WorldCover: {acc["oa3"]:.0%} OA (κ {acc["kappa3"]:.2f}) 3-class · built-up user\'s accuracy {acc["ua_built"]:.0%}')
    d.image(s, MAPS / "04_landcover_2001_2026.png", Inches(0.45), Inches(1.45), full_w, body_h)

    # 7 urbanisation
    s = d.slide(f'RQ1 · Built-up {float(lc[0]["Built-up_pct"]):.0f}% → {float(lc[-1]["Built-up_pct"]):.0f}% of the catchment; '
                f'{float(lcc[0]["builtup_pct"]):.0f}% → {float(lcc[-1]["builtup_pct"]):.0f}% in corridor buffers')
    d.image(s, MAPS / "05_urbanisation_timing.png", Inches(0.3), Inches(1.2), Inches(7.6), Inches(5.8))
    d.image(s, FIGS / "fig02_builtup_trend.png", Inches(8.0), Inches(1.6), Inches(5.0), Inches(3.0))
    d._text(s, ["Valley floors started less built-up than the catchment and ended more built-up.",
                "2001–2011 wave: ORR / IT corridor; after 2016: Begur, Sarjapur, Varthur."], Inches(8.1), Inches(4.7), Inches(4.9), Inches(2), 13)

    # 8 conflicts
    s = d.slide("RQ2 · Where corridors meet development",
                f'{kind["Potential break (built over, no open drain mapped)"]:.0f} km potential breaks · '
                f'{kind["Potential constriction (crossing in built-up reach)"]:.0f} km potential constrictions · '
                f'{kind["Largely open"]:.0f} km largely open (of {total_km:.0f} km) · 978 road/rail crossings')
    d.image(s, MAPS / "06_corridor_conflicts.png", Inches(0.45), Inches(1.45), full_w, body_h)

    s = d.slide("RQ2 · Detail: Bellandur–Varthur reach on Sentinel-2 (Feb 2026)")
    d.image(s, MAPS / "06b_bellandur_varthur_detail.png", Inches(0.45), Inches(1.2), full_w, Inches(5.8))

    # 10 RQ3
    s = d.slide("RQ3 · Most obstructed lake connections", "Length-weighted mean bottleneck score; narrowing = loss of open buffer share 2001→2026")
    d.image(s, MAPS / "08_lake_connection_scores.png", Inches(0.3), Inches(1.45), Inches(7.4), body_h)
    d.image(s, FIGS / "fig05_connection_ranking.png", Inches(7.75), Inches(1.6), Inches(5.3), Inches(3.8))
    d._text(s, [f'#1 {conn[0]["from_name"]} → {conn[0]["to_name"]} · #2 {conn[1]["from_name"]} → {conn[1]["to_name"]}',
                "Southern feeders of Bellandur dominate the ranking."], Inches(7.8), Inches(5.5), Inches(5.2), Inches(1.4), 12)

    # 11 RQ4
    s = d.slide("RQ4 · Priority map and 15 field-check sites", "Weighted overlay of six transparent criteria per 100 m segment")
    d.image(s, MAPS / "07_bottleneck_priority_sites.png", Inches(0.45), Inches(1.45), full_w, body_h)

    s = d.slide("RQ4 · Field-check atlas (one page per site)", f'Site 1: {sites[0]["connection"].split(" | ")[0]} — {sites[0]["field_check"]}')
    d.image(s, MAPS / "atlas" / "site_01.png", Inches(0.45), Inches(1.45), full_w, body_h)

    # 13 robustness
    s = d.slide("Robustness of the ranking", "Nine alternative weightings")
    d.image(s, FIGS / "fig07_weight_sensitivity.png", Inches(0.4), Inches(1.5), Inches(7.3), Inches(5.2))
    d.bullets(s, ["Segment and connection rankings: Spearman ρ 0.93–0.99 under every scheme.",
                  "Exact top-15 site list is less stable (4–15 retained) → treat as a shortlist.",
                  "Built-up gain and drain mismatch are the criteria that most change which sites appear."],
              Inches(7.9), Inches(1.7), Inches(5.0), Inches(4.5), 15)

    # 14 limitations
    s = d.slide("Limitations")
    d.bullets(s, ["DEM paths are terrain estimates: GLO-30 is a surface model and cannot see culverts or covered drains → all conflicts are potential.",
                  f'30 m land cover under-maps leafy built-up areas (producer\'s accuracy {acc["pa_built"]:.0%}); WorldCover reference has its own error.',
                  "Different sensors across epochs; thresholds calibrated on 2021 OLI; the last epoch cannot use the temporal rule.",
                  "OSM completeness for drains and buildings varies; metro viaduct crossings counted as crossings.",
                  "NGT 2016 buffer widths used as analytical references (set aside by the Supreme Court in 2019)."],
              Inches(0.5), Inches(1.4), Inches(12.3), Inches(5.4), 17)

    # 15 conclusions
    s = d.slide("Conclusions and next steps")
    d.bullets(s, [f'Built-up land {float(lc[0]["Built-up_pct"]):.0f}% → {float(lc[-1]["Built-up_pct"]):.0f}% of catchment; corridor buffers urbanised faster '
                  f'({float(lcc[0]["builtup_pct"]):.0f}% → {float(lcc[-1]["builtup_pct"]):.0f}%).',
                  f'{kind["Potential break (built over, no open drain mapped)"]:.0f} km of corridor built over with no open drain mapped; 978 road/rail crossings.',
                  "Most obstructed links: southern chains into Bellandur (Begur, Chikka Begur, Gottigere–Hulimavu–Madiwala).",
                  "15 sites prioritised with an atlas for field verification.",
                  "Next: field visits, BBMP storm-water-drain & culvert data, culvert capacity checks, bare-earth DTM."],
              Inches(0.5), Inches(1.4), Inches(12.3), Inches(5.4), 18)

    d.p.save(OUT)
    print("deck ->", OUT, d.n, "slides")


if __name__ == "__main__":
    main()
