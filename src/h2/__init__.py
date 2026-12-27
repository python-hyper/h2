"""
Pure-Python HTTP/2 protocol implementation.
"""
from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

try:
    from . import _version
    __version__ = _version.version
except ImportError:  # pragma: no cover
    __version__ = version("h2")
except PackageNotFoundError:  # pragma: no cover
    __version__ = "0.0.0-dev"    # Fallback for uninstalled dev checkouts
