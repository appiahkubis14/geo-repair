"""CLI entry point for geo-repair.

Commands:
  validate    Check a file and report issues (no changes).
  fix         Auto-repair a file.
  repair-all  Batch-repair all supported files in a directory.
  explain     Explain what is wrong with a file in plain English.
  stats       Show before/after quality comparison.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.table import Table
from rich.text import Text
from rich import box

from geo_repair.version import __version__
from geo_repair.core import GeoRepair, RepairEngine
from geo_repair.exceptions import GeoRepairError, UnsupportedFormatError

console = Console()

SEVERITY_STYLES = {
    "critical": "bold red",
    "high":     "red",
    "medium":   "yellow",
    "low":      "dim white",
}


# ── Root group ────────────────────────────────────────────────────────────────

@click.group()
@click.version_option(__version__, "--version", "-V")
def main() -> None:
    """geo-repair — automatic detection and repair of geospatial data issues."""


# ── validate ─────────────────────────────────────────────────────────────────

@main.command("validate")
@click.argument("path", type=click.Path(exists=True, path_type=Path))
@click.option("--issues", "-i", default=None, help="Comma-separated issue IDs to check")
@click.option("--report", "-r", type=click.Choice(["text", "json"]), default="text",
              help="Output format (default: text)")
@click.option("--output", "-o", type=click.Path(path_type=Path), default=None,
              help="Write report to this file (optional)")
def validate_cmd(path: Path, issues: str | None, report: str, output: Path | None) -> None:
    """Check PATH for data issues without making any changes."""
    issue_ids = [i.strip() for i in issues.split(",")] if issues else None
    engine = RepairEngine(backup=False, dry_run=True)

    try:
        rep = engine.validate(path, issue_ids=issue_ids)
    except UnsupportedFormatError as exc:
        console.print(f"[red]✗ {exc}[/red]")
        sys.exit(1)
    except GeoRepairError as exc:
        console.print(f"[red]✗ {exc}[/red]")
        sys.exit(1)

    if report == "json":
        result = rep.to_json()
        if output:
            output.write_text(result)
            console.print(f"[green]✓[/green] Report saved to {output}")
        else:
            click.echo(result)
        return

    # Rich text output
    _render_issues_table(rep.issues_found, title=f"Validation: {path.name}")
    score_col = "green" if rep.quality_score >= 90 else ("yellow" if rep.quality_score >= 70 else "red")
    console.print(
        f"\nQuality score: [{score_col}]{rep.quality_score}/100[/{score_col}] "
        f"({'✓ CLEAN' if rep.is_clean else '⚠ issues found'})\n"
        f"Elapsed: {rep.elapsed_seconds:.2f}s\n"
    )

    if output:
        rep.save_json(output)
        console.print(f"[green]✓[/green] Report saved to {output}")

    sys.exit(0 if rep.is_clean else 2)


# ── fix ───────────────────────────────────────────────────────────────────────

@main.command("fix")
@click.argument("path", type=click.Path(exists=True, path_type=Path))
@click.option("--auto", "-a", is_flag=True, default=False,
              help="Fix all auto-fixable issues (default: True when no --issues given)")
@click.option("--issues", "-i", default=None,
              help="Comma-separated list of issue IDs to fix")
@click.option("--no-backup", is_flag=True, default=False,
              help="Skip backup creation (dangerous!)")
@click.option("--dry-run", "-n", is_flag=True, default=False,
              help="Preview changes without writing anything")
@click.option("--output", "-o", type=click.Path(path_type=Path), default=None,
              help="Write repaired file to this path (original untouched)")
@click.option("--crs", default=None, help="CRS to assign when missing/wrong (e.g. EPSG:4326)")
@click.option("--report", "-r", type=click.Choice(["text", "json"]), default="text")
@click.option("--report-file", type=click.Path(path_type=Path), default=None,
              help="Write repair report to this file")
def fix_cmd(
    path: Path, auto: bool, issues: str | None, no_backup: bool,
    dry_run: bool, output: Path | None, crs: str | None,
    report: str, report_file: Path | None,
) -> None:
    """Repair geospatial file at PATH."""
    issue_ids = [i.strip() for i in issues.split(",")] if issues else None
    engine    = RepairEngine(
        backup=not no_backup,
        dry_run=dry_run,
        crs_override=crs,
    )

    if dry_run:
        console.print("[dim]Dry-run mode — no files will be modified.[/dim]\n")

    try:
        rep = engine.fix(path, issue_ids=issue_ids, output_path=output)
    except UnsupportedFormatError as exc:
        console.print(f"[red]✗ {exc}[/red]")
        sys.exit(1)
    except GeoRepairError as exc:
        console.print(f"[red]✗ Repair failed: {exc}[/red]")
        sys.exit(1)

    if report == "json":
        result = rep.to_json()
        if report_file:
            Path(report_file).write_text(result)
        else:
            click.echo(result)
        return

    # Rich console report
    console.print()
    if rep.backup_path:
        console.print(f"[dim]Backup: {rep.backup_path}[/dim]")

    if rep.fixes_applied:
        t = Table(title="Repairs Applied", box=box.ROUNDED)
        t.add_column("Issue ID",    style="cyan", no_wrap=True)
        t.add_column("Description")
        t.add_column("Affected", justify="right")
        t.add_column("Status",  justify="center")
        for fix in rep.fixes_applied:
            status = "[green]✓[/green]" if fix.success else "[red]✗[/red]"
            t.add_row(fix.issue_id, fix.description, str(fix.features_affected), status)
        console.print(t)
    else:
        console.print("[green]✓ No issues found — file is already clean.[/green]")

    if rep.issues_remaining:
        console.print()
        _render_issues_table(rep.issues_remaining, title="Remaining Issues")

    score_col = "green" if rep.quality_score >= 90 else ("yellow" if rep.quality_score >= 70 else "red")
    console.print(
        f"\nQuality score: [{score_col}]{rep.quality_score}/100[/{score_col}] "
        f"{'✓ CLEAN' if rep.is_clean else '⚠ issues remain'} | "
        f"Elapsed: {rep.elapsed_seconds:.2f}s\n"
    )

    if report_file:
        rep.save_json(report_file)
        console.print(f"[green]✓[/green] Report saved to {report_file}")


# ── repair-all ────────────────────────────────────────────────────────────────

@main.command("repair-all")
@click.argument("directory", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--recursive", "-r", is_flag=True, default=False,
              help="Recurse into sub-directories")
@click.option("--backup/--no-backup", default=True,
              help="Create backups (default: yes)")
@click.option("--dry-run", "-n", is_flag=True, default=False,
              help="Preview only")
@click.option("--issues", "-i", default=None, help="Comma-separated issue IDs to fix")
@click.option("--report-dir", type=click.Path(path_type=Path), default=None,
              help="Write per-file JSON reports here")
def repair_all_cmd(
    directory: Path, recursive: bool, backup: bool,
    dry_run: bool, issues: str | None, report_dir: Path | None,
) -> None:
    """Repair all supported files in DIRECTORY."""
    issue_ids = [i.strip() for i in issues.split(",")] if issues else None
    engine    = RepairEngine(backup=backup, dry_run=dry_run)

    if dry_run:
        console.print("[dim]Dry-run mode — no files will be modified.[/dim]\n")

    reports = engine.repair_all(directory, recursive=recursive, backup=backup,
                                issue_ids=issue_ids)

    if not reports:
        console.print("[yellow]No supported geospatial files found.[/yellow]")
        sys.exit(0)

    # Summary table
    t = Table(title=f"Batch Repair: {directory}", box=box.ROUNDED)
    t.add_column("File", style="cyan", no_wrap=True)
    t.add_column("Issues", justify="right")
    t.add_column("Fixed",  justify="right")
    t.add_column("Remaining", justify="right")
    t.add_column("Score",  justify="right")

    total_issues = total_fixed = total_remaining = 0
    for rep in reports:
        score_col = "green" if rep.quality_score >= 90 else ("yellow" if rep.quality_score >= 70 else "red")
        t.add_row(
            Path(rep.source_path).name,
            str(rep.total_issues),
            str(rep.total_fixed),
            str(rep.total_remaining),
            f"[{score_col}]{rep.quality_score}[/{score_col}]",
        )
        total_issues    += rep.total_issues
        total_fixed     += rep.total_fixed
        total_remaining += rep.total_remaining

    console.print(t)
    console.print(
        f"\nTotal: {len(reports)} files | {total_issues} issues | "
        f"{total_fixed} fixed | {total_remaining} remaining\n"
    )

    if report_dir:
        report_dir.mkdir(parents=True, exist_ok=True)
        for rep in reports:
            stem    = Path(rep.source_path).stem
            out_file = report_dir / f"{stem}_report.json"
            rep.save_json(out_file)
        console.print(f"[green]✓[/green] Reports written to {report_dir}/")


# ── explain ───────────────────────────────────────────────────────────────────

_EXPLANATIONS: dict[str, str] = {
    "invalid_geometry": (
        "The geometry has a self-intersection or other topological error. "
        "This causes failures in spatial operations like overlay, buffer, and area calculation. "
        "Fix: geo-repair applies shapely make_valid() which resolves intersections by "
        "splitting or removing the invalid portions."
    ),
    "empty_geometry": (
        "One or more features have no geometry (null or zero-extent). "
        "These are usually artefacts from import errors or data processing. "
        "Fix: rows with empty/null geometries are removed."
    ),
    "missing_crs_vector": (
        "The vector file has no coordinate reference system. "
        "Without a CRS, the file cannot be reprojected, overlaid with other data, "
        "or displayed correctly on a map. "
        "Fix: geo-repair assigns EPSG:4326 (WGS84) by default, or auto-detects from bounds."
    ),
    "wrong_crs": (
        "The CRS declared in the file does not match the actual coordinate values. "
        "For example, coordinates are in metres but the CRS says degrees. "
        "Fix: geo-repair re-assigns the correct CRS in-place (no reprojection)."
    ),
    "duplicate_features": (
        "There are exact duplicate rows — same geometry and same attributes. "
        "Duplicates inflate statistics and can cause double-counting. "
        "Fix: drop_duplicates() removes the extra copies."
    ),
    "unclosed_ring": (
        "A polygon's exterior ring does not close (first and last vertex differ). "
        "This violates the OGC Simple Features specification. "
        "Fix: geo-repair appends the first coordinate as the last to close the ring."
    ),
    "wrong_winding_order": (
        "Polygon exterior rings are wound clockwise instead of counter-clockwise. "
        "Some tools (e.g. three.js, MapboxGL) require CCW exteriors. "
        "Fix: shapely orient(sign=1.0) reverses the ring direction."
    ),
    "small_features": (
        "Tiny polygon features (area < 1 m²) are likely digitising artefacts or "
        "slivers from polygon overlay operations. "
        "Fix: features below the threshold are removed."
    ),
    "null_attributes": (
        "One or more attribute columns contain null/NaN values. "
        "These can cause errors in attribute-dependent joins and style rules. "
        "Fix: fill nulls with 0 (numeric) or '' (string) by default."
    ),
    "topology_gaps": (
        "Gaps exist between adjacent polygon boundaries — small holes in a continuous dataset. "
        "This usually arises from snapping errors during digitising. "
        "Fix: snap vertices to a precision grid and close gaps."
    ),
    "topology_overlaps": (
        "Adjacent or neighbouring polygons overlap. "
        "Overlapping polygons cause double-counting and failures in area calculations. "
        "Fix: later polygons are clipped against the union of earlier ones."
    ),
    "slivers": (
        "Very thin, elongated polygons (high perimeter-to-area ratio) often arise from "
        "dissolve or clip operations on non-matching boundaries. "
        "Fix: slivers below the ratio threshold are removed."
    ),
    "missing_crs_raster": (
        "The raster file has no CRS. Without a CRS the raster cannot be displayed "
        "or used in spatial analysis. "
        "Fix: EPSG:4326 is assigned, or a CRS is derived from the extent bounds."
    ),
    "corrupted_metadata": (
        "The raster's geotransform is missing or is the default identity matrix, "
        "meaning the file has no spatial position. "
        "Fix: geo-repair rebuilds the transform from known bounds or world-extent defaults."
    ),
    "nodata_mismatch": (
        "Pixels with a specific value (e.g. -9999, 255) appear to be NoData "
        "but are not registered as such in the file's metadata. "
        "This causes those pixels to be treated as valid data values. "
        "Fix: the correct sentinel is detected from the histogram and set as NoData."
    ),
    "data_gaps": (
        "More than 5% of pixels contain the NoData / missing value, suggesting "
        "acquisition gaps or cloud masking. "
        "Fix: gaps are filled using nearest-neighbour interpolation (scipy)."
    ),
    "missing_overviews": (
        "Large rasters without overview levels must be decoded at full resolution "
        "even for coarse display, causing slow rendering in GIS applications. "
        "Fix: geo-repair builds pyramid overviews at levels [2, 4, 8, 16, 32]."
    ),
    "wrong_dtype": (
        "The raster uses float64 (8 bytes/pixel) where float32 (4 bytes/pixel) "
        "is sufficient for nearly all geospatial use cases. "
        "Fix: the data is cast to float32, halving file size."
    ),
    "band_order": (
        "The band order does not follow the standard RGB (or RGBA) convention. "
        "Wrong band order causes incorrect false-colour composites and "
        "misinterpretation by analysis tools. "
        "Fix: bands are reordered to the standard sequence."
    ),
}


@main.command("explain")
@click.argument("path", type=click.Path(exists=True, path_type=Path))
@click.option("--issue", "-i", default=None, help="Explain a specific issue ID")
def explain_cmd(path: Path, issue: str | None) -> None:
    """Explain what is wrong with PATH in plain English."""
    engine = RepairEngine(backup=False, dry_run=True)

    try:
        rep = engine.validate(path)
    except GeoRepairError as exc:
        console.print(f"[red]✗ {exc}[/red]")
        sys.exit(1)

    issues = rep.issues_found
    if issue:
        issues = [i for i in issues if i.issue_id == issue]

    if not issues:
        console.print(f"[green]✓ {path.name} — no issues detected.[/green]")
        return

    console.print(f"\n[bold]{path.name}[/bold] — {len(issues)} issue(s) found:\n")
    for iss in issues:
        sty = SEVERITY_STYLES.get(iss.severity.value, "white")
        console.print(f"[{sty}][{iss.severity.value.upper()}] {iss.issue_id}[/{sty}]")
        console.print(f"  Detected: {iss.description}")
        explanation = _EXPLANATIONS.get(iss.issue_id, "No detailed explanation available.")
        console.print(f"  Explanation: {explanation}")
        if iss.fix_description:
            console.print(f"  Suggested fix: {iss.fix_description}")
        console.print()


# ── stats ─────────────────────────────────────────────────────────────────────

@main.command("stats")
@click.argument("path", type=click.Path(exists=True, path_type=Path))
@click.option("--json", "as_json", is_flag=True, default=False, help="Output as JSON")
def stats_cmd(path: Path, as_json: bool) -> None:
    """Show before/after quality statistics for PATH."""
    engine = RepairEngine(backup=False, dry_run=True)

    try:
        data = engine.stats(path)
    except GeoRepairError as exc:
        console.print(f"[red]✗ {exc}[/red]")
        sys.exit(1)

    if as_json:
        click.echo(json.dumps(data, indent=2, default=str))
        return

    s = data["stats"]
    console.print(f"\n[bold]Stats:[/bold] {path.name}\n")
    console.print(f"  File type       : {s.get('file_type', '?')}")
    console.print(f"  File size       : {_fmt_bytes(s.get('file_size_bytes'))}")
    console.print(f"  CRS             : {s.get('crs') or '[red]MISSING[/red]'}")
    console.print(f"  Bounds          : {s.get('bounds')}")

    ft = s.get("file_type", "")
    if ft == "vector":
        console.print(f"  Features        : {s.get('feature_count', '?')}")
        console.print(f"  Geometry types  : {s.get('geometry_types', '?')}")
        console.print(f"  Invalid geoms   : {s.get('invalid_geom_count', 0)}")
        console.print(f"  Empty geoms     : {s.get('empty_geom_count', 0)}")
        console.print(f"  Duplicates      : {s.get('duplicate_count', 0)}")
        console.print(f"  Null attributes : {s.get('null_count', 0)}")
    else:
        console.print(f"  Dimensions      : {s.get('width')} × {s.get('height')}")
        console.print(f"  Bands           : {s.get('band_count')}")
        console.print(f"  Data type       : {s.get('dtype')}")
        console.print(f"  NoData value    : {s.get('nodata')}")

    col_b = "green" if data["score_before"] >= 90 else ("yellow" if data["score_before"] >= 70 else "red")
    col_a = "green" if data["score_after"]  >= 90 else ("yellow" if data["score_after"]  >= 70 else "red")
    console.print(
        f"\n  Issues found    : {data['issues_found']} "
        f"({data['auto_fixable']} auto-fixable)"
    )
    console.print(f"  Quality before  : [{col_b}]{data['score_before']}/100[/{col_b}]")
    console.print(f"  Quality after   : [{col_a}]{data['score_after']}/100[/{col_a}]")
    console.print()


# ── Helpers ───────────────────────────────────────────────────────────────────

def _render_issues_table(issues: list, title: str = "Issues") -> None:
    if not issues:
        console.print(f"[green]✓ {title}: No issues detected.[/green]")
        return

    t = Table(title=title, box=box.ROUNDED)
    t.add_column("Issue ID",   style="cyan", no_wrap=True)
    t.add_column("Severity",   justify="center")
    t.add_column("Count",      justify="right")
    t.add_column("Auto-fix?",  justify="center")
    t.add_column("Description")

    for iss in issues:
        sty  = SEVERITY_STYLES.get(iss.severity.value, "white")
        auto = "[green]Yes[/green]" if iss.auto_fixable else "[red]No[/red]"
        t.add_row(
            iss.issue_id,
            f"[{sty}]{iss.severity.value.upper()}[/{sty}]",
            str(iss.count),
            auto,
            iss.description,
        )
    console.print(t)


def _fmt_bytes(n: int | None) -> str:
    if n is None:
        return "?"
    if n < 1024:
        return f"{n} B"
    if n < 1024 ** 2:
        return f"{n/1024:.1f} KB"
    if n < 1024 ** 3:
        return f"{n/1024**2:.1f} MB"
    return f"{n/1024**3:.2f} GB"
