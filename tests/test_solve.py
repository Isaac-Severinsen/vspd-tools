"""End-to-end vSPD solves on 21 Mar 2025, TP1 (6 intervals, about 12 s per run).

Four runs, made once per session:
  base      the GDX as published
  copy      an unedited copy of the GDX written by gams.transfer (must reproduce base)
  override  +MW at three nodes through vSPD's demand_overrides (increment)
  gdxedit   the same change written into i_dateTimeNodeParameter 'demand'

HEP1101 and TMK1101 have no demand records in the GDX; HOR0331 has 4-11 MW.
``execute`` raises if any interval fails to solve, so every run here solved (SolveStatus 1).
"""
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from vspd_tools import emi, execute, gdx, overrides, prepare_run, results

pytestmark = pytest.mark.solve

DAY = date(2025, 3, 21)
PERIODS = ["TP1"]
CHANGE = pd.DataFrame({"dt": "All", "n": ["HEP1101", "HOR0331", "TMK1101"], "addMW": [50.0, 30.0, 20.0]})
KEYS = ["CaseID", "DateTime", "Node"]
TOL = 0.01  # $/MWh and MW; vSPD writes 4 d.p.
DATA = Path(__file__).parent / "data"


@pytest.fixture(scope="module")
def runs(cfg):
    src = emi.download(DAY, cfg.data_dir)

    def run(name, inputs, **kw):
        r = execute(cfg, prepare_run(cfg, f"test_{name}", inputs, periods=PERIODS, overwrite=True, **kw))
        df = results.read_report(r.output_dir, r.name, "NodeResults_TP")
        return df.astype({"CaseID": str})

    out = {"base": run("base", [src])}
    ovrd = overrides.write_override(cfg.runs_dir / "_test_inputs" / "ovrd.gdx", cfg.gams_dir,
                                    demand_overrides=overrides.demand_increment(CHANGE))
    out["override"] = run("override", [src], override_gdx=ovrd)
    c = gdx.load(src, cfg.gams_dir)
    out["copy"] = run("copy", [gdx.write(c, cfg.runs_dir / "_test_inputs" / "copy" / src.name)])
    gdx.add_node_demand(c, CHANGE)
    out["gdxedit"] = run("gdxedit", [gdx.write(c, cfg.runs_dir / "_test_inputs" / "edited" / src.name)])
    return out


def _max_diff(a, b, cols=("Load (MW)", "Price ($/MWh)", "Generation (MW)")):
    x = a.merge(b, on=KEYS, suffixes=("_a", "_b"), validate="1:1")
    assert len(x) == len(a) == len(b)
    return {c: float((x[f"{c}_a"] - x[f"{c}_b"]).abs().max()) for c in cols}


def test_unedited_gdx_copy_reproduces_base(runs):
    assert max(_max_diff(runs["copy"], runs["base"]).values()) <= TOL


def test_override_and_gdx_edit_give_identical_results(runs):
    assert max(_max_diff(runs["gdxedit"], runs["override"]).values()) <= TOL


@pytest.mark.parametrize("route", ["override", "gdxedit"])
def test_demand_change_reaches_the_node(runs, route):
    x = runs["base"].merge(runs[route], on=KEYS, suffixes=("_base", ""))
    x = x.merge(CHANGE.rename(columns={"n": "Node"}), on="Node")
    d = x["Load (MW)"] - x["Load (MW)_base"] - x["addMW"]
    assert len(x) == 6 * len(CHANGE) and d.abs().max() <= TOL


def test_regression_three_node_demand_change(runs):
    ref = pd.read_csv(DATA / "demand_20250321_TP1_3nodes.csv", dtype={"CaseID": str})
    for col, run, refcol in [("Load (MW)", "base", "load_base_mw"), ("Load (MW)", "override", "load_changed_mw"),
                             ("Price ($/MWh)", "base", "price_base"), ("Price ($/MWh)", "override", "price_changed")]:
        x = ref.merge(runs[run], on=KEYS, validate="1:1")
        assert len(x) == len(ref)
        assert (x[col] - x[refcol]).abs().max() <= TOL, (run, col)


def test_regression_mwe_base_at_ota2201(runs):
    """The package's base run reproduces the standalone mwe_vspd.py base (vSPD run in place)."""
    ref = pd.read_csv(DATA / "mwe_20250321_TP1_OTA2201_plus50.csv", dtype={"CaseID": str})
    x = ref.merge(runs["base"], on=KEYS, validate="1:1")
    assert len(x) == len(ref)
    assert (x["Price ($/MWh)"] - x["price_base"]).abs().max() <= TOL


