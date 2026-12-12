# wattplan design

## Goal

An open-source home energy planner. It turns prices, forecasts and the
current state into the cheapest plan for each slot across every flexible
asset, and leaves control to separate **executors** through a documented,
versioned contract. wattplan itself never touches hardware.

Built for one Solis and Octopus home first, with setup kept simple for
everyone else.

## Decisions

| Decision | Choice | Why |
|---|---|---|
| Optimiser | Linear program (mixed-integer where needed), solved with HiGHS | Battery, solar, EV, heat pump and hot water are all coming. With dynamic programming the state space multiplies with each storage asset; with an LP the problem grows roughly in proportion. |
| Language | Python | The solver does the heavy work in C++. HA is Python, and plugins should be easy to write. A measured hot spot can move to Rust (PyO3) later. |
| Repo | Monorepo: core package, HA integration, later the standalone service | The contract, assets and executors change together early on. HACS allows one integration per repo, so executors and assets are built into the one integration and chosen during setup. |
| HA coupling | The core has no HA imports; `custom_components/wattplan` is a thin layer that requires the PyPI release of the same version | HA without being tied to it. A standalone service (command line, MQTT, REST) can wrap the same core. |
| Reference executor | Solis, through wills106's SolaX Modbus HA integration, with features detected at runtime rather than hard-coded | The user's inverter (older firmware, with one update button). A good test of the contract, because Solis is driven by a small number of timed charge and discharge windows. |
| Tariffs | Octopus, through BottlecapDave's HA integration | The user's supplier. |

Checked on 2026-12-12: `highspy` 1.16.1 has musllinux wheels for x86-64 and
aarch64 for Python 3.13 and 3.14. The test suite passes inside
`ghcr.io/home-assistant/home-assistant:stable` (Python 3.14, Alpine), and CI
keeps checking it.

## How the model works

Units: kWh per slot, pence.

Each **asset** (`wattplan.assets.base.Asset`) adds its own variables, limits
and costs to the model, and calls `model.supply(slot, energy)` for the energy
it puts into the home (negative when it takes energy out). The model requires
the supply in every slot to sum to zero, and minimises the total cost. Assets
never reference one another: everything they share goes through that
balance. This is what lets new assets be plugins.

Built in so far:

- `Load` and `Solar`: forecasts. Solar can optionally be curtailed.
- `Grid`: import and export at per-slot prices, with limits. Wherever export
  pays more than import costs, a binary per slot stops it importing and
  exporting at once. Those are the only integer variables, so most plans stay
  pure LPs.
- `Battery`: fixed charge and discharge efficiencies, rate limits, a reserve,
  and a wear cost per kWh discharged. Leftover energy is valued at
  `end_value_p`, by default the cheapest import price in the horizon.

Third-party assets and executors register through the `wattplan.assets` and
`wattplan.executors` entry-point groups.

## Principles

- **Detect, don't hard-code.** Executors work out what the hardware supports
  and read its limits live. Configuration exists only for preferences, such
  as a lower current cap.
- **Fail safe.** No executor sets anything that persists if wattplan stops,
  such as a forced mode. Every command should expire on its own.

## The contract

`wattplan.contract.Plan`: the version, when it was made, the start, the slot
length and number of slots, the cost, and one `AssetPlan` for each asset.
Each `AssetPlan` maps quantity names to one value per slot:

- battery: `charge_kwh`, `discharge_kwh`, `start_soc_kwh`, `soc_kwh` (end of slot)
- grid: `import_kwh`, `export_kwh`
- load: `use_kwh`
- solar: `generate_kwh`

`CONTRACT_VERSION` changes with the contract: the minor number for additions,
the major for anything an existing executor could misread.

`battery_actions(plan)` turns a battery's flows into a mode for each slot,
from how they compare with the home's solar surplus or shortfall:
`charge` (from the grid), `export`, `hold` (idle through a shortfall) or
`self_use`. Each comes with a target charge for the end of the slot and a
floor. Every executor needs this step, so it lives in the contract.

Executors see only the published plan, never the model. Built-in executors
follow the same rule, which proves the contract is enough for everyone else.
Executors declare `Capabilities`, so plans stay achievable. These aren't used
by the planner yet.

## Next

1. **Solis executor: the part without HA code is done** (`wattplan.executors.solax_modbus_solis`).
   - Nothing about a particular inverter is hard-coded. Firmware features are
     detected from which SolaX Modbus keys exist (every entity's unique id is
     `{hub}_{key}`, so renamed entities still match): the number of windows,
     one update button or separate ones, enable switches, and a target charge.
     Battery voltage and current limits are read live from the inverter.
     Configuration is optional caps only.
   - It keeps timed window 1 covering the current slot at the planned current,
     clears every other window, and stops at the target itself, which firmware
     other than FB00 can't do. Where the inverter has a target (FB00), that is
     set too.
   - It never uses force charge or discharge, which stay on if HA stops. A
     window ends with its slot. Solis windows repeat daily, though, so the last
     one set recurs at the same time each day until cleared.
   - HOLD is a 0 A timed charge window. The user believes this works on Solis;
     still to be confirmed on hardware.
   - Still to do: the HA half. It finds the entities by key in the entity
     registry, reads the live state, calls `decide` every minute or so, and
     applies `writes`, skipping anything already set.
2. **HA integration.** A setup screen (battery, tariff and inverter entities),
   re-planning on a timer from the live state of charge, and the plan
   published as entities and an event.
3. **Default load forecast.** The average of the same slot over the previous
   7 days, from recorder history.
4. **Replay harness.** Score plans against the hindsight optimum on a year of
   history.
5. Later: power-dependent efficiency as straight segments, EV, hot water,
   heat pump.
