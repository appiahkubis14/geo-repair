"""Package version."""
__version__ = "1.0.0"


def version_info() -> dict:
    """Return structured version information."""
    major, minor, patch = __version__.split(".")
    return {
        "version": __version__,
        "major": int(major),
        "minor": int(minor),
        "patch": int(patch),
    }
