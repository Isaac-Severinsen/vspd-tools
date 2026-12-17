from pathlib import Path

import pandas as pd
import pytest

from vspd_tools import DemandChange, DispatchableDemand, Result, dr


class Fake(Result):
    """A Result from a per-TP node table (Period, Node, Load (MW), Price), no vSPD run."""

    def __init__(self, tp_nodes):
        super().__init__([], None)
        self._t = tp_nodes.assign(**{"Generation (MW)": 0.0})

    def tp_nodes(self):
        return self._t

    def prices(self):
        return self._t[["Period", "Node", "Price"]]

SITES = [dr.DRSite("Smelter", "A", mw=55, strike=160, curtail_mw=110),
         dr.DRSite("Boiler 1", "B", mw=20, strike=45), dr.DRSite("Boiler 2", "B", mw=10, strike=60)]


def test_read_sites_example_file():
    s = dr.read_sites(Path(__file__).parent / "data" / "dr_sites.csv")
    assert len(s) == 28 and s[0].site == "NZAS Tiwai Point" and (s[0].mw, s[0].curtail_mw) == (55, 110)


def test_pnode_names_are_unique_per_node():
    assert dr.pnode_names(SITES) == ["A DR1", "B DR1", "B DR2"]


def test_bidding_scenario_curtail_is_fixed_cut_plus_bid_for_the_full_range():
    ch = dr.bidding_scenario("2025-03-21", SITES).changes
    assert ch[0] == DemandChange("A", -110)
    assert ch[1] == DispatchableDemand("A", [(165, 160)], name="A DR1")   # net +55 below $160, -110 above
    assert ch[2:] == [DispatchableDemand("B", [(20, 45)], name="B DR1"),
                      DispatchableDemand("B", [(10, 60)], name="B DR2")]


def test_compare_prices_others_and_dr_savings():
    base = pd.DataFrame({"Period": ["TP1"] * 2, "Node": ["A", "B"], "Load (MW)": [500.0, 100.0],
                         "Price": [100.0, 50.0]})
    scen = base.assign(Price=[120.0, 40.0])
    disp = pd.DataFrame({"Period": "TP1", "site": ["Smelter", "Boiler 1", "Boiler 2"], "dr_mw": [55.0, 20.0, 10.0]})
    per_tp, tot = dr.compare(Fake(base), {"x": (Fake(scen), disp)}, SITES)
    assert tot.loc["base", "others_cost"] == pytest.approx((500 * 100 + 100 * 50) * 0.5)
    assert tot.loc["x", "others_cost_vs_base"] == pytest.approx((500 * 20 - 100 * 10) * 0.5)
    # smelter on at $120 < $160: +55*40*0.5; boilers at $40: 20*5*0.5 + 10*20*0.5
    assert tot.loc["x", "dr_saving"] == pytest.approx(55 * 40 * 0.5 + 20 * 5 * 0.5 + 10 * 20 * 0.5)
    assert tot.loc["x", "dr_mwh"] == pytest.approx(85 * 0.5)
    assert per_tp.query("scenario == 'x'").avg_price.item() == pytest.approx((500 * 120 + 100 * 40) / 600)


def test_react_to_last_price_switches_on_below_strike():
    from vspd_tools.rebid import State

    r = dr.ReactToLastPrice(SITES)
    ch = r.changes(State("TP3", pd.Series({"A": 200.0, "B": 50.0})))
    assert ch == [DemandChange("A", -110, "TP3"), DemandChange("B", 10, "TP3")]  # only boiler 2 ($60 > $50) on
    assert [d["dr_mw"] for d in r.decisions] == [-110, 0, 10]


def test_compare_penalises_wrong_way_switching():
    base = pd.DataFrame({"Period": ["TP1"], "Node": ["B"], "Load (MW)": [100.0], "Price": [80.0]})
    disp = pd.DataFrame({"Period": "TP1", "site": ["Boiler 1"], "dr_mw": [20.0]})  # on although $80 > $45
    _, tot = dr.compare(Fake(base), {"x": (Fake(base), disp)}, SITES)
    assert tot.loc["x", "dr_saving"] == pytest.approx(20 * (45 - 80) * 0.5)


def test_dr_comparison_plot(tmp_path):
    pytest.importorskip("matplotlib")
    import matplotlib

    matplotlib.use("Agg")
    from vspd_tools.plots import dr_comparison

    per_tp = pd.DataFrame({"Period": ["TP1", "TP2"] * 2, "scenario": ["base"] * 2 + ["bidding"] * 2,
                           "avg_price": [100, 200, 90, 150], "dr_mw": [0, 0, 10, -5]})
    dr_comparison(per_tp, tmp_path / "x.png", "t")
    assert (tmp_path / "x.png").stat().st_size > 1000
