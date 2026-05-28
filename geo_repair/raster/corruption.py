"""Raster file corruption detection and recovery."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


def can_open(path: str | Path) -> tuple[bool, Optional[str]]:
    """Check whether *path* can be opened by rasterio.

    Returns:
        (ok, error_message) where error_message is None if ok.
    """
    import rasterio

    try:
        with rasterio.open(path) as src:
            _ = src.profile
            _ = src.width, src.height, src.count
        return True, None
    except Exception as exc:
        return False, str(exc)


def validate_raster_integrity(path: str | Path) -> list[str]:
    """Return a list of integrity problems found in *path*.

    Checks:
      - Can file be opened?
      - Non-zero dimensions
      - Valid geotransform (not identity)
      - At least one band
      - Bands can be read without error

    Returns:
        List of problem description strings (empty = file is clean).
    """
    import numpy as np
    import rasterio
    from affine import Affine

    problems: list[str] = []

    ok, err = can_open(path)
    if not ok:
        problems.append(f"Cannot open file: {err}")
        return problems  # cannot proceed further

    try:
        with rasterio.open(path) as src:
            width     = src.width
            height    = src.height
            band_count = src.count
            transform  = src.transform

            if width <= 0 or height <= 0:
                problems.append(f"Invalid dimensions: {width}×{height}")

            if band_count <= 0:
                problems.append("No bands in raster")

            if transform == Affine.identity() or transform is None:
                problems.append("Identity / missing geotransform")

            # Attempt to read each band
            for b in range(1, band_count + 1):
                try:
                    data = src.read(b)
                    if data is None or data.size == 0:
                        problems.append(f"Band {b} returned empty data")
                    elif not np.isfinite(data).any():
                        problems.append(f"Band {b} contains only non-finite values")
                except Exception as e:
                    problems.append(f"Band {b} read error: {type(e).__name__}")

    except Exception as exc:
        problems.append(f"Metadata read error: {type(exc).__name__}: {exc}")

    return problems


def rebuild_cog(
    src_path: str | Path,
    dst_path: str | Path,
    overview_levels: list[int] | None = None,
) -> None:
    """Re-write *src_path* as a Cloud-Optimised GeoTIFF.

    This effectively rebuilds internal tiling and overview structure,
    repairing broken tiling or corrupted internal layout.

    Args:
        src_path: Input raster (potentially with broken tiling).
        dst_path: Output path (COG).
        overview_levels: Decimation levels for overviews.
    """
    import numpy as np
    import rasterio
    from rasterio.enums import Resampling

    overview_levels = overview_levels or [2, 4, 8, 16, 32]

    with rasterio.open(src_path) as src:
        profile = src.profile.copy()
        data    = src.read()

    # Write as tiled GeoTIFF first (temp file)
    import tempfile, os
    with tempfile.NamedTemporaryFile(suffix=".tif", delete=False) as tmp:
        tmp_path = tmp.name

    try:
        tiled_profile = profile.copy()
        tiled_profile.update({
            "driver": "GTiff",
            "tiled":  True,
            "blockxsize": 256,
            "blockysize": 256,
            "compress": "deflate",
        })
        with rasterio.open(tmp_path, "w", **tiled_profile) as dst:
            dst.write(data)
            # Build overviews inside the temp file
            overview_list = [l for l in overview_levels if l < min(profile["width"], profile["height"])]
            if overview_list:
                dst.build_overviews(overview_list, Resampling.average)
                dst.update_tags(ns="rio_overview", resampling="average")

        # Copy_files to COG output
        from rasterio.shutil import copy as rio_copy
        copy_profile = tiled_profile.copy()
        copy_profile["copy_src_overviews"] = True
        rio_copy(tmp_path, str(dst_path), **copy_profile)
        logger.info("rebuild_cog: %s → %s", src_path, dst_path)

    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
