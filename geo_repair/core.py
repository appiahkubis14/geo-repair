"""RepairEngine and GeoRepair — the main orchestrator.

Architecture:
  GeoRepair          Public API (thin wrapper with convenience defaults)
  └── RepairEngine   Core logic: detect → backup → repair → report
        ├── detectors/       issue detection (20+ detectors)
        ├── vector/*         geometry/CRS/topology/attribute repair
        ├── raster/*         metadata/nodata/corruption repair
        └── plugins/         custom plugin dispatch
"""

from __future__ import annotations

import logging
import shutil
import time
from pathlib import Path
from typing import Optional

from geo_repair.exceptions import (
    BackupError,
    GeoRepairError,
    RepairError,
    UnsupportedFormatError,
)
from geo_repair.models import FileStats, FileType, IssueRecord, RepairAction
from geo_repair.report import RepairDiff, RepairReport
from geo_repair.detectors import classify_file, detect_all, VECTOR_EXTS, RASTER_EXTS

logger = logging.getLogger(__name__)


# ── Stats helpers ─────────────────────────────────────────────────────────────

def _collect_vector_stats(path: str | Path) -> FileStats:
    """Gather FileStats for a vector file."""
    import geopandas as gpd

    try:
        gdf  = gpd.read_file(path)
        null_count = int(sum(
            gdf[c].isna().sum()
            for c in gdf.columns if c != "geometry"
        ))
        invalid_count = int((~gdf.geometry.is_valid & ~gdf.geometry.is_empty).sum())
        empty_count   = int((gdf.geometry.is_empty | gdf.geometry.isna()).sum())
        dup_count     = int(gdf.duplicated().sum())
        bounds        = list(map(float, gdf.total_bounds)) if len(gdf) > 0 else None
        gtypes        = list(gdf.geometry.geom_type.dropna().unique())

        return FileStats(
            file_type=FileType.VECTOR,
            feature_count=len(gdf),
            geometry_types=gtypes,
            crs=str(gdf.crs) if gdf.crs else None,
            bounds=bounds,
            file_size_bytes=Path(path).stat().st_size,
            null_count=null_count,
            invalid_geom_count=invalid_count,
            empty_geom_count=empty_count,
            duplicate_count=dup_count,
        )
    except Exception as exc:
        logger.warning("_collect_vector_stats failed for %s: %s", path, exc)
        return FileStats(file_type=FileType.VECTOR)


def _collect_raster_stats(path: str | Path) -> FileStats:
    """Gather FileStats for a raster file."""
    import rasterio
    import numpy as np

    try:
        with rasterio.open(path) as src:
            return FileStats(
                file_type=FileType.RASTER,
                crs=str(src.crs) if src.crs else None,
                bounds=list(src.bounds),
                file_size_bytes=Path(path).stat().st_size,
                width=src.width,
                height=src.height,
                band_count=src.count,
                dtype=str(src.dtypes[0]),
                nodata=float(src.nodata) if src.nodata is not None else None,
            )
    except Exception as exc:
        logger.warning("_collect_raster_stats failed for %s: %s", path, exc)
        return FileStats(file_type=FileType.RASTER)


def _collect_stats(path: str | Path) -> FileStats:
    ft = classify_file(path)
    if ft == FileType.VECTOR:
        return _collect_vector_stats(path)
    return _collect_raster_stats(path)


# ── Backup helper ─────────────────────────────────────────────────────────────

def _make_backup(path: Path) -> Path:
    """Create a timestamped backup copy of *path*.

    Shapefile companions (.dbf, .shx, .prj, .cpg) are also copied.

    Returns:
        Path to the backup copy.

    Raises:
        BackupError: If copy fails.
    """
    import datetime
    ts      = datetime.datetime.utcnow().strftime("%Y%m%dT%H%M%S")
    backup  = path.with_name(f"{path.stem}__georepair_backup_{ts}{path.suffix}")

    try:
        shutil.copy2(path, backup)
        # Shapefile companions
        if path.suffix.lower() == ".shp":
            for ext in (".dbf", ".shx", ".prj", ".cpg"):
                companion = path.with_suffix(ext)
                if companion.exists():
                    shutil.copy2(companion, backup.with_suffix(ext))
        logger.info("Backup created: %s", backup)
        return backup
    except OSError as exc:
        raise BackupError(str(path), str(exc)) from exc


