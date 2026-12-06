"""Shared by the examples: command line, the base run, and a scenario-vs-base summary."""
import argparse
import json
import logging

from vspd_tools import Config, Result, Scenario


def setup(doc: str, day: str, **extra):
    """Parse ``day [--tps 4 | --tps 22-27] [--config vspd.toml]`` plus ``extra`` options (name=(type, default, help)).
    Returns (args, cfg, periods, tag)."""
    p = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("day", nargs="?", default=day)
    p.add_argument("--tps", help="solve TP1..TPn ('4') or TPm..TPn ('22-27') only; default the whole day")
    p.add_argument("--config", default="vspd.toml")
    for name, (typ, default, hlp) in extra.items():
        p.add_argument(f"--{name.replace('_', '-')}", type=typ, default=default, help=hlp)
    a = p.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    first, _, last = (a.tps or "").rpartition("-")
    periods = [f"TP{i}" for i in range(int(first or 1), int(last) + 1)] if a.tps else None
    tag = a.day.replace("-", "") + (f"_tp{a.tps}" if a.tps else "")
    return a, Config.from_toml(a.config), periods, tag


def base(cfg: Config, day: str, periods, tag: str) -> Result:
    """The day without changes, solved once and reused by every example."""
    name = f"base_{tag}"
    root = cfg.runs_dir / name
    try:
        done = json.loads((root / "run.json").read_text())["returncode"] == 0
        if done and json.loads((root / "scenario.json").read_text())["periods"] == periods:
            return Result.load(cfg, name)
    except (FileNotFoundError, KeyError):
        pass
    return Scenario(day, periods).run(cfg, name)


def summary(res: Result, base: Result, title: str, plot: str | None = None) -> None:
    """The load-weighted price and what the base day's load pays, and a chart (warnings are logged)."""
    cmp = res.compare(base)
    lc = cmp.load_cost()
    mwh = lc.MWh.sum()
    print(f"\n{title}\nload-weighted price: base ${lc.cost_base.sum() / mwh:.2f}/MWh, scenario ${lc.cost.sum() / mwh:.2f}/MWh;"
          f" the base day's load pays {lc.dcost.sum() / 1e6:+.3f} $m")
    if plot:
        try:
            import matplotlib  # noqa: F401  (pip install vspd-tools[plots])
        except ImportError:
            return
        from vspd_tools.plots import comparison

        path = res.runs[0].root.parent / plot
        comparison(cmp, path, title)
        print("chart:", path)
