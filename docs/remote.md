[README](../README.md) · [Gallery](gallery.md) · [Scenarios](scenarios.md) · [Reading the output](analysis.md) · [Rebidding and DR](rebidding.md) · [Before Nov 2022](pre_rtp.md) · [Laptop and solver PC](remote.md) · [Internals](internals.md)

# Set up on a laptop, solve on another PC

Only the solve needs GAMS with CPLEX and vSPD. Everything else works on a laptop without them:
checking changes against the day's data, writing the override GDX and the edited GDX copy, and
reading and comparing results. So a scenario can be set up anywhere, solved on a PC that has
GAMS and vSPD (without logging in to its desktop), and read back on the laptop.

## The laptop

```powershell
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install "gamsapi[transfer]==50.5.0" "gamspy_base==50.5.0" -e .[plots]
```

`gamspy_base` (about 100 MB, no licence needed) provides the GAMS libraries that read and write
GDX files. Its version must match `gamsapi`'s. `vspd.toml` needs only two paths:

```toml
[paths]
data_dir = 'C:\vspd\data'   # input GDX files, downloaded from EMI as needed
runs_dir = 'C:\vspd\runs'   # one folder per run
```

## 1. Prepare (laptop)

```python
from vspd_tools import Config, Scenario, DispatchableDemand

cfg = Config.from_toml("vspd.toml")
Scenario("2025-08-22").prepare(cfg, "base")
Scenario("2025-08-22").add(DispatchableDemand("EDN0331", [(20, 150)])).prepare(cfg, "dr")
```

`prepare` checks every change against the day (a misspelt node raises here, not on the solver)
and writes `<runs_dir>/<name>/`: `run.json`, `scenario.json`, the override GDX, and the edited
input GDX if a change needed one (about 30 MB). A day used unedited is only named, so its
folder is a few kB; the solver fetches the day into its own `data_dir`. `Scenario.run` on a
machine without GAMS and vSPD prepares the folder and then stops with an error saying so.

## 2. Solve (PC with GAMS and vSPD)

Copy the folders across (USB drive, OneDrive, `scp`, ...), then on the solver PC, in the repo
with its venv active:

```powershell
vspd-tools list  D:\from_laptop                  # what is prepared, solved or failed
vspd-tools solve D:\from_laptop --workers 4      # every run in the folder; or name run folders
```

`solve` copies vSPD's `Programs/` into each run, writes the settings, fetches missing input
days, and runs vSPD. Already-solved runs are skipped (`--force` solves them again), and one
failure does not stop the others. `--prune` shrinks each solved run from about 130 MB a day to
20 MB (deletes the vSPD copy, the GAMS log and the branch and bus reports).

## 3. Read (laptop)

Copy the folders back into `runs_dir`, then:

```python
from vspd_tools import Result

dr = Result.load(cfg, "dr")             # or Result.load(cfg, r"D:\back\dr")
dr.compare(Result.load(cfg, "base")).load_cost()
```

The results are the same as from a run made on the solver PC with `Scenario.run`
(`tests/test_solve_remote.py` checks this).

## Script jobs: studies that need results between solves

`rebid.sequential`, `dr.off_market` and `run_days` decide each solve from the last one, so they
cannot be prepared as fixed files. Send the whole script instead:

```python
from vspd_tools import jobs

jobs.script_job(cfg, "onslow_week", "onslow_week.py", files=["my_sites.csv"])
```

This makes `<runs_dir>/onslow_week/` holding the script as `job.py` plus the listed files. On
the solver PC, `vspd-tools solve` runs `python job.py` in that folder. The script gets its
config from `Config.from_toml()`: the solver's paths, except that its runs go into the job's own
`runs/` folder, so copying the job folder back brings everything. Output is logged to
`job.log`. Write anything the script produces (CSV, charts) to its working folder.

```python
# onslow_week.py
from vspd_tools import Config, PumpedHydro, run_days

cfg = Config.from_toml()
days = run_days(cfg, "2025-10-18", "2025-10-24", [PumpedHydro("ROX2201")], "onslow")
days.storage_change(by="scheme").to_csv("storage.csv", index=False)
```

## Notes

* Both machines need the same vSPD version for results to be comparable. The input files come
  from EMI, so they are identical on both.
* Keep the PC from sleeping during long batches (see [Other machines](other_machines.md)).
* Later: a shared or network folder that the solver PC watches, so jobs need no manual copying.
