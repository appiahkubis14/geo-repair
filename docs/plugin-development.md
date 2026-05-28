# Plugin Development

geo-repair's plugin system lets you add custom repair rules without modifying the core
library.  Plugins are regular Python classes that inherit from `RepairPlugin` and are
registered at import time.

---

## Quick example

```python
# myproject/plugins/assign_epsg32632.py
from geo_repair.plugins import RepairPlugin, register_plugin
from geo_repair.models import IssueRecord, RepairAction


class AssignEPSG32632(RepairPlugin):
    """Assigns UTM 32N to any file with missing CRS."""
    issue_id    = "missing_crs_vector"
    name        = "UTM 32N CRS assigner"
    description = "Always assigns EPSG:32632 for our project area"

    def can_fix(self, issue: IssueRecord) -> bool:
        return issue.issue_id == "missing_crs_vector"

    def fix(self, path, issue, dry_run=False):
        if dry_run:
            return RepairAction(
                issue_id=self.issue_id,
                description="[dry-run] Would assign EPSG:32632",
                features_affected=0,
            )
        import geopandas as gpd
        gdf = gpd.read_file(path)
        gdf = gdf.set_crs("EPSG:32632")
        gdf.to_file(path)
        return RepairAction(
            issue_id=self.issue_id,
            description="Assigned EPSG:32632",
            features_affected=len(gdf),
        )


# Register when this module is imported
register_plugin(AssignEPSG32632())
```

---

## Loading plugins

### Option 1: Pass module path to `RepairEngine`

```python
from geo_repair import GeoRepair

repair = GeoRepair()
repair._engine = __import__("geo_repair.core", fromlist=["RepairEngine"]).RepairEngine(
    plugin_modules=["myproject.plugins.assign_epsg32632"]
)
report = repair.fix("no_crs.gpkg")
```

### Option 2: Import the module before calling `fix()`

```python
import myproject.plugins.assign_epsg32632  # triggers register_plugin()
from geo_repair import GeoRepair
report = GeoRepair().fix("no_crs.gpkg")
```

### Option 3: Load via `load_plugin_module()`

```python
from geo_repair.plugins import load_plugin_module
load_plugin_module("myproject.plugins.assign_epsg32632")
```

---

## `RepairPlugin` API

| Attribute / Method | Type | Required | Description |
|--------------------|------|----------|-------------|
| `issue_id` | `str` | ✅ | Must match an `IssueRecord.issue_id` |
| `name` | `str` | ✅ | Human-readable name |
| `description` | `str` | ❌ | Shown in listing |
| `can_fix(issue)` | `bool` | ✅ | Return `True` to claim the issue |
| `fix(path, issue, dry_run)` | `RepairAction` | ✅ | Apply the repair |

---

## Creating a new detector

To also detect a custom issue (not just fix an existing one), write a detector:

```python
from geo_repair.detectors import BaseDetector
from geo_repair.models import FileType, IssueCategory, IssueRecord, Severity


class EmptyLayerDetector(BaseDetector):
    issue_id  = "empty_layer"
    file_type = FileType.VECTOR

    def detect(self, path):
        import geopandas as gpd
        gdf = gpd.read_file(path)
        if len(gdf) == 0:
            return [IssueRecord(
                issue_id="empty_layer",
                category=IssueCategory.GEOMETRY,
                severity=Severity.HIGH,
                description="Layer contains zero features",
                count=0,
                fix_description="Nothing to fix — investigate source data",
                auto_fixable=False,
            )]
        return []
```

Then register it:
```python
from geo_repair.detectors import ALL_DETECTORS, DETECTOR_REGISTRY
detector = EmptyLayerDetector()
ALL_DETECTORS.append(detector)
DETECTOR_REGISTRY[detector.issue_id] = detector
```

---

## Plugin listing

```bash
geo-repair --help        # shows available commands
python -c "from geo_repair.plugins import list_plugins; print(list_plugins())"
```

---

## Testing plugins

```python
from click.testing import CliRunner
from geo_repair.cli import main

def test_my_plugin(tmp_path):
    import myproject.plugins.assign_epsg32632
    runner = CliRunner()
    result = runner.invoke(main, ["fix", str(my_broken_file), "--no-backup"])
    assert result.exit_code == 0
```
