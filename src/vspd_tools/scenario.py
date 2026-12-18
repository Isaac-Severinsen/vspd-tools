"""Scenario = one day + a list of changes + vSPD settings.

    sc = Scenario("2025-03-21", periods=["TP12"])
    sc.add(DemandChange("EDG0331", 20))
    res = sc.run(cfg, "edg_plus20")
    base = Scenario("2025-03-21", periods=["TP12"]).run(cfg, "base")
    res.compare(base).prices()

``prepare`` validates every change first (a typo'd node raises before anything is solved), then
writes one override GDX (if any change uses that route) and one edited copy of the input GDX
(if any change needs it) to ``<runs_dir>/<name>/``, and records the changes and warnings in
``scenario.json`` next to vSPD's ``run.json``.  It needs no GAMS or vSPD.  ``run`` prepares
and solves; on a machine without GAMS and vSPD, solve prepared folders elsewhere with
``vspd-tools solve`` (see ``docs/remote.md``).
"""
from __future__ import annotations

import dataclasses
import json
import logging
import tempfile
from datetime import date
from pathlib import Path

import pandas as pd

from . import emi, gdx, overrides, pre_rtp, results
from .config import Config
from .inputs import Inputs
from .run import Run, solve, stage

log = logging.getLogger(__name__)
HOURS_PER_TP = 0.5


class Scenario:
    def __init__(self, day: str | date, periods: list[str] | None = None,
                 settings: dict[str, object] | None = None):
        self.day = date.fromisoformat(day) if isinstance(day, str) else day
        self.periods, self.settings = periods, settings or {}
        self.changes: list = []

    def add(self, *changes) -> Scenario:
        self.changes.extend(changes)
        return self

    def run(self, cfg: Config, name: str, overwrite: bool = True, timeout: float | None = None) -> Result:
        """Prepare and solve the scenario.  ``timeout`` (s) stops GAMS, e.g. if vSPD falls into slow
        branch-flow MIP re-solves (it does this when it finds non-physical flows)."""
        run, inp = self._prepare(cfg, name, overwrite)
        if not cfg.can_solve:
            raise RuntimeError(f"prepared {run.root}, but GAMS and vSPD are not here: "
                               f"solve it with 'vspd-tools solve' on a machine that has them")
        solve(cfg, run.root, timeout=timeout)
        return Result.load(cfg, name, inp)

    def prepare(self, cfg: Config, name: str, overwrite: bool = True) -> Run:
        """Check the changes and write the run folder ``<runs_dir>/<name>``, ready to solve
        here or on another machine (``vspd-tools solve``).  Needs no GAMS or vSPD."""
        return self._prepare(cfg, name, overwrite)[0]

    def _prepare(self, cfg: Config, name: str, overwrite: bool) -> tuple[Run, Inputs]:
        Path(cfg.runs_dir).mkdir(parents=True, exist_ok=True)
        src = emi.download(self.day, cfg.data_dir)  # no download if already in data_dir
        inp = Inputs.open(src, cfg.gdx_dir)
        warnings = [w for ch in self.changes for w in ch.validate(inp)]
        for p in self.periods or []:
            if p not in inp.periods:
                raise ValueError(f"period {p!r} is not in {src.name}")

        recs: dict[str, list[pd.DataFrame]] = {}
        for ch in self.changes:
            for sym, df in ch.override_records(inp).items():
                recs.setdefault(sym, []).append(df)

        with tempfile.TemporaryDirectory(dir=cfg.runs_dir, prefix=f"_{name}_") as tmp:
            recs = {s: merge_override_records(s, v) for s, v in recs.items()}
            ovrd, gdx_in = None, src
            v3 = pre_rtp.override_records(recs, inp.periods) if inp.pre_rtp else recs  # vSPD 3.1.0's symbols
            if v3:
                ovrd = overrides.write_override(Path(tmp) / f"ovrd_{name}.gdx", cfg.gdx_dir,
                                                pre_rtp.OVERRIDE_SYMBOLS if inp.pre_rtp else overrides.OVERRIDE_SYMBOLS,
                                                **v3)
            in_gdx = inp.pre_rtp and bool(set(recs) & set(pre_rtp.IN_GDX))  # 3.1.0 has no such overrides
            if in_gdx or any(ch.needs_gdx(inp) for ch in self.changes):
                c = gdx.load(src, cfg.gdx_dir)  # a fresh copy: inp keeps the original for validation
                if inp.pre_rtp:
                    c = pre_rtp.PreRTPContainer(c, inp)
                for ch in self.changes:
                    warnings += ch.edit_gdx(c, inp)
                if in_gdx:
                    pre_rtp.apply_overrides(c, recs, inp)
                gdx_in = gdx.write(c, Path(tmp) / src.name)  # same file name = same vSPD case name
            for w in warnings:
                log.warning(w)
            run = stage(cfg, name, [gdx_in], override_gdx=ovrd, settings=self.settings,
                        periods=self.periods, overwrite=overwrite)

        (run.root / "scenario.json").write_text(json.dumps({
            "day": self.day.isoformat(), "source_gdx": str(src), "periods": self.periods,
            "settings": self.settings, "gdx_edited": gdx_in != src, "override": ovrd is not None,
            "changes": [{"type": type(ch).__name__, **dataclasses.asdict(ch)} for ch in self.changes],
            "warnings": warnings}, indent=2))
        return run, inp


