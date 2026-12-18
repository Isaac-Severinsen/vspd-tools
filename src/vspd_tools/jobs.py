"""Solve prepared work on a machine with GAMS and vSPD: the ``vspd-tools`` command.

    vspd-tools list  <folder>                         # what is prepared, solved or failed
    vspd-tools solve <folder> [<folder> ...] --workers 4 [--prune] [--force] [--config vspd.toml]

A folder is one of:

* a **run**: a folder with ``run.json``, written by ``Scenario.prepare`` (or ``Scenario.run`` on
  a machine without GAMS);
* a **script job**: a folder with ``job.py``, for work that needs results between solves
  (``rebid.sequential``, ``dr.off_market``, ``run_days``).  ``python job.py`` runs in the folder
  with ``VSPD_CONFIG`` pointing to a ``vspd.toml`` of this machine's paths, except that its runs
  go to the job's own ``runs/``; its output is logged to ``job.log``.  Make one with
  :func:`script_job`;
* any other folder: every run and script job directly inside it.

Finished work is skipped unless ``--force``.  Copy the folders back to read the results
(``Result.load(cfg, folder)``).  See ``docs/remote.md``.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from .config import Config
from .run import prune, solve

log = logging.getLogger(__name__)


def script_job(cfg: Config, name: str, script: str | Path, files: list[str | Path] = ()) -> Path:
    """Folder ``<runs_dir>/<name>`` holding ``script`` (as ``job.py``) and ``files`` (e.g. a
    site list it reads), ready for ``vspd-tools solve``.  The script reads its config with
    ``Config.from_toml()`` and finds ``files`` in its working folder."""
    root = Path(cfg.runs_dir) / name
    root.mkdir(parents=True, exist_ok=True)
    shutil.copy2(script, root / "job.py")
    for f in files:
        shutil.copy2(f, root / Path(f).name)
    return root


def find(paths: list[str | Path]) -> list[Path]:
    """The runs and script jobs at or directly inside ``paths``."""
    out = []
    for p in map(Path, paths):
        out += [p] if _kind(p) else sorted(q for q in p.iterdir() if q.is_dir() and _kind(q))
    return out


def _kind(p: Path) -> str | None:
    return "script" if (p / "job.py").exists() else "run" if (p / "run.json").exists() else None


def status(p: Path) -> str:
    """'prepared', 'solved' or 'failed'."""
    f = p / ("job.json" if _kind(p) == "script" else "run.json")
    rc = json.loads(f.read_text()).get("returncode") if f.exists() else None
    return "prepared" if rc is None else "solved" if rc == 0 else "failed"


def solve_one(config: str | None, p: str | Path, prune_after: bool = False) -> tuple[str, str, float]:
    """Solve one run or script job here; returns (folder, 'solved' or the error, seconds)."""
    cfg, p, t0 = Config.from_toml(config), Path(p), time.time()
    try:
        if _kind(p) == "script":
            _run_script(cfg, p)
        else:
            solve(cfg, p)
            if prune_after:
                prune(p)
        return str(p), "solved", time.time() - t0
    except Exception as e:  # noqa: BLE001  (reported per folder; the others go on)
        return str(p), f"failed: {e}", time.time() - t0


def _run_script(cfg: Config, p: Path) -> None:
    toml = "[paths]\n" + "".join(f"{k} = '{v}'\n" for k, v in (
        ("data_dir", cfg.data_dir), ("runs_dir", p.resolve() / "runs"), ("gams_dir", cfg.gams_dir),
        ("vspd_dir", cfg.vspd_dir), ("vspd3_dir", cfg.vspd3_dir)) if v)
    (p / "vspd.toml").write_text(toml)
    t0 = time.time()
    with open(p / "job.log", "w") as logf:
        rc = subprocess.run([sys.executable, "job.py"], cwd=p, stdout=logf, stderr=subprocess.STDOUT,
                            env=dict(os.environ, VSPD_CONFIG=str((p / "vspd.toml").resolve()))).returncode
    (p / "job.json").write_text(json.dumps({"returncode": rc, "seconds": round(time.time() - t0, 1)}))
    if rc:
        raise RuntimeError(f"job.py returned {rc}; see {p / 'job.log'}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="vspd-tools", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    ls = sub.add_parser("list", help="show runs and script jobs and whether they are solved")
    ls.add_argument("folders", nargs="+")
    sv = sub.add_parser("solve", help="solve prepared runs and script jobs here")
    sv.add_argument("folders", nargs="+")
    sv.add_argument("--workers", type=int, default=1, help="solve this many at once")
    sv.add_argument("--prune", action="store_true", help="shrink solved runs (about 130 MB to 20 MB a day)")
    sv.add_argument("--force", action="store_true", help="solve again what is already solved")
    sv.add_argument("--config", help="default: $VSPD_CONFIG or ./vspd.toml")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    items = find(a.folders)
    if a.cmd == "list":
        for p in items:
            print(f"{status(p):9} {_kind(p):7} {p}")
        return 0
    todo = [p for p in items if a.force or status(p) != "solved"]
    log.info("%d to solve (%d found)", len(todo), len(items))
    failed = 0
    with ProcessPoolExecutor(max(1, a.workers)) as pool:
        for f in as_completed([pool.submit(solve_one, a.config, p, a.prune) for p in todo]):
            p, msg, secs = f.result()
            failed += msg != "solved"
            log.info("%s %s (%.0f s)", msg, p, secs)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
