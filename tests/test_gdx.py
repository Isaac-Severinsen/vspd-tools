import pandas as pd
import pytest

from vspd_tools.gdx import add_node_demand_records

REC = pd.DataFrame(
    [  # ca, dt, n, par, value
        ("c1", "t1", "A", "demand", 100.0), ("c1", "t1", "A", "referenceNode", 1.0),
        ("c1", "t1", "B", "referenceNode", 0.0),                      # B has zero demand
        ("c1", "t2", "A", "demand", 80.0), ("c2", "t2", "A", "demand", 81.0),  # two cases at t2
        ("c1", "t2", "B", "referenceNode", 0.0),
    ], columns=["ca", "dt", "n", "par", "value"])


def _d(out):
    d = out[out["par"] == "demand"]
    return {(r.ca, r.dt, r.n): r.value for r in d.itertuples()}


def test_increment_one_interval():
    out = add_node_demand_records(REC, pd.DataFrame({"dt": ["t2"], "n": ["A"], "addMW": [-30.0]}))
    assert _d(out) == {("c1", "t1", "A"): 100.0, ("c1", "t2", "A"): 50.0, ("c2", "t2", "A"): 51.0}
    assert len(out) == len(REC)  # non-demand records untouched
    assert out[out["par"] != "demand"].reset_index(drop=True).equals(REC[REC["par"] != "demand"].reset_index(drop=True))


def test_increment_all_intervals_and_zero_demand_node():
    out = add_node_demand_records(REC, pd.DataFrame({"dt": ["All"], "n": ["B"], "addMW": [5.0]}))
    d = _d(out)
    assert d[("c1", "t1", "B")] == 5.0 and d[("c1", "t2", "B")] == 5.0
    assert d[("c1", "t1", "A")] == 100.0


def test_node_without_parameter_records_is_valid_when_in_node_bus():
    # like HEP1101: a bus node with no i_dateTimeNodeParameter records at all
    ch = pd.DataFrame({"dt": ["All"], "n": ["C"], "addMW": [7.0]})
    with pytest.raises(KeyError):
        add_node_demand_records(REC, ch)
    nodes = pd.concat([REC[["ca", "dt", "n"]],
                       pd.DataFrame({"ca": ["c1", "c1", "c2"], "dt": ["t1", "t2", "t2"], "n": "C"})])
    d = _d(add_node_demand_records(REC, ch, nodes))
    assert d[("c1", "t1", "C")] == d[("c1", "t2", "C")] == d[("c2", "t2", "C")] == 7.0


def test_repeated_rows_are_summed():
    ch = pd.DataFrame({"dt": ["t1", "All"], "n": ["A", "A"], "addMW": [1.0, 2.0]})
    d = _d(add_node_demand_records(REC, ch))
    assert d[("c1", "t1", "A")] == 103.0 and d[("c2", "t2", "A")] == 83.0


def test_unknown_node_or_interval_raises():
    with pytest.raises(KeyError):
        add_node_demand_records(REC, pd.DataFrame({"dt": ["All"], "n": ["Z"], "addMW": [1.0]}))
    with pytest.raises(KeyError):
        add_node_demand_records(REC, pd.DataFrame({"dt": ["t9"], "n": ["A"], "addMW": [1.0]}))


def test_negative_result_is_kept_and_warned(caplog):
    out = add_node_demand_records(REC, pd.DataFrame({"dt": ["t1"], "n": ["A"], "addMW": [-150.0]}))
    assert _d(out)[("c1", "t1", "A")] == -50.0
    assert "negative" in caplog.text


def test_existing_negative_demand_elsewhere_is_not_warned(caplog):
    # embedded generation gives some nodes negative demand in the GDX itself
    rec = pd.concat([REC, pd.DataFrame([("c1", "t1", "N", "demand", -11.0)], columns=REC.columns)])
    add_node_demand_records(rec, pd.DataFrame({"dt": ["t1"], "n": ["A"], "addMW": [5.0]}))
    assert "negative" not in caplog.text
