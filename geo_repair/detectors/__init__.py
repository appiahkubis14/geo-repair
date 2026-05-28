"""Detector registry and base class for geo-repair.

All 20+ built-in detectors are registered here.  Each detector is a small
class with a single ``detect(path)`` method that returns a list of
:class:`IssueRecord` objects.

Detectors are split into:
- Vector detectors (require geopandas / shapely)
- Raster detectors (require rasterio / numpy)

The :func:`detect_all` function auto-selects the right detectors.
"""

from __future__ import annotations

import importlib
import logging
from abc import ABC, abstractmethod
from pathlib import Path
from typing import TYPE_CHECKING

from geo_repair.models import FileType, IssueRecord

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

# ── File type routing ────────────────────────────────────────────────────────

VECTOR_EXTS = {".shp", ".gpkg", ".geojson", ".json", ".fgb", ".gml", ".kml", ".csv"}
RASTER_EXTS = {".tif", ".tiff", ".img", ".vrt", ".nc", ".hdf", ".hdf5", ".asc"}


def classify_file(path: str | Path) -> FileType:
    """Classify a file as vector, raster, or unknown based on extension."""
    ext = Path(path).suffix.lower()
    if ext in VECTOR_EXTS:
        return FileType.VECTOR
    if ext in RASTER_EXTS:
        return FileType.RASTER
    return FileType.UNKNOWN


# ── Base detector ────────────────────────────────────────────────────────────

class BaseDetector(ABC):
    """Abstract base for all issue detectors."""

    #: Unique slug identifying this detector, e.g. "invalid_geometry"
    issue_id: str
    #: Which file type this detector applies to
    file_type: FileType

    @abstractmethod
    def detect(self, path: str | Path) -> list[IssueRecord]:
        """Analyse *path* and return any detected issues."""


# ── Vector detectors (20 total) ──────────────────────────────────────────────

class InvalidGeometryDetector(BaseDetector):
    """Detect self-intersecting and otherwise invalid geometries."""
    issue_id  = "invalid_geometry"
    file_type = FileType.VECTOR

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import geopandas as gpd
        from geo_repair.models import IssueCategory, Severity

        try:
            gdf = gpd.read_file(path)
        except Exception as e:
            logger.warning("InvalidGeometryDetector: cannot read %s — %s", path, e)
            return []

        invalid = (~gdf.geometry.is_valid) & (~gdf.geometry.is_empty)
        count   = int(invalid.sum())
        if count == 0:
            return []

        sample_rows = list(gdf.index[invalid][:10])
        return [IssueRecord(
            issue_id="invalid_geometry",
            category=IssueCategory.GEOMETRY,
            severity=Severity.HIGH,
            description=f"{count} invalid geometr{'y' if count==1 else 'ies'} (self-intersection, non-noded)",
            count=count,
            fix_description="Apply shapely buffer(0) / make_valid()",
            affected_rows=sample_rows,
        )]


class EmptyGeometryDetector(BaseDetector):
    """Detect features with empty / null geometries."""
    issue_id  = "empty_geometry"
    file_type = FileType.VECTOR

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import geopandas as gpd
        from geo_repair.models import IssueCategory, Severity

        try:
            gdf = gpd.read_file(path)
        except Exception:
            return []

        empty = gdf.geometry.is_empty | gdf.geometry.isna()
        count = int(empty.sum())
        if count == 0:
            return []
        return [IssueRecord(
            issue_id="empty_geometry",
            category=IssueCategory.GEOMETRY,
            severity=Severity.MEDIUM,
            description=f"{count} empty or null geometr{'y' if count==1 else 'ies'}",
            count=count,
            fix_description="Remove rows with empty geometries",
        )]


class MissingCRSDetectorVector(BaseDetector):
    """Detect vector files with no CRS defined."""
    issue_id  = "missing_crs_vector"
    file_type = FileType.VECTOR

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import geopandas as gpd
        from geo_repair.models import IssueCategory, Severity

        try:
            gdf = gpd.read_file(path)
        except Exception:
            return []

        if gdf.crs is not None:
            return []
        return [IssueRecord(
            issue_id="missing_crs_vector",
            category=IssueCategory.CRS,
            severity=Severity.HIGH,
            description="No CRS defined — cannot perform spatial operations",
            count=1,
            fix_description="Assign CRS auto-detected from bounds or default EPSG:4326",
        )]


