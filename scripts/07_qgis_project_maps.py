"""07 – Build the QGIS project and export all map deliverables.

Creates `Bellandur_Varthur_Lake_Connectivity.qgz` in the repository root with
styled, grouped layers and the print layouts stored inside it, then exports
every layout to PNG (outputs/maps) and a combined PDF map book, plus a
field-check atlas (one page per priority site).
"""
import os
import shutil

from osgeo import gdal, ogr
from qgis.core import (
    Qgis, QgsCategorizedSymbolRenderer, QgsColorRampShader, QgsCoordinateReferenceSystem,
    QgsFillSymbol, QgsGraduatedSymbolRenderer, QgsLayerTreeLayer, QgsLayoutExporter, QgsLayoutFrame,
    QgsLayoutItemAttributeTable, QgsLayoutItemLabel, QgsLayoutItemLegend, QgsLayoutItemMap,
    QgsLayoutItemMapGrid, QgsLayoutItemPage, QgsLayoutItemPicture, QgsLayoutItemScaleBar,
    QgsLayoutItemShape, QgsLayoutMeasurement, QgsLayoutPoint, QgsLayoutSize, QgsLayoutTableColumn,
    QgsLegendStyle, QgsLineSymbol, QgsMarkerLineSymbolLayer, QgsMarkerSymbol, QgsPalLayerSettings,
    QgsPalettedRasterRenderer, QgsPrintLayout, QgsProject, QgsProperty, QgsRasterLayer,
    QgsRasterShader, QgsRectangle, QgsRendererCategory, QgsRendererRange, QgsSimpleFillSymbolLayer,
    QgsSingleBandGrayRenderer, QgsSingleBandPseudoColorRenderer, QgsSymbolLayer, QgsTextBufferSettings,
    QgsTextFormat, QgsUnitTypes, QgsVectorLayer, QgsVectorLayerSimpleLabeling, QgsContrastEnhancement,
    QgsSingleSymbolRenderer, QgsMapLayerLegendUtils,
)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QFont, QPainter

from qgis_env import qgs  # noqa: F401  (starts QGIS)
import config as C
import gisutil as U

PROJECT_FILE = C.ROOT / "Bellandur_Varthur_Lake_Connectivity.qgz"
G = str(C.GPKG)
CRS = QgsCoordinateReferenceSystem(C.CRS)
FONT = "Helvetica"
DPI = 220
P = QgsProject.instance()
YEARS = sorted(C.EPOCHS)
LC_COL = {1: ("#2c7fb8", "Water"), 2: ("#3a8a3a", "Vegetation"), 3: ("#d7301f", "Built-up"), 4: ("#e9d8a6", "Open land")}
PRIORITY_COL = {"Very high": "#a50026", "High": "#f46d43", "Moderate": "#fdcf6f", "Low": "#91bfdb"}
CREDIT = ("Data: Copernicus DEM GLO-30 © DLR/ESA; Landsat C2 L2 courtesy USGS; Sentinel-2 © ESA/Copernicus; "
          "ESA WorldCover 2021; © OpenStreetMap contributors (ODbL). CRS: WGS 84 / UTM 43N.")
AUTHORS = "Ishaan Sodhi (IMT2023090) · Ivan Bhargawa (IMT2023022) · Swayam Kotecha (IMT2023615)"


# =========================================================== data prep for the project
def prepare_extra_data():
    """Clip Sentinel-2 to the catchment and build a mask of everything outside it."""
    catch = U.read_layer(C.GPKG, "catchment")[0][0]
    xmin, xmax, ymin, ymax = catch.GetEnvelope()
    s2_out = C.PROC / "sentinel2_2026_truecolour.tif"
    s2_src = C.RAW / "sentinel2" / "s2_truecolour_10m.tif"
    if s2_src.exists() and not s2_out.exists():
        gdal.Translate(str(s2_out), str(s2_src), projWin=[xmin - 1000, ymax + 1000, xmax + 1000, ymin - 1000],
                       creationOptions=["COMPRESS=JPEG", "JPEG_QUALITY=85", "PHOTOMETRIC=YCBCR", "TILED=YES"])
    big = ogr.CreateGeometryFromWkt(
        f"POLYGON(({xmin-20000} {ymin-20000},{xmax+20000} {ymin-20000},{xmax+20000} {ymax+20000},{xmin-20000} {ymax+20000},{xmin-20000} {ymin-20000}))")
    U.write_layer(C.GPKG, "outside_mask", ogr.wkbMultiPolygon,
                  [(ogr.ForceToMultiPolygon(big.Difference(catch)), {"note": "outside catchment"})])
    U.finalize_gpkg()


# =========================================================== layer helpers
def vlayer(name, title, subset=None):
    lyr = QgsVectorLayer(f"{G}|layername={name}", title, "ogr")
    assert lyr.isValid(), name
    if subset:
        lyr.setSubsetString(subset)
    return lyr


def rlayer(path, title):
    lyr = QgsRasterLayer(str(path), title)
    assert lyr.isValid(), path
    return lyr


def text_format(size, bold=False, color="#1a1a1a", buffer=None, italic=False):
    f = QgsTextFormat()
    font = QFont(FONT)
    font.setBold(bold)
    font.setItalic(italic)
    f.setFont(font)
    f.setSize(size)
    f.setColor(QColor(color))
    if buffer:
        b = QgsTextBufferSettings()
        b.setEnabled(True)
        b.setSize(0.8)
        b.setColor(QColor(buffer))
        f.setBuffer(b)
    return f


