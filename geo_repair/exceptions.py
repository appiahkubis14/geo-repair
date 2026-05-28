"""Exception hierarchy for geo-repair."""

from __future__ import annotations


class GeoRepairError(Exception):
    """Base exception for all geo-repair errors."""


class DetectionError(GeoRepairError):
    """Raised when issue detection fails on a file."""

    def __init__(self, path: str, reason: str) -> None:
        self.path = path
        self.reason = reason
        super().__init__(f"Detection failed for '{path}': {reason}")


class RepairError(GeoRepairError):
    """Raised when a repair operation fails."""

    def __init__(self, issue_id: str, reason: str) -> None:
        self.issue_id = issue_id
        self.reason = reason
        super().__init__(f"Repair '{issue_id}' failed: {reason}")


class BackupError(GeoRepairError):
    """Raised when backup creation fails."""

    def __init__(self, path: str, reason: str) -> None:
        self.path = path
        self.reason = reason
        super().__init__(f"Backup failed for '{path}': {reason}")


class UnsupportedFormatError(GeoRepairError):
    """Raised for file formats that geo-repair cannot handle."""

    def __init__(self, path: str) -> None:
        self.path = path
        super().__init__(
            f"Unsupported file format: '{path}'. "
            "Supported: .shp .gpkg .geojson .fgb .tif .tiff .img .vrt"
        )


class PluginError(GeoRepairError):
    """Raised when a plugin cannot be loaded or executed."""

    def __init__(self, plugin_name: str, reason: str) -> None:
        self.plugin_name = plugin_name
        self.reason = reason
        super().__init__(f"Plugin '{plugin_name}' error: {reason}")