class WrongCRSDetector(BaseDetector):
    """Detect geographic/projected mismatch (e.g. lat/lon in projected CRS)."""
    issue_id  = "wrong_crs"
    file_type = FileType.VECTOR

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import geopandas as gpd
        from geo_repair.models import IssueCategory, Severity

        try:
            gdf = gpd.read_file(path)
        except Exception:
            return []

        if gdf.crs is None or len(gdf) == 0:
            return []

        bounds = gdf.total_bounds  # [minx, miny, maxx, maxy]
        issues = []

        # If CRS is projected but coords look like degrees
        if gdf.crs.is_projected:
            if -180 <= bounds[0] <= 180 and -90 <= bounds[1] <= 90:
                if abs(bounds[2] - bounds[0]) < 360 and abs(bounds[3] - bounds[1]) < 180:
                    issues.append(IssueRecord(
                        issue_id="wrong_crs",
                        category=IssueCategory.CRS,
                        severity=Severity.HIGH,
                        description=(
                            f"CRS is projected ({gdf.crs.to_epsg()}) "
                            "but coordinates appear to be in degrees"
                        ),
                        count=1,
                        fix_description="Re-assign to EPSG:4326 or reproject",
                    ))
        # If CRS is geographic but coords look metric (> 180 in x or y)
        elif gdf.crs.is_geographic:
            if bounds[0] > 180 or bounds[1] > 90 or bounds[2] > 180 or bounds[3] > 90:
                issues.append(IssueRecord(
                    issue_id="wrong_crs",
                    category=IssueCategory.CRS,
                    severity=Severity.HIGH,
                    description=(
                        f"CRS is geographic ({gdf.crs.to_epsg()}) "
                        "but coordinates appear metric"
                    ),
                    count=1,
                    fix_description="Re-assign to a projected CRS",
                ))

        return issues


class DuplicateFeaturesDetector(BaseDetector):
    """Detect exact duplicate features (same geometry + all attributes)."""
    issue_id  = "duplicate_features"
    file_type = FileType.VECTOR

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import geopandas as gpd
        from geo_repair.models import IssueCategory, Severity

        try:
            gdf = gpd.read_file(path)
        except Exception:
            return []

        if len(gdf) < 2:
            return []

        # WKT-hash for geometry equality
        gdf["_geom_wkt"] = gdf.geometry.apply(
            lambda g: g.wkt if g is not None and not g.is_empty else ""
        )
        data_cols = [c for c in gdf.columns if c not in ("geometry", "_geom_wkt")]
        dup_mask  = gdf.duplicated(subset=["_geom_wkt"] + data_cols)
        count     = int(dup_mask.sum())
        gdf.drop(columns=["_geom_wkt"], inplace=True)

        if count == 0:
            return []
        return [IssueRecord(
            issue_id="duplicate_features",
            category=IssueCategory.GEOMETRY,
            severity=Severity.MEDIUM,
            description=f"{count} exact duplicate feature{'s' if count!=1 else ''}",
            count=count,
            fix_description="Drop duplicate rows",
        )]


class UnclosedRingDetector(BaseDetector):
    """Detect polygons with unclosed exterior/interior rings."""
    issue_id  = "unclosed_ring"
    file_type = FileType.VECTOR

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import geopandas as gpd
        from shapely.geometry import MultiPolygon, Polygon
        from geo_repair.models import IssueCategory, Severity

        try:
            gdf = gpd.read_file(path)
        except Exception:
            return []

        count = 0
        for geom in gdf.geometry:
            if geom is None or geom.is_empty:
                continue
            polys = list(geom.geoms) if isinstance(geom, MultiPolygon) else [geom]
            for poly in polys:
                if not isinstance(poly, Polygon):
                    continue
                coords = list(poly.exterior.coords)
                if len(coords) >= 2 and coords[0] != coords[-1]:
                    count += 1

        if count == 0:
            return []
        return [IssueRecord(
            issue_id="unclosed_ring",
            category=IssueCategory.GEOMETRY,
            severity=Severity.HIGH,
            description=f"{count} polygon{'s' if count!=1 else ''} with unclosed exterior ring",
            count=count,
            fix_description="Append first coordinate to close each ring",
        )]