def label(lyr, field_expr, size=7, color="#08306b", buffer="white", bold=False, is_expr=False, placement=None):
    s = QgsPalLayerSettings()
    s.fieldName = field_expr
    s.isExpression = is_expr
    s.enabled = True
    s.setFormat(text_format(size, bold, color, buffer))
    if placement is not None:
        s.placement = placement
    lyr.setLabeling(QgsVectorLayerSimpleLabeling(s))
    lyr.setLabelsEnabled(True)


def fill(color, outline="#333333", width=0.2, alpha=255, style="solid"):
    c = QColor(color)
    c.setAlpha(alpha)
    sym = QgsFillSymbol.createSimple({"color": c.name(QColor.HexArgb), "outline_color": outline,
                                     "outline_width": str(width), "style": style})
    return sym


def line(color, width, style="solid"):
    return QgsLineSymbol.createSimple({"line_color": color, "line_width": str(width), "line_style": style,
                                      "capstyle": "round", "joinstyle": "round"})


def arrow_line(color, width):
    sym = line(color, width)
    ml = QgsMarkerLineSymbolLayer()
    ml.setPlacements(Qgis.MarkerLinePlacement.Interval)
    ml.setInterval(25)
    m = QgsMarkerSymbol.createSimple({"name": "filled_arrowhead", "color": color, "outline_style": "no",
                                      "size": str(width * 4)})
    ml.setSubSymbol(m)
    ml.setRotateSymbols(True)
    sym.appendSymbolLayer(ml)
    return sym


def marker(shape, color, size, outline="white", owidth=0.3):
    return QgsMarkerSymbol.createSimple({"name": shape, "color": color, "size": str(size),
                                         "outline_color": outline, "outline_width": str(owidth)})


def categorized(lyr, field, cats):
    lyr.setRenderer(QgsCategorizedSymbolRenderer(field, [QgsRendererCategory(v, s, l) for v, s, l in cats]))


def paletted(lyr, classes):
    r = QgsPalettedRasterRenderer(lyr.dataProvider(), 1,
                                  [QgsPalettedRasterRenderer.Class(v, QColor(c), l) for v, c, l in classes])
    lyr.setRenderer(r)


def pseudocolor(lyr, stops, mode=QgsColorRampShader.Interpolated):
    shader_fn = QgsColorRampShader(stops[0][0], stops[-1][0])
    shader_fn.setColorRampType(mode)
    shader_fn.setColorRampItemList([QgsColorRampShader.ColorRampItem(v, QColor(c), l) for v, c, l in stops])
    shader = QgsRasterShader()
    shader.setRasterShaderFunction(shader_fn)
    r = QgsSingleBandPseudoColorRenderer(lyr.dataProvider(), 1, shader)
    r.setClassificationMin(stops[0][0])
    r.setClassificationMax(stops[-1][0])
    lyr.setRenderer(r)


def hillshade_style(lyr, opacity=0.45):
    r = QgsSingleBandGrayRenderer(lyr.dataProvider(), 1)
    ce = QgsContrastEnhancement(lyr.dataProvider().dataType(1))
    ce.setContrastEnhancementAlgorithm(QgsContrastEnhancement.StretchToMinimumMaximum)
    ce.setMinimumValue(60)
    ce.setMaximumValue(255)
    r.setContrastEnhancement(ce)
    lyr.setRenderer(r)
    lyr.setBlendMode(QPainter.CompositionMode_Multiply)
    lyr.setOpacity(opacity)


def width_by(sym, expr):
    sym.symbolLayer(0).setDataDefinedProperty(QgsSymbolLayer.PropertyStrokeWidth, QgsProperty.fromExpression(expr))
    return sym


