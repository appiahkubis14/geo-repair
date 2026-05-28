# geo-repair

[![PyPI version](https://badge.fury.io/py/geo-repair.svg)](https://badge.fury.io/py/geo-repair)
[![CI](https://github.com/yourusername/geo-repair/actions/workflows/ci.yml/badge.svg)](https://github.com/yourusername/geo-repair/actions)
[![codecov](https://codecov.io/gh/yourusername/geo-repair/branch/main/graph/badge.svg)](https://codecov.io/gh/yourusername/geo-repair)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)

**Automatic detection and repair of common geospatial data issues.**

geo-repair finds and fixes 20+ problems in vector and raster files — invalid geometries,
missing CRS, NoData mismatches, topology errors, and more — with a single command and
zero data loss.

---

## Before / After

**Vector (invalid geometries + missing CRS):**

```
BEFORE                                          AFTER
──────────────────────────────────────────────  ──────────────────────────────────────
File  : broken.shp                              File  : broken.shp
CRS   : None (missing)                          CRS   : EPSG:4326 (auto-assigned)
Features : 1,200                                Features : 1,198 (2 duplicates removed)
Invalid  : 47                                   Invalid  : 0
Score    : 28/100                               Score    : 97/100
```

**Raster (missing CRS + nodata mismatch):**

```
BEFORE                                          AFTER
──────────────────────────────────────────────  ──────────────────────────────────────
File  : satellite.tif                           File  : satellite.tif
CRS   : None                                    CRS   : EPSG:32633
NoData: None (−9999 lurking in 12% of pixels)  NoData: −9999.0 (registered correctly)
Score : 35/100                                  Score : 100/100
```

---

## Quick start

```bash
pip install geo-repair

# Validate (no changes)
geo-repair validate broken.shp

# Fix everything automatically
geo-repair fix broken.shp

# Preview without writing
geo-repair fix broken.shp --dry-run

# Fix specific issues
geo-repair fix broken.tif --issues missing_crs_raster,nodata_mismatch

# Batch repair
geo-repair repair-all ./data/ --recursive --backup

# Explain in plain English
geo-repair explain error.geojson

# Quality statistics
geo-repair stats broken.gpkg
```

## Python API

```python
from geo_repair import GeoRepair, RepairReport

repair = GeoRepair()

# Repair in-place (backup created automatically)
report = repair.fix("broken.gpkg")
print(report.fixes_applied)      # ['fixed_geometries', 'added_crs']
print(report.issues_remaining)   # []
print(report.quality_score)      # 97.5

# Preview only
diff = repair.preview("broken.shp")
diff.show()

# Validate only
report = repair.validate("suspect.gpkg")
print(report.total_issues)

# Batch
from pathlib import Path
for f in Path("data/").glob("*.shp"):
    report = repair.fix(f, backup=True)
    print(f"{f.name}: {report.quality_score}/100")
```

---

## Issue matrix

### Vector (12 issues)

| Issue ID | Severity | Auto-fix |
|----------|----------|----------|
| `invalid_geometry` | HIGH | ✅ |
| `empty_geometry` | MEDIUM | ✅ |
| `missing_crs_vector` | HIGH | ✅ |
| `wrong_crs` | HIGH | ✅ |
| `duplicate_features` | MEDIUM | ✅ |
| `unclosed_ring` | HIGH | ✅ |
| `wrong_winding_order` | MEDIUM | ✅ |
| `small_features` | LOW | ✅ |
| `null_attributes` | LOW | ✅ |
| `topology_gaps` | MEDIUM | ✅ |
| `topology_overlaps` | MEDIUM | ✅ |
| `slivers` | LOW | ✅ |

### Raster (8 issues)

| Issue ID | Severity | Auto-fix |
|----------|----------|----------|
| `missing_crs_raster` | HIGH | ✅ |
| `corrupted_metadata` | CRITICAL | ✅ |
| `nodata_mismatch` | MEDIUM | ✅ |
| `data_gaps` | MEDIUM | ✅ |
| `missing_overviews` | LOW | ✅ |
| `wrong_dtype` | LOW | ✅ |
| `band_order` | MEDIUM | ✅ |

---

## Custom plugins

```python
from geo_repair.plugins import RepairPlugin, register_plugin
from geo_repair.models import IssueRecord, RepairAction

class MyCustomFix(RepairPlugin):
    issue_id = "my_custom_issue"
    name     = "Custom fix"

    def can_fix(self, issue: IssueRecord) -> bool:
        return issue.issue_id == self.issue_id

    def fix(self, path, issue, dry_run=False) -> RepairAction:
        # ... your logic here ...
        return RepairAction(issue_id=self.issue_id, description="Fixed!", features_affected=1)

register_plugin(MyCustomFix())
```

See [Plugin Development](docs/plugin-development.md) for the full guide.

---

## Safety

- ✅ **Backup first** — originals copied before any write
- ✅ **Dry-run mode** — `--dry-run` previews everything without touching files
- ✅ **Atomic writes** — all raster edits go through a temp file; partial writes never
  overwrite originals
- ✅ **Shapefile companions** — `.dbf`, `.shx`, `.prj`, `.cpg` all backed up together

---

## Dependencies

| Package | Use |
|---------|-----|
| `shapely` | Geometry repair |
| `geopandas` | Vector I/O |
| `pyproj` | CRS detection |
| `rasterio` | Raster I/O |
| `numpy` | Raster arrays |
| `scipy` | Gap interpolation |
| `click` | CLI framework |
| `rich` | Terminal formatting |
| `pydantic` | Data models |

---

## License

[MIT](LICENSE) — © 2026 geo-repair contributors