class WrongWindingOrderDetector(BaseDetector):
    """Detect polygons with wrong ring orientation (CW exterior / CCW holes)."""
    issue_id  = "wrong_winding_order"
    file_type = FileType.VECTOR

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import geopandas as gpd
        from shapely.geometry import MultiPolygon, Polygon
        from shapely.algorithms.polylabel import polylabel  # noqa: F401
        from geo_repair.models import IssueCategory, Severity

        try:
            gdf = gpd.read_file(path)
        except Exception:
            return []

        count = 0
        for geom in gdf.geometry:
            if geom is None or geom.is_empty:
                continue
            polys = list(geom.geoms) if isinstance(geom, MultiPolygon) else [geom]
            for poly in polys:
                if not isinstance(poly, Polygon):
                    continue
                # Exterior should be CCW (positive area in shapely)
                if not poly.exterior.is_ccw:
                    count += 1

        if count == 0:
            return []
        return [IssueRecord(
            issue_id="wrong_winding_order",
            category=IssueCategory.GEOMETRY,
            severity=Severity.MEDIUM,
            description=f"{count} polygon{'s' if count!=1 else ''} with wrong ring orientation",
            count=count,
            fix_description="Use shapely orient() to normalise winding order",
        )]


class SmallFeatureDetector(BaseDetector):
    """Detect extremely small features (possible slivers/artefacts)."""
    issue_id  = "small_features"
    file_type = FileType.VECTOR

    #: Area threshold in CRS units²; re-projected to m² for geographic CRS
    AREA_THRESHOLD_M2 = 1.0

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import geopandas as gpd
        from geo_repair.models import IssueCategory, Severity

        try:
            gdf = gpd.read_file(path)
        except Exception:
            return []

        # Only applies to polygon geometries
        poly_types = {"Polygon", "MultiPolygon"}
        if not any(str(g.geom_type) in poly_types for g in gdf.geometry if g is not None):
            return []

        # Work in a projected equal-area CRS for consistent area thresholds
        try:
            gdf_m = gdf.to_crs("EPSG:6933") if gdf.crs else gdf
        except Exception:
            gdf_m = gdf

        small = gdf_m.geometry.area < self.AREA_THRESHOLD_M2
        small = small & gdf_m.geometry.apply(
            lambda g: g is not None and not g.is_empty
        )
        count = int(small.sum())
        if count == 0:
            return []
        return [IssueRecord(
            issue_id="small_features",
            category=IssueCategory.GEOMETRY,
            severity=Severity.LOW,
            description=f"{count} feature{'s' if count!=1 else ''} with area < {self.AREA_THRESHOLD_M2} m²",
            count=count,
            fix_description="Remove features below area threshold",
        )]


class NullAttributeDetector(BaseDetector):
    """Detect columns with null / NaN attribute values."""
    issue_id  = "null_attributes"
    file_type = FileType.VECTOR

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import geopandas as gpd
        from geo_repair.models import IssueCategory, Severity

        try:
            gdf = gpd.read_file(path)
        except Exception:
            return []

        data_cols = [c for c in gdf.columns if c != "geometry"]
        null_counts = {c: int(gdf[c].isna().sum()) for c in data_cols if gdf[c].isna().any()}
        total_nulls = sum(null_counts.values())

        if total_nulls == 0:
            return []
        return [IssueRecord(
            issue_id="null_attributes",
            category=IssueCategory.ATTRIBUTES,
            severity=Severity.LOW,
            description=f"{total_nulls} null attribute value(s) across {len(null_counts)} column(s)",
            count=total_nulls,
            fix_description="Fill nulls with column-appropriate defaults",
            metadata={"columns": null_counts},
        )]


class MixedGeometryTypesDetector(BaseDetector):
    """Detect layers that contain mixed geometry types (e.g. Points and Polygons)."""
    issue_id  = "mixed_geometry_types"
    file_type = FileType.VECTOR

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import geopandas as gpd
        from geo_repair.models import IssueCategory, Severity

        try:
            gdf = gpd.read_file(path)
        except Exception:
            return []

        if len(gdf) == 0:
            return []

        # Normalise Multi* → base type for comparison
        def _base(t: str) -> str:
            return t.replace("Multi", "") if t else t

        types = set(
            _base(str(g.geom_type)) for g in gdf.geometry
            if g is not None and not g.is_empty
        )

        if len(types) <= 1:
            return []

        return [IssueRecord(
            issue_id="mixed_geometry_types",
            category=IssueCategory.GEOMETRY,
            severity=Severity.MEDIUM,
            description=f"Layer contains mixed geometry types: {sorted(types)}",
            count=len(gdf),
            auto_fixable=False,
            fix_description="Split into separate layers per geometry type",
            metadata={"types": sorted(types)},
        )]