# =========================================================== build layers
def build_layers():
    L = {}
    # --- base / context
    L["hill"] = rlayer(C.PROC / "hillshade.tif", "Hillshade")
    hillshade_style(L["hill"], 0.5)
    L["hill_light"] = rlayer(C.PROC / "hillshade.tif", "Hillshade (light)")
    hillshade_style(L["hill_light"], 0.25)
    L["dem"] = rlayer(C.PROC / "dem_catchment.tif", "Elevation (m, Copernicus GLO-30)")
    pseudocolor(L["dem"], [(840, "#1a9850", "840 m"), (870, "#91cf60", ""), (900, "#d9ef8b", "900 m"),
                           (930, "#fee08b", ""), (950, "#fc8d59", "950 m"), (980, "#b35806", "980 m")])
    L["mask"] = vlayer("outside_mask", "Outside catchment")
    L["mask"].setRenderer(QgsSingleSymbolRenderer(fill("#ffffff", "#ffffff", 0, 165)))
    L["catch"] = vlayer("catchment", "Varthur catchment (DEM-derived)")
    L["catch"].setRenderer(QgsSingleSymbolRenderer(fill("#000000", "#111111", 0.6, 0, "no")))
    L["roads"] = vlayer("roads", "Major roads (OSM)", "\"road_class\" = 'major'")
    L["roads"].setRenderer(QgsSingleSymbolRenderer(width_by(line("#7a7a7a", 0.3),
                                                            "CASE WHEN \"rank\">=4 THEN 0.55 WHEN \"rank\"=3 THEN 0.4 ELSE 0.25 END")))
    L["roads_all"] = vlayer("roads", "Roads (OSM)")
    L["roads_all"].setRenderer(QgsSingleSymbolRenderer(width_by(line("#9e9e9e", 0.2),
                                                                "CASE WHEN \"rank\">=4 THEN 0.6 WHEN \"rank\">=2 THEN 0.4 ELSE 0.18 END")))
    L["rail"] = vlayer("railways", "Railways (OSM)")
    L["rail"].setRenderer(QgsSingleSymbolRenderer(line("#444444", 0.4, "dash")))
    L["osm_ww"] = vlayer("osm_waterways", "Mapped drains / streams (OSM)")
    L["osm_ww"].setRenderer(QgsSingleSymbolRenderer(line("#e7298a", 0.3)))
    L["bld"] = vlayer("buildings", "Building footprints (OSM)")
    L["bld"].setRenderer(QgsSingleSymbolRenderer(fill("#5a5a5a", "#5a5a5a", 0.05, 200)))
    # --- hydrology
    L["drain"] = vlayer("drainage_network", "Terrain-derived drainage (Strahler order)")
    cats = []
    for o, (c, w) in {1: ("#9ecae1", 0.25), 2: ("#6baed6", 0.45), 3: ("#3182bd", 0.7), 4: ("#08519c", 1.0), 5: ("#08306b", 1.4)}.items():
        cats.append((o, line(c, w), f"Order {o}"))
    categorized(L["drain"], "strahler", cats)
    L["acc"] = rlayer(C.PROC / "flow_accumulation_log10.tif", "Contributing area (km², log scale)")
    pseudocolor(L["acc"], [(-3.05, "#f7fbff", "0.001"), (-2, "#deebf7", "0.01"), (-1, "#9ecae1", "0.1"),
                           (0, "#4292c6", "1"), (1, "#08519c", "10"), (2.45, "#08306b", "280")])
    L["lakes"] = vlayer("lakes", "Lakes (OSM, ≥ 2 ha)")
    L["lakes"].setRenderer(QgsSingleSymbolRenderer(fill("#74b9e8", "#08519c", 0.3)))
    L["lakes_lab"] = vlayer("lakes", "Lakes (labelled)")
    L["lakes_lab"].setRenderer(QgsSingleSymbolRenderer(fill("#74b9e8", "#08519c", 0.3)))
    label(L["lakes_lab"], "CASE WHEN \"area_ha\" >= 7 THEN replace(replace(\"name\",' Lake',''),' Kere','') END",
          6.5, "#08306b", "white", True, True)
    L["outlets"] = vlayer("lake_outlets", "Lake outlets (DEM spill point)")
    L["outlets"].setRenderer(QgsSingleSymbolRenderer(marker("circle", "#08306b", 1.4)))
    L["corr"] = vlayer("corridors", "Lake-to-lake terrain corridors")
    L["corr"].setRenderer(QgsSingleSymbolRenderer(arrow_line("#0b4f9c", 0.55)))
    L["corr_buf"] = vlayer("corridor_buffer", "NGT corridor buffer (25/35/50 m)")
    L["corr_buf"].setRenderer(QgsSingleSymbolRenderer(fill("#6a3d9a", "#6a3d9a", 0.15, 40)))
    L["lake_buf"] = vlayer("lake_buffer", "NGT lake buffer (75 m)")
    L["lake_buf"].setRenderer(QgsSingleSymbolRenderer(fill("#a6cee3", "#1f78b4", 0.15, 50, "solid")))
    L["outlet"] = vlayer("outlet", "System outlet (Varthur)")
    L["outlet"].setRenderer(QgsSingleSymbolRenderer(marker("star", "#e31a1c", 4.5, "black", 0.3)))
    # --- land cover
    for y in YEARS:
        lyr = rlayer(C.PROC / f"landcover_{y}.tif", f"Land cover {y}")
        paletted(lyr, [(k, c, n) for k, (c, n) in LC_COL.items()])
        L[f"lc{y}"] = lyr
        tc = rlayer(C.PROC / f"truecolour_{y}.tif", f"Landsat true colour {y}")
        L[f"tc{y}"] = tc
    L["urb"] = rlayer(C.PROC / "urbanisation_epoch.tif", "First mapped as built-up")
    paletted(L["urb"], [(2001, "#67000d", "by 2001"), (2011, "#cb181d", "2001–2011"), (2016, "#fb6a4a", "2011–2016"),
                        (2021, "#fcae91", "2016–2021"), (2026, "#fee391", "2021–2026")])
    if (C.PROC / "sentinel2_2026_truecolour.tif").exists():
        L["s2"] = rlayer(C.PROC / "sentinel2_2026_truecolour.tif", "Sentinel-2 true colour (Feb 2026, 10 m)")
    # --- conflicts and ranking
    L["cross"] = vlayer("crossings", "Road / rail crossings of flow paths")
    L["cross"].setRenderer(QgsSingleSymbolRenderer(marker("cross2", "#000000", 1.8, "#000000", 0.35)))
    L["conflict"] = vlayer("segment_scores", "Conflict type (per 100 m segment)")
    categorized(L["conflict"], "conflict_type", [
        ("Potential break (built over, no open drain mapped)", line("#b2182b", 1.1), "Potential break – built over, no open drain mapped"),
        ("Potential constriction (crossing in built-up reach)", line("#ff7f00", 1.1), "Potential constriction – crossing in built-up reach"),
        ("Encroached buffer", line("#fdbf6f", 1.0), "Encroached buffer (≥ 50 % built-up)"),
        ("Largely open", line("#33a02c", 0.9), "Largely open corridor"),
    ])
    L["conflict_wide"] = vlayer("segment_scores", "Conflict type (per 100 m segment)")
    categorized(L["conflict_wide"], "conflict_type", [
        ("Potential break (built over, no open drain mapped)", line("#b2182b", 1.7), "Potential break – built over, no open drain mapped"),
        ("Potential constriction (crossing in built-up reach)", line("#ff7f00", 1.7), "Potential constriction – crossing in built-up reach"),
        ("Encroached buffer", line("#5c3a92", 1.3), "Encroached buffer (≥ 50 % built-up)"),
        ("Largely open", line("#1b7837", 1.1), "Largely open corridor"),
    ])
    L["lc2026_faint"] = rlayer(C.PROC / "landcover_2026.tif", "Land cover 2026 (faded)")
    paletted(L["lc2026_faint"], [(k, c, n) for k, (c, n) in LC_COL.items()])
    L["lc2026_faint"].setOpacity(0.35)
    L["prio"] = vlayer("segment_scores", "Bottleneck priority (weighted overlay)")
    categorized(L["prio"], "priority", [(k, line(c, {"Very high": 1.5, "High": 1.2, "Moderate": 0.9, "Low": 0.7}[k]),
                                         f"{k}") for k, c in PRIORITY_COL.items()])
    L["sites"] = vlayer("field_check_sites", "Field-check sites (ranked)")
    L["sites"].setRenderer(QgsSingleSymbolRenderer(marker("circle", "#111111", 4.2, "white", 0.5)))
    s = QgsPalLayerSettings()
    s.fieldName = "rank"
    s.enabled = True
    s.setFormat(text_format(6.5, True, "white"))
    s.placement = Qgis.LabelPlacement.OverPoint
    L["sites"].setLabeling(QgsVectorLayerSimpleLabeling(s))
    L["sites"].setLabelsEnabled(True)
    L["conn"] = vlayer("connection_scores", "Lake connection – mean bottleneck score")
    rngs = [(0.0, 0.40, "#4575b4", "< 0.40"), (0.40, 0.48, "#91bfdb", "0.40 – 0.48"),
            (0.48, 0.54, "#fee090", "0.48 – 0.54"), (0.54, 0.58, "#fc8d59", "0.54 – 0.58"), (0.58, 1.0, "#d73027", "≥ 0.58")]
    L["conn"].setRenderer(QgsGraduatedSymbolRenderer("mean_score", [QgsRendererRange(a, b, arrow_line(c, 0.9), l) for a, b, c, l in rngs]))
    label(L["conn"], "CASE WHEN \"rank\" <= 10 THEN '#' || \"rank\" END", 7, "#67001f", "white", True, True)

    # add to project in groups (bottom -> top drawing order handled by map layer lists)
    root = P.layerTreeRoot()
    groups = {
        "Results – bottlenecks": ["sites", "prio", "conflict", "conflict_wide", "conn", "cross"],
        "Lakes and corridors": ["outlet", "outlets", "corr", "lakes_lab", "lakes", "lake_buf", "corr_buf"],
        "Hydrology": ["drain", "acc", "catch", "mask"],
        "Land cover": ["urb", "lc2026_faint"] + [f"lc{y}" for y in YEARS],
        "Context (OSM)": ["bld", "osm_ww", "rail", "roads", "roads_all"],
        "Imagery and terrain": (["s2"] if "s2" in L else []) + [f"tc{y}" for y in YEARS] + ["hill", "hill_light", "dem"],
    }
    for gname, keys in groups.items():
        grp = root.addGroup(gname)
        for k in keys:
            P.addMapLayer(L[k], False)
            node = grp.addLayer(L[k])
            node.setItemVisibilityChecked(k in ("sites", "prio", "corr", "lakes_lab", "catch", "mask", "hill", "dem", "drain", "roads"))
        grp.setExpanded(gname.startswith("Results"))
    return L


