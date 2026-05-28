"""Plugin system for geo-repair custom repair rules."""

from __future__ import annotations

import importlib
import logging
from abc import ABC, abstractmethod
from pathlib import Path
from typing import TYPE_CHECKING, Any

from geo_repair.exceptions import PluginError
from geo_repair.models import IssueRecord, RepairAction

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


class RepairPlugin(ABC):
    """Abstract base for geo-repair plugins.

    To create a custom plugin:

    1. Subclass ``RepairPlugin``.
    2. Define ``issue_id``, ``name``, and optionally ``description``.
    3. Implement ``can_fix(issue)`` and ``fix(path, issue, dry_run)``.
    4. Register with :func:`register_plugin`.

    Example::

        from geo_repair.plugins import RepairPlugin, register_plugin
        from geo_repair.models import IssueRecord, RepairAction

        class MyCRSPlugin(RepairPlugin):
            issue_id    = "my_custom_crs"
            name        = "My Custom CRS Fixer"
            description = "Assigns a project-specific CRS"

            def can_fix(self, issue: IssueRecord) -> bool:
                return issue.issue_id == self.issue_id

            def fix(self, path, issue, dry_run=False):
                if dry_run:
                    return RepairAction(issue_id=self.issue_id,
                                       description="[dry-run] Would assign custom CRS",
                                       features_affected=0)
                # ... real logic here ...
                return RepairAction(issue_id=self.issue_id,
                                    description="Assigned custom CRS",
                                    features_affected=1)

        register_plugin(MyCRSPlugin())
    """

    #: Unique identifier matching an IssueRecord.issue_id this plugin handles
    issue_id: str
    #: Human-readable plugin name
    name: str
    #: Optional description shown in 'geo-repair providers'
    description: str = ""

    @abstractmethod
    def can_fix(self, issue: IssueRecord) -> bool:
        """Return True if this plugin can handle *issue*."""

    @abstractmethod
    def fix(
        self,
        path: str | Path,
        issue: IssueRecord,
        dry_run: bool = False,
    ) -> RepairAction:
        """Apply the repair to *path* for *issue*.

        Args:
            path: File to repair.
            issue: The detected issue.
            dry_run: If True, do not write any files; return a descriptive action.

        Returns:
            :class:`RepairAction` describing what was done.
        """


# ── In-memory plugin registry ─────────────────────────────────────────────────

_PLUGIN_REGISTRY: dict[str, RepairPlugin] = {}


def register_plugin(plugin: RepairPlugin) -> None:
    """Add *plugin* to the global registry.

    Args:
        plugin: A :class:`RepairPlugin` instance.

    Raises:
        PluginError: If the plugin's ``issue_id`` is already registered.
    """
    if not hasattr(plugin, "issue_id") or not plugin.issue_id:
        raise PluginError(type(plugin).__name__, "Plugin must define a non-empty issue_id")
    if plugin.issue_id in _PLUGIN_REGISTRY:
        logger.warning("Plugin '%s' overwrites existing registration", plugin.issue_id)
    _PLUGIN_REGISTRY[plugin.issue_id] = plugin
    logger.debug("Registered plugin: %s", plugin.issue_id)


def unregister_plugin(issue_id: str) -> None:
    """Remove a plugin from the registry by its issue_id."""
    _PLUGIN_REGISTRY.pop(issue_id, None)


def get_plugin(issue_id: str) -> RepairPlugin | None:
    """Look up a plugin by issue_id."""
    return _PLUGIN_REGISTRY.get(issue_id)


def list_plugins() -> list[RepairPlugin]:
    """Return all registered plugins."""
    return list(_PLUGIN_REGISTRY.values())


def load_plugin_module(module_path: str) -> None:
    """Dynamically import a Python module so its register_plugin() calls run.

    Args:
        module_path: Dotted module path, e.g. ``"myproject.geo_plugins"``.

    Raises:
        PluginError: If the module cannot be imported.
    """
    try:
        importlib.import_module(module_path)
        logger.info("Loaded plugin module: %s", module_path)
    except ImportError as exc:
        raise PluginError(module_path, f"Cannot import: {exc}") from exc
