# Examples

Each script runs one use case against the same day without changes (the base) and prints what
changed. Run them from the repository root, which holds your `vspd.toml` (see the [main README](../README.md#install)).
The first run of a day downloads its GDX file, about 40 MB, from the Electricity Authority's EMI
datasets.

```
python examples/industrial_load.py 2025-03-21            # the whole day: 15-20 minutes per solve
```

**What they produce: see the [gallery](../docs/gallery.md)**, made by `gallery.py`, which runs
every example on its whole default day.

Every script takes a day (`YYYY-MM-DD`); `--help` lists its other options. For a quick check
while changing a script, `--tps 4` (TP1 to TP4) or `--tps 22-27` solves only some trading
periods. The base run is saved
as `base_<day>` in `runs_dir` and reused, so later examples for the same day solve only the
scenario. With matplotlib installed (`pip install -e .[plots]`), they also save a chart of the
load-weighted price and of lake storage against the base.

| Script | Use case | Changes used |
|---|---|---|
| `industrial_load.py` | Electrifying process heat as fixed load: an electrode boiler that always runs | `DemandChange` |
| `dr_plant.py` | Demand response: a boiler that runs only when the price is at or below its strike | `DispatchableDemand` |
| `dr_comparison.py` | 28 industrial DR sites (`dr_sites.csv`): bidding in the market vs reacting to last period's price | `dr.bidding_scenario`, `dr.off_market` |
| `onslow.py` | Onslow pumped hydro at Roxburgh: 12 TWh, pumping below $15, generating above $200 | `PumpedHydro` |
| `lng.py` | LNG imports: gas units offering at cost for a fixed gas price, e.g. $50/GJ | `FuelCostOffers` |
| `new_generator.py` | A new wind farm (output from a profile) and a geothermal station | `NewGenerator` |
| `transmission.py` | Upgrading a line, adding a line, relaxing a security constraint | `BranchUpgrade`, `NewBranch`, `ConstraintLimit` |
| `dr_month.py` | DR bidding over a month, several days at once (resumable) | `dr.bidding_scenario`, `plots.dr_days` |
| `market_output.py` | Reading a day: price setters, binding constraints, hydro block dispatch | `analysis` |

`common.py` holds the shared code: the command line, the reused base run, and the summary.
`gallery.py` runs them all for the gallery; `fetch_days.py` downloads input days in advance.

## Things to know before changing an example

* **Big changes meet ramp limits.** vSPD starts each 5-minute interval from what was actually
  happening, and units and the HVDC link can change only so fast from there. A large change made
  all at once can therefore be stuck behind a ramp limit. For example, removing 550 MW at Tiwai
  on 22 Aug 2025 holds the HVDC at its ramp limit southward (`DCSmin`), and South Island prices
  fall to $0.03. In reality the change would come gradually. `analysis.binding` shows these
  constraints.
* **Grid changes often do nothing.** Security constraints usually bind before a line's own
  rating does, and on many days nothing in the grid binds at all. Check `grid.constraints_on` and
  `analysis.binding` first.
* **Days before 1 Nov 2022** run on vSPD 3.1.0 (set `vspd3_dir`; see [Days before 1 Nov 2022](../docs/pre_rtp.md)). Each
  example works on them; `market_output.py` measures block dispatch per trading period there.
* **DR at a node with bids.** A dispatchable demand bid placed directly on a node removes that
  node's fixed load. `DispatchableDemand` avoids this by putting the bid on its own pnode.