# =========================================================== layout helpers
def new_layout(name, landscape=True):
    for old in P.layoutManager().printLayouts():
        if old.name() == name:
            P.layoutManager().removeLayout(old)
    lay = QgsPrintLayout(P)
    lay.initializeDefaults()
    lay.setName(name)
    lay.pageCollection().page(0).setPageSize("A4", QgsLayoutItemPage.Landscape if landscape else QgsLayoutItemPage.Portrait)
    P.layoutManager().addLayout(lay)
    return lay


def add_text(lay, text, x, y, size, bold=False, color="#1a1a1a", w=None, h=None, italic=False, html=False):
    t = QgsLayoutItemLabel(lay)
    t.setText(text)
    t.setTextFormat(text_format(size, bold, color, italic=italic))
    if html:
        t.setMode(QgsLayoutItemLabel.ModeHtml)
    lay.addLayoutItem(t)
    t.attemptMove(QgsLayoutPoint(x, y))
    if w:
        t.attemptResize(QgsLayoutSize(w, h or 10))
    else:
        t.adjustSizeToText()
    return t


def header(lay, title, subtitle, fig_no):
    band = QgsLayoutItemShape(lay)
    band.setShapeType(QgsLayoutItemShape.Rectangle)
    band.setSymbol(fill("#0b3c5d", "#0b3c5d", 0))
    lay.addLayoutItem(band)
    band.attemptMove(QgsLayoutPoint(0, 0))
    band.attemptResize(QgsLayoutSize(297, 17))
    add_text(lay, f"Map {fig_no}  |  {title}", 7, 2.5, 15, True, "white", 283, 8)
    add_text(lay, subtitle, 7, 10.3, 8.5, False, "#d6e6f2", 283, 6)
    add_text(lay, "Bellandur–Varthur lake connectivity study, Bengaluru  ·  " + AUTHORS, 7, 203.5, 6.2, False, "#555555", 200, 4)
    add_text(lay, CREDIT, 7, 199.5, 5.4, False, "#777777", 283, 4)


