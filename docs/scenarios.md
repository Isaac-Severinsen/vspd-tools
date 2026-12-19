# Scenarios and changes

[README](../README.md) · [Gallery](gallery.md) · [Scenarios](scenarios.md) · [Reading the output](analysis.md) · [Rebidding and DR](rebidding.md) · [Before Nov 2022](pre_rtp.md) · [Laptop and solver PC](remote.md) · [Internals](internals.md)

A `Scenario` is one day (all of it, or some trading periods), a list of changes, and vSPD
settings. `run` solves it in its own folder; compare the result with a base run of the same day.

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

## Changes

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
| `BranchLimit(branch, mw)` or `(branch, forward=, backward=)` | branch capacity, MW | override* |
| `BranchOutage(branch)` | take a branch out of service | override* |
| `ConstraintLimit(constraint, mw)` | limit of a branch group constraint (e.g. a stability limit) | override* |
| `BranchUpgrade(branch, factor=2)` | upgrade a line or transformer as `factor` parallel circuits (capacity ×, impedance ÷) | GDX |
| `NewBranch(name, from_node, to_node, capacity, resistance, reactance)` | new line or transformer (per unit on 100 MVA) | GDX |
| `DispatchableDemand(node, [(mw, price), ...], name=, periods=)` | new flexible load (DR plant) bidding at a node, on its own pnode `<node> DR` (in `periods` only, if given) | GDX |
| `NewGenerator(node, [(mw, price), ...], name=, intermittent=, profile=)` | new generator offering at a node, on its own pnode `<node> NEW` | GDX |
| `FuelCostOffers(fuel_price, plants=LNG, basis='srmc')` | thermal units offer all their capacity at cost for a fuel price ($/GJ) | override |
| `PumpedHydro(node, pump_mw=, gen_mw=, pump_below=, generate_above=, ...)` | pumped storage (e.g. Onslow): pump bid and generator offer, reservoir tracked | GDX |

\* GDX on days before 1 Nov 2022: vSPD 3.1.0 has no branch or constraint overrides (see [days before 1 Nov 2022](pre_rtp.md)).
You never choose the route: each change uses the one it needs.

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

## Cases and non-conforming load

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

### Several days

`run_days` solves a change on consecutive days, each against its own base (`base_run`, which
reuses a finished base of the same day and periods), and carries storage from one day to the
next:

```python
from vspd_tools import PumpedHydro, NewGenerator, run_days

days = run_days(cfg, "2025-10-18", "2025-10-24", [NewGenerator("LTN2201", [(200, 0)])], "wind_week")
days.storage_change(by="scheme")  # water kept vs base, per day and TP, cumulative over the week
days.load_cost()                  # per day and TP

ph = run_days(cfg, "2025-10-18", "2025-10-24", [PumpedHydro("ROX2201")], "onslow_week")
ph.table(lambda d: d.changes[0].storage(d.result))  # Onslow's reservoir, day by day
```

After each day every change is asked for its next day's version (`Change.next_day(result)`):
`PumpedHydro` starts at the storage it ended with, and other changes stay the same. Each item of
the result is a `Day` (`day`, `changes`, `base`, `result`, `compare()`). Water kept in the
hydro lakes is still accounting: the base days' hydro offers are as offered, so water kept on
one day does not cheapen hydro's offers the next. A rebidder can do that.

## Industrial demand response

`dr.DRSite(site, node, mw, strike, curtail_mw, added_mw=, min_off=)` is a site that takes `mw` more
load when the price is below its `strike` (the fuel it replaces), and gives up `curtail_mw` above
it. A plant that did not exist on the historical day has `added_mw`: its load running flat.

| Case | Built with |
|---|---|
| Reference: new plants flat, never flexing | `dr.reference_scenario(day, sites)` |
| Out of market: runs from its own forecast | `dr.forecast_dr(sites, forecast.blend(...))` → `dr.plan_changes(sites, plan)` |
| In market: bids at its strike | `dr.bidding_scenario(day, sites, plan=plan)`, dispatch from `dr.bidding_dispatch` |
| Reacting to the last price | `dr.off_market(...)` (TP by TP, via `rebid.sequential`) |

`min_off` (TPs) is the shortest curtailment worth making: shorter ones in the forecast are not
made. In market such a site bids only in the TPs its plan curtails, and runs flat elsewhere.
`dr.compare(reference, {...}, sites)` gives what everyone else pays, what the sites pay
(`sites_cost`: electricity, plus what they curtail at their strike) and the sites' saving.
`analysis.system_cost(res)` gives vSPD's objective per TP (offer cost of generation and reserve,
value of cleared bids, penalties).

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