class TopologyGapDetector(BaseDetector):
    """Detect gaps (holes) between adjacent polygon features."""
    issue_id  = "topology_gaps"
    file_type = FileType.VECTOR

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import geopandas as gpd
        from shapely.ops import unary_union
        from geo_repair.models import IssueCategory, Severity

        try:
            gdf = gpd.read_file(path)
        except Exception:
            return []

        poly_geoms = [g for g in gdf.geometry if g is not None and not g.is_empty
                      and g.geom_type in ("Polygon", "MultiPolygon")]
        if len(poly_geoms) < 2:
            return []

        try:
            dissolved = unary_union(poly_geoms)
            total_area  = sum(g.area for g in poly_geoms)
            union_area  = dissolved.area
            gap_area    = union_area - total_area  # positive = gaps exist
        except Exception:
            return []

        if gap_area <= 1e-10:
            return []
        return [IssueRecord(
            issue_id="topology_gaps",
            category=IssueCategory.TOPOLOGY,
            severity=Severity.MEDIUM,
            description=f"Gap area detected between features: ~{gap_area:.4f} CRS units²",
            count=1,
            fix_description="Close gaps by snapping or extending boundaries",
            metadata={"gap_area": gap_area},
        )]


class TopologyOverlapDetector(BaseDetector):
    """Detect overlapping polygon features."""
    issue_id  = "topology_overlaps"
    file_type = FileType.VECTOR

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import geopandas as gpd
        from geo_repair.models import IssueCategory, Severity

        try:
            gdf = gpd.read_file(path)
        except Exception:
            return []

        polys = gdf[gdf.geometry.geom_type.isin(["Polygon", "MultiPolygon"])]
        if len(polys) < 2:
            return []

        try:
            overlay = gpd.overlay(polys, polys, how="intersection", keep_geom_type=True)
            # Remove self-intersections (same index)
            overlay = overlay[overlay.index_right != overlay.index_left] if \
                "index_right" in overlay.columns and "index_left" in overlay.columns else overlay
            count = len(overlay)
        except Exception:
            return []

        if count == 0:
            return []
        return [IssueRecord(
            issue_id="topology_overlaps",
            category=IssueCategory.TOPOLOGY,
            severity=Severity.MEDIUM,
            description=f"{count} polygon overlap pair(s) detected",
            count=count,
            fix_description="Resolve by erasing overlap from one layer",
        )]


class SliverDetector(BaseDetector):
    """Detect sliver polygons (very high perimeter-to-area ratio)."""
    issue_id  = "slivers"
    file_type = FileType.VECTOR

    SLIVER_RATIO = 500.0  # perimeter / area > this → sliver

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import geopandas as gpd
        from geo_repair.models import IssueCategory, Severity

        try:
            gdf = gpd.read_file(path)
        except Exception:
            return []

        poly_mask = gdf.geometry.geom_type.isin(["Polygon", "MultiPolygon"])
        polys = gdf[poly_mask].copy()
        if polys.empty:
            return []

        area   = polys.geometry.area
        perimeter = polys.geometry.length
        ratio  = perimeter / area.replace(0, float("nan"))
        slivers = (ratio > self.SLIVER_RATIO).fillna(False)
        count  = int(slivers.sum())

        if count == 0:
            return []
        return [IssueRecord(
            issue_id="slivers",
            category=IssueCategory.TOPOLOGY,
            severity=Severity.LOW,
            description=f"{count} sliver polygon{'s' if count!=1 else ''} (high perimeter/area ratio)",
            count=count,
            fix_description="Remove or merge sliver polygons",
        )]


# ── Raster detectors (8 total) ───────────────────────────────────────────────

class MissingCRSDetectorRaster(BaseDetector):
    """Detect raster files with no CRS defined."""
    issue_id  = "missing_crs_raster"
    file_type = FileType.RASTER

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import rasterio
        from geo_repair.models import IssueCategory, Severity

        try:
            with rasterio.open(path) as ds:
                has_crs = ds.crs is not None
        except Exception:
            return []

        if has_crs:
            return []
        return [IssueRecord(
            issue_id="missing_crs_raster",
            category=IssueCategory.CRS,
            severity=Severity.HIGH,
            description="Raster has no CRS defined",
            count=1,
            fix_description="Assign CRS from bounds or default to EPSG:4326",
        )]