def add_map(lay, layers, extent, x, y, w, h, grid=True, frame=True, interval=0.05):
    m = QgsLayoutItemMap(lay)
    m.setCrs(CRS)
    lay.addLayoutItem(m)
    m.attemptMove(QgsLayoutPoint(x, y))
    m.attemptResize(QgsLayoutSize(w, h))
    m.setLayers(layers)
    m.setKeepLayerSet(True)
    m.zoomToExtent(extent)
    m.setFrameEnabled(frame)
    m.setFrameStrokeWidth(QgsLayoutMeasurement(0.3))
    m.setBackgroundColor(QColor("white"))
    if grid:
        gr = QgsLayoutItemMapGrid("geo grid", m)
        m.grids().addGrid(gr)            # must be attached before it is configured
        gr.setEnabled(True)
        gr.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        gr.setUnits(QgsLayoutItemMapGrid.MapUnit)
        gr.setIntervalX(interval)
        gr.setIntervalY(interval)
        gr.setStyle(QgsLayoutItemMapGrid.FrameAnnotationsOnly)
        gr.setFrameStyle(QgsLayoutItemMapGrid.Zebra)
        gr.setFrameWidth(1.2)
        gr.setAnnotationEnabled(True)
        gr.setAnnotationFormat(QgsLayoutItemMapGrid.DecimalWithSuffix)
        gr.setAnnotationPrecision(2)
        gr.setAnnotationTextFormat(text_format(5.5, color="#333333"))
        for side in (QgsLayoutItemMapGrid.Left, QgsLayoutItemMapGrid.Right, QgsLayoutItemMapGrid.Top, QgsLayoutItemMapGrid.Bottom):
            gr.setAnnotationPosition(QgsLayoutItemMapGrid.OutsideMapFrame, side)
            show = side in (QgsLayoutItemMapGrid.Left, QgsLayoutItemMapGrid.Bottom)
            gr.setAnnotationDisplay(QgsLayoutItemMapGrid.ShowAll if show else QgsLayoutItemMapGrid.HideAll, side)
        gr.setAnnotationDirection(QgsLayoutItemMapGrid.Vertical, QgsLayoutItemMapGrid.Left)
        m.updateBoundingRect()
    return m


def add_legend(lay, m, layers, x, y, title="Legend", cols=1, w=None, size=6.5):
    lg = QgsLayoutItemLegend(lay)
    lg.setLinkedMap(m)
    lg.setAutoUpdateModel(False)
    root = lg.model().rootGroup()
    root.clear()
    for lyr in layers:
        node = root.addLayer(lyr)
        nodes = lg.model().layerLegendNodes(node)
        keep = [i for i, n in enumerate(nodes) if not str(n.data(Qt.DisplayRole) or "").startswith("Band ")]
        if len(keep) < len(nodes):
            QgsMapLayerLegendUtils.setLegendNodeOrder(node, keep)
            lg.model().refreshLayerLegend(node)
    lg.setTitle(title)
    lg.setColumnCount(cols)
    lg.setSymbolWidth(6)
    lg.setSymbolHeight(3.5)
    lg.setWrapString("|")
    for st, sz, b in ((QgsLegendStyle.Title, size + 2, True), (QgsLegendStyle.Group, size + 0.5, True),
                      (QgsLegendStyle.Subgroup, size + 0.3, True), (QgsLegendStyle.SymbolLabel, size, False)):
        s = lg.style(st)
        s.setTextFormat(text_format(sz, b))
        lg.setStyle(st, s)
    lay.addLayoutItem(lg)
    lg.attemptMove(QgsLayoutPoint(x, y))
    lg.adjustBoxSize()
    if w:
        lg.setResizeToContents(True)
    return lg


def add_scalebar(lay, m, x, y, seg_km=1.0, nseg=4):
    sb = QgsLayoutItemScaleBar(lay)
    sb.setStyle("Single Box")
    sb.setLinkedMap(m)
    sb.setUnits(QgsUnitTypes.DistanceKilometers)
    sb.setUnitLabel("km")
    sb.setUnitsPerSegment(seg_km)
    sb.setNumberOfSegments(nseg)
    sb.setNumberOfSegmentsLeft(0)
    sb.setHeight(1.8)
    sb.setTextFormat(text_format(6))
    lay.addLayoutItem(sb)
    sb.attemptMove(QgsLayoutPoint(x, y))
    sb.update()
    return sb


def add_north(lay, x, y, size=11):
    na = QgsLayoutItemPicture(lay)
    na.setPicturePath(":/images/north_arrows/layout_default_north_arrow.svg")
    lay.addLayoutItem(na)
    na.attemptMove(QgsLayoutPoint(x, y))
    na.attemptResize(QgsLayoutSize(size * 0.75, size))
    return na


def export(lay, stem):
    ex = QgsLayoutExporter(lay)
    s = QgsLayoutExporter.ImageExportSettings()
    s.dpi = DPI
    r = ex.exportToImage(str(C.MAPS / f"{stem}.png"), s)
    assert r == QgsLayoutExporter.Success, (stem, r)
    print("exported", stem)


