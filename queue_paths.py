"""Default queue locations for scripts and frozen executables."""

import sys
from pathlib import Path


def default_queue_path(name: str) -> Path:
    """Use the executable's directory when frozen, otherwise the working directory."""
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path()
    return base / name
