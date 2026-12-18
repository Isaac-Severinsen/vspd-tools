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


def test_result_load_reads_manifests(tmp_path):
    import json
    from types import SimpleNamespace

    from vspd_tools import Result

    root = tmp_path / "r1"
    root.mkdir()
    (root / "run.json").write_text(json.dumps({"name": "r1", "root": "elsewhere", "inputs": ["x.gdx"],
                                               "override": None, "settings": {}, "returncode": 0, "seconds": 1.0}))
    (root / "scenario.json").write_text(json.dumps({"source_gdx": "Pricing_20251019.gdx", "warnings": ["w"]}))
    (root / "Input").mkdir()
    (root / "Input" / "Pricing_20251019.gdx").write_bytes(b"x")
    r = Result.load(SimpleNamespace(runs_dir=tmp_path, gdx_dir="g"), "r1")
    assert r.runs[0].root == root and r.runs[0].output_dir == root / "Output" / "r1"
    assert r.inputs.path.name == "Pricing_20251019.gdx" and r.warnings == ["w"]


def test_result_from_output_points_at_a_plain_vspd_run(tmp_path):
    from vspd_tools import Result

    out = tmp_path / "vSPD" / "Output" / "myRun"
    r = Result.from_output(out, tmp_path / "Pricing_20251019.gdx", "g")
    assert r.runs[0].name == "myRun" and r.runs[0].output_dir == out
    assert r.inputs.path.name == "Pricing_20251019.gdx"
