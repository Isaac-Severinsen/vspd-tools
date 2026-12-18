# Running on another Windows machine

This page sets up a machine that solves. To set up scenarios on a laptop without GAMS and solve
them here, see [Laptop and solver PC](remote.md).

None of this needs admin rights. Finish with `python setup_check.py`: it checks each step and
stops at the first problem with what to do.

## 1. Install

1. **GAMS 50.5** (the `gamsapi` version must match): run the installer and choose to install for
   the current user only, e.g. to `C:\Users\<you>\GAMS\50`. Put your `gamslice.txt` in that folder.
2. **Python 3.11** from python.org: untick "Use admin privileges" / "Install for all users".
3. **This repo**: `git clone`, or copy the folder.
4. **vSPD 5.0.6**: copy the whole install folder (only ever read; runs work in copies).
5. In the repo:

   ```powershell
   py -3.11 -m venv .venv
   .venv\Scripts\activate
   pip install -e .            # offline: pip install --no-index --find-links <wheelhouse> -e .
   copy vspd.toml.example vspd.toml   # then edit the five paths
   python setup_check.py
   ```

## 2. A machine with little or no internet

Prepare on a connected PC, then copy across:

```powershell
# Python packages (about 80 MB)
pip download -d wheelhouse "gamsapi[transfer]==50.5.0" matplotlib "setuptools>=77" wheel `
    --python-version 3.11 --platform win_amd64 --only-binary=:all:
# input GDX (about 40 MB a day) and forecast prices, into <data_dir>\GDX and <data_dir>\Forecast
python examples/fetch_days.py 2025-09-01:2025-09-30 --forecast PRSS
```

Copy the GAMS and Python installers, `wheelhouse\`, the repo, the vSPD folder and `<data_dir>`
(it must contain `GDX\2025\Pricing_20250321.gdx` for the setup check).

## 3. Long batches

- Stop the machine from sleeping during a batch (a sleeping PC turned some 20-minute solves into
  6 hours): `powercfg /change standby-timeout-ac 0`, and set it back afterwards.
- Run folders take about 130 MB per solve; `vspd_tools.prune(folder)` cuts that to about 20 MB
  once a run is finished (`inputs=True` also drops the input GDX copy). Keep only what you use.
- Choosing `--workers`: start with half the logical cores and watch memory in Task Manager.

Reference: the R5 3600 home PC (12 logical cores, 32 GB) solves the setup check's TP1 in
13 s, and a whole day in about 20 minutes with 4 days running at once. A faster TP1 time on
another machine should shorten batches by roughly the same factor.
