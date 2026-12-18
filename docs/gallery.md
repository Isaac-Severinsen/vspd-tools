[README](../README.md) · [Gallery](gallery.md) · [Scenarios](scenarios.md) · [Reading the output](analysis.md) · [Rebidding and DR](rebidding.md) · [Before Nov 2022](pre_rtp.md) · [Laptop and solver PC](remote.md) · [Internals](internals.md)

# Gallery

What the [examples](../examples/README.md) produce, each run on a whole real day: every
5-minute interval vSPD solved for final pricing, in 48 trading periods. Each chart compares the
scenario with vSPD's solve of the same day unchanged (the base). The top panel shows the
load-weighted price across all nodes. The bottom panel shows the change in hydro lake storage
the scenario causes, by scheme (+ = water kept). The grey line under each title gives the day's
load-weighted price, base and scenario, and the change in what the base day's consumption pays.

Made with `python examples/gallery.py` (about an hour on a 12-core PC); every number below is
from those runs. These are illustrations of what the tools do, not studies: the sites, sizes and
prices are examples.

## New industrial load

`industrial_load.py`: an electrode boiler that always runs, 20 MW at Edendale (EDN0331), on
21 March 2025, a dry autumn day with prices near $280/MWh.

![+20 MW at EDN0331, 21 March 2025](gallery/load_EDN0331_20250321.png)

On a tight day, 20 MW lifts the load-weighted price by about $14/MWh: the rest of the day's
load pays $1.44m more. The boiler itself pays $332/MWh on average, against $303/MWh at base
prices.

## Demand response plant

`dr_plant.py`: the same 20 MW boiler bidding to run only at or below $150/MWh
(`DispatchableDemand`), on 19 May 2025, when prices crossed $150 several times.

![20 MW DR plant bidding $150, 19 May 2025](gallery/drplant_EDN0331_20250519.png)

It runs overnight and through the morning, when prices are low, and again in the afternoon
lull, and stops when prices rise above its bid: 186 of a possible 480 MWh, at an average of $93/MWh. Where it runs, it raises the price
it pays; vSPD settles that within the same interval.

## Demand response sites: bidding vs reacting

`dr_comparison.py`: 28 industrial sites (`examples/dr_sites.csv`) that switch to electricity
below a strike price (their alternative fuel), including Tiwai, which can also give up 110 MW
above $160, on 1 November 2023. Either the sites bid in the market, or they react to the last trading
period's price outside it (solved period by period with `rebid.sequential`).

![DR sites bidding vs reacting to last price, 1 November 2023](gallery/dr_20231101.png)

Bidding smooths the day: the evening peak falls from $607 to $317/MWh and the rest of the load
pays $0.49m less. Reacting to the last price makes the sites herd: they all switch on after a
cheap period, which makes the next one dear, so they all switch off. Prices swing between $2
and $9,700/MWh, the rest of the load pays $58m more, and the sites themselves lose $7.8m.

## New generation

`new_generator.py`: a 100 MW wind farm at LTN2201 (output from a profile) and a 50 MW
geothermal station at WRK2201, both new offers on their own nodes (`NewGenerator`), on
21 March 2025.

![100 MW wind and 50 MW geothermal, 21 March 2025](gallery/newgen_20250321.png)

The load-weighted price falls from $279 to $234/MWh, and the day's load pays $4.7m less. Part of
what the new plant displaces is hydro: Waitaki keeps about 0.8 GWh in its lakes by the end of
the day, water that is there for later.

## LNG at a fixed price

`lng.py`: every gas unit offering at its short-run marginal cost with gas at $50/GJ, as with
imported LNG (`FuelCostOffers`), on 22 August 2025.

![LNG at $50/GJ, 22 August 2025](gallery/lng_50_20250822.png)

Offered at that cost, the gas units are dearer than they actually offered that day, so prices rise from $257 to
$408/MWh and load pays $19m more. Hydro runs harder in its place, drawing about 2.3 GWh from the
Waikato lakes alone.

## Pumped hydro

`onslow.py`: Onslow-sized pumped storage at Roxburgh (ROX2201): 1,000 MW pumping below $15/MWh
and generating above $200/MWh, coupled to Roxburgh station downstream (`PumpedHydro`), on
19 October 2025, a wet spring day with prices near zero.

![Onslow at ROX2201, 19 October 2025](gallery/onslow_20251019.png)

Onslow pumps 3.3 GWh into storage and lifts prices from $0.31 to $7.27/MWh. The water it stores
comes from the other lakes: Waikato and Manapōuri generate more to supply the pumping.
`run_days` carries the reservoir from one day to the next.

## Transmission

`transmission.py`: rebuild the Ōtāhuhu–Ōhinewai 220 kV line OHW_OTA1.1 as two circuits
(`BranchUpgrade`) on 1 November 2023. The example also adds a new line (`NewBranch`) and relaxes
the most expensive binding security constraint by 100 MW (`ConstraintLimit`).

![OHW_OTA1.1 upgraded, 1 November 2023](gallery/grid_upgrade_20231101.png)

The upgrade carries 114 MW more on average and saves load $0.11m that day. The new line and the
relaxed constraint (the HVDC pole 2 northward limit) each change the day by less than $0.02m:
on most days, security constraints bind before any one line does, and many days have nothing
binding at all.

## Reading a day

`market_output.py` reads the base run of 22 August 2025 without changing anything: who set
the price, which constraints bound, and where hydro chains were block dispatched.

```
289 of 290 cases have a price setter; by how: {'offer': 360, 'offer + reserve': 33}
most frequent setters:
 Name          Trader
WKM2201 WKM0  MRPL      44
SFD2201 SPL0  CTCT      37
BEN2202 BEN0  MERI      27
TUI1101 PRI0  GENE      24

block dispatch by hydro block (MW; share of intervals with >= 10 MW moved between stations):
                     stations  dispatched  reallocated   net  flagged  frequency_keeper
scheme       Trader
Waikato      MRPL           9      737.22        50.23 -4.07     0.98              0.96
Waitaki      MERI           6     1244.03        28.45  1.23     0.48              1.00
```
