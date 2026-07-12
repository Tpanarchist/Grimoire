"""Grimoire V0 semantic workbench."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("grimoire")
except PackageNotFoundError:  # pragma: no cover - source-tree fallback
    __version__ = "0.0.0"

__all__ = ["__version__"]
