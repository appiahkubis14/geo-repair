"""Geometry repair functions for vector data."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import geopandas as gpd

logger = logging.getLogger(__name__)


def fix_invalid_geometries(gdf: "gpd.GeoDataFrame") -> tuple["gpd.GeoDataFrame", int]:
    """Repair invalid geometries using shapely make_valid / buffer(0).

    Args:
        gdf: Input GeoDataFrame.

    Returns:
        (repaired_gdf, count_fixed) tuple.
    """
    from shapely.validation import make_valid

    invalid_mask = ~gdf.geometry.is_valid & ~gdf.geometry.is_empty
    count = int(invalid_mask.sum())
    if count == 0:
        return gdf, 0

    def _repair(geom):
        if geom is None or geom.is_empty:
            return geom
        if geom.is_valid:
            return geom
        try:
            fixed = make_valid(geom)
            return fixed
        except Exception:
            try:
                return geom.buffer(0)
            except Exception:
                return geom

    gdf = gdf.copy()
    gdf.loc[invalid_mask, "geometry"] = gdf.loc[invalid_mask, "geometry"].apply(_repair)
    logger.info("fix_invalid_geometries: repaired %d geometries", count)
    return gdf, count


def fix_empty_geometries(gdf: "gpd.GeoDataFrame") -> tuple["gpd.GeoDataFrame", int]:
    """Remove features with empty or null geometries.

    Args:
        gdf: Input GeoDataFrame.

    Returns:
        (cleaned_gdf, count_removed) tuple.
    """
    empty_mask = gdf.geometry.is_empty | gdf.geometry.isna()
    count = int(empty_mask.sum())
    if count == 0:
        return gdf, 0

    gdf = gdf[~empty_mask].copy().reset_index(drop=True)
    logger.info("fix_empty_geometries: removed %d empty/null rows", count)
    return gdf, count


def fix_unclosed_rings(gdf: "gpd.GeoDataFrame") -> tuple["gpd.GeoDataFrame", int]:
    """Close unclosed exterior and interior rings.

    Args:
        gdf: Input GeoDataFrame.

    Returns:
        (repaired_gdf, count_fixed) tuple.
    """
    from shapely.geometry import LinearRing, MultiPolygon, Polygon

    def _close_ring(ring) -> LinearRing:
        coords = list(ring.coords)
        if coords[0] != coords[-1]:
            coords.append(coords[0])
        return LinearRing(coords)

    def _close_poly(poly: Polygon) -> Polygon:
        exterior = _close_ring(poly.exterior)
        interiors = [_close_ring(r) for r in poly.interiors]
        return Polygon(exterior, interiors)

    def _close_geom(geom):
        if geom is None or geom.is_empty:
            return geom
        if geom.geom_type == "Polygon":
            return _close_poly(geom)
        if geom.geom_type == "MultiPolygon":
            return MultiPolygon([_close_poly(p) for p in geom.geoms])
        return geom

    poly_types = {"Polygon", "MultiPolygon"}
    needs_fix = gdf.geometry.apply(
        lambda g: g is not None and g.geom_type in poly_types and not g.is_empty
    )
    count = int(needs_fix.sum())
    if count == 0:
        return gdf, 0

    gdf = gdf.copy()
    gdf.loc[needs_fix, "geometry"] = gdf.loc[needs_fix, "geometry"].apply(_close_geom)
    logger.info("fix_unclosed_rings: processed %d polygons", count)
    return gdf, count


def fix_winding_order(gdf: "gpd.GeoDataFrame") -> tuple["gpd.GeoDataFrame", int]:
    """Normalise ring orientation: exterior CCW, holes CW (OGC standard).

    Args:
        gdf: Input GeoDataFrame.

    Returns:
        (repaired_gdf, count_fixed) tuple.
    """
    from shapely.geometry import MultiPolygon, Polygon
    from shapely.ops import orient

    def _orient_geom(geom):
        if geom is None or geom.is_empty:
            return geom
        if geom.geom_type in ("Polygon", "MultiPolygon"):
            return orient(geom, sign=1.0)  # CCW exterior = positive area
        return geom

    poly_types = {"Polygon", "MultiPolygon"}
    needs_fix = gdf.geometry.apply(
        lambda g: g is not None and not g.is_empty and g.geom_type in poly_types
    )
    count = int(needs_fix.sum())
    if count == 0:
        return gdf, 0

    gdf = gdf.copy()
    gdf.loc[needs_fix, "geometry"] = gdf.loc[needs_fix, "geometry"].apply(_orient_geom)
    logger.info("fix_winding_order: oriented %d polygons", count)
    return gdf, count


def fix_small_features(
    gdf: "gpd.GeoDataFrame",
    area_threshold_m2: float = 1.0,
) -> tuple["gpd.GeoDataFrame", int]:
    """Remove polygon features below *area_threshold_m2* square metres.

    Args:
        gdf: Input GeoDataFrame.
        area_threshold_m2: Minimum allowed area in m².

    Returns:
        (filtered_gdf, count_removed) tuple.
    """
    poly_types = {"Polygon", "MultiPolygon"}
    has_polys = gdf.geometry.apply(
        lambda g: g is not None and not g.is_empty and g.geom_type in poly_types
    )
    if not has_polys.any():
        return gdf, 0

    try:
        gdf_m = gdf.to_crs("EPSG:6933") if gdf.crs else gdf
    except Exception:
        gdf_m = gdf

    small = (
        has_polys &
        gdf_m.geometry.apply(
            lambda g: g is not None and not g.is_empty and g.area < area_threshold_m2
        )
    )
    count = int(small.sum())
    if count == 0:
        return gdf, 0

    gdf = gdf[~small].copy().reset_index(drop=True)
    logger.info("fix_small_features: removed %d features below %.2f m²", count, area_threshold_m2)
    return gdf, count


def remove_duplicate_features(gdf: "gpd.GeoDataFrame") -> tuple["gpd.GeoDataFrame", int]:
    """Remove exact duplicate features (same geometry + attributes).

    Args:
        gdf: Input GeoDataFrame.

    Returns:
        (deduplicated_gdf, count_removed) tuple.
    """
    before = len(gdf)
    gdf = gdf.copy()
    gdf["_geom_wkt"] = gdf.geometry.apply(
        lambda g: g.wkt if g is not None and not g.is_empty else ""
    )
    data_cols = [c for c in gdf.columns if c not in ("geometry", "_geom_wkt")]
    gdf = gdf.drop_duplicates(subset=["_geom_wkt"] + data_cols).reset_index(drop=True)
    gdf.drop(columns=["_geom_wkt"], inplace=True)
    count = before - len(gdf)
    if count > 0:
        logger.info("remove_duplicate_features: removed %d duplicates", count)
    return gdf, count
