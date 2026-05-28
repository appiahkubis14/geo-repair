"""NoData detection and repair for raster data."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import numpy as np
import rasterio

logger = logging.getLogger(__name__)

# Sentinel values commonly used as NoData in GIS workflows
COMMON_SENTINELS = [-9999.0, -9999, 0.0, 255.0, 65535.0, -32768.0, -32767.0, 32767.0]


def detect_nodata_sentinel(path: str | Path, band: int = 1) -> Optional[float]:
    """Heuristically detect the most likely NoData sentinel value.

    Strategy:
      1. Check file metadata.
      2. Scan histogram for edge-concentrated extreme values.
      3. Compare against known sentinel list.

    Args:
        path: Raster file path.
        band: Band index (1-based).

    Returns:
        Detected sentinel value or ``None``.
    """
    with rasterio.open(path) as src:
        if src.nodata is not None:
            return float(src.nodata)

        data = src.read(band, masked=False).astype(float)

    data_flat = data.ravel()
    finite    = data_flat[np.isfinite(data_flat)]
    if len(finite) == 0:
        return None

    data_min, data_max = float(finite.min()), float(finite.max())
    total_pixels = len(data_flat)

    best_sentinel  = None
    best_count     = 0
    threshold_pct  = 0.001  # at least 0.1% of pixels

    for sentinel in COMMON_SENTINELS:
        count = int(np.sum(data_flat == sentinel))
        frac  = count / max(total_pixels, 1)
        if frac >= threshold_pct and count > best_count:
            best_count    = count
            best_sentinel = sentinel

    # Also check min/max extremes that aren't typical data values
    for extreme in [data_min, data_max]:
        count = int(np.sum(data_flat == extreme))
        frac  = count / max(total_pixels, 1)
        if frac >= threshold_pct and count > best_count:
            best_count    = count
            best_sentinel = extreme

    return best_sentinel


def set_nodata_value(
    src_path: str | Path,
    dst_path: str | Path,
    nodata_value: float,
) -> None:
    """Write a copy of *src_path* with nodata metadata set to *nodata_value*.

    Args:
        src_path: Input raster.
        dst_path: Output path.
        nodata_value: The value to register as NoData.
    """
    with rasterio.open(src_path) as src:
        profile = src.profile.copy()
        profile["nodata"] = nodata_value
        data = src.read()

    with rasterio.open(dst_path, "w", **profile) as dst:
        dst.write(data)

    logger.info("set_nodata_value: nodata=%s → %s", nodata_value, dst_path)


def fill_data_gaps(
    src_path: str | Path,
    dst_path: str | Path,
    method: str = "interpolate",
) -> int:
    """Fill NoData / gap pixels in *src_path*.

    Args:
        src_path: Input raster.
        dst_path: Output path.
        method: ``"interpolate"`` (scipy nearest-neighbour) or
                ``"zero"`` (fill with 0) or ``"mean"`` (band mean).

    Returns:
        Total number of pixels filled.
    """
    filled_total = 0

    with rasterio.open(src_path) as src:
        profile = src.profile.copy()
        nodata  = src.nodata
        bands   = src.read()

    out_bands = []
    for band_data in bands:
        if nodata is not None:
            gap_mask = band_data == nodata
        else:
            gap_mask = ~np.isfinite(band_data)

        n_gaps = int(gap_mask.sum())
        if n_gaps == 0:
            out_bands.append(band_data)
            continue

        filled = band_data.copy().astype(float)

        if method == "interpolate":
            try:
                from scipy.ndimage import distance_transform_edt

                # Nearest-neighbour fill: for each gap pixel, use value of nearest valid pixel
                valid_mask = ~gap_mask
                if valid_mask.any():
                    indices     = distance_transform_edt(
                        gap_mask, return_distances=False, return_indices=True
                    )
                    # indices has shape (2, H, W) with row/col of nearest valid
                    nearest_row = indices[0]
                    nearest_col = indices[1]
                    filled[gap_mask] = filled[nearest_row[gap_mask], nearest_col[gap_mask]]
                else:
                    filled[gap_mask] = 0.0
            except ImportError:
                method = "mean"

        if method == "mean":
            valid_vals = band_data[~gap_mask]
            mean_val   = float(valid_vals.mean()) if len(valid_vals) > 0 else 0.0
            filled[gap_mask] = mean_val
        elif method == "zero":
            filled[gap_mask] = 0.0

        out_bands.append(filled.astype(band_data.dtype))
        filled_total += n_gaps

    profile["nodata"] = nodata
    with rasterio.open(dst_path, "w", **profile) as dst:
        dst.write(np.stack(out_bands))

    logger.info("fill_data_gaps: filled %d gap pixels using method='%s'", filled_total, method)
    return filled_total
