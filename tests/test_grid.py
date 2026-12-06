from pathlib import Path

import pandas as pd
import pytest

from vspd_tools import analysis, grid


class FakeInputs:
    path = Path("Pricing_X.gdx")
    nodes = {"A", "B", "C"}
    branch_defn = pd.DataFrame([("c", "d", br, "1", "2") for br in ("ATI_T1.T1", "RDF_T4A.T4A", "ARI_HAM1.1", "BEN_HAY1.1")],
                               columns=["ca", "dt", "br", "b1", "b2"])
    branches = set(branch_defn.br)
    branch_parameters = pd.DataFrame(
        [("c", "d", "ATI_T1.T1", "forwardCap", 2000), ("c", "d", "ARI_HAM1.1", "forwardCap", 58.7),
         ("c2", "d", "ARI_HAM1.1", "forwardCap", 70.0), ("c", "d", "BEN_HAY1.1", "HVDCbranch", 1)],
        columns=["ca", "dt", "br", "par", "value"])
    branch_constraint_factors = pd.DataFrame([("c", "d", "K1", "ARI_HAM1.1", -1.0), ("c", "d", "K2", "ATI_T1.T1", 1.0)],
                                             columns=["ca", "dt", "c", "br", "value"])
    node_bus_factors = pd.DataFrame([("c", "d", "A", "1", 0.3), ("c", "d", "A", "5", 0.7), ("c", "d", "B", "2", 1.0),
                                     ("c", "d", "C", "5", 1.0)], columns=["ca", "dt", "n", "b", "value"])
    cases = pd.DataFrame({"ca": ["c"], "dt": ["d"], "tp": ["TP1"]})
    periods = ["TP1"]

    def records(self, symbol, names):
        return pd.DataFrame([("c", "d", "K1", "cnstrSense", -1.0), ("c", "d", "K1", "cnstrLimit", 900.0)], columns=names)


def test_branch_table_kinds_and_largest_capacity():
    t = grid.branches(FakeInputs()).set_index("branch")
    assert t.kind.to_dict() == {"ARI_HAM1.1": "line", "ATI_T1.T1": "transformer", "BEN_HAY1.1": "HVDC",
                                "RDF_T4A.T4A": "transformer"}
    assert t.loc["ARI_HAM1.1", "forwardCap"] == 70.0


def test_constraints_on_branch():
    c = grid.constraints_on(FakeInputs(), "ARI_HAM1.1")
    assert c.to_dict("records") == [{"constraint": "K1", "factor": -1.0, "sense": -1.0, "limit": 900.0}]
    w = grid.BranchUpgrade("ARI_HAM1.1").validate(FakeInputs())
    assert len(w) == 1 and "K1" in w[0]


def test_new_branch_uses_main_buses_and_rejects_same_bus():
    e = grid.NewBranch("N.1", "A", "B", 100, 0.01, 0.08)._ends(FakeInputs())
    assert e[["b1", "b2"]].values.tolist() == [["5", "2"]]  # A's main bus is 5 (0.7)
    with pytest.raises(ValueError, match="same bus"):
        grid.NewBranch("N.1", "A", "C", 100, 0.01, 0.08).validate(FakeInputs())
    with pytest.raises(ValueError, match="already exists"):
        grid.NewBranch("ATI_T1.T1", "A", "B", 100, 0.01, 0.08).validate(FakeInputs())


def test_tranches_cumulate_in_tranche_order():
    class Inp:
        energy_offers = pd.DataFrame(
            [("c", "d", "X", b, cmp, v) for b, mw, p in (("t10", 5, 90), ("t2", 20, 50), ("t1", 10, 0), ("t3", 0, 70))
             for cmp, v in (("limitMW", mw), ("price", p))], columns=["ca", "dt", "o", "blk", "cmp", "value"])

    t = analysis._tranches(Inp())
    assert t.blk.tolist() == ["t1", "t2", "t10"] and t.top.tolist() == [10, 30, 35] and t.bottom.tolist() == [0, 10, 30]