def padded(rect, frac=0.03, ratio=None):
    r = QgsRectangle(rect)
    r.grow(max(r.width(), r.height()) * frac)
    if ratio:   # force the extent to the map frame aspect ratio
        cx, cy = r.center().x(), r.center().y()
        w, h = r.width(), r.height()
        if w / h < ratio:
            w = h * ratio
        else:
            h = w / ratio
        r = QgsRectangle(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
    return r


# =========================================================== the maps
MAP_X, MAP_Y, MAP_W, MAP_H = 9, 22, 196, 168
PANEL_X = 213


def standard(lay, layers, legend_layers, ext, seg_km=2, notes=None, legend_title="Legend"):
    m = add_map(lay, layers, padded(ext, 0.02, MAP_W / MAP_H), MAP_X, MAP_Y, MAP_W, MAP_H)
    add_north(lay, PANEL_X, 22)
    add_scalebar(lay, m, PANEL_X + 12, 27, seg_km, 3)
    add_legend(lay, m, legend_layers, PANEL_X, 40, legend_title)
    if notes:
        add_text(lay, notes, PANEL_X, 150, 6.3, False, "#333333", 78, 46)
    return m


def build_maps(L):
    catch_ext = L["catch"].extent()
    bv = QgsRectangle()
    for f in L["lakes"].getFeatures():
        if f["name"] in ("Bellandur Lake", "Varthur Lake"):
            bv.combineExtentWith(f.geometry().boundingBox())
    exports = []

    # 1 ── study area and lake network
    lay = new_layout("01 Study area and lake network")
    header(lay, "Study area: Varthur catchment and its lake network",
           "Koramangala–Challaghatta valley, south-east Bengaluru · catchment delineated from Copernicus GLO-30 at the Varthur Lake spill point", 1)
    m = standard(lay, [L["outlet"], L["lakes_lab"], L["corr"], L["roads"], L["catch"], L["mask"], L["hill"], L["dem"]],
                 [L["outlet"], L["lakes_lab"], L["corr"], L["roads"], L["catch"], L["dem"]], catch_ext,
                 notes=("Catchment area: 260 km² (DEM-derived). 53 OSM lakes ≥ 2 ha fall inside it; arrows show the "
                        "terrain-derived path from each lake's spill point to the next lake downstream. "
                        "Bellandur (315 ha) and Varthur (154 ha) are the terminal lakes of the system."))
    exports.append((lay, "01_study_area_lake_network"))

    # 2 ── terrain and drainage
    lay = new_layout("02 Terrain and drainage network")
    header(lay, "Terrain and terrain-derived drainage network",
           "Wang & Liu sink filling (QGIS) → D8 flow directions → flow accumulation; channels start at 0.27 km² contributing area", 2)
    standard(lay, [L["outlet"], L["lakes"], L["drain"], L["catch"], L["mask"], L["hill"], L["dem"]],
             [L["drain"], L["lakes"], L["catch"], L["dem"]], catch_ext,
             notes=("530 channel segments up to Strahler order 5. Elevation falls from ≈ 970 m on the "
                    "western ridge (Lalbagh / Jayanagar) to ≈ 860 m at Varthur. Copernicus GLO-30 is a surface "
                    "model, so buildings and trees add noise; paths are terrain estimates, not surveyed drains."))
    exports.append((lay, "02_terrain_drainage"))

    # 3 ── flow accumulation vs mapped drains
    lay = new_layout("03 Flow accumulation and mapped drains")
    header(lay, "Flow accumulation and comparison with mapped drains",
           "Contributing area per 30 m cell (log scale) with OpenStreetMap drains / streams overlaid", 3)
    standard(lay, [L["lakes"], L["osm_ww"], L["catch"], L["mask"], L["acc"]],
             [L["acc"], L["osm_ww"], L["lakes"], L["catch"]], catch_ext,
             notes=("Where the dark-blue accumulation lines are not shadowed by a pink mapped drain, the natural "
                    "flow path is either unmapped, carried in a covered drain, or diverted. This mismatch is one of "
                    "the six bottleneck criteria (Map 7)."))
    exports.append((lay, "03_flow_accumulation_vs_mapped_drains"))

    # 4 ── land cover multi-panel
    lay = new_layout("04 Land cover 2001-2026")
    header(lay, "Multi-temporal land cover, 2001–2026",
           "Landsat 7 / 5 / 8 surface reflectance, dry season (Feb–Mar), index rule set calibrated on ESA WorldCover 2021", 4)
    W_, H_ = 92, 82
    pos = [(9, 22), (104, 22), (199, 22), (9, 112), (104, 112)]
    ext = padded(catch_ext, 0.01, W_ / H_)
    for (x, y), yr in zip(pos, YEARS):
        m = add_map(lay, [L["catch"], L["mask"], L[f"lc{yr}"]], ext, x, y, W_, H_, grid=False)
        add_text(lay, str(yr), x + 2, y + 1.5, 11, True, "#111111")
    add_legend(lay, m, [L["lc2026"], L["catch"]], 202, 114, "Land cover")
    add_scalebar(lay, m, 202, 157, 2, 3)
    add_north(lay, 278, 112, 10)
    import csv as _csv
    rows = list(_csv.DictReader(open(C.TABLES / "landcover_area_catchment.csv")))
    txt = "Share of catchment (%)\nYear   Built   Veg.   Open   Water\n" + "\n".join(
        f"{r['year']}   {float(r['Built-up_pct']):5.1f}   {float(r['Vegetation_pct']):5.1f}   {float(r['Open land_pct']):5.1f}   {float(r['Water_pct']):4.1f}"
        for r in rows)
    add_text(lay, txt + "\nWhite patches in 2026 = cloud-masked pixels.", 202, 167, 6, False, "#222222", 90, 27)
    exports.append((lay, "04_landcover_2001_2026"))

    # 5 ── urbanisation epoch
    lay = new_layout("05 Urbanisation timing")
    header(lay, "When did the catchment urbanise?",
           "First epoch from which each 30 m pixel is continuously classified as built-up (temporal-consistency rule)", 5)
    standard(lay, [L["outlet"], L["corr"], L["lakes"], L["catch"], L["mask"], L["urb"], L["hill_light"]],
             [L["urb"], L["corr"], L["lakes"], L["catch"]], catch_ext,
             notes=("Built-up land grew from 58 km² (22 %) in 2001 to 144 km² (58 %) in 2026. The 2001–2011 "
                    "wave follows the Outer Ring Road / IT corridor around Bellandur; after 2016 growth pushes "
                    "south and east into the Varthur, Sarjapur and Begur sub-catchments."))
    exports.append((lay, "05_urbanisation_timing"))

    # 6 ── corridor conflicts (whole catchment)
    lay = new_layout("06 Corridor conflicts")
    header(lay, "Where terrain corridors meet development (RQ2)",
           "Each 100 m corridor segment typed by 2026 built-up share of its NGT buffer, road/rail crossings and presence of a mapped open drain", 6)
    standard(lay, [L["outlet"], L["conflict_wide"], L["lakes"], L["catch"], L["mask"], L["lc2026_faint"], L["hill_light"]],
             [L["conflict_wide"], L["lc2026_faint"], L["lakes"]], catch_ext,
             notes=("Of 112 km of lake-to-lake terrain corridor, 24 km are built over with no open drain mapped "
                    "(potential breaks) and 14 km are built-up reaches crossed by roads or rail (potential "
                    "constrictions). 978 road/rail crossings of the flow paths were found."))
    exports.append((lay, "06_corridor_conflicts"))

    # 6b ── Bellandur–Varthur zoom
    lay = new_layout("06b Bellandur–Varthur detail")
    header(lay, "Detail: Bellandur–Varthur reach",
           "Sentinel-2 (1 Feb 2026, 10 m) with NGT buffers, OSM buildings, crossings and segment conflict type", "6b")
    standard(lay, [L["outlet"], L["cross"], L["conflict"], L["bld"], L["corr_buf"], L["lake_buf"], L["roads"]] + ([L["s2"]] if "s2" in L else []),
             [L["conflict"], L["cross"], L["bld"], L["corr_buf"], L["lake_buf"], L["roads"]], padded(bv, 0.05), seg_km=0.5,
             notes=("The 4 km channel from the Bellandur spill point to Varthur carries runoff from 150 km². "
                    "Lake buffers (75 m) and drain buffers (NGT order of 4 May 2016) are shown against the "
                    "built fabric visible in 2026."))
    exports.append((lay, "06b_bellandur_varthur_detail"))

    # 7 ── bottleneck priority + site table
    lay = new_layout("07 Bottleneck priority and field-check sites")
    header(lay, "Ranked potential bottlenecks and field-check sites (RQ3–RQ4)",
           "Weighted overlay of six transparent criteria per 100 m segment; top 15 sites ≥ 400 m apart selected for field verification", 7)
    m = add_map(lay, [L["sites"], L["prio"], L["lakes"], L["catch"], L["mask"], L["roads"], L["hill_light"]],
                padded(catch_ext, 0.02, 150 / 168), 9, 22, 150, 168)
    add_north(lay, 163, 22, 10)
    add_scalebar(lay, m, 172, 26, 2, 3)
    add_legend(lay, m, [L["sites"], L["prio"], L["lakes"], L["roads"]], 163, 36, "Priority (score percentile)")
    add_text(lay, "Classes by score percentile: Very high ≥ P90 · High P75–90 · Moderate P50–75 · Low < P50.\nWeights: built-up 2026 0.30 · built-up gain 0.20 · crossings 0.15 · "
             "flow importance 0.15 · drain mismatch 0.10 · building overlap 0.10", 163, 101, 5.6, False, "#333333", 128, 10)
    tbl = QgsLayoutItemAttributeTable.create(lay)
    tbl.setVectorLayer(L["sites"])
    cols = []
    for fld, head in (("rank", "#"), ("score", "Score"), ("connection", "Lake connection (terrain corridor)"), ("lat", "Lat"),
                      ("lon", "Lon"), ("built_2026_pct", "Built %")):
        c = QgsLayoutTableColumn(head)
        c.setAttribute(fld if fld != "connection" else "left(regexp_replace(\"connection\", ' \\\\|.*', ''), 46)")
        cols.append(c)
    tbl.setColumns(cols)
    tbl.setMaximumNumberOfFeatures(15)
    tbl.setHeaderTextFormat(text_format(5.6, True))
    tbl.setContentTextFormat(text_format(5.3))
    tbl.setCellMargin(0.6)
    fr = QgsLayoutFrame(lay, tbl)
    fr.attemptMove(QgsLayoutPoint(163, 113))
    fr.attemptResize(QgsLayoutSize(128, 84))
    tbl.addFrame(fr)
    lay.addMultiFrame(tbl)
    exports.append((lay, "07_bottleneck_priority_sites"))

    # 8 ── connection scores
    lay = new_layout("08 Lake connection scores")
    header(lay, "Which lake connections look most narrowed or obstructed? (RQ3)",
           "Length-weighted mean bottleneck score of each lake-to-lake corridor; labels give the rank (1 = most obstructed)", 8)
    standard(lay, [L["outlet"], L["conn"], L["lakes_lab"], L["catch"], L["mask"], L["hill_light"]],
             [L["conn"], L["lakes_lab"], L["catch"]], catch_ext,
             notes=("Narrowing index = loss of non-built share in the corridor buffer, 2001→2026. The southern "
                    "chains feeding Bellandur via Begur and Chikka Begur, and the Gottigere–Hulimavu–Madiwala "
                    "chain, score highest; full table in outputs/tables/connection_scores.csv."))
    exports.append((lay, "08_lake_connection_scores"))

    for lay, stem in exports:
        export(lay, stem)
    return exports


# =========================================================== field-check atlas
def build_atlas(L):
    lay = new_layout("09 Field-check atlas")
    atlas = lay.atlas()
    atlas.setCoverageLayer(L["sites"])
    atlas.setEnabled(True)
    atlas.setFilenameExpression("'site_' || lpad(\"rank\", 2, '0')")
    atlas.setSortFeatures(True)
    atlas.setSortExpression("rank")
    band = QgsLayoutItemShape(lay)
    band.setSymbol(fill("#0b3c5d", "#0b3c5d", 0))
    lay.addLayoutItem(band)
    band.attemptMove(QgsLayoutPoint(0, 0))
    band.attemptResize(QgsLayoutSize(297, 17))
    add_text(lay, "Field-check site [% \"rank\" %] of 15  |  score [% format_number(\"score\", 3) %]  ([% \"priority\" %])",
             7, 2.5, 15, True, "white", 283, 8)
    add_text(lay, "[% \"connection\" %]", 7, 10.3, 8.5, False, "#d6e6f2", 283, 6)
    maps = []
    panels = ([("Sentinel-2, 1 Feb 2026 (10 m)", L["s2"])] if "s2" in L else []) + \
             [("Landsat 8, 12 Feb 2026 (30 m)", L["tc2026"]), ("Landsat 7, 3 Mar 2001 (30 m)", L["tc2001"])]
    x = 9
    use = [panels[0], panels[2]] if len(panels) == 3 else panels
    for title, base in use:
        lyrs = ([L["sites"], L["cross"], L["conflict"], L["corr_buf"], L["lake_buf"], L["bld"], L["roads_all"], base]
                if base is not L["tc2001"] else [L["sites"], L["conflict"], L["corr_buf"], L["lake_buf"], base])
        m = add_map(lay, lyrs, QgsRectangle(0, 0, 1, 1), x, 22, 108, 108, grid=False)
        m.setAtlasDriven(True)
        m.setAtlasScalingMode(QgsLayoutItemMap.Fixed)
        m.setScale(9000)
        add_text(lay, title, x + 1.5, 23.5, 7, True, "#ffffff")
        maps.append(m)
        x += 112
    add_scalebar(lay, maps[0], 9, 132, 0.1, 3)
    add_north(lay, 110, 131, 8)
    add_legend(lay, maps[0], [L["sites"], L["conflict"], L["cross"], L["corr_buf"], L["lake_buf"], L["bld"], L["roads_all"]],
               236, 22, "Legend", size=5.6)
    fields = ("<b>Location:</b> [% \"lat\" %] N, [% \"lon\" %] E<br>"
              "<b>Conflict type:</b> [% \"conflict_type\" %]<br>"
              "<b>Upstream area:</b> [% \"upstream_km2\" %] km² · Strahler order [% \"strahler\" %] · NGT buffer [% \"ngt_buffer_m\" %] m<br>"
              "<b>Built-up share of buffer:</b> [% \"built_2001_pct\" %] % (2001) → [% \"built_2026_pct\" %] % (2026)<br>"
              "<b>Road/rail crossings:</b> [% \"crossings\" %] [% CASE WHEN \"crossing_roads\" <> '' THEN '(' || \"crossing_roads\" || ')' ELSE '' END %]<br>"
              "<b>Distance to nearest mapped drain:</b> [% \"drain_dist_m\" %] m · <b>building cover:</b> [% \"bldg_cover_pct\" %] %<br>"
              "<b>Main drivers:</b> [% \"drivers\" %]<br>"
              "<b>Suggested field check:</b> [% \"field_check\" %]")
    add_text(lay, fields, 9, 143, 8, False, "#1a1a1a", 280, 46, html=True)
    add_text(lay, "Terrain-derived path: may not capture culverts, covered or engineered drains. Listed as a *potential* "
             "bottleneck until verified on the ground. Map scale 1:9 000.", 9, 190, 6.5, False, "#7a0000", 280, 6, italic=True)
    add_text(lay, CREDIT, 9, 199.5, 5.4, False, "#777777", 283, 4)
    add_text(lay, "Bellandur–Varthur lake connectivity study  ·  " + AUTHORS, 9, 203.5, 6.2, False, "#555555", 220, 4)

    s = QgsLayoutExporter.PdfExportSettings()
    s.dpi = 200
    s.rasterizeWholeImage = False
    res, err = QgsLayoutExporter.exportToPdf(atlas, str(C.MAPS / "09_field_check_atlas.pdf"), s)
    assert res == QgsLayoutExporter.Success, err
    si = QgsLayoutExporter.ImageExportSettings()
    si.dpi = 130
    (C.MAPS / "atlas").mkdir(exist_ok=True)
    res, err = QgsLayoutExporter.exportToImage(atlas, str(C.MAPS / "atlas" / "site"), "png", si)
    assert res == QgsLayoutExporter.Success, err
    print("atlas exported")


def export_pdfs(exports):
    """Vector PDF of every thematic layout (merged into a map book by 09_report.py)."""
    s = QgsLayoutExporter.PdfExportSettings()
    s.dpi = 220
    (C.MAPS / "pdf").mkdir(exist_ok=True)
    for lay, stem in exports:
        assert QgsLayoutExporter(lay).exportToPdf(str(C.MAPS / "pdf" / f"{stem}.pdf"), s) == QgsLayoutExporter.Success


def strip_absolute_paths(qgz):
    """Layout items keep an absolute fallback path to their source layer; make it
    relative so the project is portable and carries no local user paths."""
    import zipfile
    tmp = qgz.with_suffix(".tmp")
    with zipfile.ZipFile(qgz) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename.endswith(".qgs"):
                data = data.replace((str(C.ROOT) + "/").encode(), b"./")
            zout.writestr(item, data)
    tmp.replace(qgz)


def main():
    prepare_extra_data()
    P.clear()
    P.setCrs(CRS)
    P.setTitle("Bellandur–Varthur lake connectivity study")
    L = build_layers()
    exports = build_maps(L)
    build_atlas(L)
    export_pdfs(exports)
    P.setFileName(str(PROJECT_FILE))
    P.writeEntry("Paths", "/Absolute", False)
    assert P.write(str(PROJECT_FILE)), "could not save project"
    strip_absolute_paths(PROJECT_FILE)
    print("project saved ->", PROJECT_FILE)


if __name__ == "__main__":
    main()
