"""Start a headless QGIS application with the Processing framework loaded.

Import this first in every standalone PyQGIS script:

    from qgis_env import qgs, processing
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import QgsApplication  # noqa: E402

_prefix = os.environ.get("QGIS_PREFIX_PATH")
if _prefix:
    QgsApplication.setPrefixPath(_prefix, True)
qgs = QgsApplication([], False)
qgs.initQgis()

# The Processing plugin lives in the QGIS python/plugins folder
_plugins = os.path.join(QgsApplication.pkgDataPath(), "python", "plugins")
if _plugins not in sys.path:
    sys.path.append(_plugins)

import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402
from qgis.analysis import QgsNativeAlgorithms  # noqa: E402

Processing.initialize()
if not QgsApplication.processingRegistry().providerById("native"):
    QgsApplication.processingRegistry().addProvider(QgsNativeAlgorithms())