# ── Vector repair dispatcher ──────────────────────────────────────────────────

def _repair_vector(
    path: Path,
    issues: list[IssueRecord],
    dry_run: bool,
    crs_override: Optional[str],
) -> tuple[list[RepairAction], list[IssueRecord]]:
    """Apply all vector repairs.

    Returns (actions_applied, issues_not_fixed).
    """
    import geopandas as gpd
    from geo_repair.vector.geometry import (
        fix_invalid_geometries, fix_empty_geometries,
        fix_unclosed_rings, fix_winding_order,
        fix_small_features, remove_duplicate_features,
    )
    from geo_repair.vector.crs import assign_crs_vector, reassign_crs_vector
    from geo_repair.vector.topology import fix_topology_overlaps, remove_slivers
    from geo_repair.vector.attributes import fill_null_attributes

    actions: list[RepairAction] = []
    unfixed: list[IssueRecord]  = []
    issue_ids = {i.issue_id for i in issues}

    if dry_run:
        for issue in issues:
            actions.append(RepairAction(
                issue_id=issue.issue_id,
                description=f"[dry-run] Would repair: {issue.description}",
                features_affected=issue.count,
            ))
        return actions, []

    try:
        gdf = gpd.read_file(path)
    except Exception as exc:
        return [], issues

    changed = False

    if "missing_crs_vector" in issue_ids:
        target_crs = crs_override or "auto"
        gdf, assigned = assign_crs_vector(gdf, crs=target_crs)
        actions.append(RepairAction(
            issue_id="missing_crs_vector",
            description=f"Assigned CRS {assigned}",
            features_affected=len(gdf),
        ))
        changed = True

    if "wrong_crs" in issue_ids:
        target = crs_override or "EPSG:4326"
        gdf, old, new = reassign_crs_vector(gdf, target_crs=target)
        actions.append(RepairAction(
            issue_id="wrong_crs",
            description=f"Re-assigned CRS {old} → {new}",
            features_affected=len(gdf),
        ))
        changed = True

    if "unclosed_ring" in issue_ids:
        gdf, n = fix_unclosed_rings(gdf)
        actions.append(RepairAction(issue_id="unclosed_ring",
                                    description=f"Closed rings on {n} polygon(s)", features_affected=n))
        changed = True

    if "wrong_winding_order" in issue_ids:
        gdf, n = fix_winding_order(gdf)
        actions.append(RepairAction(issue_id="wrong_winding_order",
                                    description=f"Fixed winding order on {n} polygon(s)", features_affected=n))
        changed = True

    if "invalid_geometry" in issue_ids:
        gdf, n = fix_invalid_geometries(gdf)
        actions.append(RepairAction(issue_id="invalid_geometry",
                                    description=f"Repaired {n} invalid geometr{'y' if n==1 else 'ies'}",
                                    features_affected=n))
        changed = True

    if "empty_geometry" in issue_ids:
        gdf, n = fix_empty_geometries(gdf)
        actions.append(RepairAction(issue_id="empty_geometry",
                                    description=f"Removed {n} empty geometr{'y' if n==1 else 'ies'}",
                                    features_affected=n))
        changed = True

    if "duplicate_features" in issue_ids:
        gdf, n = remove_duplicate_features(gdf)
        actions.append(RepairAction(issue_id="duplicate_features",
                                    description=f"Removed {n} duplicate feature(s)", features_affected=n))
        changed = True

    if "topology_overlaps" in issue_ids:
        gdf, n = fix_topology_overlaps(gdf)
        actions.append(RepairAction(issue_id="topology_overlaps",
                                    description=f"Resolved {n} overlap(s)", features_affected=n))
        changed = True

    if "slivers" in issue_ids:
        gdf, n = remove_slivers(gdf)
        actions.append(RepairAction(issue_id="slivers",
                                    description=f"Removed {n} sliver(s)", features_affected=n))
        changed = True

    if "small_features" in issue_ids:
        gdf, n = fix_small_features(gdf)
        actions.append(RepairAction(issue_id="small_features",
                                    description=f"Removed {n} sub-threshold feature(s)", features_affected=n))
        changed = True

    if "null_attributes" in issue_ids:
        gdf, n = fill_null_attributes(gdf)
        actions.append(RepairAction(issue_id="null_attributes",
                                    description=f"Filled {n} null attribute value(s)", features_affected=n))
        changed = True

    # topology_gaps is not auto-fixable
    if "topology_gaps" in issue_ids:
        gap_issue = next(i for i in issues if i.issue_id == "topology_gaps")
        if gap_issue.auto_fixable:
            pass  # currently flagged; skip auto-repair
        unfixed.append(gap_issue)

    if changed:
        try:
            gdf.to_file(path, driver=_driver_for_ext(path.suffix))
        except Exception as exc:
            raise RepairError("vector_write", str(exc)) from exc

    return actions, unfixed


