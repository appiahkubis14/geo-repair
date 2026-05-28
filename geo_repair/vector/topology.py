"""Topology repair functions for vector polygon data."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import geopandas as gpd

logger = logging.getLogger(__name__)


def fix_topology_overlaps(
    gdf: "gpd.GeoDataFrame",
) -> tuple["gpd.GeoDataFrame", int]:
    """Resolve polygon overlaps by clipping subsequent features against earlier ones.

    Uses a sequential erase approach: for each feature, subtract all
    previously processed features to eliminate overlaps.

    Args:
        gdf: Input GeoDataFrame with overlapping polygons.

    Returns:
        (repaired_gdf, overlap_pairs_resolved) tuple.
    """
    import geopandas as gpd_mod
    from shapely.ops import unary_union

    poly_types = {"Polygon", "MultiPolygon"}
    if not gdf.geometry.geom_type.isin(poly_types).any():
        return gdf, 0

    rows   = []
    unions = []
    count  = 0

    for idx, row in gdf.iterrows():
        geom = row.geometry
        if geom is None or geom.is_empty:
            rows.append(row)
            continue

        if unions:
            cumulative = unary_union(unions)
            overlap    = geom.intersection(cumulative)
            if not overlap.is_empty:
                geom  = geom.difference(cumulative)
                count += 1

        unions.append(geom)
        row = row.copy()
        row["geometry"] = geom
        rows.append(row)

    if count == 0:
        return gdf, 0

    result = gpd_mod.GeoDataFrame(rows, crs=gdf.crs).reset_index(drop=True)
    logger.info("fix_topology_overlaps: resolved %d overlap(s)", count)
    return result, count


def remove_slivers(
    gdf: "gpd.GeoDataFrame",
    perimeter_area_ratio: float = 500.0,
) -> tuple["gpd.GeoDataFrame", int]:
    """Remove sliver polygons identified by a high perimeter-to-area ratio.

    Args:
        gdf: Input GeoDataFrame.
        perimeter_area_ratio: Threshold for sliver detection.

    Returns:
        (filtered_gdf, count_removed) tuple.
    """
    poly_mask = gdf.geometry.geom_type.isin(["Polygon", "MultiPolygon"])
    if not poly_mask.any():
        return gdf, 0

    area = gdf.geometry.area
    perim = gdf.geometry.length
    ratio = (perim / area.replace(0, float("nan"))).fillna(float("inf"))
    sliver_mask = poly_mask & (ratio > perimeter_area_ratio)
    count = int(sliver_mask.sum())

    if count == 0:
        return gdf, 0

    gdf = gdf[~sliver_mask].copy().reset_index(drop=True)
    logger.info("remove_slivers: removed %d sliver(s)", count)
    return gdf, count


def snap_to_grid(
    gdf: "gpd.GeoDataFrame",
    precision: float = 1e-6,
) -> tuple["gpd.GeoDataFrame", int]:
    """Snap vertices to a coordinate grid to eliminate micro-gaps from floating point.

    Args:
        gdf: Input GeoDataFrame.
        precision: Grid cell size in CRS units.

    Returns:
        (snapped_gdf, features_affected) tuple.
    """
    from shapely.set_operations import snap  # not always available; try alternative
    from shapely import set_precision

    try:
        gdf = gdf.copy()
        gdf["geometry"] = gdf.geometry.apply(
            lambda g: set_precision(g, grid_size=precision) if g is not None else g
        )
        count = len(gdf)
        logger.info("snap_to_grid: snapped %d features to grid %.2e", count, precision)
        return gdf, count
    except Exception as exc:
        logger.warning("snap_to_grid: set_precision unavailable (%s), skipping", exc)
        return gdf, 0