def base_run(cfg: Config, day: str | date, periods: list[str] | None = None, name: str | None = None) -> Result:
    """The day without changes, solved once: an earlier run of the same name that finished and
    solved the same periods is reused.  Default name: 'base_<YYYYMMDD>' (+ '_<first>-<last>' TP)."""
    day = date.fromisoformat(day) if isinstance(day, str) else day
    name = name or f"base_{day:%Y%m%d}" + (f"_{periods[0]}-{periods[-1]}".lower() if periods else "")
    root = Path(cfg.runs_dir) / name
    try:
        done = json.loads((root / "run.json").read_text())["returncode"] == 0
        meta = json.loads((root / "scenario.json").read_text())
        if done and meta["periods"] == periods and meta["day"] == day.isoformat() and not meta["changes"]:
            return Result.load(cfg, name)
    except (FileNotFoundError, KeyError):
        pass
    return Scenario(day, periods).run(cfg, name)


def merge_override_records(symbol: str, frames: list[pd.DataFrame]) -> pd.DataFrame:
    """Combine several changes' records for one override symbol.

    Demand increments for the same (time, location, loadType) are summed (two DR sites at one
    node).  Any other duplicate key must have one value: overrides replace values, so two
    different values for the same thing is a conflict and raises.
    """
    df = pd.concat(frames, ignore_index=True)
    keys = list(df.columns[:-1])
    val = df.columns[-1]
    if symbol == "demand_overrides":
        inc = df[keys[-1]] == "increment"
        df = pd.concat([df[~inc], df[inc].groupby(keys, as_index=False, sort=False)[val].sum()], ignore_index=True)
    dup = df.groupby(keys)[val].nunique()
    if (dup > 1).any():
        raise ValueError(f"conflicting {symbol} for {[tuple(k) for k in dup[dup > 1].index[:5]]}")
    return df.drop_duplicates(keys).reset_index(drop=True)


