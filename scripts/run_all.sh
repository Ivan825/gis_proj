#!/usr/bin/env bash
# Run the full pipeline.
#   Steps 01–08 use the Python interpreter bundled with QGIS (PyQGIS + GDAL).
#   Steps 09–10 (report PDF, map book, slides) use a normal Python with
#   requirements.txt installed (default: .venv in the repository root).
# Usage:  bash scripts/run_all.sh            (all steps)
#         bash scripts/run_all.sh 04 05      (selected steps)
set -euo pipefail
ulimit -n 4096 2>/dev/null || true
QGIS_APP="${QGIS_APP:-/Applications/QGIS-LTR.app}"
QGIS_PY="$QGIS_APP/Contents/MacOS/python"
export QT_QPA_PLATFORM=offscreen
export PROJ_DATA="$QGIS_APP/Contents/Resources/qgis/proj"
export GDAL_DATA="$QGIS_APP/Contents/Resources/qgis/gdal"
cd "$(dirname "$0")"
REPORT_PY="${REPORT_PY:-../.venv/bin/python}"
STEPS=("$@")
[ ${#STEPS[@]} -eq 0 ] && STEPS=(01 02 03 04 05 06 07 08 09 10)
for s in "${STEPS[@]}"; do
  f=$(ls ${s}_*.py | head -1)
  echo "=== $f ==="
  case "$s" in
    09|10) "$REPORT_PY" "$f" ;;
    *)     "$QGIS_PY" "$f" ;;
  esac
done