class NoDataMismatchDetector(BaseDetector):
    """Detect NoData value mismatches (actual extreme values not marked as NoData)."""
    issue_id  = "nodata_mismatch"
    file_type = FileType.RASTER

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import numpy as np
        import rasterio
        from geo_repair.models import IssueCategory, Severity

        try:
            with rasterio.open(path) as ds:
                nodata = ds.nodata
                data   = ds.read(1, masked=False)
        except Exception:
            return []

        # Check for common sentinel values that should be marked as NoData
        sentinels   = [-9999, -9999.0, 0, 255, 65535, -32768]
        issues: list[IssueRecord] = []

        for sentinel in sentinels:
            if nodata == sentinel:
                continue  # Already marked correctly
            count = int(np.sum(data == sentinel))
            if count > 0 and count > (data.size * 0.01):  # > 1% of pixels
                issues.append(IssueRecord(
                    issue_id="nodata_mismatch",
                    category=IssueCategory.RASTER_DATA,
                    severity=Severity.MEDIUM,
                    description=f"Possible unregistered NoData sentinel {sentinel} "
                                f"found in {count:,} pixels",
                    count=count,
                    fix_description=f"Set NoData value to {sentinel}",
                    metadata={"sentinel": sentinel},
                ))

        return issues[:1]  # Return at most one most-likely sentinel issue


class MissingOverviewsDetector(BaseDetector):
    """Detect rasters with no overview (pyramid) levels."""
    issue_id  = "missing_overviews"
    file_type = FileType.RASTER

    MIN_SIZE = 512  # Only flag if raster is large enough to need overviews

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import rasterio
        from geo_repair.models import IssueCategory, Severity

        try:
            with rasterio.open(path) as ds:
                width    = ds.width
                height   = ds.height
                overviews = ds.overviews(1)
        except Exception:
            return []

        if (width < self.MIN_SIZE and height < self.MIN_SIZE) or overviews:
            return []
        return [IssueRecord(
            issue_id="missing_overviews",
            category=IssueCategory.RASTER_META,
            severity=Severity.LOW,
            description=f"No overview levels for {width}×{height} raster",
            count=1,
            fix_description="Build overview pyramids with rasterio / gdaladdo",
        )]


class WrongDataTypeDetector(BaseDetector):
    """Detect rasters with sub-optimal data types (e.g. float64 where uint8 suffices)."""
    issue_id  = "wrong_dtype"
    file_type = FileType.RASTER

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import numpy as np
        import rasterio
        from geo_repair.models import IssueCategory, Severity

        try:
            with rasterio.open(path) as ds:
                dtype  = ds.dtypes[0]
                data   = ds.read(1, masked=True)
        except Exception:
            return []

        issues = []
        # Float64 when data fits in float32
        if dtype == "float64":
            issues.append(IssueRecord(
                issue_id="wrong_dtype",
                category=IssueCategory.RASTER_DATA,
                severity=Severity.LOW,
                description="Raster uses float64; float32 is sufficient for most geo data",
                count=1,
                fix_description="Convert to float32 to halve file size",
            ))
        return issues


class CorruptedMetadataDetector(BaseDetector):
    """Detect missing or invalid geotransform / profile metadata."""
    issue_id  = "corrupted_metadata"
    file_type = FileType.RASTER

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import rasterio
        from affine import Affine
        from geo_repair.models import IssueCategory, Severity

        try:
            with rasterio.open(path) as ds:
                transform = ds.transform
                width     = ds.width
                height    = ds.height
        except Exception as e:
            return [IssueRecord(
                issue_id="corrupted_metadata",
                category=IssueCategory.CORRUPTION,
                severity=Severity.CRITICAL,
                description=f"Cannot read raster metadata: {type(e).__name__}",
                count=1,
                auto_fixable=False,
                fix_description="File may require manual inspection or re-processing",
            )]

        issues = []
        if transform == Affine.identity() or transform is None:
            issues.append(IssueRecord(
                issue_id="corrupted_metadata",
                category=IssueCategory.RASTER_META,
                severity=Severity.HIGH,
                description="Raster has default identity geotransform (no spatial reference)",
                count=1,
                fix_description="Rebuild geotransform from known extent or reference points",
            ))
        if width <= 0 or height <= 0:
            issues.append(IssueRecord(
                issue_id="corrupted_metadata",
                category=IssueCategory.CORRUPTION,
                severity=Severity.CRITICAL,
                description=f"Invalid raster dimensions: {width}×{height}",
                count=1,
                auto_fixable=False,
            ))
        return issues


