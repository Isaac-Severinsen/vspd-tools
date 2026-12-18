# Reading the output

[README](../README.md) · [Gallery](gallery.md) · [Scenarios](scenarios.md) · [Reading the output](analysis.md) · [Rebidding and DR](rebidding.md) · [Before Nov 2022](pre_rtp.md) · [Laptop and solver PC](remote.md) · [Internals](internals.md)

These functions work on any vSPD run (5.x, or 3.1.0 for days before 1 Nov 2022), including one
made in a vSPD install without this package. Open it with
`Result.from_output(r"<vSPD>\Output\<runName>", "<input GDX it solved>", gams_dir)`.

## Binding constraints and price setters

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

## Forecast schedules

vSPD solves only what a Pricing GDX holds: the RTD and PRSS cases used in final pricing. SPD's other
schedules (NRSS, NRSL, PRSL, and PRSS runs not used in pricing) are not published as vSPD inputs, so
they cannot be re-solved; `emi.forecast_prices('NRSL', day, data_dir)` reads their published prices.

## Block dispatch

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
