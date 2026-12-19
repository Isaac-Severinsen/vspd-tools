"""Validation and override records of the override-only changes (no GAMS: a stub Inputs)."""
from pathlib import Path

import pandas as pd
import pytest

from vspd_tools import (
    BidChange,
    BranchLimit,
    BranchOutage,
    ConstraintLimit,
    DemandChange,
    OfferChange,
    OfferParameterChange,
)


class StubInputs:
    path = Path("Pricing_test.gdx")
    periods = ["TP1", "TP2"]
    offers = {"HLY2201 HLY2"}
    bids = {"HLY0331 RHO99"}
    offer_parameter_names = {"potentialMW", "rampUpRate"}
    branches = {"BEN_HAY1.1"}
    branch_constraints = {"GZ14_IMPORT_STABILITY_P_1A"}
    _cases = pd.DataFrame({"ca": ["c1", "c2"], "dt": ["d1", "d2"], "tp": ["TP1", "TP2"]})
    energy_offers = pd.DataFrame([("c1", "d1", "HLY2201 HLY2", "t1", "limitMW", 100.0),
                                  ("c2", "d2", "HLY2201 HLY2", "t2", "limitMW", 50.0)],
                                 columns=["ca", "dt", "o", "blk", "cmp", "value"])
    energy_bids = pd.DataFrame([("c1", "d1", "HLY0331 RHO99", "t1", "limitMW", 1.0)],
                               columns=["ca", "dt", "bd", "blk", "cmp", "value"])
    node_parameters = pd.DataFrame([("c1", "d1", "N1", "demand", 20.0), ("c2", "d2", "N1", "demand", 25.0)],
                                   columns=["ca", "dt", "n", "par", "value"])

    def cases_in(self, period="All", mode=None):
        return self._cases if period == "All" else self._cases[self._cases.tp == period]


INP = StubInputs()


def _rec(ch):
    (sym, df), = ch.override_records(INP).items()
    return sym, df.values.tolist()


def test_offer_change_records_component_before_block():
    ch = OfferChange("HLY2201 HLY2", 1, price=0, mw=80)
    assert ch.validate(INP) == []
    assert _rec(ch) == ("energy_offer_overrides", [["All", "HLY2201 HLY2", "limitMW", "t1", 80.0],
                                                   ["All", "HLY2201 HLY2", "price", "t1", 0.0]])


@pytest.mark.parametrize("mw, period, expect", [
    (-10.0, "All", -10.0),
    (-20.0, "TP2", -20.0),          # TP2's demand is 25 MW: not removed completely
    (-20.0, "All", -20.000001),     # c1 would be left at exactly 0, which vSPD ignores
    (-25.0, "TP2", -25.000001),
    (5.0, "All", 5.0),
])
def test_demand_change_never_leaves_exactly_zero(mw, period, expect):
    (sym, df), = DemandChange("N1", mw, period=period).override_records(INP).items()
    assert sym == "demand_overrides" and df.values.tolist() == [[period, "N1", "All", "increment", pytest.approx(expect, abs=1e-12)]]


def test_tranche_missing_in_period():
    with pytest.raises(ValueError, match="give both"):  # t2 exists only in TP2
        OfferChange("HLY2201 HLY2", 2, price=10, period="TP1").validate(INP)
    w = OfferChange("HLY2201 HLY2", "t2", price=10, mw=5, period="TP1").validate(INP)
    assert "added" in w[0]
    assert OfferChange("HLY2201 HLY2", 2, price=10, period="TP2").validate(INP) == []


@pytest.mark.parametrize("ch, match", [
    (OfferChange("HLY2201 HLY9", 1, price=1), "offer"),
    (OfferChange("HLY2201 HLY2", 21, price=1), "tranche"),
    (OfferChange("HLY2201 HLY2", 1), "price and/or mw"),
    (OfferChange("HLY2201 HLY2", 1, mw=-1), "mw"),
    (OfferChange("HLY2201 HLY2", 1, price=1, period="TP3"), "period"),
    (BidChange("HLY0331 RHO98", 1, price=1), "bid"),
    (OfferParameterChange("HLY2201 HLY2", "potentialMw", 5), "parameter"),
    (BranchLimit("BEN_HAY1.2", 300), "branch"),
    (BranchLimit("BEN_HAY1.1"), "give mw"),
    (BranchOutage("XXX"), "branch"),
    (ConstraintLimit("GZ14", 100), "constraint"),
])
def test_validation_errors(ch, match):
    with pytest.raises(ValueError, match=match):
        ch.validate(INP)


def test_bid_change_records():
    ch = BidChange("HLY0331 RHO99", 1, price=0.0, period="TP1")
    assert ch.validate(INP) == []
    assert _rec(ch) == ("energy_bid_overrides", [["TP1", "HLY0331 RHO99", "price", "t1", 0.0]])


