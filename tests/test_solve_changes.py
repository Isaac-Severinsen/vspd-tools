"""vSPD solves of Scenario changes on 21 Mar 2025: demand at an NCL node, override changes.

``execute`` raises if any interval fails to solve, so every run here solved (SolveStatus 1).
"""
from datetime import date
from pathlib import Path

import pytest

pytestmark = pytest.mark.solve

DAY = date(2025, 3, 21)
PERIODS = ["TP1"]
TOL = 0.01  # $/MWh and MW; vSPD writes 4 d.p.
DATA = Path(__file__).parent / "data"


# --- Scenario API ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def sc_runs(cfg):
    from vspd_tools import DemandChange, Scenario

    out = {"base": Scenario(DAY, periods=["TP12"]).run(cfg, "test_sc_base")}
    for mw in (20.0, -10.0, -40.0):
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


def test_removing_more_than_the_bids_carry_leaves_no_negative_load(sc_runs):
    # the PRSS case's bids at EDG0331 total about 29.6 MW; cutting them to 0 used to bring back the
    # node demand (0 there) plus the -40 MW override, i.e. -40 MW of load (vSPDsolve.gms line 752)
    r = sc_runs[-40.0]
    n = r.nodes()
    prss = n[(n.Node == "EDG0331") & (n["mode"] == "PRSS")]
    assert len(prss) == 1 and abs(prss["Load (MW)"].item()) <= TOL
    assert any("could not be removed" in w for w in r.warnings)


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


def test_removing_a_nodes_whole_demand_reaches_zero(cfg):
    # vSPD skips a node demand override whose scale (demand + increment) / demand is exactly 0
    # (vSPDoverrides.gms line 749); DemandChange removes 1e-6 MW more where that would happen
    from vspd_tools import DemandChange, Scenario, emi
    from vspd_tools.inputs import Inputs

    inp = Inputs.open(emi.download(DAY, cfg.data_dir), cfg.gams_dir)
    p = inp.node_parameters
    d = p[(p.n == "HOR0331") & (p.par == "demand")].merge(inp.cases_in("TP1", "RTD")[["ca", "dt"]])
    low = float(d.value.min())
    base = Scenario(DAY, PERIODS).run(cfg, "test_sc_hor_base")
    r = Scenario(DAY, PERIODS).add(DemandChange("HOR0331", -low, period="TP1")).run(cfg, "test_sc_hor_zero")
    n = r.compare(base).nodes()
    n = n[(n.Node == "HOR0331") & (n["mode"] == "RTD")]
    assert len(n) == 6 and n["Load (MW)"].min() <= TOL and (n["dLoad (MW)"] + low).abs().max() <= TOL
