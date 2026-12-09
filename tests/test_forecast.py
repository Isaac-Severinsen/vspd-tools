import numpy as np
import pandas as pd
import pytest

from vspd_tools import DemandChange, dr, forecast

D0, D1 = pd.Timestamp("2025-09-02"), pd.Timestamp("2025-09-03")
NTP = 48


def _runs(issued, node="A", horizon=8, price=lambda d, tp, k: 100.0 + k):
    """PRSS rows: one run per issue TP (date, tp), covering it and the next horizon-1 TPs.
    The price is 100 + k, k = TPs ahead the run was made, so the chosen lead is visible."""
    rows = []
    for d, tp in issued:
        rt = d + pd.Timedelta(minutes=30 * (tp - 1) + 3)
        for k in range(horizon):
            dd, t = (d, tp + k) if tp + k <= NTP else (d + pd.Timedelta(days=1), tp + k - NTP)
            rows.append({"Node": node, "Date": dd, "Period": f"TP{t}", "Price": price(dd, t, k), "RunTime": rt})
    return pd.DataFrame(rows)


ALL = [(D0, tp) for tp in range(41, NTP + 1)] + [(D1, tp) for tp in range(1, NTP + 1)]


def test_lead_one_is_the_run_made_during_the_previous_tp():
    f = forecast.prss_at_lead(_runs(ALL), lead=1)
    day = f[f.Date == D1]
    assert len(day) == NTP and (day.Lead == 1).all() and (day.Price == 101).all()


def test_early_tps_use_the_previous_evenings_runs():
    f = forecast.prss_at_lead(_runs(ALL), lead=1).set_index(["Date", "Period"])
    assert f.loc[(D1, "TP1"), "Lead"] == 1  # issued during TP48 of the day before


@pytest.mark.parametrize("lead", [1, 3, 7])
def test_longer_lead_uses_older_runs(lead):
    f = forecast.prss_at_lead(_runs(ALL), lead=lead)
    day = f[f.Date == D1]
    assert len(day) == NTP and (day.Lead == lead).all() and (day.Price == 100 + lead).all()


def test_missing_runs_fall_back_to_older_ones():
    gap = [x for x in ALL if not (x[0] == D1 and 10 <= x[1] <= 12)]   # runs of TP10-12 missing
    f = forecast.prss_at_lead(_runs(gap), lead=1).set_index(["Date", "Period"])
    assert f.loc[(D1, "TP13"), "Lead"] == 4 and f.loc[(D1, "TP14"), "Lead"] == 1


def test_tps_beyond_the_horizon_are_absent():
    gap = [x for x in ALL if not (x[0] == D1 and x[1] <= 20)]   # a missing morning
    f = forecast.prss_at_lead(_runs(gap), lead=1)
    tps = set(f[f.Date == D1].Period)
    assert "TP7" in tps and "TP8" not in tps and "TP21" not in tps and "TP22" in tps


def test_short_daylight_saving_day_counts_tp_positions():
    # a 46-TP day: TP46 is followed by the next day's TP1
    issued = [(D0, tp) for tp in range(40, 47)] + [(D1, tp) for tp in range(1, 10)]
    rows = _runs(issued)
    rows = rows[~((rows.Date == D0) & (rows.Period.str[2:].astype(int) > 46))]
    f = forecast.prss_at_lead(rows, lead=2).set_index(["Date", "Period"])
    assert f.loc[(D1, "TP1"), "Lead"] == 2  # issued during TP45, two positions ahead


def test_blend_between_actual_and_prss():
    actual = pd.DataFrame({"Period": ["TP1", "TP2"], "Node": "A", "Price": [100.0, 50.0]})
    prss = pd.DataFrame({"Period": ["TP1"], "Node": "A", "Price": [200.0]})
    b = forecast.blend(actual, prss, 0.25).set_index("Period")
    assert b.loc["TP1", "Forecast"] == 125 and np.isnan(b.loc["TP2", "Forecast"])
    assert (forecast.blend(actual, prss, 0).Forecast.iloc[0], forecast.blend(actual, prss, 1).Forecast.iloc[0]) == (100, 200)


SITES = [dr.DRSite("B1", "A", mw=20, strike=45), dr.DRSite("B2", "A", mw=10, strike=60),
         dr.DRSite("B3", "C", mw=8, strike=90)]
FC = pd.DataFrame({"Period": ["TP1", "TP2"] * 2, "Node": ["A", "A", "C", "C"], "Forecast": [40.0, 50.0, 100.0, 80.0]})


def test_forecast_schedule_on_below_strike():
    s = dr.forecast_schedule(SITES, FC).set_index(["Period", "site"]).mw
    assert s.to_dict() == {("TP1", "B1"): 20, ("TP2", "B1"): 0, ("TP1", "B2"): 10, ("TP2", "B2"): 10,
                           ("TP1", "B3"): 0, ("TP2", "B3"): 8}


def test_forecast_schedule_refuses_missing_forecasts():
    with pytest.raises(ValueError, match="no forecast"):
        dr.forecast_schedule(SITES, FC[FC.Node == "A"])


def test_cap_to_load_scales_a_nodes_sites_together():
    s = dr.forecast_schedule(SITES, FC)
    load = pd.DataFrame({"Period": ["TP1", "TP2", "TP1", "TP2"], "Node": ["A", "A", "C", "C"],
                         "min_mw": [15.0, 50.0, 0.0, 5.0]})
    c = dr.cap_to_load(s, load).set_index(["Period", "site"])
    assert c.loc[("TP1", "B1"), "mw"] == pytest.approx(10) and c.loc[("TP1", "B2"), "mw"] == pytest.approx(5)
    assert c.loc[("TP2", "B2"), "mw"] == 10 and c.loc[("TP2", "B2"), "capped"] == 0
    assert c.loc[("TP2", "B3"), "mw"] == 5 and c.loc[("TP2", "B3"), "capped"] == 3


def test_cap_to_load_removes_nothing_at_a_node_without_load():
    s = dr.forecast_schedule(SITES, FC)
    c = dr.cap_to_load(s, pd.DataFrame(columns=["Period", "Node", "min_mw"]))
    assert (c.mw == 0).all() and c.capped.sum() == s.mw.sum()


def test_removal_changes_sum_sites_per_node_and_tp():
    s = dr.forecast_schedule(SITES, FC)
    assert dr.removal_changes(s) == [DemandChange("A", -30, period="TP1"), DemandChange("A", -10, period="TP2"),
                                     DemandChange("C", -8, period="TP2")]
