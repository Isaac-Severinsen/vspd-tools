"""Check that this machine can run vspd-tools, step by step, stopping at the first failure.

    python setup_check.py [--config vspd.toml] [--keep]

1. Python packages (pandas, gams.transfer, vspd_tools).
2. Paths in vspd.toml: GAMS, the vSPD install, data and runs folders (writable).
3. GAMS licence with CPLEX: a one-variable LP.
4. The sample day Pricing_20250321.gdx: found under <data_dir>/GDX/2025/, else downloaded.
   Without internet, copy it there from another machine.
5. vSPD end to end: 21 Mar 2025 TP1, base and +50 MW at OTA2201, against the stored reference
   (tests/data/mwe_20250321_TP1_OTA2201_plus50.csv) within $0.01/MWh.
6. Machine summary (cores, memory, free disk, solve time) to choose ``--workers`` for batches.

Needs no admin rights: GAMS and Python can be installed "for current user only", and the
package goes in a venv (see docs/other_machines.md).
"""
from __future__ import annotations

import argparse
import ctypes
import os
import shutil
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

HERE = Path(__file__).parent
DAY = date(2025, 3, 21)
REF = HERE / "tests" / "data" / "mwe_20250321_TP1_OTA2201_plus50.csv"
TOL = 0.01
LP = """variable z; positive variable x; equation o, c;
o.. z =e= x;  c.. x =g= 1;
model m /all/; option lp = cplex; solve m using lp minimizing z;
abort$(m.modelstat <> 1 or abs(z.l - 1) > 1e-6) 'CPLEX did not solve the test LP';
"""


def step(n: int, text: str) -> None:
    print(f"\n[{n}] {text}", flush=True)


def fail(msg: str) -> None:
    print(f"    FAIL: {msg}")
    sys.exit(1)


def ok(msg: str = "") -> None:
    print(f"    ok {msg}")


def memory_gb() -> float | None:
    if os.name != "nt":
        return None

    class MS(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (k, ctypes.c_ulonglong) for k in ("total", "avail", "tpf", "apf", "tv", "av", "aev")]

    m = MS()
    m.len = ctypes.sizeof(MS)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return m.total / 2**30


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(HERE / "vspd.toml"))
    ap.add_argument("--keep", action="store_true", help="keep the two run folders")
    a = ap.parse_args()

    step(1, f"Python {sys.version.split()[0]} and packages")
    if sys.version_info < (3, 11):  # noqa: UP036 - a new machine may have an old Python
        fail("Python 3.11 or newer is needed")
    try:
        import pandas as pd
        from gams import __version__ as gams_version
        from gams import transfer  # noqa: F401

        import vspd_tools
        from vspd_tools import Config, DemandChange, Scenario, emi
    except ImportError as e:
        fail(f"{e}.  In the repo: python -m venv .venv; .venv\\Scripts\\activate; pip install -e .")
    ok(f"pandas {pd.__version__}, gamsapi {gams_version}, vspd_tools from {Path(vspd_tools.__file__).parent}")

    step(2, f"Paths in {a.config}")
    if not Path(a.config).exists():
        fail("no config file: copy vspd.toml.example to vspd.toml and edit the paths")
    cfg = Config.from_toml(a.config)
    if not cfg.gams_exe.exists():
        fail(f"no gams.exe in gams_dir = {cfg.gams_dir}")
    if not (cfg.vspd_dir / "Programs" / "runvSPD.gms").exists():
        fail(f"no Programs/runvSPD.gms in vspd_dir = {cfg.vspd_dir} (vSPD 5 zips unpack to a nested folder)")
    for d in (cfg.data_dir, cfg.runs_dir):
        try:
            d.mkdir(parents=True, exist_ok=True)
            (d / ".write_test").write_text("x")
            (d / ".write_test").unlink()
        except OSError as e:
            fail(f"cannot write to {d}: {e}")
    ok(f"GAMS {cfg.gams_dir}, vSPD {cfg.vspd_dir}")

    step(3, "GAMS licence with CPLEX")
    tmp = cfg.runs_dir / "_setup_check"
    tmp.mkdir(exist_ok=True)
    (tmp / "lp.gms").write_text(LP)
    p = subprocess.run([str(cfg.gams_exe), "lp.gms", "lo=3"], cwd=tmp, capture_output=True, text=True)
    out = p.stdout + p.stderr
    if p.returncode != 0 or "LICENSE ERROR" in out:
        lic = [ln for ln in out.splitlines() if "icen" in ln]
        fail(f"GAMS returned {p.returncode}. " + (" | ".join(lic[:4]) or f"see {tmp / 'lp.lst'}"))
    ok(next((ln.strip() for ln in out.splitlines() if ln.startswith("GAMS ")), ""))

    step(4, f"Sample input GDX for {DAY}")
    try:
        src = emi.find_local(cfg.data_dir, DAY)
    except FileNotFoundError:
        print("    not found locally, downloading (~40 MB) ...", flush=True)
        try:
            src = emi.download(DAY, cfg.data_dir)
        except OSError as e:
            fail(f"{e}.  Copy Pricing_20250321.gdx into {cfg.data_dir / 'GDX' / '2025'}")
    ok(str(src))

    step(5, "vSPD: 21 Mar 2025 TP1, base and +50 MW at OTA2201 (two solves, ~1 min)")
    t0 = time.time()
    try:
        base = Scenario(DAY, ["TP1"]).run(cfg, "setup_check_base")
        t_solve = time.time() - t0
        plus = Scenario(DAY, ["TP1"]).add(DemandChange("OTA2201", 50)).run(cfg, "setup_check_plus50")
    except Exception as e:  # noqa: BLE001 - report any failure in plain words
        fail(f"{type(e).__name__}: {e}")
    keys = ["CaseID", "DateTime", "Node"]
    ref = pd.read_csv(REF, dtype={"CaseID": str})
    got = base.nodes().astype({"CaseID": str})[keys + ["Load (MW)", "Price ($/MWh)"]].merge(
        plus.nodes().astype({"CaseID": str})[keys + ["Load (MW)", "Price ($/MWh)"]], on=keys, suffixes=("_b", "_o"))
    x = ref.merge(got, on=keys, validate="1:1")
    if len(x) != len(ref):
        fail(f"{len(x)} of {len(ref)} reference intervals found in the results")
    diff = max((x[c] - x[r]).abs().max() for c, r in [("Price ($/MWh)_b", "price_base"), ("Price ($/MWh)_o", "price_override"),
                                                       ("Load (MW)_b", "load_base_mw"), ("Load (MW)_o", "load_override_mw")])
    if diff > TOL:
        print(x.to_string())
        fail(f"results differ from the reference by up to {diff:.4f} (tolerance {TOL})")
    ok(f"6 intervals x 2 runs match the reference (max difference {diff:.4f})")
    if not a.keep:
        for r in base.runs + plus.runs:
            shutil.rmtree(r.root, ignore_errors=True)
    shutil.rmtree(tmp, ignore_errors=True)

    step(6, "Machine")
    mem = memory_gb()
    free = shutil.disk_usage(cfg.runs_dir).free / 2**30
    print(f"    {os.cpu_count()} logical cores, {mem:.0f} GB memory, {free:.0f} GB free at {cfg.runs_dir}" if mem else
          f"    {os.cpu_count()} logical cores, {free:.0f} GB free at {cfg.runs_dir}")
    print(f"    one TP1 solve took {t_solve:.0f} s (reference: R5 3600 home PC, see docs/other_machines.md)")
    print("\nALL CHECKS PASSED")


if __name__ == "__main__":
    main()
