"""Attribute / tabular data cleaning for vector GeoDataFrames."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import geopandas as gpd
    import pandas as pd

logger = logging.getLogger(__name__)


def fill_null_attributes(
    gdf: "gpd.GeoDataFrame",
    fill_values: dict[str, Any] | None = None,
) -> tuple["gpd.GeoDataFrame", int]:
    """Fill null / NaN attribute values with sensible defaults.

    Default fill strategy:
      - numeric columns  → 0
      - object/string    → ""
      - bool columns     → False

    Args:
        gdf: Input GeoDataFrame.
        fill_values: Optional dict of ``{column: fill_value}`` overrides.

    Returns:
        (filled_gdf, total_nulls_filled) tuple.
    """
    import numpy as np

    gdf     = gdf.copy()
    overrides = fill_values or {}
    total   = 0

    data_cols = [c for c in gdf.columns if c != "geometry"]
    for col in data_cols:
        null_count = int(gdf[col].isna().sum())
        if null_count == 0:
            continue

        if col in overrides:
            fill_val = overrides[col]
        elif gdf[col].dtype in (np.float64, np.float32, np.int64, np.int32, np.int16, np.int8):
            fill_val = 0
        elif gdf[col].dtype == bool:
            fill_val = False
        else:
            fill_val = ""

        gdf[col].fillna(fill_val, inplace=True)
        total += null_count
        logger.debug("fill_null_attributes: '%s' filled %d nulls with %r", col, null_count, fill_val)

    if total:
        logger.info("fill_null_attributes: filled %d total null value(s)", total)
    return gdf, total


def drop_all_null_columns(
    gdf: "gpd.GeoDataFrame",
    threshold: float = 1.0,
) -> tuple["gpd.GeoDataFrame", list[str]]:
    """Drop columns that are entirely (or mostly) null.

    Args:
        gdf: Input GeoDataFrame.
        threshold: Fraction of nulls (0–1) at or above which a column is dropped.

    Returns:
        (cleaned_gdf, list_of_dropped_columns) tuple.
    """
    data_cols = [c for c in gdf.columns if c != "geometry"]
    to_drop   = [
        c for c in data_cols
        if gdf[c].isna().mean() >= threshold
    ]
    if not to_drop:
        return gdf, []

    gdf = gdf.drop(columns=to_drop)
    logger.info("drop_all_null_columns: dropped columns %s", to_drop)
    return gdf, to_drop


def normalise_column_names(
    gdf: "gpd.GeoDataFrame",
) -> tuple["gpd.GeoDataFrame", dict[str, str]]:
    """Sanitise column names: lowercase, no spaces, no special chars.

    Args:
        gdf: Input GeoDataFrame.

    Returns:
        (renamed_gdf, {old_name: new_name}) rename map.
    """
    import re

    rename_map: dict[str, str] = {}
    for col in gdf.columns:
        if col == "geometry":
            continue
        new_col = re.sub(r"[^\w]", "_", col.strip().lower())
        new_col = re.sub(r"_+", "_", new_col).strip("_")
        if new_col != col:
            rename_map[col] = new_col

    if not rename_map:
        return gdf, {}

    gdf = gdf.rename(columns=rename_map)
    logger.info("normalise_column_names: renamed %d column(s)", len(rename_map))
    return gdf, rename_map
