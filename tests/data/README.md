# Test data

- `summary_license_error.csv`: SummaryResults_TP from a failed run (CPLEX licence error, SolveStatus 0).
- `vSPDsettings.inc`: settings file used by the settings-edit tests.
- `mwe_20250321_TP1_OTA2201_plus50.csv`: first regression reference (4 Dec 2026). From a standalone
  script: vSPD 5.0.6, GAMS 50.5.0 + CPLEX, `Pricing_20250321.gdx`, TP1 (6 intervals),
  opMode SPD, base run vs. a `demand_overrides` increment of +50 MW at OTA2201. All 12 solves had
  SolveStatus 1 and no licence errors. Node results at OTA2201 only, as written by vSPD (4 d.p.).

`offmarket_20231101_TP1-2_prices.csv`: TP price at every node from the off-market DR comparison
(`examples/dr_comparison.py --day 2023-11-01`, sites in `examples/dr_sites.csv`), TP1 and TP2,
solved by the pre-refactor `dr.off_market` on 5 Dec 2026. TP1 reacts to base prices, TP2 to TP1.

`dr_sites.csv`: a copy of `examples/dr_sites.csv`, so tests do not depend on the examples.
