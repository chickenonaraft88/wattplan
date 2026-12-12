"""Make the bundled wattplan package importable.

A HACS install carries the package in ``lib/`` beside this file (built by
scripts/bundle.py), since HACS installs only this folder. In development
the package is installed normally and ``lib/`` doesn't exist.
"""

import sys
from pathlib import Path

LIB = Path(__file__).parent / "lib"

if (LIB / "wattplan").is_dir() and str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))
