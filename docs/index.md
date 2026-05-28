# geo-repair

**Automatic detection and repair of geospatial data issues.**

geo-repair finds and fixes 20+ common problems in vector and raster files — invalid
geometries, missing CRS, NoData mismatches, topology errors, and more — with a single
command and zero data loss.

---

## Quick start

```bash
pip install geo-repair

# Check a file (no changes)
geo-repair validate broken.shp

# Fix everything automatically (with backup)
geo-repair fix broken.shp --auto

# Preview what would be repaired
geo-repair fix broken.shp --dry-run

# Batch-repair a directory
geo-repair repair-all ./data/ --recursive --backup

# Explain what is wrong in plain English
geo-repair explain error.geojson

# Before/after quality statistics
geo-repair stats broken.gpkg
```

## Python API

```python
from geo_repair import GeoRepair, RepairReport

repair = GeoRepair()
report = repair.fix("broken.gpkg")

print(report.fixes_applied)      # ['fixed_geometries', 'added_crs']
print(report.issues_remaining)   # []
print(report.quality_score)      # 95.5

# Preview changes (no write)
diff = repair.preview("broken.shp")
diff.show()

# Batch repair
from pathlib import Path
for f in Path("data/").glob("*.shp"):
    report = repair.fix(f, backup=True)
```

## Supported formats

| Format | Extension | Type |
|--------|-----------|------|
| ESRI Shapefile | `.shp` | Vector |
| GeoPackage | `.gpkg` | Vector |
| GeoJSON | `.geojson` | Vector |
| FlatGeobuf | `.fgb` | Vector |
| GeoTIFF | `.tif` / `.tiff` | Raster |
| ERDAS Imagine | `.img` | Raster |
| Virtual Raster | `.vrt` | Raster |

## Detected & repaired issues

### Vector (12)
| Issue ID | Severity | Description |
|----------|----------|-------------|
| `invalid_geometry` | HIGH | Self-intersecting polygons |
| `empty_geometry` | MEDIUM | Null or zero-extent features |
| `missing_crs_vector` | HIGH | No CRS defined |
| `wrong_crs` | HIGH | CRS/coordinate mismatch |
| `duplicate_features` | MEDIUM | Exact duplicate rows |
| `unclosed_ring` | HIGH | Polygon rings not closed |
| `wrong_winding_order` | MEDIUM | CW exterior rings |
| `small_features` | LOW | Area below threshold |
| `null_attributes` | LOW | Null attribute values |
| `topology_gaps` | MEDIUM | Gaps between polygons |
| `topology_overlaps` | MEDIUM | Overlapping polygons |
| `slivers` | LOW | High perimeter/area ratio |

### Raster (8)
| Issue ID | Severity | Description |
|----------|----------|-------------|
| `missing_crs_raster` | HIGH | No CRS defined |
| `corrupted_metadata` | CRITICAL | Identity/missing geotransform |
| `nodata_mismatch` | MEDIUM | Unregistered sentinel value |
| `data_gaps` | MEDIUM | >5% NoData pixels |
| `missing_overviews` | LOW | No pyramid levels |
| `wrong_dtype` | LOW | float64 instead of float32 |
| `band_order` | MEDIUM | Non-standard band sequence |

## Safety guarantees

- **Backup first**: originals are copied before any modification
- **Dry-run mode**: inspect what would change without touching files
- **Atomic writes**: temporary files are used; partial writes never replace originals
- **Plugin system**: extend with custom rules without modifying core code
