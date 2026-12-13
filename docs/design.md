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
| HA coupling | The core has no HA imports; `custom_components/wattplan` is a thin layer. HACS release zips bundle the core package inside the integration (`lib/wattplan`), so only `highspy` comes from PyPI | HA without being tied to it. Bundling means no PyPI release is needed yet; entry-point plugins only work once the core is installed as a package. A standalone service (command line, MQTT, REST) can wrap the same core. |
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

## Naming

Code that reads or drives another integration is named after that
integration's Home Assistant domain, so it's clear what it depends on:
`executors/solax_modbus_solis` (SolaX Modbus, Solis plugin),
`sources/octopus_energy`, `sources/solcast_solar`. Code that depends on no
particular integration, such as `forecast.load`, is named for what it does.

## The Home Assistant integration

One integration (`custom_components/wattplan`), set up from the UI:

- **Inputs:** the SolaX Modbus hub, battery capacity, reserve and wear cost,
  Octopus Energy rate events for import (and optionally export), a cumulative
  home energy meter, and optionally Solcast forecast sensors.
- **Planning** runs every 5 minutes from the live state of charge. The
  horizon runs to the last published import rate, at least 24 hours (unknown
  slots repeat the previous day's price) and at most 48. Charge and discharge
  power come from the battery's live current limits. The reserve is the
  inverter's own minimum charge setting where it has one.
- **Load forecast:** the same slot averaged over the previous 7 days, from
  the meter's 5-minute statistics. Needs at least a day of history.
- **Published:** a Battery action sensor (with the executor's last reason)
  and a Planned cost sensor carrying the plan per slot.
- **Control** is a switch, off until the user turns it on, so a new install
  only plans. While on, the executor runs every minute and writes only what
  has changed; an update button is pressed only when its window changed.
  Turning it off, unloading, HA stopping, or a plan more than 30 minutes
  old (planning keeps failing) clears every window and leaves
  the inverter in self-use. A crash can't do that: see the fail-safe note.

**Releases:** pushing a tag `vX.Y.Z` runs the release workflow, which
checks the tag matches the versions in `pyproject.toml` and `manifest.json`,
builds `wattplan.zip` (`scripts/bundle.py`) and attaches it to a GitHub
release. HACS installs that zip. CI also checks that the bundle imports in
the Home Assistant image with only `highspy` installed.

**Dummy executor** (`wattplan.executors.dummy`, core only): controls nothing
and reads nothing; it describes what a real executor would do now from the
plan alone. For debugging. It may grow into a simulator later.

The HA tests (`tests_ha`) run the integration in Home Assistant's test
harness against fake SolaX Modbus, Octopus Energy and meter entities.

## Next

1. **Install** the latest release through HACS as a custom repository.
2. **First run on the user's inverter**, control off: check entity
   detection and the plan, then turn control on. Confirm that HOLD (a 0 A
   timed charge window) stops discharge.
3. **Replay harness.** Score plans against the hindsight optimum on a year of
   history.
4. Options flow, so settings can change without re-adding; a tie-break that
   prefers later charging, for steadier plans.
5. Later: power-dependent efficiency as straight segments, EV, hot water,
   heat pump.
