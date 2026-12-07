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
* **Results against a base.** vSPD is a counterfactual tool: every scenario is compared with a
  base run of the same day (prices, load, generation, cost to load).

## Install

Requires GAMS (tested: GAMS 50.5 with CPLEX, and a licence able to compile vSPD, i.e. `licenseMode 1`)
and vSPD 5.0.x for days from 1 Nov 2022. Earlier days also need vSPD 3.1.0 (`vspd3_dir`, see
[Days before 1 Nov 2022](#days-before-1-nov-2022)).

```
python -m venv .venv && .venv\Scripts\activate
pip install "gamsapi[transfer]==50.5.0" -e .[dev]   # gamsapi must match your GAMS version
pre-commit install
copy vspd.toml.example vspd.toml   # then edit the paths
```

## Scenarios

[`examples/`](examples/README.md) has one runnable script per use case: industrial load, DR
plants, Onslow, LNG, new generators, transmission, and reading the output.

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
| `BranchUpgrade(branch, factor=2)` | upgrade a line or transformer as `factor` parallel circuits (capacity ×, impedance ÷) | GDX |
| `NewBranch(name, from_node, to_node, capacity, resistance, reactance)` | new line or transformer (per unit on 100 MVA) | GDX |
| `DispatchableDemand(node, [(mw, price), ...], name=)` | new flexible load (DR plant) bidding at a node, on its own pnode `<node> DR` | GDX |
| `NewGenerator(node, [(mw, price), ...], name=, intermittent=, profile=)` | new generator offering at a node, on its own pnode `<node> NEW` | GDX |
| `FuelCostOffers(fuel_price, plants=LNG, basis='srmc')` | thermal units offer all their capacity at cost for a fuel price ($/GJ) | override |
| `PumpedHydro(node, pump_mw=, gen_mw=, pump_below=, generate_above=, ...)` | pumped storage (e.g. Onslow): pump bid and generator offer, reservoir tracked | GDX |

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

`FuelCostOffers` is for fuel in unlimited volume at a fixed price, e.g. LNG at $50/GJ:
`FuelCostOffers(50)`. Each unit offers its capacity (largest `resrvGenMax` that day) in one
tranche at its SRMC (heat rate × fuel price + VOM) or, with `basis='lrmc'`, its LRMC (plus fixed
O&M and a capital annuity over a capacity factor). The default plants (`thermal.LNG`) are Huntly
1, 2, 4, 5 and 6, the Stratford peakers, McKee and Junction Road; TCC is not included.
`thermal.costs(50)` tabulates the costs, from MBIE's 2020 thermal stack update (WSP) and the
EA's SRMC method (see `thermal.py` for sources and assumptions; McKee's and Junction Road's heat
rates are assumed equal to Stratford's). Units that offered no MW that day stay out. Ramp limits
are lifted (`free_ramp=True`), because vSPD starts each interval from the unit's actual output and
a unit that was off would otherwise reach only a few MW. vSPD has no unit commitment, so a
Rankine unit can also stop at once, which it cannot in reality.

`PumpedHydro('ROX2201')` is Onslow-sized by default: 1,000 MW pumping and generating, 12 TWh,
75% full, pumping below $15/MWh at 85% efficiency, generating above $200/MWh; every value can be
changed. The pump is a dispatchable bid and the generator an offer, each on its own pnode
(`ROX2201 ONSP`, `ROX2201 ONS0`), so vSPD decides which runs from the node price.
`ph.storage(res)` follows the reservoir per TP (GWh it can generate). vSPD does not see the
reservoir, so the MW are capped where a whole day would overfill or empty it; chain days with
`start_full`. `downstream=` couples a station below that shares the water: Onslow pumps from
and releases into Lake Roxburgh, so with `downstream=47/600` (Roxburgh's head over Onslow's,
approximate) the offer includes Roxburgh's extra output from the released water, and the bid
includes Roxburgh's output lost to pumping. This assumes the headpond passes the water on within
the trading period and Roxburgh has room for it. Where Roxburgh is spilling, pumping costs it
nothing, so the bid is then overstated. See `examples/onslow.py`.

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

## Days before 1 Nov 2022

Days before real-time pricing use the same `Scenario` API. Their input is an `FP_*.gdx` file
from the EMI archive, which vSPD 3.1.0 solves under that day's market rules (it switches rules on
the date, e.g. dispatchable demand from 2014). Set `vspd3_dir` in `vspd.toml` to a vSPD 3.1.0
install. `legacy.py` translates between the two formats at the edges, so every change, result
and analysis is the same code:

* **Inputs.** `LegacyInputs` reads an FP file through the 5.x accessors. The old format has one
  case per trading period: `CaseID` is the TP label, `mode` is 'FP', and each case prices all
  1800 s of its TP. `prices()` are vSPD's node prices.
* **GDX edits.** The changes edit a `LegacyContainer`, which shows the FP file under 5.x symbol
  names and writes the edits back into the old symbols. New offers, bids, pnodes, traders and
  branches are also added to the sets vSPD 3.1.0 uses as domains. Reading every symbol and
  writing it back unchanged reproduces the base exactly (2020, 2021 and 2022 days).
* **Overrides.** Demand, offer, bid and offer-parameter changes become vSPD 3.1.0 overrides.
  3.1.0 has no branch or constraint overrides, so `BranchLimit`, `BranchOutage` and
  `ConstraintLimit` edit the GDX copy instead.

Every change works on these days, and so do `marginal`, `binding` and `block_dispatch`, with
these differences:

* **Overrides.** vSPD 3.1.0 applies offer and bid overrides only where the value is >= 0, so a
  negative price raises an error.
* **Branch capacity.** Before 11 Dec 2020 a branch has one capacity for both directions, so
  `BranchLimit(forward=..., backward=...)` with different values raises an error. From then on,
  where a TP has no reverse ratings, vSPD 3.1.0 uses the forward capacity in both directions.
* **Offer parameters.** 3.1.0 has no `maxFactorFIR`, `maxFactorSIR`, `solvedInitialMW` or
  offer `dispatchable` parameter, so new offers are written without them.
* **Price setters.** vSPD 3.1.0 writes no risk report, so `marginal` finds no risk setters on
  these days. It still finds units carrying reserve.
* **Traders.** The FP files give traders as numeric participant IDs (e.g. 38486).
  `block_dispatch` shows codes (MRPL) where the dispatch it is given has them.
* **`FuelCostOffers`.** It knows only today's thermal plants. Plants that have since closed keep
  their own offers, e.g. TCC (`SFD2201 SPL0`, closed 2022).

**Validation.** The base of 6 Jan 2020 TP1-2 reproduces the published final prices to within
$0.005 (they are rounded to 2 decimal places). Its dispatch equals SPD's published final pricing
dispatch exactly on 6 Jan 2020 and 15 Jun 2022.

## Comparing with the base

vSPD is useful as a counterfactual, so every scenario is read against a base run of the same
day. `res.compare(base)` returns a `Comparison`; each table has the scenario value, `<col>_base`
and `d<col>`, for the periods both runs solved:

| Method | Rows |
|---|---|
| `nodes()` | case, node: load, generation, price |
| `prices()` | TP, node: final-pricing-style price (cases weighted by the seconds they priced) |
| `tp_nodes()`, `tp_offers()` | TP, node or offer: load, generation, price (seconds-weighted) |
| `load_cost()` | TP: what the base day's load pays at base and at scenario prices |

A new pnode or offer counts as 0 MW in the base. With `pip install -e .[plots]`,
`plots.comparison(cmp, "out.png")` draws the load-weighted price against the base, and the change in
lake storage.

### Lake storage

Generation that a change defers or induces includes hydro, and that is water kept in or taken from
the lakes. `hydro.storage_change(cmp)` gives the change in storage per TP and in total since the
first TP, in GWh, as minus the change in hydro generation. Each row is a lake with its scheme:
every market hydro station is tagged with the lake or headpond it draws from (Benmore, Pukaki,
Cobb, Matahina, Mahinerangi, ...), and each lake with its scheme (Waitaki, Rangitaiki, Waipori,
...); see `hydro.STATIONS` and `hydro.LAKES`. `storage_change(cmp, by='scheme')` sums by scheme,
which is exact when a whole cascade changes together. A lake's GWh are counted at its own
station only, although water kept in Benmore would also generate at Aviemore and Waitaki.
Storage is accounting only: vSPD solves each interval on its own and does not see it, unless a
rebidder uses it. `hydro.read_storage(path)` reads daily storage (GWh) by lake for rebidders that
need levels, and `hydro.by_scheme(...)` sums lakes by scheme.

## Grid planning

Every line, transformer (each winding of a three-winding one) and HVDC pole is a branch in vSPD.
`grid.branches(inputs)` lists them with buses, kind (line, transformer, HVDC; transformers by their
names, `<SUB>_T<n>.<winding>`), capacity, resistance and susceptance. `BranchUpgrade` scales a branch
as if circuits were added in parallel, so it also attracts more flow; `BranchLimit` changes the
rating alone. `NewBranch` adds a line or transformer between two nodes' main buses.

Ratings are seldom what limits the NZ grid: security constraints (branch group constraints such as
`SOUTHLAND_STABILITY_P_1D` or `RDF_T3&T4_P_1`) are. On the days tested no branch reached its rating,
while constraints bound. `grid.constraints_on(inputs, branch)` lists the constraints on a branch
(an upgrade warns about them), and `ConstraintLimit` changes one. New branches are in no constraint.

## Reading the output

These functions work on any vSPD 5.x run, including one made in a vSPD install without this
package. Open it with
`Result.from_output(r"<vSPD>\Output\<runName>", "<input GDX it solved>", gams_dir)`.

`analysis.binding(res)` lists, per case, the branches, branch constraints and market node constraints
with a non-zero shadow price ($/MWh: what one more MW of limit is worth for an hour).

`analysis.marginal(res)` finds what set each price, as vSPD does not report it: every offer or
demand bid cleared part way into a tranche, and `sets_price` where it set its node's price:
`'offer'` or `'bid'` where the price equals the tranche price; `'offer + reserve'` where reserve
explains the gap. The island's risk setter (the largest unit) needs one more MW of FIR and of
SIR per MW it generates, so its price is exactly offer + FIR price + SIR price; a unit carrying
reserve prices within FIR + SIR price of its offer (above for capacity shared with reserve,
below for partly loaded spinning reserve). On 22 Aug 2025 this found a setter in 289 of 290
cases (261 exact, 33 via reserve). Wind and solar held at their forecast are partly dispatched
but not at their offer price. On spill days, with prices near $0, many offers tie, and a few
cases are priced by constraints alone (see `binding`). A result reads offers and bids from the
GDX it solved, so new plant (e.g. the Onslow pump) is seen, but changes made by overrides are not.

vSPD solves only what a Pricing GDX holds: the RTD and PRSS cases used in final pricing. SPD's other
schedules (NRSS, NRSL, PRSL, and PRSS runs not used in pricing) are not published as vSPD inputs, so
they cannot be re-solved; `emi.forecast_prices('NRSL', day, data_dir)` reads their published prices.

### Block dispatch

Under block dispatch the system operator dispatches a group of stations together and the owner
meets the total from any of them. `analysis.block_dispatch(inputs, dispatched)` compares, per hydro
block (scheme and trader) and interval, what was dispatched with what each station then
generated (the next interval's `initialMW`, the telemetered output): MW `reallocated` between
stations while the block meets its total, stations dispatched part way, and whether the block is
the frequency keeper. `dispatched` is `analysis.dispatch(base_result)` or SPD's own,
`emi.cleared_offers(day, data_dir)`, which needs no vSPD run (the two agree).

Intervals are 5-minute RTD cases from 1 Nov 2022 and trading periods before. Before then, final
pricing has one case per TP: its dispatch is the target for the end of the TP, and the next TP's
`initialMW` is what the stations reached. The EMI archive of SPD's dispatch has no files for May
to December 2021; on those days use `analysis.dispatch` of a base run. A 30-minute snapshot
misses movement within the TP, so these numbers are not directly comparable with the 5-minute
ones. On 6 Jan 2020, Mercury's Waikato stations moved 56 MW between them on average (96% of TPs),
and Meridian's Waitaki stations 88 MW (89%).

Over ten days from Nov 2023 to Jun 2026: Mercury's Waikato stations moved 29-69 MW between
stations on average, in 76-100% of intervals; Meridian's Waitaki stations 17-67 MW (36-97%);
Genesis moved a few MW between Rangipo and Tokaanu (deviations -0.96 correlated) on days Tokaanu
was not the frequency keeper; other owners about 0. Mercury's and Meridian's blocks are also the
island frequency keepers (`FK_WTO`, `FK_WTR`, every day), so their net error (about 8-26 MW on
average, 5-95% range about ±20-40 MW) is the frequency keeping response, not imprecise dispatch.

## Rebidding

`rebid.sequential(cfg, scenario, rebidders, name, base)` solves a day one trading period at a time.
Before each period it asks every rebidder for changes: any object with `changes(state)`, where
`state` holds the period, the last solved prices by node, the change in lake storage so far, and the
results so far. Rebidding methods written by other people plug in the same way. The off-market DR
below is one rebidder (`dr.ReactToLastPrice`). A water-value rebidder that prices hydro offers from
`state.dstorage` is sketched in `rebid.py`. A day takes about 12 minutes (one vSPD run per period).

## Demand response: bidding vs reacting to last period's price

`vspd_tools.dr` compares two ways the same industrial DR sites (`examples/dr_sites.csv`:
node, flexible MW, strike price = cost of the alternative fuel) can behave:

* **bidding**: each site bids its flexible MW at its strike price (`DispatchableDemand`), so
  vSPD dispatches it against the price it sets itself;
* **off-market**: each site switches on if the price at its node in the *previous* trading
  period of the same simulation was below its strike (a rebidder, solved period by period).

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

## Lower-level functions

`Scenario` is built on these; use them directly for anything it does not cover.

```python
from datetime import date
from vspd_tools import Config, emi, execute, gdx, overrides, prepare_run

cfg = Config.from_toml("vspd.toml")
src = emi.download(date(2025, 3, 21), cfg.data_dir)
o = overrides.write_override(cfg.runs_dir / "ovrd.gdx", cfg.gams_dir, demand_overrides=...)
run = execute(cfg, prepare_run(cfg, "my_run", [src], override_gdx=o, periods=["TP1"]))
c = gdx.load(src, cfg.gams_dir)          # edit a copy of the input GDX, then gdx.write(c, path)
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
  results.py    read vSPD CSV reports
  inputs.py     read-only view of an input GDX (cases, nodes, NCL nodes, bids) for validation
  legacy.py     days before 1 Nov 2022: FP_*.gdx inputs and vSPD 3.1.0 overrides
  changes.py    scenario changes
  scenario.py   Scenario, Result, Comparison
  hydro.py      lake storage change by lake and scheme
  thermal.py    thermal plant costs (SRMC, LRMC), FuelCostOffers
  pumped.py     PumpedHydro (pumped storage, e.g. Onslow)
  grid.py       branch table, constraints on a branch, BranchUpgrade, NewBranch
  analysis.py   binding constraints, price-setting offers, block dispatch
  rebid.py      period-by-period solves with pluggable rebidders
  dr.py         demand response: bidding vs reacting to last price
  plots.py      charts (optional extra)
examples/       one script per use case (see examples/README.md)
docs/legacy_audit.md   map of the legacy code this package replaces, and flagged issues
```

## Tests

```
pytest -m "not solve and not network"  # unit tests (no GAMS needed; this is what CI runs)
pytest                                # everything; GAMS tests use ./vspd.toml or VSPD_CONFIG
pytest -m solve -n 4 --dist loadfile  # vSPD solves, one test file per worker (~3 min; run on git push)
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
* vSPD starts each interval from the actual state (unit output, HVDC flow), and ramp limits apply
  from there. A large change made all at once can be held back by a ramp constraint (e.g. the
  HVDC's `DCSmin`), which a gradual change in reality would not meet. `analysis.binding` shows them.
* Pricing GDX files are about 40 MB per day, so a year is about 15 GB. For bulk mirroring, use
  AzCopy (see `emi.py`).

## Licence

MIT (see LICENSE). vSPD itself is published by the Electricity Authority and is not part of this
package. `tests/data/vSPDsettings.inc` is a copy of the vSPD 5.0.2 settings file, included as a
test fixture.
