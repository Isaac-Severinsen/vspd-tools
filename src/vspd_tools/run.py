r"""Prepare a self-contained vSPD run directory and execute ``runvSPD.gms``.

A run is made in two steps, which may be on different machines:

* :func:`stage` (no GAMS or vSPD needed): ``Input/``, ``Override/`` and ``run.json`` with the
  settings and periods.  An input GDX from ``data_dir`` (an unedited EMI file) is not copied:
  the solving machine fetches it into its own ``data_dir``.
* :func:`solve` (GAMS and vSPD): :func:`install` copies ``Programs/``, writes the settings files
  and fetches missing inputs, then :func:`execute` runs vSPD.

``runvSPD.gms`` writes into its own folder (``Programs/lst``, ``vSPDcase.inc``,
``ProgressReport.txt``) and into ``..\Output``.  To keep the vSPD install pristine,
every run gets a fresh copy of ``Programs/`` in its own directory::

    <runs_dir>/<run_name>/
        Programs/   copy of <vspd_dir>/Programs with edited vSPDsettings.inc,
                    vSPDfileList.inc and (optionally) vSPDtpsToSolve.inc
        Input/      the GDX file(s) solved in this run
        Override/   override GDX, if any
        Output/<run_name>/<run_name>_*.csv   vSPD reports
        gams.log    console output of the GAMS run
        run.json    manifest: inputs, override, settings changes, timings, return code

Only the *copies* of the settings files are edited, and only the lines named by the
caller; the model .gms files are copied unchanged.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .config import Config

log = logging.getLogger(__name__)

# Files in an install's Programs folder that are not part of vSPD and need not be copied.
_COPY_IGNORE = shutil.ignore_patterns("lst", "*.ipynb", "*.lst", "*.log", "*.~*", "ProgressReport.txt")


# --------------------------------------------------------------------------- settings files
def edit_settings(text: str, values: dict[str, object]) -> str:
    """Return ``vSPDsettings.inc`` text with the named ``$setglobal``/``Scalar`` values replaced.

    ``values`` maps a setting name (e.g. ``"runName"``, ``"vSPDinputOvrdData"``,
    ``"useReserveModel"``) to its new value.  Raises ``KeyError`` if a name is not found,
    so a typo cannot silently leave the default in place.
    """
    for name, value in values.items():
        glob_pat = re.compile(rf"^(\$setglobal\s+{re.escape(name)}\s+)(\S.*?)(\s*(!.*)?)$", re.M | re.I)
        scal_pat = re.compile(rf"^(Scalar\s+{re.escape(name)}\s*/\s*)([^/]*?)(\s*/.*)$", re.M | re.I)
        if glob_pat.search(text):
            text = glob_pat.sub(lambda m, v=value: f"{m.group(1)}{v}{m.group(3)}", text, count=1)
        elif scal_pat.search(text):
            text = scal_pat.sub(lambda m, v=value: f"{m.group(1)}{v}{m.group(3)}", text, count=1)
        else:
            raise KeyError(f"setting {name!r} not found in vSPDsettings.inc")
    return text


def gams_list(entries: list[str]) -> str:
    """Text for a GAMS ``/ ... /`` list include file (vSPDfileList.inc, vSPDtpsToSolve.inc)."""
    return "/\n" + "".join(f"'{e}'\n" for e in entries) + "/\n"


# --------------------------------------------------------------------------- run directory
@dataclass
class Run:
    """A prepared (and possibly executed) vSPD run."""

    name: str
    root: Path
    inputs: list[str]
    override: str | None = None
    settings: dict[str, object] = field(default_factory=dict)
    returncode: int | None = None
    seconds: float | None = None
    periods: list[str] | None = None

    @classmethod
    def load(cls, root: str | Path) -> Run:
        """The run in folder ``root`` (its run.json), wherever the folder now is."""
        root = Path(root)
        return cls(**{**json.loads((root / "run.json").read_text()), "root": root})

    @property
    def programs(self) -> Path:
        return self.root / "Programs"

    @property
    def output_dir(self) -> Path:
        return self.root / "Output" / self.name

    def write_manifest(self) -> None:
        d = {k: (str(v) if isinstance(v, Path) else v) for k, v in self.__dict__.items()}
        (self.root / "run.json").write_text(json.dumps(d, indent=2, default=str))


# Reports deleted by prune() by default: the two big ones (about 75 MB of a 130 MB day run).
BIG_REPORTS = ("BranchResults_TP", "BusResults_TP")


def prune(root: str | Path, drop: tuple[str, ...] = BIG_REPORTS, inputs: bool = False) -> int:
    """Shrink a finished run folder; returns the bytes freed.

    Deletes ``Programs/`` (a copy of vSPD), ``gams.log`` and the reports named in ``drop``.
    ``inputs=True`` also deletes ``Input/``; a run whose GDX was edited (``scenario.json``
    gdx_edited) can then no longer be reopened with ``Result.load``.
    """
    root = Path(root)
    if json.loads((root / "run.json").read_text()).get("returncode") != 0:
        raise ValueError(f"{root} did not finish; not pruned")
    paths = [root / "Programs", root / "gams.log"] + [f for r in drop for f in root.glob(f"Output/*/*_{r}.csv")]
    if inputs:
        paths.append(root / "Input")
    freed = 0
    for q in paths:
        files = [q] if q.is_file() else list(q.rglob("*")) if q.exists() else []
        freed += sum(f.stat().st_size for f in files if f.is_file())
        shutil.rmtree(q) if q.is_dir() else q.unlink(missing_ok=True)
    return freed


def is_pre_rtp(gdx: str | Path) -> bool:
    """A pre-RTP input (FP_*.gdx, days before 1 Nov 2022), solved by vSPD 3.1.0."""
    return Path(gdx).name.upper().startswith("FP_")


def vspd_install(cfg: Config, gdx_files: list[str | Path]) -> Path:
    """vSPD 5.x for Pricing_*.gdx, vSPD 3.1.0 (``cfg.vspd3_dir``) for FP_*.gdx; not both in one run."""
    pre = {is_pre_rtp(g) for g in gdx_files}
    if pre == {True, False}:
        raise ValueError("FP_*.gdx (vSPD 3.1.0) and Pricing_*.gdx (vSPD 5.x) cannot be solved in one run")
    if pre == {True} and cfg.vspd3_dir is None:
        raise ValueError("FP_*.gdx (before 1 Nov 2022) needs vSPD 3.1.0: set vspd3_dir in vspd.toml")
    return Path(cfg.vspd3_dir if pre == {True} else cfg.vspd_dir)


def stage(
    cfg: Config,
    name: str,
    gdx_files: list[str | Path],
    override_gdx: str | Path | None = None,
    settings: dict[str, object] | None = None,
    periods: list[str] | None = None,
    overwrite: bool = False,
) -> Run:
    """Create ``<runs_dir>/<name>`` with everything but vSPD itself (no GAMS or vSPD needed).

    gdx_files:    input GDX files (one per day).  Files in ``cfg.data_dir`` (as downloaded from
                  EMI) are named only; others (edited copies) are copied into ``Input/``.
    override_gdx: optional override GDX (see :mod:`vspd_tools.overrides`).
    settings:     extra ``vSPDsettings.inc`` changes, e.g. ``{"useReserveModel": 0}``.
    periods:      trading periods to solve, e.g. ``["TP1"]``; default all.
    """
    if len({is_pre_rtp(g) for g in gdx_files}) > 1:
        raise ValueError("FP_*.gdx (vSPD 3.1.0) and Pricing_*.gdx (vSPD 5.x) cannot be solved in one run")
    root = Path(cfg.runs_dir) / name
    if root.exists():
        if not overwrite:
            raise FileExistsError(f"{root} exists; pass overwrite=True to replace it")
        shutil.rmtree(root)
    for sub in ("Input", "Override"):
        (root / sub).mkdir(parents=True)
    data = Path(cfg.data_dir).resolve()
    for g in map(Path, gdx_files):
        if data not in g.resolve().parents:
            shutil.copy2(g, root / "Input" / g.name)
    ovrd_stem = ""
    if override_gdx is not None:
        o = Path(override_gdx)
        shutil.copy2(o, root / "Override" / o.name)
        ovrd_stem = o.stem
    # opMode is forced to a normal SPD run unless the caller asks otherwise: the install's own
    # vSPDsettings.inc may have been left in another mode (e.g. DPS, demand price sensitivity).
    changes: dict[str, object] = {"runName": name, "vSPDinputOvrdData": f"'{ovrd_stem}'", "opMode": "SPD"}
    changes.update(settings or {})
    run = Run(name, root, [Path(g).stem for g in gdx_files], ovrd_stem or None, changes, periods=periods)
    run.write_manifest()
    log.info("staged run %s at %s", name, root)
    return run


def install(cfg: Config, run: Run) -> Run:
    """Make a staged run solvable here: a copy of vSPD's ``Programs/`` with the run's settings,
    file list and periods, and every input GDX in ``Input/`` (fetched into ``data_dir`` if missing)."""
    from .emi import download

    for stem in run.inputs:
        if not (run.root / "Input" / f"{stem}.gdx").exists():
            src = download(_day_of(stem), cfg.data_dir)
            shutil.copy2(src, run.root / "Input" / f"{stem}.gdx")
    shutil.rmtree(run.programs, ignore_errors=True)
    shutil.rmtree(run.root / "Output", ignore_errors=True)
    shutil.copytree(vspd_install(cfg, [f"{s}.gdx" for s in run.inputs]) / "Programs", run.programs, ignore=_COPY_IGNORE)
    (run.root / "Output").mkdir()
    # vSPD paths are relative to Programs (%system.fp%), so a copied tree is self-consistent.
    s = run.programs / "vSPDsettings.inc"
    s.write_text(edit_settings(s.read_text(), run.settings))
    (run.programs / "vSPDfileList.inc").write_text(gams_list(run.inputs))
    if run.periods:
        (run.programs / "vSPDtpsToSolve.inc").write_text("/\n" + "\n".join(run.periods) + "\n/\n")
    return run


def _day_of(stem: str):
    from datetime import datetime
    return datetime.strptime(re.search(r"\d{8}", stem).group(0), "%Y%m%d").date()


def prepare_run(cfg: Config, name: str, gdx_files: list[str | Path], override_gdx: str | Path | None = None,
                settings: dict[str, object] | None = None, periods: list[str] | None = None,
                overwrite: bool = False) -> Run:
    """:func:`stage` and :func:`install`: ``<runs_dir>/<name>`` ready for :func:`execute`."""
    return install(cfg, stage(cfg, name, gdx_files, override_gdx, settings, periods, overwrite))


def solve(cfg: Config, root: str | Path, timeout: float | None = None) -> Run:
    """Solve the staged (or earlier failed) run in folder ``root`` here."""
    if not cfg.can_solve:
        raise RuntimeError(f"cannot solve {root} here: set gams_dir and vspd_dir in vspd.toml")
    run = Run.load(root)
    run.returncode = run.seconds = None
    return execute(cfg, install(cfg, run), timeout=timeout)


def execute(cfg: Config, run: Run, timeout: float | None = None) -> Run:
    """Run ``gams runvSPD.gms`` inside the run's ``Programs`` folder.

    ``runvSPD.gms`` shells out to ``gams`` by name, so the configured GAMS directory is
    put first on ``PATH`` (the machine PATH may point at another GAMS version).
    """
    env = dict(os.environ, PATH=f"{cfg.gams_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    t0 = time.time()
    with open(run.root / "gams.log", "w") as logf:
        proc = subprocess.Popen([str(cfg.gams_exe), "runvSPD.gms", "lo=3"],
                                cwd=run.programs, env=env, stdout=logf, stderr=subprocess.STDOUT)
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)  # runvSPD.gms starts child gams processes; kill them too
            run.returncode, run.seconds = None, round(time.time() - t0, 1)
            run.write_manifest()
            raise TimeoutError(f"vSPD run {run.name} stopped after {timeout} s; see {run.root / 'gams.log'}") from None
    run.returncode, run.seconds = proc.returncode, round(time.time() - t0, 1)
    run.write_manifest()
    if proc.returncode != 0:
        raise RuntimeError(f"GAMS returned {proc.returncode}; see {run.root / 'gams.log'}")
    report = run.output_dir / "ProgressReport.txt"
    text = report.read_text(errors="replace") if report.exists() else ""
    if "could not be found" in text or not any(run.output_dir.glob(f"{run.name}_*.csv")):
        raise RuntimeError(f"vSPD did not produce results; see {report} and {run.root / 'gams.log'}")
    summary = run.output_dir / f"{run.name}_SummaryResults_TP.csv"
    problems = solve_problems((run.root / "gams.log").read_text(errors="replace"),
                              pd.read_csv(summary) if summary.exists() else None)
    if problems:
        raise RuntimeError(f"vSPD run {run.name} did not solve properly: " + "; ".join(problems))
    log.info("run %s finished in %.1f s", run.name, run.seconds)
    return run


def _kill_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.kill()
    proc.wait()


def solve_problems(gams_log: str, summary: pd.DataFrame | None) -> list[str]:
    """Reasons a finished vSPD run must not be trusted (empty list = OK).

    vSPD does not stop when the solver fails: it writes reports anyway, with every
    interval in deficit and $0 prices.  This happens, for example, when the GAMS licence does
    not include CPLEX ("LICENSE ERROR" in the log, ``SolveStatus (1=OK)`` = 0 everywhere).
    """
    out = []
    n_lic = gams_log.count("LICENSE ERROR")
    if n_lic:
        out.append(f"{n_lic} solver LICENSE ERROR(s) in gams.log (is the solver in your GAMS licence?)")
    if summary is None:
        out.append("no SummaryResults_TP report")
    else:
        col = next((c for c in summary.columns if c.strip().startswith("SolveStatus")), None)
        if col is None:
            out.append("SummaryResults_TP has no SolveStatus column")
        else:
            bad = int((summary[col] != 1).sum())
            if bad:
                out.append(f"{bad} of {len(summary)} intervals have SolveStatus != 1")
    return out