class Result:
    """Reports of one or more finished runs of the same day (see :meth:`combine`), and the
    inputs solved (the edited GDX copy where a change edited it).  Rows are per
    case (``CaseID``), not per dateTime: a PRSS case can share a dateTime with an RTD case.
    The ``tp_*`` tables are per trading period, weighted by the seconds each case priced the TP,
    as vSPD weights published prices."""

    def __init__(self, runs: list[Run], inputs: Inputs, warnings: list[str] | None = None):
        self.runs, self.inputs, self.warnings = runs, inputs, warnings or []

    @classmethod
    def load(cls, cfg: Config, name: str | Path, inputs: Inputs | None = None) -> Result:
        """A finished run, written by :meth:`Scenario.run` or solved by ``vspd-tools solve``,
        without solving it again: ``name`` in ``cfg.runs_dir``, or the run's folder.  ``inputs``:
        the unedited day's inputs, if already open."""
        root = Path(cfg.runs_dir) / name
        meta = json.loads((root / "scenario.json").read_text())
        run = Run.load(root)
        if run.returncode != 0:
            raise RuntimeError(f"{root} has not been solved" + ("" if run.returncode is None else " (it failed)"))
        src = Path(meta["source_gdx"]).name
        if meta.get("gdx_edited"):  # results read offers, bids and pnodes from the GDX actually solved
            inputs = Inputs.open(root / "Input" / src, cfg.gdx_dir)
        elif inputs is None:  # the day as downloaded: here, or wherever this machine keeps it
            here = root / "Input" / src
            gdx_in = here if here.exists() else emi.download(date.fromisoformat(meta["day"]), cfg.data_dir)
            inputs = Inputs.open(gdx_in, cfg.gdx_dir)
        return cls([run], inputs, meta["warnings"])

    @classmethod
    def from_output(cls, output_dir: str | Path, gdx: str | Path, gams_dir: str | Path | None = None) -> Result:
        """Any vSPD run, e.g. one made in a vSPD install without this package:
        ``output_dir`` = <vSPD>/Output/<runName> and ``gdx`` the input GDX it solved."""
        out = Path(output_dir)
        return cls([Run(name=out.name, root=out.parent.parent, inputs=[str(gdx)])], Inputs.open(gdx, gams_dir))

    @classmethod
    def combine(cls, parts: list[Result]) -> Result:
        """One result from runs of different periods of the same day (e.g. solved TP by TP)."""
        return cls([r for p in parts for r in p.runs], parts[0].inputs, [w for p in parts for w in p.warnings])

    def report(self, name: str) -> pd.DataFrame:
        df = pd.concat([results.read_report(r.output_dir, r.name, name) for r in self.runs], ignore_index=True)
        if self.inputs.pre_rtp and "DateTime" in df:  # vSPD 3.1.0 reports have no CaseID, Period or Trader
            c = self.inputs.cases.rename(columns={"ca": "CaseID", "dt": "DateTime", "tp": "Period"})
            df = c[["CaseID", "DateTime", "Period"]].merge(df, on="DateTime")
            for col, sym in (("Offer", "i_dateTimeOfferTrader"), ("Bid", "i_dateTimeBidTrader")):
                if col in df:
                    t = self.inputs.records(sym, ["CaseID", "DateTime", col, "Trader"])
                    df = df.merge(t, on=["CaseID", "DateTime", col], how="left")
        return df.astype({"CaseID": str}) if "CaseID" in df else df

    def _with_cases(self, df: pd.DataFrame) -> pd.DataFrame:
        c = self.inputs.cases.rename(columns={"ca": "CaseID", "dt": "DateTime", "tp": "Period"})
        return df.merge(c, on=["CaseID", "DateTime", "Period"], how="left")

    def nodes(self) -> pd.DataFrame:
        """NodeResults_TP per case, with the case's study mode and published seconds."""
        return self._with_cases(self.report("NodeResults_TP"))

    def prices(self) -> pd.DataFrame:
        """Final-pricing-style price per TP and node: vSPD's PublishedEnergyPrices_TP, i.e. case
        prices weighted by the seconds each case priced the TP (vSPDsolve.gms line 1788)."""
        if self.inputs.pre_rtp:  # vSPD 3.1.0: one case per TP, so its node prices are the TP prices
            return self.nodes().rename(columns={"Price ($/MWh)": "Price"})[["Period", "Node", "Price"]]
        df = self.report("PublishedEnergyPrices_TP")
        return df.rename(columns={"TradingPeriod": "Period", "Pnodename": "Node",
                                  "vSPDDollarsPerMegawattHour": "Price"})[["Period", "Node", "Price"]]

    def tp_nodes(self) -> pd.DataFrame:
        """Per TP and node: Load (MW) and Generation (MW), and the TP price."""
        n = tp_average(self.nodes(), ["Node"], ["Load (MW)", "Generation (MW)"])
        return n.merge(self.prices(), on=["Period", "Node"], how="left")

    def tp_offers(self) -> pd.DataFrame:
        """Per TP and offer: Generation (MW)."""
        return tp_average(self._with_cases(self.report("OfferResults_TP")), ["Offer"], ["Generation (MW)"])

    def tp_bids(self) -> pd.DataFrame:
        """Per TP and bid: Cleared Bid (MW)."""
        return tp_average(self._with_cases(self.report("BidResults_TP")), ["Bid"], ["Cleared Bid (MW)"])

    @property
    def periods(self) -> list[str]:
        """The TPs this result solved, in order."""
        return sorted(self.prices().Period.unique(), key=lambda p: int(p[2:]))

    def compare(self, base: Result) -> Comparison:
        return Comparison(base, self)


