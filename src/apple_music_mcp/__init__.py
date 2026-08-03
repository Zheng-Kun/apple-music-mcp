"""Safe, structured MCP access to Apple Music on macOS."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("apple-music-mcp")
except PackageNotFoundError:  # pragma: no cover - source tree without installation
    __version__ = "0.1.0"

__all__ = ["__version__"]
