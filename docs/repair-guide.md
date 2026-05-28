# Repair Guide

This guide explains every issue geo-repair can detect and fix, with before/after examples.

---

## Vector Repairs

### `invalid_geometry` — Invalid Geometries

**What it is:** Self-intersecting polygons, non-noded intersections, or rings that cross
themselves. These arise from manual digitising errors or imprecise coordinate transformations.

**Before:**
```
POLYGON ((0 0, 10 10, 10 0, 0 10, 0 0))  ← bowtie (self-intersecting)
```
**After:**
```
MULTIPOLYGON (((0 5, 10 10, 10 0, 0 5, 0 0)),   ← split into valid parts
              ((0 5, 0 10, 10 10, 0 5)))
```

**Fix:** `shapely.validation.make_valid()` resolves intersections by splitting or
triangulating the invalid region.

```bash
geo-repair fix broken.shp --issues invalid_geometry
```

---

### `missing_crs_vector` — Missing CRS

**What it is:** The file has no coordinate reference system defined. Without a CRS the
file cannot be displayed correctly or joined with other data.

**Fix:** geo-repair auto-detects the most likely CRS from the coordinate bounds, then
assigns it (no reprojection — the numbers stay the same).

```bash
geo-repair fix no_crs.gpkg --crs EPSG:4326
```

```python
from geo_repair import GeoRepair
report = GeoRepair(crs_override="EPSG:32632").fix("no_crs.shp")
```

---

### `wrong_crs` — Wrong CRS

**What it is:** The declared CRS doesn't match the actual coordinate values.
Common case: file says projected (metres) but coordinates are in degrees.

**Detection logic:**
- If CRS is projected but `|x| ≤ 180` and `|y| ≤ 90` → likely geographic
- If CRS is geographic but coordinates exceed ±180/90 → likely projected

**Fix:** Re-assign CRS in-place. Use `--crs` to specify the correct CRS.

---

### `duplicate_features` — Duplicate Features

**What it is:** Two or more rows share identical geometry and attribute values.
Duplicates inflate statistics and cause issues in spatial joins.

**Before:** 4 rows, 3 identical
**After:**  2 unique rows

**Fix:** `pandas.drop_duplicates()` on geometry WKT + all attribute columns.

---

### `unclosed_ring` — Unclosed Polygon Rings

**What it is:** A polygon's exterior (or interior) ring does not repeat the first
coordinate as the last. This violates the OGC Simple Features spec.

**Before:** `[(0,0), (1,0), (1,1), (0,1)]` — 4 vertices, not closed
**After:**  `[(0,0), (1,0), (1,1), (0,1), (0,0)]` — 5 vertices, closed

---

### `wrong_winding_order` — Wrong Ring Orientation

**What it is:** OGC requires polygon exteriors to be counter-clockwise (CCW) and
holes to be clockwise (CW). Wrong winding causes rendering errors in WebGL, Mapbox GL JS,
and tools like `three.js`.

**Fix:** `shapely.ops.orient(sign=1.0)` reverses CW rings to CCW.

---

### `topology_overlaps` — Overlapping Polygons

**What it is:** Two polygon features share area. Overlaps cause double-counting in
area/population analyses and fail in some spatial join operations.

**Before:** two squares sharing a 1×1 overlap region
**After:**  sequential erase — the second square is clipped to exclude the overlapping region

---

### `topology_gaps` — Topology Gaps

**What it is:** Small holes between adjacent polygon boundaries. Arises from
digitising with different snapping tolerances or mis-matched edge simplification.

**Detection:** `union_area − sum(individual_areas) > ε`

---

### `slivers` — Sliver Polygons

**What it is:** Very long, thin polygons with a perimeter/area ratio above a threshold.
Usually created by dissolve or overlay operations on imprecisely digitised boundaries.

**Fix:** Remove polygons where `perimeter / area > 500`.

---

### `null_attributes` — Null Attribute Values

**What it is:** Missing values in attribute columns. These cause errors in attribute
filters and may propagate silently in statistical analyses.

**Default fill values:**
- Numeric columns → `0`
- String/object columns → `""`
- Boolean columns → `False`

Override per column:
```python
from geo_repair.vector.attributes import fill_null_attributes
gdf, n = fill_null_attributes(gdf, fill_values={"population": -1, "name": "Unknown"})
```

---

## Raster Repairs

### `missing_crs_raster` — Missing CRS

**What it is:** The GeoTIFF/raster has no CRS. GDAL treats it as "pixels in abstract space".

**Fix:** `rasterio` writes the CRS into the file's profile. Use `--crs` to specify.

```bash
geo-repair fix satellite.tif --issues missing_crs_raster --crs EPSG:32633
```

---

### `corrupted_metadata` — Corrupted Geotransform

**What it is:** The affine geotransform is the default identity matrix, meaning the
file has no spatial extent. Often caused by incomplete GDAL writes.

**Fix:** Rebuild the geotransform from known extent bounds:
```python
from geo_repair.raster.metadata import rebuild_geotransform
rebuild_geotransform("broken.tif", "fixed.tif", bounds=(10, 45, 15, 50), crs="EPSG:4326")
```

---

### `nodata_mismatch` — NoData Sentinel Mismatch

**What it is:** Pixels contain a common sentinel value (e.g. `-9999`, `255`) that is
NOT registered as the NoData value in file metadata. These pixels appear as valid data.

**Detection:** Histogram scan for common sentinels that cover ≥0.1% of pixels.

**Before:** `nodata=None`, but 8% of pixels = `-9999`
**After:**  `nodata=-9999.0`, those pixels excluded from analysis

---

### `data_gaps` — Data Gaps / Missing Pixels

**What it is:** Large contiguous or scattered regions of NoData/NaN values suggesting
acquisition gaps, cloud masking, or sensor striping.

**Fix methods:**
- `interpolate` (default): scipy nearest-neighbour fill
- `mean`: fill with band mean
- `zero`: fill with 0

```bash
geo-repair fix gapped.tif --issues data_gaps
```

---

### `missing_overviews` — Missing Pyramid Overviews

**What it is:** Large rasters without overviews must be read at full resolution even
for thumbnail display, causing slow rendering in QGIS, ArcGIS, and web map tiles.

**Fix:** Builds levels `[2, 4, 8, 16, 32]` using `rasterio.build_overviews()`.

---

### `wrong_dtype` — Suboptimal Data Type

**What it is:** `float64` arrays use 8 bytes/pixel; `float32` at 4 bytes/pixel is
sufficient for virtually all geospatial data while halving file size and memory usage.

**Fix:** Cast all bands to `float32` and re-write.

---

### `band_order` — Non-standard Band Order

**What it is:** For 3-band images, the standard is Red=1, Green=2, Blue=3.
Wrong order causes false colours in true-colour composites.

**Fix:** Reorder bands to the standard sequence.

---

## Quality Scoring

geo-repair calculates a quality score (0–100) based on remaining issues:

| Severity | Penalty |
|----------|---------|
| CRITICAL | -25 pts |
| HIGH     | -15 pts |
| MEDIUM   | -8 pts  |
| LOW      | -3 pts  |

A fully repaired file achieves 100. A file with one HIGH and two LOW issues scores
100 − 15 − 6 = **79**.
