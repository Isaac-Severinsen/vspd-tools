# Legacy code audit (read Nov 2026)

The package began as a port of earlier, unpublished notebook code that drove vSPD. This page
records what that code did, so that results can be compared, and the issues found in it.

## What is there and what is relevant to running vSPD

| File | Role | Status |
|---|---|---|
| `vSPD_interface.py` | Path class; editing `vSPDfileList.inc` and `vSPDsettings.inc` (v3 and v5); `find_file_with_date`; override builders `create_override`, `create_override_v3`, `create_bid_override` | **Ported** (`run.py`, `overrides.py`, `emi.py`) |
| `MWE.ipynb` | Runs `runvSPD.gms` through `GamsWorkspace`, loads a day GDX, writes a bid override | **Ported** (`Scenario`; checked by `tests/test_solve_routes.py`) |
| `pyGAMS.ipynb` (also in `vSPD-5.0.2/Programs`) | Line-by-line Python port of `runvSPD.gms` using gamspy | Not ported: calls APIs that do not exist (`gp.system.date`, `gp.Include`), mode branches pass unformatted `{}` strings to `os.system`, and it was never run. Running `runvSPD.gms` unchanged is more reliable |
| `EMI_scraping.ipynb` | HTML scraping of EMI pages for price/bid CSVs | Replaced by `emi.py`, which reads the Azure blob store |
| `parsing*.ipynb` | EMI CSV to pickles, DST handling | Out of scope (analysis) |
| `analysing*.ipynb`, `ICOSSE*.ipynb`, `per_dam_profits.ipynb` | Read offers from input GDX (`i_dateTimeEnergyOffer`, `i_dateTimeReserveOffer`) to find marginal units | Out of scope; candidates for a later `analysis` module |
| `AI bidding/` | ML bid prediction | Out of scope |
| `NZEC_data/` | Results of base / override / DR runs (clean vs messy) | Reference results for later regression tests |

**Not found.** Two things are missing from the folder. The first is the script that produced
`NZEC_data/*/DR_df_final.csv`, which has columns `addMW, n, price, dt` (a strike-price DR rule) and
the matching override runs. The second is any code that amends an input GDX. `gdx.add_node_demand`
is therefore new code and is not a port. If that script exists elsewhere, it should be the reference
for a regression test.

## Legacy data flow (one run)

1. `update_vspd_settings_v5` edits `C:\vSPD-5.0.2\Programs\vSPDsettings.inc` **in place**
   (`vSPDinputOvrdData`).
2. `update_file_list_v5` edits `Programs\vSPDfileList.inc` **in place**.
3. `create_override(...)` fills `Programs\override_template.gdx`, and the result is written to
   `Override\`.
4. `GamsWorkspace(...).add_job_from_file('runvSPD.gms').run()`.
5. Results are read from `Output\Testing\Testing_*.csv`, because `runName` is fixed at `Testing`.

New flow: `prepare_run` copies the install's `Programs/` to `runs/<name>/` and edits only those
copies. `execute` then runs it, and `results` reads `runs/<name>/Output/<name>/`.

## Mapping

| Legacy | New |
|---|---|
| `paths_and_variables` | `Config` + `vspd.toml` |
| `update_file_list_v5(override=True)` | `run.gams_list` (identical text; tested) |
| `update_vspd_settings_v5` | `run.edit_settings` (any setting; unknown names raise) |
| `find_file_with_date` | `emi.find_local`, `emi.pick_archive_file` (same order of preference; tested) |
| `create_override` | `overrides.demand_increment` + `write_override` (same records; tested) |
| `create_bid_override` | `overrides.energy_bid` + `write_override` (same records; tested) |
| `*_v3` variants | `pre_rtp.py` (see [Days before 1 Nov 2022](pre_rtp.md)) |

## Suspected issues, flagged but not "fixed" in behaviour

1. **The install is modified in place.** Settings, the file list, overrides and outputs all live in
   the install, so runs cannot be parallel and every run overwrites `Output\Testing`. Resolved by
   per-run copies.
2. **Hard-coded paths** to GAMS, vSPD and data. These now come from `vspd.toml`.
3. **Two different `find_file_with_date` functions.** The module version searches `DATA_DIR/<year>`
   and leaves `GXP_dir` unused. The MWE version searches `DATA_DIR/GDX/<year>`. The new code uses
   `<data_dir>/GDX/<year>`.
4. **The MWE day is the wrong format for the vSPD version.** The MWE uses 2012-05-15, which is an
   `FP_` file, while the install is vSPD 5.0.2. vSPD 5 reads only post-RTP `Pricing_` files.
5. **The bid name differs between cells.** `STK0331 SZR0` (zero) in MWE cell 10 and `STK0331 SZRO`
   (letter O) in cell 11. One is a typo, and the bid name must be checked against
   `i_dateTimeBidNode`.
6. **`override_template.gdx` is missing.** The code refers to it, but it is not in the vSPD-5.0.2
   folder. The override GDX is now built from `howtoread.inc`, with all 11 symbols always written
   because `vSPDoverrides.gms` `$load`s every one.
7. **`ws.gamslib('trnsport')`** copies a GAMS demo model into the vSPD `Programs` folder. This is
   a side effect with no purpose, and it has been dropped.
8. **The wrong GAMS may run.** `runvSPD.gms` shells out to `gams` by name, so with several GAMS
   versions installed the one first on PATH runs. `execute` puts the configured GAMS first on PATH.
9. **`licenseMode 1`** recompiles `vSPDmodel.gms` on every run, which needs a full GAMS licence. It
   is left as installed.
10. **Zero rows are dropped.** `create_override` drops `addMW == 0` rows. This behaviour is
    reproduced.
11. **Node-level `increment` override semantics (vSPDoverrides.gms).** vSPD turns a node increment
    into a scale factor `(inc + d)/d` when the node has demand `d`. When the node has no demand, it
    uses the increment directly. This should equal adding `inc` to `demand` in the GDX.
    `tests/test_solve_routes.py` (override vs GDX edit) is the check.
12. **GDX demand edits need `dailymode = 1`.** This is the default. See the README caveats.
13. **Zero-valued overrides were silently dropped (found 4 Dec 2026).** vSPD applies an override
    only where its value is non-zero and reads EPS as an explicit 0 (`vSPDoverrides.gms`). Legacy
    `create_bid_override` (and vspd-tools before this fix) wrote with `gams.transfer`'s default
    `write()`, which turns EPS into 0 and drops zero records. So a bid override with `price = 0` or
    `limitMW = 0` never reached vSPD and the original bid was kept. Results are affected only if a
    legacy override had a zero value. `write_override` now writes zeros as EPS
    (`tests/test_overrides.py::test_write_override_zero_becomes_eps`).
