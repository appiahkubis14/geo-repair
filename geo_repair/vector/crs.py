"""CRS detection and repair for vector data."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Optional

from pyproj import CRS

if TYPE_CHECKING:
    import geopandas as gpd

logger = logging.getLogger(__name__)

# Bounding boxes for known regions — used in auto-detection
_EPSG_BOUNDS: list[tuple[int, float, float, float, float]] = [
    # EPSG, minx, miny, maxx, maxy
    (4326,   -180, -90,   180,  90),    # WGS84 degrees
    (32631,  166022, 0, 833978, 9329005),  # UTM 31N (m)
    (3857,   -20026376, -20048966, 20026376, 20048966),  # Web Mercator
]

# Common geographic CRS to try when bounds are degree-like
_GEO_CANDIDATES = ["EPSG:4326", "EPSG:4269", "EPSG:4230"]


def autodetect_crs_from_bounds(
    minx: float, miny: float, maxx: float, maxy: float
) -> Optional[str]:
    """Guess a CRS from bounding-box coordinates.

    Returns the most likely EPSG code as a string (e.g. ``"EPSG:4326"``)
    or ``None`` if no confident match is found.
    """
    # Geographic degree-range check
    if -180 <= minx <= 180 and -90 <= miny <= 90 and -180 <= maxx <= 180 and maxy <= 90:
        return "EPSG:4326"

    # Web Mercator / metric range
    if abs(minx) > 20_000 or abs(miny) > 20_000:
        if abs(minx) < 21_000_000 and abs(miny) < 21_000_000:
            return "EPSG:3857"

    # UTM-like metric bounds (positive quadrant, 6-digit easting)
    if 100_000 <= minx <= 900_000 and 0 <= miny <= 10_000_000:
        return "EPSG:32632"  # UTM 32N as a reasonable fallback

    return None


def assign_crs_vector(
    gdf: "gpd.GeoDataFrame",
    crs: str = "EPSG:4326",
) -> tuple["gpd.GeoDataFrame", str]:
    """Assign a CRS to a GeoDataFrame that has none.

    If *crs* is ``"auto"``, attempt to auto-detect from bounds.

    Args:
        gdf: Input GeoDataFrame with no CRS.
        crs: Target CRS string or ``"auto"``.

    Returns:
        (gdf_with_crs, assigned_crs_string) tuple.
    """
    if gdf.crs is not None:
        return gdf, str(gdf.crs)

    if crs == "auto":
        if len(gdf) > 0:
            bounds = gdf.total_bounds
            detected = autodetect_crs_from_bounds(*bounds)
            crs = detected or "EPSG:4326"
        else:
            crs = "EPSG:4326"

    gdf = gdf.set_crs(crs)
    logger.info("assign_crs_vector: assigned %s", crs)
    return gdf, crs


def reassign_crs_vector(
    gdf: "gpd.GeoDataFrame",
    target_crs: str = "EPSG:4326",
) -> tuple["gpd.GeoDataFrame", str, str]:
    """Re-assign (not reproject) CRS when current CRS is detected as wrong.

    Args:
        gdf: Input GeoDataFrame with an incorrect CRS.
        target_crs: The CRS to assign in-place.

    Returns:
        (gdf_with_new_crs, old_crs, new_crs) tuple.
    """
    old_crs = str(gdf.crs) if gdf.crs else "none"
    gdf = gdf.set_crs(target_crs, allow_override=True)
    logger.info("reassign_crs_vector: %s → %s", old_crs, target_crs)
    return gdf, old_crs, target_crs
