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


# --- override-only changes (TP1) --------------------------------------------------------------
# One scenario per network change: combining a branch limit, an outage and a tighter stability
# limit made vSPD re-solve every interval as a branch-flow MIP (minutes each instead of seconds).
OVR = {
    # generator side together: withdraw Manapouri (its tranches that day), cap a wind farm, zero a bid
    "supply": lambda m: [m.OfferChange("MAN2201 MAN0", t, mw=0) for t in ("t2", "t5")]
    + [m.OfferParameterChange("LTN2201 TUR0", "potentialMW", 50),                 # 174 MW in base
       m.BidChange("HLY0331 RHO99", 1, price=0), m.BidChange("HLY0331 RHO99", 2, price=0)],  # $0 -> EPS
    "brlim": lambda m: [m.BranchLimit("THI_WKM1.1", 200)],                         # 320 MW in base
    "brout": lambda m: [m.BranchOutage("WKM_WRK1.1")],                             # 289 MW in base
    "cnstr": lambda m: [m.ConstraintLimit("GZ14_IMPORT_STABILITY_P_1A", 300)],     # LHS 372 MW in base
    "withdraw": lambda m: [m.OfferChange("MAN2201 MAN0", t, mw=0) for t in ("t2", "t5")],
}


@pytest.fixture(scope="module")
def ovr_runs(cfg):
    import vspd_tools as m

    out = {"base": m.Scenario(DAY, PERIODS).run(cfg, "test_ovr_base", timeout=300)}
    for k, make in OVR.items():
        out[k] = m.Scenario(DAY, PERIODS).add(*make(m)).run(cfg, f"test_ovr_{k}", timeout=300)
    return out


def test_override_changes_take_effect(ovr_runs):
    off = ovr_runs["supply"].report("OfferResults_TP")
    assert off.query("Offer == 'MAN2201 MAN0'")["Generation (MW)"].abs().max() <= TOL
    assert off.query("Offer == 'LTN2201 TUR0'")["Generation (MW)"].max() <= 50 + TOL
    bid = ovr_runs["supply"].report("BidResults_TP")
    assert bid.query("Bid == 'HLY0331 RHO99'")["Cleared Bid (MW)"].max() <= TOL
    flow = {k: ovr_runs[k].report("BranchResults_TP").set_index("Branch")["Flow (MW) (From->To)"].abs()
            for k in ("brlim", "brout")}
    assert flow["brlim"].loc["THI_WKM1.1"].max() <= 200 + TOL
    assert flow["brout"].loc["WKM_WRK1.1"].max() <= TOL
    cn = ovr_runs["cnstr"].report("BrConstraintResults_TP")
    assert cn.query("BranchConstraint == 'GZ14_IMPORT_STABILITY_P_1A'")["LHS (MW)"].max() <= 300 + TOL


def test_withdrawing_supply_never_lowers_a_price(ovr_runs):
    n = ovr_runs["withdraw"].compare(ovr_runs["base"]).nodes()
    assert n["dPrice ($/MWh)"].min() >= -TOL and n["dPrice ($/MWh)"].max() > 1  # and it does bite


# --- new DR plant (DispatchableDemand), 21 Mar 2025 TP12 (5 RTD + 1 PRSS case) ---------------
DR_PRICES = (45.0, 295.0, 2000.0)  # below, inside and above that period's prices at EDN0331


@pytest.fixture(scope="module")
def dr_runs(cfg):
    from vspd_tools import DispatchableDemand, Scenario

    out = {"base": Scenario(DAY, ["TP12"]).run(cfg, "test_dr_base")}
    for p in DR_PRICES:
        out[p] = Scenario(DAY, ["TP12"]).add(DispatchableDemand("EDN0331", [(20, p)])).run(cfg, f"test_dr_{p:g}")
    return out


