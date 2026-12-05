import pandas as pd
import pytest

from vspd_tools.scenario import diff, tp_average


def test_tp_average_weights_cases_by_published_seconds():
    df = pd.DataFrame({"Period": ["TP1", "TP1", "TP2"], "Node": "A", "secs": [1500, 300, 1800],
                       "Load (MW)": [10.0, 40.0, 7.0]})
    out = tp_average(df, ["Node"], ["Load (MW)"]).set_index("Period")["Load (MW)"]
    assert out["TP1"] == pytest.approx((10 * 1500 + 40 * 300) / 1800) and out["TP2"] == 7.0


def test_diff_matches_rows_and_treats_new_rows_as_zero_mw():
    base = pd.DataFrame({"Node": ["A", "B"], "Load (MW)": [10.0, 5.0], "Price": [100.0, 90.0]})
    other = pd.DataFrame({"Node": ["A", "B", "B DR"], "Load (MW)": [12.0, 5.0, 20.0], "Price": [110.0, 90.0, 90.0]})
    d = diff(base, other, ["Node"], ["Load (MW)", "Price"]).set_index("Node")
    assert d.loc["A", "dLoad (MW)"] == 2 and d.loc["A", "dPrice"] == 10
    assert d.loc["B DR", "dLoad (MW)"] == 20 and pd.isna(d.loc["B DR", "dPrice"])  # no base price
    with pytest.raises(pd.errors.MergeError):
        diff(base, pd.concat([other, other]), ["Node"], ["Price"])
