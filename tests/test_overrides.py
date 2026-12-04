import pandas as pd
import pytest

from vspd_tools import overrides


def test_demand_increment_reproduces_legacy_create_override():
    df = pd.DataFrame({"dt": ["All", "All", "2025-03-21 00:30"], "n": ["OTA2201", "HAY2201", "BEN2201"],
                       "addMW": [10.0, 0.0, -5.0]})
    rec = overrides.demand_increment(df)
    # legacy: drop zero rows; (dt, n, 'All', 'increment', value)
    assert rec.values.tolist() == [["All", "OTA2201", "All", "increment", 10.0],
                                   ["2025-03-21 00:30", "BEN2201", "All", "increment", -5.0]]


def test_energy_bid_reproduces_legacy_create_bid_override():
    df = pd.DataFrame({"dt": ["All"], "n": ["STK0331 SZR0"], "tranche": ["t1"], "limitMW": [10], "price": [50]})
    assert overrides.energy_bid(df).values.tolist() == [["All", "STK0331 SZR0", "limitMW", "t1", 10.0],
                                                       ["All", "STK0331 SZR0", "price", "t1", 50.0]]


def test_symbol_table_matches_howtoread():
    assert overrides.OVERRIDE_SYMBOLS["demand_overrides"] == 4
    assert overrides.OVERRIDE_SYMBOLS["reserve_offer_overrides"] == 6
    assert len(overrides.OVERRIDE_SYMBOLS) == 11


@pytest.mark.gams
def test_write_override_round_trip(cfg, tmp_path):
    import gams.transfer as gt

    rec = overrides.demand_increment(pd.DataFrame({"dt": ["All"], "n": ["OTA2201"], "addMW": [5.0]}))
    p = overrides.write_override(tmp_path / "o.gdx", cfg.gams_dir, demand_overrides=rec)
    c = gt.Container(str(p), system_directory=str(cfg.gams_dir))
    assert set(c.data) == set(overrides.OVERRIDE_SYMBOLS)
    assert c["demand_overrides"].records.iloc[0].tolist() == ["All", "OTA2201", "All", "increment", 5.0]


def test_write_override_zero_becomes_eps(cfg, tmp_path):
    """vSPD skips zero overrides; an intended 0 (e.g. a $0 tranche) must reach it as EPS."""
    import gams.transfer as gt

    rec = pd.DataFrame([("All", "O1", "price", "t1", 0.0), ("All", "O1", "limitMW", "t1", 30.0)])
    p = overrides.write_override(tmp_path / "o.gdx", cfg.gams_dir, energy_offer_overrides=rec)
    v = gt.Container(str(p), system_directory=str(cfg.gams_dir))["energy_offer_overrides"].records.iloc[:, -1]
    assert gt.SpecialValues.isEps(v.values).tolist() == [True, False] and v.iloc[1] == 30.0
