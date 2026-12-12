#!/bin/sh
# Check the HACS zip works on its own: unpack it as HA would and import the
# integration with only the manifest's requirements installed, not wattplan.
set -eu
config=$(mktemp -d)
mkdir -p "$config/custom_components/wattplan"
python3 -m zipfile -e dist/wattplan.zip "$config/custom_components/wattplan"
cd "$config"
python3 - <<'PY'
import importlib.util
assert importlib.util.find_spec("wattplan") is None, "wattplan is installed: not a fair test"
import custom_components.wattplan.config_flow  # noqa: F401
import custom_components.wattplan.coordinator  # noqa: F401
import wattplan
assert "custom_components/wattplan/lib" in wattplan.__file__, wattplan.__file__
print("bundle ok:", wattplan.__file__)
PY
