# wattplan

Read docs/design.md first: it records the decisions and the contract.

- `src/wattplan` must never import Home Assistant. HA code lives only in `custom_components/wattplan`.
- Assets interact only through `model.supply` and `model.cost`, never with each other.
- Executors read only `wattplan.contract.Plan`. Changing the plan's shape means bumping `CONTRACT_VERSION`.
- Keep the model linear. Add integer variables only where needed, and only for the slots that need them.
- Before committing, run `uv run ruff check .`, `uv run ruff format .` and `uv run pytest`.
