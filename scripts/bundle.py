"""Build the HACS release zip: the integration with the wattplan package inside.

HACS installs only custom_components/wattplan, so the package goes in its
lib/ folder, which the integration puts on the import path (_bundle.py).
The repository keeps one copy of the code; only the zip carries two.

    python scripts/bundle.py [--tag vX.Y.Z]

--tag checks the tag matches the package and integration versions.
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INTEGRATION = ROOT / "custom_components" / "wattplan"
PACKAGE = ROOT / "src" / "wattplan"
OUT = ROOT / "dist" / "wattplan.zip"


def versions() -> tuple[str, str]:
    package = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    integration = json.loads((INTEGRATION / "manifest.json").read_text())["version"]
    return package, integration


def files(folder: Path):
    for path in sorted(folder.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
            yield path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag")
    args = parser.parse_args()

    package, integration = versions()
    if package != integration:
        print(f"Package {package} and integration {integration} versions differ")
        return 1
    if args.tag and args.tag != f"v{package}":
        print(f"Tag {args.tag} doesn't match version {package}")
        return 1

    OUT.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in files(INTEGRATION):
            if "lib" not in path.relative_to(INTEGRATION).parts:
                zf.write(path, path.relative_to(INTEGRATION).as_posix())
        for path in files(PACKAGE):
            zf.write(path, (Path("lib/wattplan") / path.relative_to(PACKAGE)).as_posix())
    print(f"Built {OUT.relative_to(ROOT)} for {package}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
