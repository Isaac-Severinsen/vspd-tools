# vspd-tools

Python tools for running [vSPD](https://github.com/ElectricityAuthority/vSPD) — the Electricity
Authority's replica of SPD, the NZ electricity market clearing engine — for counterfactual
studies such as industrial demand response.

* **Reproducible run directories.** Each run gets its own copy of vSPD `Programs/`, its inputs, its
  override, its outputs, a GAMS log and a `run.json` manifest. The vSPD install is only read.
* **Overrides.** Override GDX files are built in Python for vSPD's own override mechanism (demand,
  bids, offers, ...). No Excel or template GDX is needed.
* **GDX edits.** These change node demand in a copy of an input GDX. Use them for demand response
  and for changes the override mechanism cannot express.
* **Data.** Daily input GDX files can be downloaded from the EA's EMI Azure store, for one day or a
  date range.
* **Results.** vSPD CSV reports are read into pandas and two runs can be compared.

## Install

Requires GAMS (tested: GAMS 50.5 with CPLEX, and a licence able to compile vSPD, i.e. `licenseMode 1`)
and vSPD 5.0.x for days from 1 Nov 2022 (pre-RTP `FP_*.gdx` days need vSPD 3.1.0 and are rejected).

```
python -m venv .venv && .venv\Scripts\activate
pip install "gamsapi[transfer]==50.5.0" -e .[dev]   # gamsapi must match your GAMS version
pre-commit install
copy vspd.toml.example vspd.toml   # then edit the four paths
```

## Scenarios

```python
from vspd_tools import Config, Scenario, DemandChange

cfg = Config.from_toml("vspd.toml")
base = Scenario("2025-03-21", periods=["TP12"]).run(cfg, "base")
sc = Scenario("2025-03-21", periods=["TP12"]).add(DemandChange("EDG0331", +20))
res = sc.run(cfg, "edg_plus20")          # downloads the day if needed; runs in runs_dir/edg_plus20
res.warnings                             # e.g. where the change had to go into bids (see below)
res.compare(base).nodes()                # per case and node: load, generation, price and differences
res.compare(base).prices()               # per TP and node: final-pricing-style weighted price
```

Each change is checked against the day's GDX before anything runs, so a misspelt node or
period raises an error instead of being silently ignored by vSPD. The scenario writes one
override GDX and, only if needed, one edited copy of the input GDX; `scenario.json` in the run
folder records the changes and warnings.

Changes (every one takes `period="All"` or a trading period such as `"TP12"`):

| Change | What it does | Route |
|---|---|---|
| `DemandChange(node, mw)` | add (or remove) MW of load at a node | override (+ GDX bid at NCL nodes in PRSS cases) |
| `OfferChange(offer, tranche, price=, mw=)` | set an offer tranche's price and/or MW (`mw=0` withdraws it) | override |
| `OfferParameterChange(offer, parameter, value)` | e.g. `potentialMW` (wind/solar), `rampUpRate` | override |
| `BidChange(bid, tranche, price=, mw=)` | set a demand bid tranche's price and/or MW | override |
| `BranchLimit(branch, mw)` or `(branch, forward=, backward=)` | branch capacity, MW | override |
| `BranchOutage(branch)` | take a branch out of service | override |
| `ConstraintLimit(constraint, mw)` | limit of a branch group constraint (e.g. a stability limit) | override |
| `DispatchableDemand(node, [(mw, price), ...], name=)` | new flexible load (DR plant) bidding at a node, on its own pnode `<node> DR` | GDX |
| `NewGenerator(node, [(mw, price), ...], name=, intermittent=, profile=)` | new generator offering at a node, on its own pnode `<node> NEW` | GDX |

`DispatchableDemand` copies how SolarZero's `STK0331 SZR0` appears in the GDX: a new pnode on
the host node's bus with its own dispatchable bid, in every case (RTD and PRSS). The host node's
load is unchanged.

`NewGenerator` offers its tranches in every case. For wind or solar set `intermittent=True` and
give `profile={'TP1': mw, ...}` (e.g. from renewables ninja): vSPD caps output at that MW. If the
name is an existing pnode without an offer (e.g. `TAB2201 TAB0`, Tauhara, before it started), the
offer is attached to it. To add a unit beside an existing generator, give its pnode as `node`
(e.g. Ngāwhā's uplift: `NewGenerator('KOE1101 NGB0', [(32, 0.01)], name='KOE1101 NGB1')`).
`risk_generator=True` lets a large unit set the island's reserve requirement. No reserve offers
are written.

Overrides *replace* values. A value of 0 (e.g. a $0 tranche) is written as EPS so vSPD applies
it. `run(..., timeout=300)` stops a run that is taking too long: vSPD re-solves an interval as a
slow branch-flow MIP when it finds non-physical flows, which some combinations of network
changes trigger.

**Cases, not intervals.** Since real-time pricing (1 Nov 2022) a day's GDX holds every
schedule used in final pricing: mostly 5-minute RTD cases, plus PRSS cases (price-responsive
short schedule, 30-minute intervals) where no RTD price was in force, e.g. at the start of a
trading period when its first RTD is late, or during an RTD outage. Each case carries the
seconds it priced each TP (`i_priceCaseFilesPublishedSecs`, 1800 s per TP). PRSS priced 0.3%
of 21 Mar 2025 but 11.8% of 14 Aug 2024 (TP22-26 entirely). Results are therefore per
`CaseID`, and `prices()` uses vSPD's seconds-weighted TP price.

**Non-conforming load in PRSS cases.** At non-conforming nodes (e.g. EDG0331, GLN0331,
TWI2201) the PRSS cases carry the load as retailers' bids at the node, and vSPD then ignores
the node's demand. `DemandChange` handles this: an increase is added there as a bid
`<node>_VSPDT` at $999,999 (always cleared, like fixed load); a decrease scales the node's bids
down. It logs a warning saying how much of the day's pricing time this affects.

## Demand response: bidding vs reacting to last period's price

`vspd_tools.dr` compares two ways the same industrial DR sites (`examples/dr_sites.csv`:
node, flexible MW, strike price = cost of the alternative fuel) can behave:

* **bidding**: each site bids its flexible MW at its strike price (`DispatchableDemand`), so
  vSPD dispatches it against the price it sets itself;
* **off-market**: each site switches on if the price at its node in the *previous* trading
  period of the same simulation was below its strike (solved period by period, ~15 s each).

```
python examples/dr_comparison.py --day 2023-11-01
```

With `pip install -e .[plots]` it also saves `dr_<day>.png` (prices and DR MW per period) to the
runs folder.

It reports prices per period and, for the day, what everyone else pays for the base day's
load at the new prices, and what the DR sites save against their alternative fuel. On 1 Nov 2023
(TP1-48), bidding lowered everyone else's cost by $0.49M and the sites saved $46k; reacting to
the last period's price made prices swing between $2 and $9,700/MWh from TP20 to TP31 (sites
switch on when it was cheap, cause shortages, switch off), costing everyone else $58M more and
the sites $7.8M.

