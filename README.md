# Bellandur–Varthur Lake Connectivity Study

**Mapping disruption of natural drainage pathways and lake connectivity in the Bellandur–Varthur system, Bengaluru, using multi-temporal remote sensing and GIS (QGIS).**

Ishaan Sodhi (IMT2023090) · Ivan Bhargawa (IMT2023022) · Swayam Kotecha (IMT2023615)

![Bottleneck priority map](outputs/maps/07_bottleneck_priority_sites.png)

## Problem

Bengaluru's lakes were once linked by valley channels that passed runoff from one tank to the next. This project asks whether land-cover change and urban development around the Bellandur–Varthur system coincide with potential breaks or constrictions in the terrain corridors that connect its lakes. It then ranks candidate bottlenecks for field inspection. It does not claim to verify the condition of covered or engineered drains. The full brief is in [`docs/Project_Proposal.pdf`](docs/Project_Proposal.pdf).

## Key results

| | |
|---|---|
| Catchment (DEM-derived, Varthur spill point) | **260 km²**, 53 lakes ≥ 2 ha, 52 lake-to-lake terrain corridors (112 km) |
| Land-cover accuracy (independent hold-out vs ESA WorldCover 2021) | **80 %** overall accuracy, κ 0.70 (water / pervious / built-up); built-up user's accuracy 91 % |
| **RQ1** Built-up share, 2001 → 2026 | catchment **22 % → 58 %**; corridor buffers **18 % → 59 %** (valley floors urbanised faster) |
| **RQ2** Corridor conflicts | **24 km** potential breaks (built over, no open drain mapped), **14 km** potential constrictions, 978 road/rail crossings |
| **RQ3** Most obstructed connections | southern feeders of Bellandur: Begur → Bellandur, Chikka Begur → Bellandur, Gottigere → Hulimavu → Madiwala; ranking robust to weights (Spearman ρ 0.93–0.99) |
| **RQ4** Field verification | 15 ranked sites, each with an atlas page ([`09_field_check_atlas.pdf`](outputs/maps/09_field_check_atlas.pdf)) |

All conflicts are reported as **potential** bottlenecks. DEM-derived paths cannot see culverts, underground drains or engineered storm-water infrastructure.

## Deliverables

| Deliverable | File |
|---|---|
| Final report (PDF) | [`docs/Final_Report.pdf`](docs/Final_Report.pdf) |
| Presentation (PowerPoint) | [`docs/Presentation.pptx`](docs/Presentation.pptx) |
| QGIS project (all layers styled, 9 print layouts + atlas stored inside) | [`Bellandur_Varthur_Lake_Connectivity.qgz`](Bellandur_Varthur_Lake_Connectivity.qgz) |
| Map book (all maps + atlas, 24 pages) | [`outputs/maps/Map_Book.pdf`](outputs/maps/Map_Book.pdf) |
| Catchment and lake-network map | [`01_study_area_lake_network.png`](outputs/maps/01_study_area_lake_network.png) |
| Terrain and drainage / flow accumulation maps | [`02_terrain_drainage.png`](outputs/maps/02_terrain_drainage.png), [`03_flow_accumulation_vs_mapped_drains.png`](outputs/maps/03_flow_accumulation_vs_mapped_drains.png) |
| Multi-year land-cover change maps | [`04_landcover_2001_2026.png`](outputs/maps/04_landcover_2001_2026.png), [`05_urbanisation_timing.png`](outputs/maps/05_urbanisation_timing.png) |
| Overlay of corridor conflicts | [`06_corridor_conflicts.png`](outputs/maps/06_corridor_conflicts.png), [`06b_bellandur_varthur_detail.png`](outputs/maps/06b_bellandur_varthur_detail.png) |
| Ranked priority map + field-check sites | [`07_bottleneck_priority_sites.png`](outputs/maps/07_bottleneck_priority_sites.png), [`08_lake_connection_scores.png`](outputs/maps/08_lake_connection_scores.png) |
| Field-check atlas (one page per site) | [`outputs/maps/09_field_check_atlas.pdf`](outputs/maps/09_field_check_atlas.pdf) |
| GIS data (GeoPackage + rasters) | [`data/processed/`](data/processed) |
| Result tables (CSV) | [`outputs/tables/`](outputs/tables) |
| Charts | [`outputs/figures/`](outputs/figures) |