def test_offer_parameter_change_records():
    assert _rec(OfferParameterChange("HLY2201 HLY2", "potentialMW", 12, "TP2")) == (
        "offer_parameter_overrides", [["TP2", "HLY2201 HLY2", "potentialMW", 12.0]])


def test_branch_limit_both_or_one_direction():
    assert _rec(BranchLimit("BEN_HAY1.1", 300))[1] == [["All", "BEN_HAY1.1", "forwardCap", 300.0],
                                                       ["All", "BEN_HAY1.1", "backwardCap", 300.0]]
    assert _rec(BranchLimit("BEN_HAY1.1", 300, backward=0))[1][1] == ["All", "BEN_HAY1.1", "backwardCap", 0.0]
    assert _rec(BranchLimit("BEN_HAY1.1", forward=250))[1] == [["All", "BEN_HAY1.1", "forwardCap", 250.0]]


def test_branch_outage_and_constraint_records():
    assert _rec(BranchOutage("BEN_HAY1.1")) == ("branch_parameter_overrides",
                                                 [["All", "BEN_HAY1.1", "isOpen", 1.0]])
    assert _rec(ConstraintLimit("GZ14_IMPORT_STABILITY_P_1A", 150, "TP1")) == (
        "branch_constraint_overrides", [["TP1", "GZ14_IMPORT_STABILITY_P_1A", "cnstrLimit", 150.0]])


def test_dispatchable_demand_validation():
    from vspd_tools import DispatchableDemand

    INP.nodes, INP.bids = {"EDN0331", "STK0331", "STK0331 SZR0"}, {"STK0331 SZR0"}
    assert DispatchableDemand("EDN0331", [(20, 45)]).pnode == "EDN0331 DR"
    assert DispatchableDemand("EDN0331", [(20, 45)]).validate(INP) == []
    for dd, match in [(DispatchableDemand("EDN0332", [(20, 45)]), "node"),
                      (DispatchableDemand("STK0331", [(1, 1)], name="STK0331 SZR0"), "exists"),
                      (DispatchableDemand("EDN0331", []), "tranches"),
                      (DispatchableDemand("EDN0331", [(0, 45)]), "MW"),
                      (DispatchableDemand("EDN0331", [(20, 45)], periods=["TP99"]), "period")]:
        with pytest.raises(ValueError, match=match):
            dd.validate(INP)


def test_merge_override_records_sums_increments_and_rejects_conflicts():
    from vspd_tools.scenario import merge_override_records

    d = [pd.DataFrame([("TP1", "EDG0331", "All", "increment", 30.0)]),
         pd.DataFrame([("TP1", "EDG0331", "All", "increment", 35.0), ("TP1", "X", "All", "increment", 1.0)])]
    assert merge_override_records("demand_overrides", d).values.tolist() == [
        ["TP1", "EDG0331", "All", "increment", 65.0], ["TP1", "X", "All", "increment", 1.0]]
    same = [pd.DataFrame([("All", "B1", "isOpen", 1.0)])] * 2
    assert len(merge_override_records("branch_parameter_overrides", same)) == 1
    clash = [pd.DataFrame([("All", "B1", "forwardCap", 100.0)]), pd.DataFrame([("All", "B1", "forwardCap", 90.0)])]
    with pytest.raises(ValueError, match="conflicting"):
        merge_override_records("branch_parameter_overrides", clash)


def test_new_generator_validation():
    from vspd_tools import NewGenerator

    INP.nodes = {"EDN0331", "STK0331", "TAB2201 TAB0"}
    assert NewGenerator("EDN0331", [(20, 0)]).offer == "EDN0331 NEW"
    assert NewGenerator("EDN0331", [(20, 0), (10, 5)]).capacity == 30
    assert NewGenerator("EDN0331", [(20, 0)], intermittent=True, profile={"TP1": 5}).validate(INP) == []
    assert "attached" in NewGenerator("EDN0331", [(170, 0)], name="TAB2201 TAB0").validate(INP)[0]
    for g, match in [(NewGenerator("XXX", [(1, 0)]), "node"),
                     (NewGenerator("EDN0331", [(1, 0)], name="HLY2201 HLY2"), "already exists"),
                     (NewGenerator("EDN0331", [(0, 0)]), "tranches"),
                     (NewGenerator("EDN0331", [(20, 0)], profile={"TP1": 5}), "intermittent"),
                     (NewGenerator("EDN0331", [(20, 0)], intermittent=True, profile={"TP9": 5}), "periods"),
                     (NewGenerator("EDN0331", [(20, 0)], intermittent=True, profile={"TP1": 25}), "within")]:
        with pytest.raises(ValueError, match=match):
            g.validate(INP)