## Minimal working example (lower-level functions)

```
python examples/mwe.py --config vspd.toml --day 2025-03-21 --node OTA2201 --mw 50
python examples/mwe.py --config vspd.toml --day 2025-03-21 --periods TP1 --gdx-edit   # quick check
```

This downloads `Pricing_20250321.gdx` if needed and solves the day twice: once as published
(`20250321_base`) and once with +50 MW at OTA2201 through an override (`20250321_override`). It
then prints the load and price change at the node. With `--gdx-edit`, it also solves the same
change written into the GDX (`20250321_gdxedit`), which should reproduce the override run.

## Use from Python

```python
from datetime import date
import pandas as pd
from vspd_tools import Config, prepare_run, execute, emi, gdx, overrides, results

cfg = Config.from_toml("vspd.toml")
src = emi.download(date(2025, 3, 21), cfg.data_dir)

# 1. base run
base = execute(cfg, prepare_run(cfg, "base", [src]))

# 2. override run (vSPD's own mechanism)
o = overrides.write_override(cfg.runs_dir / "ovrd.gdx", cfg.gams_dir,
        demand_overrides=overrides.demand_increment(
            pd.DataFrame({"dt": ["All"], "n": ["OTA2201"], "addMW": [50.0]})))
ovr = execute(cfg, prepare_run(cfg, "ovr", [src], override_gdx=o))

# 3. GDX edit (for demand response): per-interval MW changes at nodes
c = gdx.load(src, cfg.gams_dir)
gdx.add_node_demand(c, dr_df)          # dr_df columns: dt, n, addMW
edited = gdx.write(c, cfg.runs_dir / "dr_inputs" / src.name)
dr = execute(cfg, prepare_run(cfg, "dr", [edited]))

nodes = results.read_report(dr.output_dir, dr.name, "NodeResults_TP")
```

`prepare_run(..., settings={"useReserveModel": 0})` changes any `$setglobal`/`Scalar` in the run's
copy of `vSPDsettings.inc`. A name that does not exist raises an error. `periods=["TP1"]` restricts
the solve to the listed trading periods.

## Layout

```
src/vspd_tools/
  config.py     paths (TOML)
  run.py        run directory, settings edits, GAMS execution
  overrides.py  override GDX builder (symbols from vSPD_Overrides/howtoread.inc)
  gdx.py        load / edit / write input GDX (node demand)
  emi.py        EMI Azure blob listing and download
  results.py    read and compare vSPD CSV reports
  inputs.py     read-only view of an input GDX (cases, nodes, NCL nodes, bids) for validation
  changes.py    scenario changes (DemandChange)
  scenario.py   Scenario, Result, Comparison
examples/mwe.py
docs/legacy_audit.md   map of the legacy code this package replaces, and flagged issues
```

## Tests

```
pytest -m "not solve and not network"  # unit tests (no GAMS needed; this is what CI runs)
pytest                                # everything; GAMS tests use ./vspd.toml or VSPD_CONFIG
pytest -m "not network"               # offline
```

`pre-commit install` sets up two git hooks: ruff and the unit tests on every commit, and the vSPD
solve tests (about 1 minute) on every push, which stops the push if a solve test fails. GitHub CI
has no GAMS, so the push hook is where solves are checked. Commit and push with the venv
activated: the hooks use whatever `pytest` is on PATH.

## Caveats

* Use GDX demand edits with `dailymode = 1` (the vSPD default). With `dailymode = 0`, RTD cases
  recompute load from `initialLoad`, which overwrites the edit.
* vSPD sets node load to zero at nodes that carry a non-difference dispatchable demand bid.
* Pricing GDX files are about 40 MB per day, so a year is about 15 GB. For bulk mirroring, use
  AzCopy (see `emi.py`).

## Licence

MIT (see LICENSE). vSPD itself is published by the Electricity Authority and is not part of this
package. `tests/data/vSPDsettings.inc` is a copy of the vSPD 5.0.2 settings file, included as a
test fixture.
