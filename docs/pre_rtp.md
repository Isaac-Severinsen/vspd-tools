# Days before 1 Nov 2022

[README](../README.md) · [Gallery](gallery.md) · [Scenarios](scenarios.md) · [Reading the output](analysis.md) · [Rebidding and DR](rebidding.md) · [Before Nov 2022](pre_rtp.md) · [Laptop and solver PC](remote.md) · [Internals](internals.md)

Days before real-time pricing use the same `Scenario` API. Their input is an `FP_*.gdx` file
from the EMI archive, which vSPD 3.1.0 solves under that day's market rules (it switches rules on
the date, e.g. dispatchable demand from 2014). Set `vspd3_dir` in `vspd.toml` to a vSPD 3.1.0
install. `pre_rtp.py` translates between the two formats at the edges, so every change, result
and analysis is the same code:

* **Inputs.** `PreRTPInputs` reads an FP file through the 5.x accessors. The old format has one
  case per trading period: `CaseID` is the TP label, `mode` is 'FP', and each case prices all
  1800 s of its TP. `prices()` are vSPD's node prices.
* **GDX edits.** The changes edit a `PreRTPContainer`, which shows the FP file under 5.x symbol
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

The EMI archive holds input files from 1 Jan 2009. Days in 2020, 2021 and 2022 are tested; vSPD
3.1.0 applies earlier rules by date, but older files may lack symbols this package has not met yet.