## Methods in brief

1. **Terrain hydrology.** Copernicus GLO-30 DEM → QGIS *Fill sinks (Wang & Liu)* with D8 flow directions → flow accumulation → catchment at the Varthur Lake spill point → Strahler-ordered channel network.
2. **Lake corridors.** OSM lakes ≥ 2 ha. From each lake's outlet (highest-accumulation cell) the D8 path is traced to the next lake downstream. Corridors are cut into 100 m segments with NGT (2016) buffer widths of 25, 35 or 50 m.
3. **Land cover.** Five dry-season Landsat C2 L2 epochs (2001, 2011, 2016, 2021, 2026). NDVI / MNDWI / SWIR-ratio rules with thresholds grid-searched on a 1 km checkerboard calibration half of ESA WorldCover 2021, and accuracy assessed on the other half. A temporal-consistency rule treats urbanisation as irreversible.
4. **Overlay.** QGIS *zonal histogram*, *line intersections*, *intersection* and *join by nearest* give six criteria per segment: built-up 2026, built-up gain, road/rail crossings, flow importance, distance to the nearest mapped drain, and building cover.
5. **Ranking.** Weighted overlay (weights in [`scripts/config.py`](scripts/config.py)), percentile priority classes, greedy selection of 15 sites ≥ 400 m apart, per-connection narrowing index, and a sensitivity test under nine alternative weightings.

## Repository layout

```
scripts/            analysis pipeline (run_all.sh runs everything)
  config.py         paths, study extent, epochs, thresholds, weights
  01_download_data.py        DEM, Landsat, WorldCover, Sentinel-2, OSM
  02_hydrology.py            sink filling, D8, accumulation, catchment, network
  03_lakes_corridors.py      lakes, outlets, lake-to-lake corridors, segments
  04_landcover.py            classification, calibration, validation, change
  05_conflicts.py            buffers, crossings, zonal stats, buildings, drains
  06_bottlenecks.py          weighted overlay, sites, connections, sensitivity
  07_qgis_project_maps.py    QGIS project, print layouts, atlas, PNG/PDF export
  08_charts.py               report charts
  09_report.py               report PDF + map book
  10_slides.py               PowerPoint deck
data/processed/     GeoPackage (all vector layers) and result rasters
outputs/maps|figures|tables  exported deliverables
docs/               proposal, final report, presentation
```

## Reproducing

1. Install **QGIS 3.44 LTR**. The scripts use its bundled Python, GDAL and Processing framework (macOS path `/Applications/QGIS-LTR.app`; set `QGIS_APP` to override).
2. For the report and slides: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`. Printing the PDF uses Google Chrome.
3. Run `bash scripts/run_all.sh`. Raw downloads (about 240 MB) go to the git-ignored `data/raw/`. Everything else is regenerated.
4. Open `Bellandur_Varthur_Lake_Connectivity.qgz` in QGIS to explore the layers, layouts and atlas.

## Data sources and credits

Copernicus DEM GLO-30 © DLR e.V. 2010–2014 and © Airbus Defence and Space GmbH 2014–2018, provided under COPERNICUS by the EU and ESA · Landsat Collection 2 Level-2 courtesy of the U.S. Geological Survey · Sentinel-2 © ESA / Copernicus · ESA WorldCover 2021 v200 (CC BY 4.0) · © OpenStreetMap contributors (ODbL). Landsat, WorldCover and Sentinel-2 were accessed through the Microsoft Planetary Computer STAC API.

## Limitations

DEM flow paths are terrain estimates from a surface model. 30 m land cover under-maps leafy built-up areas. Sensors differ across epochs. OSM completeness varies. NGT buffer widths are used as analytical references, not current legal setbacks. See section 6 of the report.
