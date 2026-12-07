"""vSPD 3.1.0 solves of a day before 1 Nov 2022 (6 Jan 2020, TP1-2) through the Scenario API.

Needs ``vspd3_dir`` in vspd.toml.  On 2 dp published final prices this base agrees to $0.005
(checked by hand on 7 Dec 2026, 490 node-periods).
"""
from dataclasses import dataclass
from datetime import date

import pytest

from vspd_tools import (
    BranchLimit,
    BranchOutage,
    Change,
    ConstraintLimit,
    DemandChange,
    DispatchableDemand,
    NewBranch,
    NewGenerator,
    OfferChange,
    Scenario,
    analysis,
    emi,
    pre_rtp,
)

pytestmark = pytest.mark.solve

DAY, PERIODS = date(2020, 1, 6), ["TP1", "TP2"]
TOL = 0.01


@pytest.fixture(scope="module")
def runs(cfg):
    if cfg.vspd3_dir is None:
        pytest.skip("no vspd3_dir (vSPD 3.1.0) in vspd.toml")
    return {"base": Scenario(DAY, PERIODS).run(cfg, "test_v3_base"),
            "same": Scenario(DAY, PERIODS).run(cfg, "test_v3_same"),
            "ota": Scenario(DAY, PERIODS).add(DemandChange("OTA2201", 50)).run(cfg, "test_v3_ota50"),
            "wkm": Scenario(DAY, PERIODS).add(OfferChange("WKM2201 WKM0", 1, price=0.0, mw=150)).run(cfg, "test_v3_wkm")}


def test_base_is_one_case_per_tp(runs):
    b = runs["base"]
    assert b.inputs.pre_rtp
    n = b.nodes()
    assert sorted(set(n.CaseID)) == PERIODS and set(n["mode"]) == {"FP"} and set(n.secs) == {1800.0}
    assert b.periods == PERIODS


def test_unchanged_scenario_reproduces_base(runs):
    assert runs["same"].compare(runs["base"]).prices().dPrice.abs().max() == 0


def test_demand_change_adds_load_at_node(runs):
    n = runs["ota"].compare(runs["base"]).nodes()
    n = n[n.Node == "OTA2201"]
    assert len(n) == 2 and (n["dLoad (MW)"] - 50).abs().max() <= TOL
    assert (n["dPrice ($/MWh)"] > 0).all()


def test_zero_price_tranche_raises_generation(runs):
    t = runs["wkm"].compare(runs["base"]).tp_offers()
    assert (t[t.Offer == "WKM2201 WKM0"]["dGeneration (MW)"] > 50).all()


def test_marginal_finds_a_price_setter_each_tp(runs):
    m = analysis.marginal(runs["base"])
    assert set(m[m.sets_price == "offer"].Period) == set(PERIODS)
    assert m.Trader.notna().all()


@dataclass
class _RoundTrip(Change):
    """Reads every translated symbol of the GDX copy and writes it back unchanged."""

    def needs_gdx(self, inp):
        return True

    def edit_gdx(self, c, inp):
        for s in [*pre_rtp.SYMBOLS, "i_dateTimeNodeParameter", "i_dateTimeBranchParameter"]:
            c[s].setRecords(c[s].records)
        return []


@pytest.fixture(scope="module")
def gdx_runs(cfg, runs):
    def run(tag, *ch):
        return Scenario(DAY, PERIODS).add(*ch).run(cfg, f"test_v3_{tag}")
    return {"roundtrip": run("rt", _RoundTrip()),
            "dr": run("dr", DispatchableDemand("OTA2201", [(30, 500)])),
            "gen": run("gen", NewGenerator("BEN2201", [(200, 0)])),
            "out": run("out", BranchOutage("ARI_HAM1.1")),
            "lim": run("lim", BranchLimit("ARI_HAM1.1", 10)),
            "new": run("new", NewBranch("OTA_HLY.NEW", "OTA2201", "HLY2201", 700, 0.01, 0.08)),
            "con": run("con", ConstraintLimit("BEN_HAYP2max", 1.0))}


def test_gdx_round_trip_reproduces_base(runs, gdx_runs):
    c = gdx_runs["roundtrip"].compare(runs["base"])
    assert c.prices().dPrice.abs().max() == 0 and c.tp_offers()["dGeneration (MW)"].abs().max() == 0


def test_dr_plant_clears_below_its_price(gdx_runs):
    n = gdx_runs["dr"].tp_nodes()
    assert (n[n.Node == "OTA2201 DR"]["Load (MW)"] - 30).abs().max() <= TOL


def test_zero_price_generator_runs_and_never_raises_price(runs, gdx_runs):
    o = gdx_runs["gen"].tp_offers()
    assert (o[o.Offer == "BEN2201 NEW"]["Generation (MW)"] > 0).all()
    assert gdx_runs["gen"].compare(runs["base"]).prices().dPrice.max() <= TOL


def test_branch_changes_reach_vspd(gdx_runs):
    def br(k, name="ARI_HAM1.1"):
        b = gdx_runs[k].report("BranchResults_TP")
        return b[b.Branch == name]
    assert not len(br("out"))
    assert (br("lim")["Capacity (MW)"] == 10).all() and (br("lim")["Flow (MW) (From->To)"].abs() <= 10 + TOL).all()
    new = br("new", "OTA_HLY.NEW")
    assert len(new) == 2 and (new["Flow (MW) (From->To)"].abs() > 1).all()
    k = gdx_runs["con"].report("BrConstraintResults_TP")
    assert (k[k.BranchConstraint == "BEN_HAYP2max"]["RHS (MW)"] == 1).all()


def test_one_capacity_per_branch_before_dec_2020(cfg, runs):
    with pytest.raises(ValueError, match="one capacity per branch"):
        Scenario(DAY, PERIODS).add(BranchLimit("ARI_HAM1.1", forward=10, backward=20)).run(cfg, "test_v3_no")


def test_block_dispatch_by_trading_period(cfg, runs):
    spd = emi.cleared_offers(DAY, cfg.data_dir)
    vspd = analysis.dispatch(runs["base"]).merge(spd, on=["CaseID", "Offer"], suffixes=("", "_spd"))
    assert len(vspd) > 50 and (vspd["Generation (MW)"] - vspd["Generation (MW)_spd"]).abs().max() <= TOL
    b = analysis.block_dispatch(runs["base"].inputs, spd)
    w = b[(b.scheme == "Waikato") & (b.Trader == "MRPL")]
    assert len(w) == 47  # SPD's dispatch covers the day; TP48 has no next initialMW
    assert (w.stations == 9).all() and w.reallocated.mean() > 10 and w.net.abs().mean() < w.reallocated.mean()