def tp_average(df: pd.DataFrame, keys: list[str], cols: list[str]) -> pd.DataFrame:
    """Average ``cols`` over the cases of each TP, weighted by published seconds ``secs``."""
    w = df[cols].mul(df.secs, axis=0).assign(secs=df.secs)
    g = w.groupby([df.Period, *(df[k] for k in keys)]).sum()
    return g[cols].div(g.secs, axis=0).reset_index()


def diff(base: pd.DataFrame, other: pd.DataFrame, keys: list[str], cols: list[str]) -> pd.DataFrame:
    """``other``'s columns, ``<col>_base`` and ``d<col>`` = other - base, matched 1:1 on ``keys``.
    A row in only one of them (e.g. a new pnode or offer) has 0 MW in the other; prices stay NaN."""
    m = base[keys + cols].merge(other[keys + cols], on=keys, suffixes=("_base", ""), how="outer", validate="1:1")
    mw = [c for c in cols if c.endswith("(MW)")]
    m = m.fillna({c: 0.0 for c in mw} | {f"{c}_base": 0.0 for c in mw})
    for c in cols:
        m[f"d{c}"] = m[c] - m[f"{c}_base"]
    return m


class Comparison:
    """A scenario against its base: every table has base, scenario and difference columns, for
    the periods both have (a base of the whole day serves a scenario of a few TPs)."""

    def __init__(self, base: Result, other: Result):
        self.base, self.other = base, other

    def _diff(self, table: str, keys: list[str], cols: list[str]) -> pd.DataFrame:
        b, o = getattr(self.base, table)(), getattr(self.other, table)()
        return diff(b[b.Period.isin(o.Period)], o[o.Period.isin(b.Period)], keys, cols)

    def nodes(self, cols=("Load (MW)", "Generation (MW)", "Price ($/MWh)")) -> pd.DataFrame:
        """Per case and node."""
        return self._diff("nodes", ["CaseID", "DateTime", "Period", "Node", "mode", "secs"], list(cols))

    def prices(self) -> pd.DataFrame:
        """Per TP and node: Price, Price_base, dPrice."""
        return self._diff("prices", ["Period", "Node"], ["Price"])

    def tp_nodes(self) -> pd.DataFrame:
        return self._diff("tp_nodes", ["Period", "Node"], ["Load (MW)", "Generation (MW)", "Price"])

    def tp_offers(self) -> pd.DataFrame:
        return self._diff("tp_offers", ["Period", "Offer"], ["Generation (MW)"])

    def load_cost(self) -> pd.DataFrame:
        """Per TP: the base day's load (MWh), what it pays at base and at scenario prices ($), and
        the load-weighted average prices.  Same consumption, different price: who pays for a change."""
        t = self.tp_nodes()
        load = t["Load (MW)_base"]
        g = t.assign(MWh=load * HOURS_PER_TP, cost_base=load * t.Price_base * HOURS_PER_TP,
                     cost=load * t.Price * HOURS_PER_TP).groupby("Period")[["MWh", "cost_base", "cost"]].sum()
        return g.assign(avg_price_base=g.cost_base / g.MWh, avg_price=g.cost / g.MWh,
                        dcost=g.cost - g.cost_base).reset_index()