@pytest.mark.parametrize("price", DR_PRICES)
def test_dr_plant_clears_by_price_and_leaves_host_load(dr_runs, price):
    r = dr_runs[price]
    n = r.nodes()
    pn = n[n.Node == "EDN0331 DR"].set_index("CaseID")
    assert sorted(pn["mode"].value_counts().items()) == [("PRSS", 1), ("RTD", 5)]  # in every case
    host = r.compare(dr_runs["base"]).nodes().query("Node == 'EDN0331'").set_index("CaseID")
    assert host["dLoad (MW)"].abs().max() <= TOL                       # host load untouched
    assert (pn["Price ($/MWh)"] - host["Price ($/MWh)"]).abs().max() <= TOL  # same bus, same price
    b = r.report("BidResults_TP").query("Bid == 'EDN0331 DR'").set_index("CaseID")["Cleared Bid (MW)"]
    assert (pn["Load (MW)"] - b).abs().max() <= TOL
    p = pn["Price ($/MWh)"]
    assert (p[b > TOL] <= price + TOL).all() and (p[b < 20 - TOL] >= price - TOL).all()
    if price == 45.0:
        assert b.max() <= TOL and host["dPrice ($/MWh)"].abs().max() <= TOL  # never clears: base
    if price == 2000.0:
        assert b.min() >= 20 - TOL and host["dPrice ($/MWh)"].min() >= -TOL  # always clears


# --- new generators ----------------------------------------------------------------------------
@pytest.fixture(scope="module")
def gen_runs(cfg):
    from vspd_tools import NewGenerator, Scenario

    ngawha = NewGenerator("KOE1101 NGB0", [(32, 0.01)], name="KOE1101 NGB1")  # planned uplift, on NGB0's bus
    wind = NewGenerator("LTN2201", [(60, 0)], name="LTN2201 WND0", intermittent=True, profile={"TP1": 12.5})
    tauhara = NewGenerator("TAB2201 TAB0", [(170, 0)], name="TAB2201 TAB0", risk_generator=True)  # before it ran
    return {"base": Scenario(DAY, PERIODS).run(cfg, "test_gen_base"),
            "new": Scenario(DAY, PERIODS).add(ngawha, wind).run(cfg, "test_gen_new"),
            "base23": Scenario("2023-11-01", ["TP16"]).run(cfg, "test_gen_base23"),
            "tauhara": Scenario("2023-11-01", ["TP16"]).add(tauhara).run(cfg, "test_gen_tauhara")}


def _gen(r, offer):
    o = r.report("OfferResults_TP")
    return o.loc[o.Offer == offer, "Generation (MW)"]


def test_new_generators_run_and_wind_follows_profile(gen_runs):
    assert len(_gen(gen_runs["new"], "KOE1101 NGB1")) == 6 and (_gen(gen_runs["new"], "KOE1101 NGB1") - 32).abs().max() <= TOL
    w = _gen(gen_runs["new"], "LTN2201 WND0")
    assert len(w) == 6 and w.max() <= 12.5 + TOL and w.min() > 0
    assert len(_gen(gen_runs["tauhara"], "TAB2201 TAB0")) > 0 and _gen(gen_runs["tauhara"], "TAB2201 TAB0").min() > 100


@pytest.mark.parametrize("base, new", [("base", "new"), ("base23", "tauhara")])
def test_new_cheap_generation_never_raises_a_price(gen_runs, base, new):
    n = gen_runs[new].compare(gen_runs[base]).nodes()
    assert n["dPrice ($/MWh)"].max() <= TOL and n["dPrice ($/MWh)"].min() < -1


# --- rebidding: off-market DR solved TP by TP ----------------------------------------------------
def test_off_market_dr_reproduces_pre_refactor_runs_and_tracks_storage(cfg):
    """dr.off_market through rebid.sequential gives the same prices as the original hand-rolled loop."""
    from vspd_tools import Scenario, dr, hydro

    sites = dr.read_sites(Path(__file__).parents[1] / "examples" / "dr_sites.csv")
    base = Scenario("2023-11-01", ["TP1", "TP2"]).run(cfg, "test_rb_base")
    res, dec = dr.off_market(cfg, "2023-11-01", sites, "test_rb_off", base)
    ref = pd.read_csv(DATA / "offmarket_20231101_TP1-2_prices.csv")
    x = ref.merge(res.prices(), on=["Period", "Node"], suffixes=("_ref", ""), validate="1:1")
    assert len(x) == len(ref) and (x.Price - x.Price_ref).abs().max() <= TOL
    assert len(dec) == 2 * len(sites)
    s = hydro.storage_change(res.compare(base))
    assert set(s.Period) == {"TP1", "TP2"} and s["dGWh"].sum() < 0  # extra load drew the lakes down