def _driver_for_ext(ext: str) -> str:
    mapping = {
        ".shp":     "ESRI Shapefile",
        ".gpkg":    "GPKG",
        ".geojson": "GeoJSON",
        ".json":    "GeoJSON",
        ".fgb":     "FlatGeobuf",
    }
    return mapping.get(ext.lower(), "GPKG")


# ── Raster repair dispatcher ──────────────────────────────────────────────────

def _repair_raster(
    path: Path,
    issues: list[IssueRecord],
    dry_run: bool,
    crs_override: Optional[str],
) -> tuple[list[RepairAction], list[IssueRecord]]:
    """Apply all raster repairs in-place (writes to same path)."""
    import tempfile, os, shutil as _sh
    from geo_repair.raster.metadata import (
        assign_crs_raster, rebuild_geotransform, build_overviews,
        convert_dtype, reorder_bands,
    )
    from geo_repair.raster.nodata import detect_nodata_sentinel, set_nodata_value, fill_data_gaps

    actions: list[RepairAction] = []
    unfixed: list[IssueRecord]  = []
    issue_ids = {i.issue_id for i in issues}

    if dry_run:
        for issue in issues:
            actions.append(RepairAction(
                issue_id=issue.issue_id,
                description=f"[dry-run] Would repair: {issue.description}",
                features_affected=issue.count,
            ))
        return actions, []

    # Work via a temp file to keep the repair atomic
    tmp_fd, tmp_path = tempfile.mkstemp(suffix=path.suffix)
    os.close(tmp_fd)
    _sh.copy2(path, tmp_path)

    try:
        if "missing_crs_raster" in issue_ids:
            target = crs_override or "EPSG:4326"
            fd2, p2 = tempfile.mkstemp(suffix=path.suffix)
            os.close(fd2)
            assign_crs_raster(tmp_path, p2, crs=target)
            _sh.move(p2, tmp_path)
            actions.append(RepairAction(issue_id="missing_crs_raster",
                                        description=f"Assigned CRS {target}", features_affected=1))

        if "corrupted_metadata" in issue_ids:
            fd2, p2 = tempfile.mkstemp(suffix=path.suffix)
            os.close(fd2)
            rebuild_geotransform(tmp_path, p2, crs=crs_override or "EPSG:4326")
            _sh.move(p2, tmp_path)
            actions.append(RepairAction(issue_id="corrupted_metadata",
                                        description="Rebuilt geotransform", features_affected=1))

        if "nodata_mismatch" in issue_ids:
            nd_issue = next(i for i in issues if i.issue_id == "nodata_mismatch")
            sentinel = nd_issue.metadata.get("sentinel")
            if sentinel is not None:
                fd2, p2 = tempfile.mkstemp(suffix=path.suffix)
                os.close(fd2)
                set_nodata_value(tmp_path, p2, nodata_value=float(sentinel))
                _sh.move(p2, tmp_path)
                actions.append(RepairAction(issue_id="nodata_mismatch",
                                            description=f"Set NoData to {sentinel}",
                                            features_affected=nd_issue.count))

        if "data_gaps" in issue_ids:
            gap_issue = next(i for i in issues if i.issue_id == "data_gaps")
            fd2, p2 = tempfile.mkstemp(suffix=path.suffix)
            os.close(fd2)
            filled = fill_data_gaps(tmp_path, p2, method="interpolate")
            _sh.move(p2, tmp_path)
            actions.append(RepairAction(issue_id="data_gaps",
                                        description=f"Filled {filled} gap pixels",
                                        features_affected=filled))

        if "wrong_dtype" in issue_ids:
            fd2, p2 = tempfile.mkstemp(suffix=path.suffix)
            os.close(fd2)
            convert_dtype(tmp_path, p2, target_dtype="float32")
            _sh.move(p2, tmp_path)
            actions.append(RepairAction(issue_id="wrong_dtype",
                                        description="Converted float64 → float32",
                                        features_affected=1))

        if "missing_overviews" in issue_ids:
            build_overviews(tmp_path)
            actions.append(RepairAction(issue_id="missing_overviews",
                                        description="Built overview pyramids",
                                        features_affected=1))

        if "band_order" in issue_ids:
            # Default: reverse BGR→RGB
            fd2, p2 = tempfile.mkstemp(suffix=path.suffix)
            os.close(fd2)
            import rasterio
            with rasterio.open(tmp_path) as src:
                n = src.count
            reorder_bands(tmp_path, p2, order=list(range(n, 0, -1)))
            _sh.move(p2, tmp_path)
            actions.append(RepairAction(issue_id="band_order",
                                        description="Reordered bands to standard order",
                                        features_affected=1))

        # Commit
        _sh.move(tmp_path, str(path))

    except Exception as exc:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise RepairError("raster_repair", str(exc)) from exc

    return actions, unfixed


