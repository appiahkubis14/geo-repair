"""Raster CRS and metadata repair."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.transform import from_bounds

logger = logging.getLogger(__name__)


def assign_crs_raster(
    src_path: str | Path,
    dst_path: str | Path,
    crs: str = "EPSG:4326",
) -> str:
    """Write a copy of *src_path* with *crs* assigned.

    Args:
        src_path: Input raster (no CRS).
        dst_path: Output path.
        crs: Target CRS string.

    Returns:
        String representation of the assigned CRS.
    """
    with rasterio.open(src_path) as src:
        profile = src.profile.copy()
        profile["crs"] = CRS.from_user_input(crs)
        data = src.read()

    with rasterio.open(dst_path, "w", **profile) as dst:
        dst.write(data)

    logger.info("assign_crs_raster: %s → %s with %s", src_path, dst_path, crs)
    return str(CRS.from_user_input(crs))


def rebuild_geotransform(
    src_path: str | Path,
    dst_path: str | Path,
    bounds: tuple[float, float, float, float] | None = None,
    crs: str = "EPSG:4326",
) -> None:
    """Rebuild a raster's geotransform from known extent bounds.

    Args:
        src_path: Input raster with missing/identity transform.
        dst_path: Output path.
        bounds: (minx, miny, maxx, maxy) in the target CRS.
                If None, defaults to world extent for EPSG:4326.
        crs: CRS to assign alongside the transform.
    """
    if bounds is None:
        bounds = (-180.0, -90.0, 180.0, 90.0)

    with rasterio.open(src_path) as src:
        width, height = src.width, src.height
        profile = src.profile.copy()
        data    = src.read()

    transform = from_bounds(*bounds, width=width, height=height)
    profile.update({"transform": transform, "crs": CRS.from_user_input(crs)})

    with rasterio.open(dst_path, "w", **profile) as dst:
        dst.write(data)

    logger.info("rebuild_geotransform: bounds=%s, crs=%s → %s", bounds, crs, dst_path)


def build_overviews(
    path: str | Path,
    levels: list[int] | None = None,
    resampling: str = "average",
) -> None:
    """Build overview (pyramid) levels for *path* in-place.

    Args:
        path: Raster file to update.
        levels: Overview decimation levels (default [2, 4, 8, 16, 32]).
        resampling: Resampling method name (e.g. 'average', 'nearest').
    """
    from rasterio.enums import Resampling

    levels    = levels or [2, 4, 8, 16, 32]
    resamp    = Resampling[resampling]

    with rasterio.open(path, "r+") as ds:
        ds.build_overviews(levels, resamp)
        ds.update_tags(ns="rio_overview", resampling=resampling)

    logger.info("build_overviews: built levels %s for %s", levels, path)


def convert_dtype(
    src_path: str | Path,
    dst_path: str | Path,
    target_dtype: str = "float32",
) -> None:
    """Convert raster data type, scaling if needed.

    Args:
        src_path: Input raster.
        dst_path: Output path.
        target_dtype: NumPy/rasterio dtype string.
    """
    with rasterio.open(src_path) as src:
        profile = src.profile.copy()
        data    = src.read()

    profile["dtype"] = target_dtype
    converted = data.astype(target_dtype)

    with rasterio.open(dst_path, "w", **profile) as dst:
        dst.write(converted)

    logger.info("convert_dtype: %s → %s (%s)", src_path, target_dtype, dst_path)


def reorder_bands(
    src_path: str | Path,
    dst_path: str | Path,
    order: list[int],
) -> None:
    """Reorder raster bands.

    Args:
        src_path: Input raster.
        dst_path: Output path.
        order: 1-based band indices in the desired output order (e.g. [3, 2, 1]).
    """
    with rasterio.open(src_path) as src:
        profile = src.profile.copy()
        data    = src.read()

    reordered = data[[i - 1 for i in order]]
    with rasterio.open(dst_path, "w", **profile) as dst:
        dst.write(reordered)

    logger.info("reorder_bands: %s → order %s", src_path, order)
