# Internals

[README](../README.md) · [Gallery](gallery.md) · [Scenarios](scenarios.md) · [Reading the output](analysis.md) · [Rebidding and DR](rebidding.md) · [Before Nov 2022](pre_rtp.md) · [Laptop and solver PC](remote.md) · [Internals](internals.md)

For changes the `Scenario` API does not cover, and for people working on the package (see also
[CONTRIBUTING](../CONTRIBUTING.md)).

## Lower-level functions

`Scenario` is built on these; use them directly for anything it does not cover.

```python
from datetime import date
from vspd_tools import Config, emi, execute, gdx, overrides, prepare_run

cfg = Config.from_toml("vspd.toml")
src = emi.download(date(2025, 3, 21), cfg.data_dir)
o = overrides.write_override(cfg.runs_dir / "ovrd.gdx", cfg.gdx_dir, demand_overrides=...)
run = execute(cfg, prepare_run(cfg, "my_run", [src], override_gdx=o, periods=["TP1"]))
c = gdx.load(src, cfg.gdx_dir)            # edit a copy of the input GDX, then gdx.write(c, path)
```

`prepare_run(..., settings={"useReserveModel": 0})` changes any `$setglobal`/`Scalar` in the run's
copy of `vSPDsettings.inc`. A name that does not exist raises an error. `periods=["TP1"]` restricts
the solve to the listed trading periods.

`prepare_run` is `run.stage` (the run folder without vSPD: inputs, override, `run.json`; no GAMS
needed) followed by `run.install` (a copy of vSPD's `Programs/` with the run's settings, and any
input day not yet in `Input/`). `run.solve(cfg, folder)` installs and executes a staged folder;
it is what `vspd-tools solve` does. `cfg.gdx_dir` is GAMS's folder, or `gamspy_base`'s on a
machine without GAMS.

## Layout

```
src/vspd_tools/
  config.py     paths (TOML)
  run.py        run directory: stage (no GAMS needed), install, execute; settings edits
  jobs.py       the vspd-tools command: solve prepared runs and script jobs, list them
  overrides.py  override GDX builder (symbols from vSPD_Overrides/howtoread.inc)
  gdx.py        load / edit / write input GDX (node demand, bids, pnodes, offers)
  emi.py        EMI Azure blob listing and download
  results.py    read vSPD CSV reports
  inputs.py     read-only view of an input GDX (cases, nodes, NCL nodes, bids) for validation
  pre_rtp.py    days before 1 Nov 2022: FP_*.gdx inputs and vSPD 3.1.0 overrides
  changes.py    scenario changes
  scenario.py   Scenario, Result, Comparison, base_run
  days.py       run_days: consecutive days, storage carried over
  hydro.py      lake storage change by lake and scheme
  thermal.py    thermal plant costs (SRMC, LRMC), FuelCostOffers
  pumped.py     PumpedHydro (pumped storage, e.g. Onslow)
  grid.py       branch table, constraints on a branch, BranchUpgrade, NewBranch
  analysis.py   binding constraints, price-setting offers, block dispatch
  rebid.py      period-by-period solves with pluggable rebidders
  dr.py         demand response: bidding vs reacting to last price
  plots.py      charts (optional extra)
examples/       one script per use case (see examples/README.md)
docs/          user guide pages; legacy_audit.md maps the old notebook code this package replaces
```
