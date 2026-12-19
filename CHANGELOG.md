# Changelog

## Unreleased

* **New flexible plants** in `dr`: `DRSite.added_mw` (a plant that was not in the historical
  load) with `dr.reference_scenario` (it runs flat), and `DRSite.min_off` (shortest curtailment
  worth making, TPs). `dr.forecast_dr` plans out-of-market operation from a forecast,
  `dr.plan_changes` turns a plan into fixed load, and `bidding_scenario(..., plan=)` bids a
  `min_off` site only in its planned curtailments. `dr.compare` adds `sites_cost` and leaves the
  sites' added load out of what everyone else pays. `DispatchableDemand(periods=)` bids in some
  TPs only. `analysis.system_cost` reads vSPD's objective per TP. `rebid` is unchanged.
* **Laptop and solver PC.** GAMS and vSPD are needed only to solve. `Scenario.prepare` writes a
  run folder on any machine (GDX files via `gamspy_base` where GAMS is absent); `vspd-tools
  solve` solves prepared folders, and script jobs (`jobs.script_job`) for studies that need
  results between solves; `Result.load` reads a solved folder wherever it is. `gams_dir` and
  `vspd_dir` are optional in `vspd.toml`, and `Config` takes `data_dir, runs_dir` first.
  See `docs/remote.md`.
* `run.stage` / `run.install` / `run.solve` split `prepare_run`: an unedited input day is now
  named in the run folder and fetched into `Input/` when solved, instead of copied when staged.
* Tests no longer read files in `examples/`.
* **Gallery** (`docs/gallery.md`): every example run on a whole day, made by
  `examples/gallery.py`. The examples lead with whole days; `--tps` stays for quick checks.
  `dr_plant`'s table is in period order, and `transmission` saves a chart per scenario.
* Charts: a summary line under the title (price, base vs scenario, and what load pays); lake
  storage in colours other than the scenario's.
* `rebid.sequential` logs total lake storage change per period, not every lake.
* `rebid.sequential(..., forecast=True)`: each period is first solved with the rebidders holding
  their position (optional `Rebidder.hold`), and they see those prices as `state.forecast`; the
  solve is reused when nobody moves. For simulating herding of out-of-market DR.
* `run_days`: a change solved on consecutive days, each against its own base, with storage
  carried over. `PumpedHydro` starts each day where the last ended (`Change.next_day`), and
  `Days.storage_change` gives hydro water kept or used, cumulative across the days.
* `scenario.base_run`: solve a day's base once and reuse it (was in `examples/common.py`).
* Comments and docs: removed notes about the original author's machine.
* `forecast`: a site's own price forecast as a blend of the base price and the published PRSS
  forecast made `lead` TPs ahead. `dr.forecast_schedule`, `dr.cap_to_load` and
  `dr.removal_changes` model DR that already operates out of market in the base day.
* `prune(run_folder)`: shrink a finished run from about 130 MB to about 20 MB (deletes the
  copy of vSPD, the GAMS log and the branch and bus reports; optionally the input GDX copy).
* `setup_check.py`, `examples/fetch_days.py` and `docs/other_machines.md`: setting up another
  machine, including one without admin rights or internet.
* **Fix:** `DemandChange` removing more than a non-conforming node's bids carry in a PRSS case
  made that case's load negative (the full removal), because vSPD uses node demand again once
  the node's bids total 0 MW. The bids now keep 0.001 MW, and the shortfall is warned as before.
* **Fix:** a `DemandChange` that removed a node's whole demand in some interval changed nothing
  there: vSPD applies node increments as a scale and skips a scale of exactly 0
  (vSPDoverrides.gms line 749). Such decreases now remove 1e-6 MW more.

## 0.2.0 (7 Dec 2026)

First version for other users.

**Scenarios**
* `Scenario`: one day (or some trading periods), a list of changes and vSPD settings, solved in
  its own run folder with `scenario.json`. Changes are checked against the day's data before
  anything runs.
* Override-route changes: `DemandChange` (also handles non-conforming load carried by bids in
  PRSS cases), `OfferChange`, `BidChange`, `OfferParameterChange`, `BranchLimit`,
  `BranchOutage`, `ConstraintLimit`, `FuelCostOffers` (e.g. LNG at a fixed $/GJ).
* GDX-route changes: `DispatchableDemand` (a DR plant on its own pnode), `NewGenerator`
  (including wind or solar from a profile), `PumpedHydro` (Onslow-style, optionally coupled to
  a downstream station), `BranchUpgrade`, `NewBranch`.
* `rebid.sequential`: solve a day period by period with pluggable rebidders. `dr` compares DR
  that bids with DR that reacts to the last price.

**Results and analysis**
* `Result` and `Comparison`: node, price, offer and load-cost tables, scenario against base, with
  final-pricing seconds weighting. `Result.load` reopens a finished run, and `Result.from_output`
  opens a run made in a plain vSPD install.
* `hydro`: change in lake storage by lake and scheme.
* `analysis`: binding constraints, price setters (including via reserve), and hydro block dispatch.
* `plots`: charts of price and storage against the base.

**Days before 1 Nov 2022**
* `FP_*.gdx` days run on vSPD 3.1.0 (`vspd3_dir`) through the same API, with every change and
  analysis available. `pre_rtp.py` translates inputs, GDX edits and overrides between the formats.
* `emi.cleared_offers` reads SPD's archived dispatch (2009-2022). `block_dispatch` works per
  trading period on these days.

**Other**
* `examples/`: one script per use case.
* Documentation split into `docs/` pages, plus `CONTRIBUTING.md`.
* Tests: 90 unit tests (CI) and 43 vSPD solve and GDX tests (push hook).

## 0.1.0 (3 Dec 2026)

First package. It has run folders, settings edits, an override GDX builder,
GDX node-demand edits, EMI downloads and a report reader.
