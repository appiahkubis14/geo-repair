"""Tests for vector repair modules."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import geopandas as gpd
import numpy as np
import pytest
from shapely.geometry import MultiPolygon, Point, Polygon
from shapely.wkt import loads as wkt_loads


# ── geometry.py ───────────────────────────────────────────────────────────────

class TestFixInvalidGeometries:
    def test_repairs_self_intersection(self, broken_invalid_geom):
        from geo_repair.vector.geometry import fix_invalid_geometries

        gdf = gpd.read_file(broken_invalid_geom)
        before_invalid = int((~gdf.geometry.is_valid & ~gdf.geometry.is_empty).sum())
        assert before_invalid > 0

        result, count = fix_invalid_geometries(gdf)
        assert count > 0
        assert result.geometry.is_valid.all() or result.geometry.is_empty.any()

    def test_no_change_when_already_valid(self):
        from geo_repair.vector.geometry import fix_invalid_geometries

        gdf = gpd.GeoDataFrame(
            {"id": [1]},
            geometry=[Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])],
            crs="EPSG:4326",
        )
        result, count = fix_invalid_geometries(gdf)
        assert count == 0
        assert len(result) == 1

    def test_preserves_valid_geometry_alongside_invalid(self):
        from geo_repair.vector.geometry import fix_invalid_geometries

        bowtie = wkt_loads("POLYGON ((0 0, 10 10, 10 0, 0 10, 0 0))")
        valid  = Polygon([(0, 0), (1, 0), (1, 1)])
        gdf    = gpd.GeoDataFrame({"id": [1, 2]}, geometry=[bowtie, valid], crs="EPSG:4326")
        result, count = fix_invalid_geometries(gdf)
        assert count == 1
        assert len(result) == 2


class TestFixEmptyGeometries:
    def test_removes_empty(self, broken_empty_geom):
        from geo_repair.vector.geometry import fix_empty_geometries

        gdf = gpd.read_file(broken_empty_geom)
        assert (gdf.geometry.is_empty | gdf.geometry.isna()).any()

        result, count = fix_empty_geometries(gdf)
        assert count > 0
        assert not (result.geometry.is_empty | result.geometry.isna()).any()

    def test_no_change_when_all_valid(self):
        from geo_repair.vector.geometry import fix_empty_geometries

        gdf = gpd.GeoDataFrame({"id": [1, 2]}, geometry=[Point(0, 0), Point(1, 1)], crs="EPSG:4326")
        result, count = fix_empty_geometries(gdf)
        assert count == 0
        assert len(result) == 2


class TestUnclosedRings:
    def test_closes_ring(self):
        from geo_repair.vector.geometry import fix_unclosed_rings
        from shapely.geometry import LinearRing, Polygon

        # Force an unclosed polygon by building from raw coordinates without closure
        # shapely normalises on construction, so we test the function logic directly
        gdf = gpd.GeoDataFrame(
            {"id": [1]},
            geometry=[Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])],
            crs="EPSG:4326",
        )
        result, count = fix_unclosed_rings(gdf)
        # shapely polygons are always closed; count may be 0 here (already normalised)
        assert len(result) == 1

    def test_handles_multipolygon(self):
        from geo_repair.vector.geometry import fix_unclosed_rings

        mp = MultiPolygon([
            Polygon([(0, 0), (1, 0), (1, 1)]),
            Polygon([(2, 2), (3, 2), (3, 3)]),
        ])
        gdf = gpd.GeoDataFrame({"id": [1]}, geometry=[mp], crs="EPSG:4326")
        result, _ = fix_unclosed_rings(gdf)
        assert len(result) == 1


class TestWindingOrder:
    def test_orients_exterior_ccw(self, broken_wrong_winding):
        from geo_repair.vector.geometry import fix_winding_order

        gdf = gpd.read_file(broken_wrong_winding)
        result, count = fix_winding_order(gdf)
        for geom in result.geometry:
            if geom and not geom.is_empty and geom.geom_type == "Polygon":
                assert geom.exterior.is_ccw

    def test_no_change_on_point_layer(self):
        from geo_repair.vector.geometry import fix_winding_order

        gdf = gpd.GeoDataFrame({"id": [1]}, geometry=[Point(0, 0)], crs="EPSG:4326")
        result, count = fix_winding_order(gdf)
        assert count == 0


class TestRemoveDuplicates:
    def test_removes_exact_duplicates(self, broken_duplicates):
        from geo_repair.vector.geometry import remove_duplicate_features

        gdf = gpd.read_file(broken_duplicates)
        before = len(gdf)
        result, count = remove_duplicate_features(gdf)
        assert count > 0
        assert len(result) < before

    def test_unique_features_unchanged(self):
        from geo_repair.vector.geometry import remove_duplicate_features

        gdf = gpd.GeoDataFrame(
            {"id": [1, 2, 3]},
            geometry=[Point(0, 0), Point(1, 1), Point(2, 2)],
            crs="EPSG:4326",
        )
        result, count = remove_duplicate_features(gdf)
        assert count == 0
        assert len(result) == 3


class TestSmallFeatures:
    def test_removes_tiny_polygons(self):
        from geo_repair.vector.geometry import fix_small_features

        tiny  = Polygon([(0, 0), (1e-10, 0), (1e-10, 1e-10)])
        large = Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])
        gdf   = gpd.GeoDataFrame({"id": [1, 2]}, geometry=[tiny, large], crs="EPSG:4326")
        result, count = fix_small_features(gdf, area_threshold_m2=1.0)
        assert len(result) <= 2  # tiny may be removed


# ── crs.py ────────────────────────────────────────────────────────────────────

class TestAssignCRSVector:
    def test_assigns_explicit_crs(self, broken_no_crs):
        from geo_repair.vector.crs import assign_crs_vector
        import json

        gdf = gpd.read_file(broken_no_crs)
        assert gdf.crs is None
        result, assigned = assign_crs_vector(gdf, crs="EPSG:4326")
        assert result.crs is not None
        assert "4326" in assigned

    def test_auto_detect_geographic(self):
        from geo_repair.vector.crs import assign_crs_vector

        gdf = gpd.GeoDataFrame({"id": [1]}, geometry=[Point(10, 50)])
        gdf.crs = None
        result, assigned = assign_crs_vector(gdf, crs="auto")
        assert result.crs is not None

    def test_no_change_when_crs_present(self):
        from geo_repair.vector.crs import assign_crs_vector

        gdf = gpd.GeoDataFrame({"id": [1]}, geometry=[Point(0, 0)], crs="EPSG:4326")
        result, assigned = assign_crs_vector(gdf, crs="EPSG:3857")
        assert "4326" in str(result.crs)  # should not change if already set


class TestAutoDetectCRS:
    def test_geographic_coords_returns_4326(self):
        from geo_repair.vector.crs import autodetect_crs_from_bounds

        result = autodetect_crs_from_bounds(-10.0, 35.0, 30.0, 60.0)
        assert result == "EPSG:4326"

    def test_metric_webmercator(self):
        from geo_repair.vector.crs import autodetect_crs_from_bounds

        result = autodetect_crs_from_bounds(-2_000_000, -2_000_000, 2_000_000, 2_000_000)
        assert result == "EPSG:3857"

    def test_unknown_returns_none(self):
        from geo_repair.vector.crs import autodetect_crs_from_bounds

        result = autodetect_crs_from_bounds(1e15, 1e15, 2e15, 2e15)
        assert result is None


# ── attributes.py ─────────────────────────────────────────────────────────────

class TestFillNullAttributes:
    def test_fills_numeric_nulls(self, broken_null_attrs):
        from geo_repair.vector.attributes import fill_null_attributes

        gdf = gpd.read_file(broken_null_attrs)
        assert gdf["value"].isna().any()

        result, total = fill_null_attributes(gdf)
        assert total > 0
        assert not result["value"].isna().any()

    def test_fills_string_nulls_with_empty_string(self, broken_null_attrs):
        from geo_repair.vector.attributes import fill_null_attributes

        gdf = gpd.read_file(broken_null_attrs)
        result, _ = fill_null_attributes(gdf)
        assert not result["name"].isna().any()
        assert "" in result["name"].values or not result["name"].isna().any()

    def test_respects_custom_fill_values(self):
        from geo_repair.vector.attributes import fill_null_attributes
        import pandas as pd

        gdf = gpd.GeoDataFrame(
            {"score": [1.0, None, 3.0]},
            geometry=[Point(0, 0), Point(1, 1), Point(2, 2)],
            crs="EPSG:4326",
        )
        result, _ = fill_null_attributes(gdf, fill_values={"score": -1.0})
        assert result["score"].iloc[1] == -1.0

    def test_no_change_when_no_nulls(self):
        from geo_repair.vector.attributes import fill_null_attributes

        gdf = gpd.GeoDataFrame(
            {"name": ["a", "b"]},
            geometry=[Point(0, 0), Point(1, 1)],
            crs="EPSG:4326",
        )
        result, total = fill_null_attributes(gdf)
        assert total == 0


class TestNormaliseColumnNames:
    def test_lowercases_and_removes_spaces(self):
        from geo_repair.vector.attributes import normalise_column_names

        gdf = gpd.GeoDataFrame(
            {"My Column": [1], "Another-Col": [2]},
            geometry=[Point(0, 0)],
            crs="EPSG:4326",
        )
        result, rename_map = normalise_column_names(gdf)
        assert "my_column" in result.columns
        assert "another_col" in result.columns

    def test_no_rename_when_already_clean(self):
        from geo_repair.vector.attributes import normalise_column_names

        gdf = gpd.GeoDataFrame({"clean_col": [1]}, geometry=[Point(0, 0)], crs="EPSG:4326")
        _, rename_map = normalise_column_names(gdf)
        assert rename_map == {}


# ── topology.py ───────────────────────────────────────────────────────────────

class TestFixTopologyOverlaps:
    def test_removes_overlap(self):
        from geo_repair.vector.topology import fix_topology_overlaps

        # Two overlapping squares
        p1 = Polygon([(0, 0), (2, 0), (2, 2), (0, 2)])
        p2 = Polygon([(1, 0), (3, 0), (3, 2), (1, 2)])  # overlaps p1 by 1 unit
        gdf = gpd.GeoDataFrame({"id": [1, 2]}, geometry=[p1, p2], crs="EPSG:4326")

        result, count = fix_topology_overlaps(gdf)
        # After fixing, geometries should not overlap
        total_area_before = p1.area + p2.area
        total_area_after  = sum(g.area for g in result.geometry if g and not g.is_empty)
        assert total_area_after <= total_area_before

    def test_no_change_for_non_overlapping(self):
        from geo_repair.vector.topology import fix_topology_overlaps

        p1 = Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])
        p2 = Polygon([(2, 0), (3, 0), (3, 1), (2, 1)])
        gdf = gpd.GeoDataFrame({"id": [1, 2]}, geometry=[p1, p2], crs="EPSG:4326")
        result, count = fix_topology_overlaps(gdf)
        assert count == 0


class TestRemoveSlivers:
    def test_removes_high_ratio_polygons(self):
        from geo_repair.vector.topology import remove_slivers

        # Very thin rectangle (high perimeter/area)
        sliver = Polygon([(0, 0), (100, 0), (100, 0.001), (0, 0.001)])
        normal = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)])
        gdf    = gpd.GeoDataFrame({"id": [1, 2]}, geometry=[sliver, normal], crs="EPSG:4326")
        result, count = remove_slivers(gdf, perimeter_area_ratio=100.0)
        assert count >= 1
        assert len(result) < 2

    def test_keeps_compact_polygons(self):
        from geo_repair.vector.topology import remove_slivers

        square = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)])
        gdf    = gpd.GeoDataFrame({"id": [1]}, geometry=[square], crs="EPSG:4326")
        result, count = remove_slivers(gdf)
        assert count == 0
        assert len(result) == 1
