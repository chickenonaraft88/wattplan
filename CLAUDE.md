# wattplan

Read docs/design.md first: it records the decisions and the contract.

- `src/wattplan` must never import Home Assistant. HA code lives only in `custom_components/wattplan`.
- Assets interact only through `model.supply` and `model.cost`, never with each other.
- Executors read only `wattplan.contract.Plan`. Changing the plan's shape means bumping `CONTRACT_VERSION`.
- Name code that reads or drives another integration after that integration's HA domain (`sources/octopus_energy`, `executors/solax_modbus_solis`).
- Keep the model linear. Add integer variables only where needed, and only for the slots that need them.
- Before committing, run `uv run ruff check .`, `uv run ruff format .` and `uv run pytest`.
- `tests_ha` needs Home Assistant's test harness, which won't run on Windows: CI runs it, or use a Linux container with `pytest-homeassistant-custom-component` and `python -m pytest tests_ha -o asyncio_mode=auto`.
