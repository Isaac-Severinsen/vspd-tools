# Rebidding and demand response

[README](../README.md) · [Gallery](gallery.md) · [Scenarios](scenarios.md) · [Reading the output](analysis.md) · [Rebidding and DR](rebidding.md) · [Before Nov 2022](pre_rtp.md) · [Laptop and solver PC](remote.md) · [Internals](internals.md)

## Rebidding

`rebid.sequential(cfg, scenario, rebidders, name, base)` solves a day one trading period at a time.
Before each period it asks every rebidder for changes: any object with `changes(state)`, where
`state` holds the period, the last solved prices by node, the change in lake storage so far, and the
results so far. Rebidding methods written by other people plug in the same way. The off-market DR
below is one rebidder (`dr.ReactToLastPrice`). A water-value rebidder that prices hydro offers from
`state.dstorage` is sketched in `rebid.py`. A day takes about 12 minutes (one vSPD run per period).

With `forecast=True` each period is first solved with every rebidder holding its current position
(its optional `hold(state)` changes), like a PRSS schedule that assumes nobody changes course.
Rebidders then see that solve's prices as `state.forecast` before deciding. If nobody changes
course, that solve is the period's result; otherwise the period is solved again with their
changes. This is how herding is simulated: many sites see a low forecast, all switch on, and
the price their combined load sets is not the one they forecast. It costs one to two runs per
period.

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
