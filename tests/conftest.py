"""conftest.py — shared pytest fixtures for geo-repair tests.

All broken fixture files are created programmatically so the test suite
requires no binary data files in the repository.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Generator

import numpy as np
import pytest


# ── Helpers ───────────────────────────────────────────────────────────────────

def _tmp(suffix: str) -> Path:
    fd, p = tempfile.mkstemp(suffix=suffix)
    os.close(fd)
    return Path(p)


# ── Vector fixtures ───────────────────────────────────────────────────────────

@pytest.fixture
def broken_invalid_geom() -> Generator[Path, None, None]:
    """GeoPackage with one self-intersecting polygon (bowtie)."""
    import geopandas as gpd
    from shapely.geometry import Polygon
    from shapely.wkt import loads

    # Classic bowtie = self-intersecting polygon
    bowtie = loads("POLYGON ((0 0, 10 10, 10 0, 0 10, 0 0))")
    valid  = Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])
    gdf = gpd.GeoDataFrame({"id": [1, 2]}, geometry=[bowtie, valid], crs="EPSG:4326")

    p = _tmp(".gpkg")
    gdf.to_file(p, driver="GPKG")
    yield p
    p.unlink(missing_ok=True)


@pytest.fixture
def broken_no_crs() -> Generator[Path, None, None]:
    """GeoJSON file with no CRS."""
    import geopandas as gpd
    from shapely.geometry import Point

    gdf = gpd.GeoDataFrame({"id": [1]}, geometry=[Point(10, 50)])
    # Deliberately strip CRS
    gdf.crs = None

    p = _tmp(".geojson")
    # write without crs
    import json
    fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"id": 1},
                "geometry": {"type": "Point", "coordinates": [10, 50]},
            }
        ],
    }
    p.write_text(json.dumps(fc))
    yield p
    p.unlink(missing_ok=True)


@pytest.fixture
def broken_duplicates() -> Generator[Path, None, None]:
    """GeoPackage with 3 duplicate features."""
    import geopandas as gpd
    from shapely.geometry import Point

    pts = [Point(1, 1), Point(1, 1), Point(1, 1), Point(2, 2)]
    gdf = gpd.GeoDataFrame({"name": ["a", "a", "a", "b"]}, geometry=pts, crs="EPSG:4326")

    p = _tmp(".gpkg")
    gdf.to_file(p, driver="GPKG")
    yield p
    p.unlink(missing_ok=True)


@pytest.fixture
def broken_null_attrs() -> Generator[Path, None, None]:
    """GeoPackage with several null attribute values."""
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import Point

    gdf = gpd.GeoDataFrame(
        {
            "name":  ["a", None, "c"],
            "value": [1.0, None, 3.0],
        },
        geometry=[Point(0, 0), Point(1, 1), Point(2, 2)],
        crs="EPSG:4326",
    )
    p = _tmp(".gpkg")
    gdf.to_file(p, driver="GPKG")
    yield p
    p.unlink(missing_ok=True)


@pytest.fixture
def broken_empty_geom() -> Generator[Path, None, None]:
    """GeoPackage with one empty geometry."""
    import geopandas as gpd
    from shapely.geometry import Point
    from shapely.wkt import loads

    gdf = gpd.GeoDataFrame(
        {"id": [1, 2]},
        geometry=[Point(5, 5), loads("POINT EMPTY")],
        crs="EPSG:4326",
    )
    p = _tmp(".gpkg")
    gdf.to_file(p, driver="GPKG")
    yield p
    p.unlink(missing_ok=True)


@pytest.fixture
def broken_wrong_winding() -> Generator[Path, None, None]:
    """GeoPackage with CW (wrong) exterior winding order."""
    import geopandas as gpd
    from shapely.geometry import Polygon

    # Explicitly clockwise
    cw_poly = Polygon([(0, 0), (0, 1), (1, 1), (1, 0), (0, 0)])
    # Reverse to make it CW in coords
    gdf = gpd.GeoDataFrame({"id": [1]}, geometry=[cw_poly], crs="EPSG:4326")
    p = _tmp(".gpkg")
    gdf.to_file(p, driver="GPKG")
    yield p
    p.unlink(missing_ok=True)


# ── Raster fixtures ───────────────────────────────────────────────────────────

@pytest.fixture
def broken_raster_no_crs() -> Generator[Path, None, None]:
    """Small GeoTIFF with no CRS."""
    import rasterio
    from rasterio.transform import from_bounds

    p = _tmp(".tif")
    transform = from_bounds(0, 0, 1, 1, 4, 4)
    profile = {
        "driver": "GTiff",
        "dtype":  "float32",
        "width":  4,
        "height": 4,
        "count":  1,
        "crs":    None,
        "transform": transform,
    }
    data = np.arange(16, dtype=np.float32).reshape(1, 4, 4)
    with rasterio.open(p, "w", **profile) as dst:
        dst.write(data)
    yield p
    p.unlink(missing_ok=True)


@pytest.fixture
def broken_raster_nodata_mismatch() -> Generator[Path, None, None]:
    """GeoTIFF where -9999 is used as NoData but not registered."""
    import rasterio
    from rasterio.crs import CRS
    from rasterio.transform import from_bounds

    p = _tmp(".tif")
    transform = from_bounds(0, 0, 1, 1, 8, 8)
    profile = {
        "driver": "GTiff", "dtype": "float32",
        "width": 8, "height": 8, "count": 1,
        "crs": CRS.from_epsg(4326), "transform": transform,
        "nodata": None,
    }
    data = np.ones((1, 8, 8), dtype=np.float32)
    data[0, 0, :] = -9999.0  # top row = sentinel
    with rasterio.open(p, "w", **profile) as dst:
        dst.write(data)
    yield p
    p.unlink(missing_ok=True)


@pytest.fixture
def broken_raster_data_gaps() -> Generator[Path, None, None]:
    """GeoTIFF with 30% NoData pixels (data gaps)."""
    import rasterio
    from rasterio.crs import CRS
    from rasterio.transform import from_bounds

    p = _tmp(".tif")
    transform = from_bounds(0, 0, 1, 1, 10, 10)
    profile = {
        "driver": "GTiff", "dtype": "float32",
        "width": 10, "height": 10, "count": 1,
        "crs": CRS.from_epsg(4326), "transform": transform,
        "nodata": -9999.0,
    }
    data = np.ones((1, 10, 10), dtype=np.float32)
    data[0, :3, :] = -9999.0  # 30 of 100 pixels = 30%
    with rasterio.open(p, "w", **profile) as dst:
        dst.write(data)
    yield p
    p.unlink(missing_ok=True)


@pytest.fixture
def broken_raster_float64() -> Generator[Path, None, None]:
    """GeoTIFF using float64 dtype."""
    import rasterio
    from rasterio.crs import CRS
    from rasterio.transform import from_bounds

    p = _tmp(".tif")
    transform = from_bounds(0, 0, 1, 1, 4, 4)
    profile = {
        "driver": "GTiff", "dtype": "float64",
        "width": 4, "height": 4, "count": 1,
        "crs": CRS.from_epsg(4326), "transform": transform,
    }
    data = np.arange(16, dtype=np.float64).reshape(1, 4, 4)
    with rasterio.open(p, "w", **profile) as dst:
        dst.write(data)
    yield p
    p.unlink(missing_ok=True)
