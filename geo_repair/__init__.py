"""geo-repair: automatic detection and repair of geospatial data issues."""

from geo_repair.version import __version__
from geo_repair.core import GeoRepair, RepairEngine
from geo_repair.report import RepairReport, RepairDiff

__all__ = [
    "__version__",
    "GeoRepair",
    "RepairEngine",
    "RepairReport",
    "RepairDiff",
]