# --- non-conforming load (NCL) in PRSS cases ------------------------------------------------
# In PRSS cases (studyMode 130) NCL nodes carry their load as retailers' <NODE>_<TRADER> bids at
# the plain node, and vSPD zeroes the node's fixed demand there (vSPDsolve.gms line 752). So a
# demand change at an NCL node reaches the RTD cases but not the PRSS case. Records vSPD behaviour.
NCL_CHANGE = pd.DataFrame({"dt": ["All"], "n": ["EDG0331"], "addMW": [20.0]})


@pytest.fixture(scope="module")
def ncl_runs(cfg):
    src = emi.download(DAY, cfg.data_dir)
    tmp = cfg.runs_dir / "_test_inputs"

    def run(name, inputs, **kw):
        r = execute(cfg, prepare_run(cfg, f"test_ncl_{name}", inputs, periods=["TP12"], overwrite=True, **kw))
        return results.read_report(r.output_dir, r.name, "NodeResults_TP").astype({"CaseID": str})

    out = {"base": run("base", [src])}
    o = overrides.write_override(tmp / "ncl_ovrd.gdx", cfg.gams_dir,
                                 demand_overrides=overrides.demand_increment(NCL_CHANGE))
    out["override"] = run("override", [src], override_gdx=o)
    c = gdx.load(src, cfg.gams_dir)
    gdx.add_node_demand(c, NCL_CHANGE)
    out["gdxedit"] = run("gdxedit", [gdx.write(c, tmp / "ncl_edited" / src.name)])
    return out


@pytest.mark.parametrize("route", ["override", "gdxedit"])
def test_ncl_demand_change_reaches_rtd_but_not_prss(ncl_runs, route):
    x = ncl_runs["base"].merge(ncl_runs[route], on=KEYS, suffixes=("_base", ""))
    x = x[x.Node == "EDG0331"]
    d = (x["Load (MW)"] - x["Load (MW)_base"]).groupby(x.CaseID.str[2:5]).agg(["min", "max", "size"])
    assert d.loc["101", "size"] == 5 and abs(d.loc["101", "min"] - 20) <= TOL and abs(d.loc["101", "max"] - 20) <= TOL
    assert d.loc["130", "size"] == 1 and abs(d.loc["130", "max"]) <= TOL


# --- Scenario API ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def sc_runs(cfg):
    from vspd_tools import DemandChange, Scenario

    out = {"base": Scenario(DAY, periods=["TP12"]).run(cfg, "test_sc_base")}
    for mw in (20.0, -10.0):
        out[mw] = Scenario(DAY, periods=["TP12"]).add(DemandChange("EDG0331", mw)).run(cfg, f"test_sc_edg{mw:+g}")
    return out


@pytest.mark.parametrize("mw", [20.0, -10.0])
def test_scenario_demand_change_at_ncl_node_reaches_every_case(sc_runs, mw):
    r = sc_runs[mw]
    n = r.compare(sc_runs["base"]).nodes()
    n = n[n.Node == "EDG0331"]
    assert sorted(n["mode"].value_counts().items()) == [("PRSS", 1), ("RTD", 5)]
    assert (n["dLoad (MW)"] - mw).abs().max() <= TOL
    assert any("carried by bids" in w for w in r.warnings)


def test_scenario_weighted_price_is_published_seconds_average(sc_runs):
    n = sc_runs["base"].nodes()
    n = n[n.Node == "EDG0331"]
    expect = (n["Price ($/MWh)"] * n["secs"]).sum() / n["secs"].sum()
    p = sc_runs["base"].prices()
    assert abs(p.loc[p.Node == "EDG0331", "Price"].item() - expect) <= TOL


def test_scenario_rejects_unknown_node_and_period(cfg):
    from vspd_tools import DemandChange, Scenario

    with pytest.raises(ValueError, match="node"):
        Scenario(DAY, periods=["TP12"]).add(DemandChange("EDG033", 5)).run(cfg, "test_sc_typo")
    with pytest.raises(ValueError, match="period"):
        Scenario(DAY).add(DemandChange("EDG0331", 5, period="TP49")).run(cfg, "test_sc_typo")
