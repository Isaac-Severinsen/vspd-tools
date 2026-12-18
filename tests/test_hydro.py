import pandas as pd
import pytest

from vspd_tools import hydro


class FakeComparison:
    def __init__(self, rows):
        self.t = pd.DataFrame(rows, columns=["Period", "Offer", "dGeneration (MW)"])

    def tp_offers(self):
        return self.t.copy()


def test_lake_of_offer_names():
    s = hydro.lake_of(pd.Series(["BEN2202 BEN0", "STK0661 COB0", "WKM2201 MOK0", "MAT1101 MAT0", "CYD0331"]))
    assert s.tolist()[:2] == ["Benmore", "Cobb"] and pd.isna(s[2]) and s[3] == "Matahina" and pd.isna(s[4])


def test_every_station_lake_has_a_scheme():
    assert set(hydro.STATIONS.values()) <= set(hydro.LAKES)


def test_storage_change_is_minus_generation_and_cumulative():
    cmp = FakeComparison([("TP1", "BEN2202 BEN0", -100.0), ("TP1", "AVI2201 AVI0", -60.0),
                          ("TP2", "BEN2202 BEN0", 40.0), ("TP10", "BEN2202 BEN0", 0.0),
                          ("TP1", "MAN2201 MAN0", 20.0), ("TP1", "HLY2201 HLY5", 300.0)])
    d = hydro.storage_change(cmp, by="scheme").set_index(["scheme", "Period"])
    assert d.loc[("Waitaki", "TP1"), "dGWh"] == pytest.approx(0.08)   # 160 MW deferred for 0.5 h
    assert d.loc[("Waitaki", "TP2"), "dStorage (GWh)"] == pytest.approx(0.06)
    assert d.loc[("Waitaki", "TP10"), "dStorage (GWh)"] == pytest.approx(0.06)  # TP10 after TP2
    assert d.loc[("Manapouri", "TP1"), "dGWh"] == pytest.approx(-0.01)
    assert "Huntly" not in d.index.get_level_values(0)
    lk = hydro.storage_change(cmp).set_index(["lake", "Period"])
    assert lk.loc[("Benmore", "TP2"), "dStorage (GWh)"] == pytest.approx(0.03)
    assert lk.loc[("Aviemore", "TP1"), "scheme"] == "Waitaki"


def test_by_scheme_sums_lakes():
    assert hydro.by_scheme({"Benmore": 1.0, "Pukaki": 2.0, "Cobb": 0.5}).to_dict() == {"Cobb": 0.5, "Waitaki": 3.0}


def test_read_storage_by_lake(tmp_path):
    cols = {"Tekapo Stored (GWh)": 1.0, "Pukaki Stored (GWh)": 2.0, "Hawea Stored (GWh)": 4.0, "Note": "x"}
    pd.DataFrame([{"Date": "21/03/2025", **cols}]).to_csv(tmp_path / "s.csv", index=False)
    s = hydro.read_storage(tmp_path / "s.csv")
    assert list(s.columns) == ["Tekapo", "Pukaki", "Hawea"] and s.loc["2025-03-21", "Pukaki"] == 2
    assert hydro.by_scheme(s.loc["2025-03-21"]).to_dict() == {"Clutha": 4.0, "Waitaki": 3.0}


def test_comparison_plot(tmp_path):
    pytest.importorskip("matplotlib")
    import matplotlib

    matplotlib.use("Agg")
    from vspd_tools.plots import comparison

    cmp = FakeComparison([("TP1", "BEN2202 BEN0", -10.0), ("TP2", "BEN2202 BEN0", 5.0)])
    cmp.load_cost = lambda: pd.DataFrame({"Period": ["TP1", "TP2"], "avg_price_base": [100.0, 300.0],
                                          "avg_price": [90.0, 250.0], "MWh": [1.0, 1.0], "cost_base": [100.0, 300.0],
                                          "cost": [90.0, 250.0], "dcost": [-10.0, -50.0]})
    comparison(cmp, tmp_path / "c.png", "t")
    assert (tmp_path / "c.png").stat().st_size > 1000
