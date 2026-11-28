"""Shared configuration for the Bellandur–Varthur lake-connectivity study.

Every script imports this module so that paths, the study extent, the
coordinate reference system and the analysis parameters live in one place.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
WORK = ROOT / "data" / "work"          # scratch, git-ignored
PROC = ROOT / "data" / "processed"     # analysis outputs kept in the repo
OUT = ROOT / "outputs"
MAPS = OUT / "maps"
TABLES = OUT / "tables"
FIGS = OUT / "figures"
for _d in (RAW, WORK, PROC, MAPS, TABLES, FIGS):
    _d.mkdir(parents=True, exist_ok=True)

GPKG = PROC / "lake_connectivity.gpkg"  # single GeoPackage holding all vector outputs

# ---------------------------------------------------------------------------
# Study extent (WGS84) – deliberately larger than the Varthur catchment so the
# watershed is never clipped by the DEM edge.
# ---------------------------------------------------------------------------
AOI_WGS84 = dict(xmin=77.45, ymin=12.80, xmax=77.85, ymax=13.08)
CRS = "EPSG:32643"          # WGS 84 / UTM zone 43N (native Landsat grid here)
PIXEL = 30                  # analysis resolution in metres

# Outlet of the system: the spill point of Varthur Lake, i.e. the cell of the
# OSM lake polygon with the largest flow accumulation (see 02_hydrology.py).
OUTLET_LAKE_NAME = "Varthur Lake"

# ---------------------------------------------------------------------------
# Multi-temporal Landsat Collection 2 Level-2 scenes (WRS-2 path 144 / row 51)
# All are dry-season (Feb–Mar), 0–0.1 % scene cloud cover.
# ---------------------------------------------------------------------------
EPOCHS = {
    2001: "LE07_L2SP_144051_20010303_02_T1",   # Landsat 7 ETM+ (pre SLC-off)
    2011: "LT05_L2SP_144051_20110307_02_T1",   # Landsat 5 TM
    2016: "LC08_L2SP_144051_20160320_02_T1",   # Landsat 8 OLI
    2021: "LC08_L2SP_144051_20210302_02_T1",   # Landsat 8 OLI (validation epoch)
    2026: "LC08_L2SP_144051_20260212_02_T1",   # Landsat 8 OLI
}
# Planetary Computer common-name asset keys work for TM, ETM+ and OLI alike
BANDS = ["blue", "green", "red", "nir08", "swir16", "swir22", "qa_pixel"]
SR_SCALE, SR_OFFSET = 0.0000275, -0.2

# ---------------------------------------------------------------------------
# Land-cover rule set (surface-reflectance indices), applied in this order:
#   1 Water       MNDWI > t_water and NDVI < 0.30
#   2 Vegetation  NDVI  > t_veg
#   3 Built-up    MNDWI > t_mndwi_built and SWIR-ratio < t_swir_built
#   4 Open land   everything else (dry grass, fallow, bare soil)
# where SWIR-ratio = (SWIR1-SWIR2)/(SWIR1+SWIR2).
# The four thresholds are grid-searched in 04_landcover.py on a calibration
# half of ESA WorldCover 2021 reference points; the other half is kept for an
# independent accuracy assessment. The values below are the search ranges.
# ---------------------------------------------------------------------------
GRID_T_WATER = [-0.10, -0.05, 0.0, 0.05, 0.10, 0.15]
GRID_T_VEG = [0.26, 0.28, 0.30, 0.32, 0.34, 0.36, 0.38, 0.40]
GRID_T_MNDWI_BUILT = [-0.46, -0.44, -0.42, -0.40, -0.38, -0.36, -0.34]
GRID_T_SWIR_BUILT = [0.08, 0.10, 0.12, 0.14, 0.16, 0.18]
LC_CLASSES = {1: "Water", 2: "Vegetation", 3: "Built-up", 4: "Open land"}

# ---------------------------------------------------------------------------
# Hydrology
# ---------------------------------------------------------------------------
STREAM_THRESHOLD_CELLS = 300        # ~0.27 km² contributing area -> channel
MIN_LAKE_HA = 2.0                   # lakes smaller than this are ignored
# Buffer widths (m) from the National Green Tribunal order (O.A. 222/2014,
# 4 May 2016) for Bengaluru: lakes 75 m, primary drains 50 m, secondary 35 m,
# tertiary 25 m. Applied to the terrain-derived corridors by stream order.
NGT_BUFFER = {"lake": 75, "primary": 50, "secondary": 35, "tertiary": 25}

# ---------------------------------------------------------------------------
# Bottleneck weighted overlay (weights sum to 1)
# ---------------------------------------------------------------------------
SEGMENT_LENGTH = 100   # corridor is cut into 100 m analysis segments
WEIGHTS = {
    "builtup_now": 0.30,     # share of buffer that is built-up in 2026
    "builtup_gain": 0.20,    # increase in built-up share 2001 -> 2026
    "crossings": 0.15,       # road / rail crossings of the flow path
    "flow_importance": 0.15, # log flow accumulation (how much water it must carry)
    "drain_mismatch": 0.10,  # terrain path far from any mapped open drain
    "building_overlap": 0.10,# OSM building footprint cover inside buffer
}
TOP_N_SITES = 15
SITE_MIN_SPACING = 400   # m between reported field-check sites