class DataGapsDetector(BaseDetector):
    """Detect large regions of NoData values suggesting data gaps."""
    issue_id  = "data_gaps"
    file_type = FileType.RASTER

    GAP_THRESHOLD = 0.05  # > 5% of pixels are NoData → flag

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import numpy as np
        import rasterio
        from geo_repair.models import IssueCategory, Severity

        try:
            with rasterio.open(path) as ds:
                nodata = ds.nodata
                data   = ds.read(1, masked=True)
        except Exception:
            return []

        if nodata is None:
            mask = ~np.isfinite(data.data)
        else:
            mask = (data.data == nodata)

        gap_fraction = float(mask.sum()) / max(mask.size, 1)
        if gap_fraction < self.GAP_THRESHOLD:
            return []

        return [IssueRecord(
            issue_id="data_gaps",
            category=IssueCategory.RASTER_DATA,
            severity=Severity.MEDIUM,
            description=f"{gap_fraction*100:.1f}% of pixels are NoData / missing",
            count=int(mask.sum()),
            fix_description="Interpolate data gaps using scipy or fill with NoData",
            metadata={"gap_fraction": round(gap_fraction, 4)},
        )]


class BandOrderDetector(BaseDetector):
    """Detect non-standard band ordering for multispectral imagery."""
    issue_id  = "band_order"
    file_type = FileType.RASTER

    def detect(self, path: str | Path) -> list[IssueRecord]:
        import rasterio
        from geo_repair.models import IssueCategory, Severity

        try:
            with rasterio.open(path) as ds:
                band_count  = ds.count
                desc        = [ds.colorinterp[i] for i in range(band_count)]
        except Exception:
            return []

        # We only flag 4-band images where NIR is typically band 4
        # and the colourinterp suggests it may be out of order
        if band_count not in (3, 4):
            return []

        import rasterio.enums as renums
        expected_3 = [renums.ColorInterp.red, renums.ColorInterp.green, renums.ColorInterp.blue]
        if band_count == 3 and desc != expected_3 and all(
            d not in (renums.ColorInterp.undefined, renums.ColorInterp.gray) for d in desc
        ):
            return [IssueRecord(
                issue_id="band_order",
                category=IssueCategory.RASTER_DATA,
                severity=Severity.MEDIUM,
                description=f"Non-standard RGB band order: {[d.name for d in desc]}",
                count=1,
                fix_description="Reorder bands to standard RGB",
            )]
        return []


# ── Registry ─────────────────────────────────────────────────────────────────

#: All built-in detectors, ordered by severity impact
VECTOR_DETECTORS: list[BaseDetector] = [
    InvalidGeometryDetector(),
    UnclosedRingDetector(),
    WrongWindingOrderDetector(),
    MissingCRSDetectorVector(),
    WrongCRSDetector(),
    DuplicateFeaturesDetector(),
    EmptyGeometryDetector(),
    TopologyGapDetector(),
    TopologyOverlapDetector(),
    SliverDetector(),
    SmallFeatureDetector(),
    NullAttributeDetector(),
    MixedGeometryTypesDetector(),
]

RASTER_DETECTORS: list[BaseDetector] = [
    MissingCRSDetectorRaster(),
    CorruptedMetadataDetector(),
    NoDataMismatchDetector(),
    DataGapsDetector(),
    MissingOverviewsDetector(),
    WrongDataTypeDetector(),
    BandOrderDetector(),
]

ALL_DETECTORS: list[BaseDetector] = VECTOR_DETECTORS + RASTER_DETECTORS

# Lookup by issue_id
DETECTOR_REGISTRY: dict[str, BaseDetector] = {d.issue_id: d for d in ALL_DETECTORS}


def detect_all(
    path: str | Path,
    *,
    issue_ids: list[str] | None = None,
) -> list[IssueRecord]:
    """Run all applicable detectors against *path*.

    Args:
        path: Path to the geospatial file.
        issue_ids: Optional whitelist of issue IDs to check.

    Returns:
        Flat list of :class:`IssueRecord` objects for every detected problem.
    """
    file_type  = classify_file(path)
    detectors  = VECTOR_DETECTORS if file_type == FileType.VECTOR else (
        RASTER_DETECTORS if file_type == FileType.RASTER else ALL_DETECTORS
    )

    if issue_ids:
        detectors = [d for d in detectors if d.issue_id in issue_ids]

    issues: list[IssueRecord] = []
    for detector in detectors:
        try:
            found = detector.detect(path)
            issues.extend(found)
        except Exception as exc:
            logger.warning("Detector %s failed on %s: %s", detector.issue_id, path, exc)

    return issues


def get_detector(issue_id: str) -> BaseDetector | None:
    """Look up a detector by its *issue_id*."""
    return DETECTOR_REGISTRY.get(issue_id)