# ── RepairEngine ──────────────────────────────────────────────────────────────

class RepairEngine:
    """Core repair orchestrator.

    Args:
        backup: If True (default), create a timestamped backup before any repair.
        dry_run: If True, detect and report issues but write nothing.
        crs_override: CRS to assign when CRS is missing/wrong (e.g. ``"EPSG:4326"``).
        plugin_modules: Dotted module paths to load for custom plugins.
    """

    def __init__(
        self,
        backup: bool = True,
        dry_run: bool = False,
        crs_override: Optional[str] = None,
        plugin_modules: list[str] | None = None,
    ) -> None:
        self.backup        = backup
        self.dry_run       = dry_run
        self.crs_override  = crs_override

        if plugin_modules:
            from geo_repair.plugins import load_plugin_module
            for mod in plugin_modules:
                load_plugin_module(mod)

    def validate(
        self,
        path: str | Path,
        issue_ids: list[str] | None = None,
    ) -> RepairReport:
        """Detect issues in *path* without modifying anything.

        Args:
            path: Geospatial file to inspect.
            issue_ids: Optional list of specific issue IDs to check.

        Returns:
            :class:`RepairReport` with issues found and no fixes applied.
        """
        path = Path(path)
        t0   = time.perf_counter()

        self._check_supported(path)
        stats  = _collect_stats(path)
        issues = detect_all(path, issue_ids=issue_ids)

        return RepairReport(
            source_path=str(path),
            dry_run=True,
            issues_found=issues,
            fixes_applied=[],
            issues_remaining=issues,
            stats_before=stats,
            elapsed_seconds=round(time.perf_counter() - t0, 3),
        )

    def fix(
        self,
        path: str | Path,
        issue_ids: list[str] | None = None,
        output_path: str | Path | None = None,
    ) -> RepairReport:
        """Detect and repair issues in *path*.

        If *backup* is True, a copy of the original is made before any
        modification.  If *dry_run* is True, behaviour is identical to
        :meth:`validate`.

        Args:
            path: Geospatial file to repair.
            issue_ids: Optional whitelist of issues to repair.
            output_path: Write repaired file here instead of in-place.

        Returns:
            :class:`RepairReport` with full before/after accounting.
        """
        path    = Path(path)
        t0      = time.perf_counter()

        self._check_supported(path)

        # If output_path supplied, work on a copy
        work_path = path
        if output_path is not None:
            work_path = Path(output_path)
            shutil.copy2(path, work_path)
            if path.suffix.lower() == ".shp":
                for ext in (".dbf", ".shx", ".prj", ".cpg"):
                    src_c = path.with_suffix(ext)
                    if src_c.exists():
                        shutil.copy2(src_c, work_path.with_suffix(ext))

        stats_before = _collect_stats(work_path)
        issues       = detect_all(work_path, issue_ids=issue_ids)

        backup_path: Optional[Path] = None
        if not self.dry_run and issues and self.backup and output_path is None:
            backup_path = _make_backup(work_path)

        # Dispatch repairs
        actions: list[RepairAction] = []
        unfixed: list[IssueRecord]  = list(issues)

        if not self.dry_run and issues:
            file_type = classify_file(work_path)
            try:
                if file_type == FileType.VECTOR:
                    actions, unfixed = _repair_vector(
                        work_path, issues, self.dry_run, self.crs_override
                    )
                elif file_type == FileType.RASTER:
                    actions, unfixed = _repair_raster(
                        work_path, issues, self.dry_run, self.crs_override
                    )
            except GeoRepairError:
                raise
            except Exception as exc:
                raise RepairError("dispatch", str(exc)) from exc

            # Check plugins for remaining issues
            from geo_repair.plugins import get_plugin
            still_unfixed: list[IssueRecord] = []
            for issue in unfixed:
                plugin = get_plugin(issue.issue_id)
                if plugin and plugin.can_fix(issue):
                    try:
                        action = plugin.fix(work_path, issue, dry_run=self.dry_run)
                        actions.append(action)
                    except Exception as exc:
                        logger.warning("Plugin %s failed: %s", plugin.issue_id, exc)
                        still_unfixed.append(issue)
                else:
                    still_unfixed.append(issue)
            unfixed = still_unfixed
        elif self.dry_run and issues:
            for issue in issues:
                actions.append(RepairAction(
                    issue_id=issue.issue_id,
                    description=f"[dry-run] Would repair: {issue.description}",
                    features_affected=issue.count,
                ))
            unfixed = []

        stats_after = _collect_stats(work_path)

        return RepairReport(
            source_path=str(path),
            output_path=str(work_path) if output_path else None,
            backup_path=str(backup_path) if backup_path else None,
            dry_run=self.dry_run,
            issues_found=issues,
            fixes_applied=actions,
            issues_remaining=unfixed,
            stats_before=stats_before,
            stats_after=stats_after,
            elapsed_seconds=round(time.perf_counter() - t0, 3),
        )

    def preview(self, path: str | Path) -> RepairDiff:
        """Describe what would be repaired without writing anything.

        Args:
            path: Geospatial file to inspect.

        Returns:
            :class:`RepairDiff` ready for ``diff.show()``.
        """
        path   = Path(path)
        self._check_supported(path)
        issues = detect_all(path)
        stats  = _collect_stats(path)

        proposed = [
            {"issue_id": i.issue_id, "description": i.description, "count": i.count}
            for i in issues if i.auto_fixable
        ]

        from geo_repair.models import Severity
        weights = {Severity.CRITICAL: 25, Severity.HIGH: 15, Severity.MEDIUM: 8, Severity.LOW: 3}
        penalty = sum(weights.get(i.severity, 5) for i in issues if not i.auto_fixable)
        estimated = max(0.0, round(100.0 - penalty, 1))

        return RepairDiff(
            source_path=str(path),
            issues_detected=issues,
            proposed_fixes=proposed,
            stats_before=stats,
            estimated_quality_after=estimated,
        )

    def repair_all(
        self,
        directory: str | Path,
        recursive: bool = False,
        backup: bool = True,
        issue_ids: list[str] | None = None,
    ) -> list[RepairReport]:
        """Repair all supported files in *directory*.

        Args:
            directory: Directory to scan.
            recursive: If True, descend into sub-directories.
            backup: Override instance backup setting for this batch.
            issue_ids: Optional whitelist of issues to check.

        Returns:
            List of :class:`RepairReport` (one per file).
        """
        directory    = Path(directory)
        all_exts     = VECTOR_EXTS | RASTER_EXTS
        glob_fn      = directory.rglob if recursive else directory.glob
        supported    = [
            f for f in glob_fn("*")
            if f.is_file() and f.suffix.lower() in all_exts
            and "__georepair_backup" not in f.name
        ]

        original_backup = self.backup
        self.backup     = backup
        reports         = []

        for f in supported:
            logger.info("repair_all: processing %s", f)
            try:
                report = self.fix(f, issue_ids=issue_ids)
                reports.append(report)
            except Exception as exc:
                logger.error("repair_all: failed on %s — %s", f, exc)
                reports.append(RepairReport(
                    source_path=str(f),
                    dry_run=self.dry_run,
                    issues_found=[],
                    fixes_applied=[],
                    issues_remaining=[],
                ))

        self.backup = original_backup
        return reports

    def stats(self, path: str | Path) -> dict:
        """Return before/after statistics dict for *path*.

        Runs detection and a dry-run repair to estimate quality after.
        """
        path   = Path(path)
        before = _collect_stats(path)
        issues = detect_all(path)

        from geo_repair.models import Severity
        weights = {Severity.CRITICAL: 25, Severity.HIGH: 15, Severity.MEDIUM: 8, Severity.LOW: 3}
        penalty = sum(weights.get(i.severity, 5) for i in issues)
        score_before = max(0.0, round(100.0 - penalty, 1))

        auto_fixable = [i for i in issues if i.auto_fixable]
        penalty_after = sum(weights.get(i.severity, 5) for i in issues if not i.auto_fixable)
        score_after  = max(0.0, round(100.0 - penalty_after, 1))

        return {
            "path":          str(path),
            "issues_found":  len(issues),
            "auto_fixable":  len(auto_fixable),
            "score_before":  score_before,
            "score_after":   score_after,
            "stats":         before.model_dump(),
            "issues":        [i.model_dump() for i in issues],
        }

    # ── Internal helpers ───────────────────────────────────────────────────────

    @staticmethod
    def _check_supported(path: Path) -> None:
        ext = path.suffix.lower()
        if ext not in (VECTOR_EXTS | RASTER_EXTS):
            raise UnsupportedFormatError(str(path))


