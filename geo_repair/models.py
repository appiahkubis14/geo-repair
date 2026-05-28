"""Pydantic models used throughout geo-repair."""

from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


class Severity(str, Enum):
    """Issue severity classification."""
    CRITICAL = "critical"   # Data loss risk / completely broken
    HIGH     = "high"       # Significant quality impact
    MEDIUM   = "medium"     # Moderate impact
    LOW      = "low"        # Minor cosmetic / optional fix


class IssueCategory(str, Enum):
    """Broad category of the detected issue."""
    GEOMETRY   = "geometry"
    CRS        = "crs"
    TOPOLOGY   = "topology"
    ATTRIBUTES = "attributes"
    RASTER_META  = "raster_metadata"
    RASTER_DATA  = "raster_data"
    CORRUPTION   = "corruption"


class FileType(str, Enum):
    """Supported file type categories."""
    VECTOR = "vector"
    RASTER = "raster"
    UNKNOWN = "unknown"


class IssueRecord(BaseModel):
    """A single detected problem in a geospatial file."""

    issue_id: str = Field(..., description="Unique slug, e.g. 'invalid_geometry'")
    category: IssueCategory
    severity: Severity
    description: str
    count: int = Field(default=0, description="Number of affected features/pixels")
    detail: Optional[str] = None
    auto_fixable: bool = True
    fix_description: Optional[str] = None
    affected_rows: Optional[list[int]] = None  # row indices for vector issues
    metadata: dict[str, Any] = Field(default_factory=dict)


class RepairAction(BaseModel):
    """Record of a repair applied to a file."""

    issue_id: str
    description: str
    features_affected: int = 0
    success: bool = True
    detail: Optional[str] = None


class FileStats(BaseModel):
    """Basic statistics for a geospatial file."""

    file_type: FileType
    feature_count: Optional[int] = None       # vector only
    geometry_types: Optional[list[str]] = None
    crs: Optional[str] = None
    bounds: Optional[list[float]] = None       # [minx, miny, maxx, maxy]
    file_size_bytes: Optional[int] = None
    # raster only
    width: Optional[int] = None
    height: Optional[int] = None
    band_count: Optional[int] = None
    dtype: Optional[str] = None
    nodata: Optional[float] = None
    # quality
    null_count: Optional[int] = None
    invalid_geom_count: Optional[int] = None
    empty_geom_count: Optional[int] = None
    duplicate_count: Optional[int] = None
