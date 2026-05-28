"""RepairReport and RepairDiff — results of a repair or validation run."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field, computed_field

from geo_repair.models import FileStats, IssueRecord, RepairAction, Severity


class RepairReport(BaseModel):
    """Full report produced by GeoRepair.fix() or GeoRepair.validate()."""

    # Input
    source_path: str
    output_path: Optional[str] = None
    backup_path: Optional[str] = None
    dry_run: bool = False
    timestamp: str = Field(default_factory=lambda: datetime.utcnow().isoformat())

    # Detection results
    issues_found: list[IssueRecord] = Field(default_factory=list)

    # Repair results
    fixes_applied: list[RepairAction] = Field(default_factory=list)
    issues_remaining: list[IssueRecord] = Field(default_factory=list)

    # Stats
    stats_before: Optional[FileStats] = None
    stats_after: Optional[FileStats] = None
    elapsed_seconds: float = 0.0

    # ── Computed properties ────────────────────────────────────────────────

    @computed_field
    @property
    def total_issues(self) -> int:
        return len(self.issues_found)

    @computed_field
    @property
    def total_fixed(self) -> int:
        return len(self.fixes_applied)

    @computed_field
    @property
    def total_remaining(self) -> int:
        return len(self.issues_remaining)

    @computed_field
    @property
    def quality_score(self) -> float:
        """0–100 quality score after repair.

        Penalty weights per severity:
          critical = 25 pts, high = 15 pts, medium = 8 pts, low = 3 pts
        Score is capped at 0 and rounded to 1 decimal.
        """
        weights = {
            Severity.CRITICAL: 25,
            Severity.HIGH:     15,
            Severity.MEDIUM:   8,
            Severity.LOW:      3,
        }
        penalty = sum(weights.get(i.severity, 5) for i in self.issues_remaining)
        return max(0.0, round(100.0 - penalty, 1))

    @computed_field
    @property
    def is_clean(self) -> bool:
        return len(self.issues_remaining) == 0

    # ── Output helpers ──────────────────────────────────────────────────────

    def to_json(self, indent: int = 2) -> str:
        """Serialise the report to a JSON string."""
        return self.model_dump_json(indent=indent)

    def save_json(self, path: str | Path) -> None:
        """Write report as JSON to *path*."""
        Path(path).write_text(self.to_json())

    def summary(self) -> str:
        """One-paragraph human-readable summary."""
        status = "DRY RUN — " if self.dry_run else ""
        lines = [
            f"{status}geo-repair Report",
            f"  File   : {self.source_path}",
            f"  Time   : {self.timestamp}",
            f"  Issues : {self.total_issues} found, "
            f"{self.total_fixed} fixed, {self.total_remaining} remaining",
            f"  Score  : {self.quality_score}/100 {'✓ CLEAN' if self.is_clean else '⚠ ISSUES REMAIN'}",
        ]
        if self.fixes_applied:
            lines.append("  Fixes  :")
            for fix in self.fixes_applied:
                chk = "✓" if fix.success else "✗"
                lines.append(f"    [{chk}] {fix.description} ({fix.features_affected} features)")
        if self.issues_remaining:
            lines.append("  Remaining :")
            for iss in self.issues_remaining:
                lines.append(f"    [{iss.severity.value.upper()}] {iss.description}")
        return "\n".join(lines)


class RepairDiff(BaseModel):
    """Preview of changes that *would* be applied — produced by GeoRepair.preview()."""

    source_path: str
    issues_detected: list[IssueRecord] = Field(default_factory=list)
    proposed_fixes: list[dict[str, Any]] = Field(default_factory=list)
    stats_before: Optional[FileStats] = None
    estimated_quality_after: float = 0.0

    def show(self) -> None:
        """Print a rich-formatted preview to the terminal."""
        try:
            from rich.console import Console
            from rich.table import Table
            from rich import box

            console = Console()
            console.print(f"\n[bold cyan]Preview:[/bold cyan] {self.source_path}\n")

            if not self.issues_detected:
                console.print("[green]✓ No issues detected — file is clean.[/green]")
                return

            table = Table(title="Detected Issues", box=box.ROUNDED)
            table.add_column("Issue ID",    style="cyan",  no_wrap=True)
            table.add_column("Severity",    justify="center")
            table.add_column("Count",       justify="right")
            table.add_column("Auto-fix?",   justify="center")
            table.add_column("Description")

            sev_styles = {
                "critical": "bold red",
                "high":     "red",
                "medium":   "yellow",
                "low":      "dim",
            }
            for iss in self.issues_detected:
                sty = sev_styles.get(iss.severity.value, "white")
                auto = "[green]Yes[/green]" if iss.auto_fixable else "[red]No[/red]"
                table.add_row(
                    iss.issue_id,
                    f"[{sty}]{iss.severity.value.upper()}[/{sty}]",
                    str(iss.count),
                    auto,
                    iss.description,
                )
            console.print(table)
            console.print(f"\nEstimated quality after repair: "
                          f"[bold green]{self.estimated_quality_after}/100[/bold green]\n")
        except ImportError:
            print(self._plain_text())

    def _plain_text(self) -> str:
        lines = [f"Preview: {self.source_path}"]
        for iss in self.issues_detected:
            lines.append(f"  [{iss.severity.value.upper()}] {iss.issue_id}: {iss.description} (n={iss.count})")
        lines.append(f"Estimated quality after repair: {self.estimated_quality_after}/100")
        return "\n".join(lines)