# ── GeoRepair convenience wrapper ─────────────────────────────────────────────

class GeoRepair:
    """High-level API with sensible defaults.

    Args:
        backup: Backup originals before modification (default True).
        dry_run: Never write files; report changes only (default False).
        crs_override: CRS to assign when auto-detection is needed.
    """

    def __init__(
        self,
        backup: bool = True,
        dry_run: bool = False,
        crs_override: Optional[str] = None,
    ) -> None:
        self._engine = RepairEngine(
            backup=backup,
            dry_run=dry_run,
            crs_override=crs_override,
        )

    def fix(
        self,
        path: str | Path,
        *,
        backup: bool | None = None,
        issue_ids: list[str] | None = None,
        output_path: str | Path | None = None,
    ) -> RepairReport:
        """Auto-repair *path*.

        Args:
            path: File to repair.
            backup: Override the instance backup setting.
            issue_ids: Repair only these issues.
            output_path: Write output here (original untouched).

        Returns:
            :class:`RepairReport`.
        """
        if backup is not None:
            self._engine.backup = backup
        return self._engine.fix(path, issue_ids=issue_ids, output_path=output_path)

    def validate(self, path: str | Path, issue_ids: list[str] | None = None) -> RepairReport:
        """Inspect *path* without modifying anything."""
        return self._engine.validate(path, issue_ids=issue_ids)

    def preview(self, path: str | Path) -> RepairDiff:
        """Return a :class:`RepairDiff` showing what would be repaired."""
        return self._engine.preview(path)

    def stats(self, path: str | Path) -> dict:
        """Return quality statistics dict."""
        return self._engine.stats(path)

    def repair_all(
        self,
        directory: str | Path,
        *,
        recursive: bool = False,
        backup: bool = True,
    ) -> list[RepairReport]:
        """Batch-repair all supported files in *directory*."""
        return self._engine.repair_all(directory, recursive=recursive, backup=backup)
