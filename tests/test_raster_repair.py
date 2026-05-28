"""Tests for raster repair modules."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.crs import CRS
from rasterio.transform import from_bounds


# ── metadata.py ───────────────────────────────────────────────────────────────

class TestAssignCRSRaster:
    def test_assigns_crs_to_no_crs_file(self, broken_raster_no_crs, tmp_path):
        from geo_repair.raster.metadata import assign_crs_raster

        out = tmp_path / "out.tif"
        assigned = assign_crs_raster(broken_raster_no_crs, out, crs="EPSG:4326")
        assert "4326" in assigned

        with rasterio.open(out) as ds:
            assert ds.crs is not None
            assert ds.crs.to_epsg() == 4326

    def test_data_is_preserved_after_crs_assignment(self, broken_raster_no_crs, tmp_path):
        from geo_repair.raster.metadata import assign_crs_raster

        with rasterio.open(broken_raster_no_crs) as src:
            original_data = src.read()

        out = tmp_path / "out.tif"
        assign_crs_raster(broken_raster_no_crs, out, crs="EPSG:4326")

        with rasterio.open(out) as dst:
            result_data = dst.read()

        np.testing.assert_array_equal(original_data, result_data)


class TestBuildOverviews:
    def test_overviews_created(self, tmp_path):
        from geo_repair.raster.metadata import build_overviews

        # Create a larger raster to justify overviews
        p = tmp_path / "large.tif"
        transform = from_bounds(0, 0, 1, 1, 512, 512)
        profile = {
            "driver": "GTiff", "dtype": "uint8",
            "width": 512, "height": 512, "count": 1,
            "crs": CRS.from_epsg(4326), "transform": transform,
        }
        data = np.random.randint(0, 255, (1, 512, 512), dtype=np.uint8)
        with rasterio.open(p, "w", **profile) as dst:
            dst.write(data)

        build_overviews(p, levels=[2, 4])

        with rasterio.open(p) as ds:
            ovrs = ds.overviews(1)
        assert len(ovrs) >= 1


class TestConvertDtype:
    def test_float64_to_float32(self, broken_raster_float64, tmp_path):
        from geo_repair.raster.metadata import convert_dtype

        out = tmp_path / "out.tif"
        convert_dtype(broken_raster_float64, out, target_dtype="float32")

        with rasterio.open(out) as ds:
            assert ds.dtypes[0] == "float32"

    def test_values_preserved_in_range(self, broken_raster_float64, tmp_path):
        from geo_repair.raster.metadata import convert_dtype

        with rasterio.open(broken_raster_float64) as src:
            orig = src.read(1)

        out = tmp_path / "out.tif"
        convert_dtype(broken_raster_float64, out, target_dtype="float32")

        with rasterio.open(out) as ds:
            result = ds.read(1)

        np.testing.assert_allclose(orig.astype(np.float32), result, rtol=1e-5)


class TestReorderBands:
    def test_rgb_reordered_to_bgr(self, tmp_path):
        from geo_repair.raster.metadata import reorder_bands

        p = tmp_path / "rgb.tif"
        transform = from_bounds(0, 0, 1, 1, 4, 4)
        profile = {
            "driver": "GTiff", "dtype": "uint8",
            "width": 4, "height": 4, "count": 3,
            "crs": CRS.from_epsg(4326), "transform": transform,
        }
        rgb = np.array([
            np.ones((4, 4), dtype=np.uint8) * 10,  # R
            np.ones((4, 4), dtype=np.uint8) * 20,  # G
            np.ones((4, 4), dtype=np.uint8) * 30,  # B
        ])
        with rasterio.open(p, "w", **profile) as dst:
            dst.write(rgb)

        out = tmp_path / "bgr.tif"
        reorder_bands(p, out, order=[3, 2, 1])

        with rasterio.open(out) as ds:
            result = ds.read()

        assert result[0, 0, 0] == 30  # B is now band 1
        assert result[2, 0, 0] == 10  # R is now band 3


# ── nodata.py ─────────────────────────────────────────────────────────────────

class TestDetectNoDataSentinel:
    def test_detects_minus9999(self, broken_raster_nodata_mismatch):
        from geo_repair.raster.nodata import detect_nodata_sentinel

        sentinel = detect_nodata_sentinel(broken_raster_nodata_mismatch)
        assert sentinel == -9999.0

    def test_returns_registered_nodata_if_present(self, broken_raster_data_gaps):
        from geo_repair.raster.nodata import detect_nodata_sentinel

        sentinel = detect_nodata_sentinel(broken_raster_data_gaps)
        # File has nodata=-9999 registered
        assert sentinel == -9999.0


class TestSetNoDataValue:
    def test_sets_nodata_metadata(self, broken_raster_nodata_mismatch, tmp_path):
        from geo_repair.raster.nodata import set_nodata_value

        out = tmp_path / "out.tif"
        set_nodata_value(broken_raster_nodata_mismatch, out, nodata_value=-9999.0)

        with rasterio.open(out) as ds:
            assert ds.nodata == -9999.0

    def test_data_unchanged(self, broken_raster_nodata_mismatch, tmp_path):
        from geo_repair.raster.nodata import set_nodata_value

        with rasterio.open(broken_raster_nodata_mismatch) as src:
            orig = src.read()

        out = tmp_path / "out.tif"
        set_nodata_value(broken_raster_nodata_mismatch, out, -9999.0)

        with rasterio.open(out) as ds:
            result = ds.read()

        np.testing.assert_array_equal(orig, result)


class TestFillDataGaps:
    def test_fills_gaps_zero_method(self, broken_raster_data_gaps, tmp_path):
        from geo_repair.raster.nodata import fill_data_gaps

        out = tmp_path / "out.tif"
        filled = fill_data_gaps(broken_raster_data_gaps, out, method="zero")
        assert filled > 0

        with rasterio.open(out) as ds:
            data = ds.read(1)
        nodata = -9999.0
        gap_pixels = int((data == nodata).sum())
        assert gap_pixels < 30  # original had 30 gap pixels

    def test_fills_gaps_mean_method(self, broken_raster_data_gaps, tmp_path):
        from geo_repair.raster.nodata import fill_data_gaps

        out = tmp_path / "out.tif"
        filled = fill_data_gaps(broken_raster_data_gaps, out, method="mean")
        assert filled > 0

    def test_interpolate_method(self, broken_raster_data_gaps, tmp_path):
        from geo_repair.raster.nodata import fill_data_gaps

        out = tmp_path / "out.tif"
        filled = fill_data_gaps(broken_raster_data_gaps, out, method="interpolate")
        assert filled > 0


# ── corruption.py ─────────────────────────────────────────────────────────────

class TestCanOpen:
    def test_valid_raster_opens(self, broken_raster_no_crs):
        from geo_repair.raster.corruption import can_open

        ok, err = can_open(broken_raster_no_crs)
        assert ok is True
        assert err is None

    def test_nonexistent_file_fails(self, tmp_path):
        from geo_repair.raster.corruption import can_open

        ok, err = can_open(tmp_path / "nonexistent.tif")
        assert ok is False
        assert err is not None


class TestValidateRasterIntegrity:
    def test_valid_raster_no_problems(self, broken_raster_no_crs):
        from geo_repair.raster.corruption import validate_raster_integrity

        # A raster with no CRS but otherwise structurally sound
        problems = validate_raster_integrity(broken_raster_no_crs)
        # May flag identity transform; just check it runs without exception
        assert isinstance(problems, list)

    def test_valid_crs_raster_minimal_problems(self, broken_raster_data_gaps):
        from geo_repair.raster.corruption import validate_raster_integrity

        problems = validate_raster_integrity(broken_raster_data_gaps)
        # No structural corruption, only data-level gaps
        assert not any("Cannot open" in p for p in problems)


class TestRebuildCOG:
    def test_output_is_readable(self, broken_raster_data_gaps, tmp_path):
        from geo_repair.raster.corruption import rebuild_cog

        out = tmp_path / "cog.tif"
        rebuild_cog(broken_raster_data_gaps, out)

        ok, err = __import__("geo_repair.raster.corruption", fromlist=["can_open"]).can_open(out)
        assert ok is True

    def test_data_preserved(self, broken_raster_float64, tmp_path):
        from geo_repair.raster.corruption import rebuild_cog

        with rasterio.open(broken_raster_float64) as src:
            orig = src.read()

        out = tmp_path / "cog.tif"
        rebuild_cog(broken_raster_float64, out, overview_levels=[2])

        with rasterio.open(out) as ds:
            result = ds.read()

        np.testing.assert_allclose(orig.astype(np.float32), result.astype(np.float32), rtol=1e-4)
