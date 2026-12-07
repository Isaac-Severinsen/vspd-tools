"""vSPD solves over two consecutive days (TP4 of each): storage carried from day to day."""
import pytest

pytestmark = pytest.mark.solve

DAYS = ("2025-10-18", "2025-10-19")
GWH = 1e-6


@pytest.fixture(scope="module")
def onslow(cfg):
    from vspd_tools import PumpedHydro, run_days

    return run_days(cfg, *DAYS, [PumpedHydro("ROX2201")], "test_days_ph", ["TP4"])


@pytest.fixture(scope="module")
def wind(cfg):
    from vspd_tools import NewGenerator, run_days

    return run_days(cfg, *DAYS, [NewGenerator("LTN2201", [(200, 0)], name="LTN2201 WND0")], "test_days_gen", ["TP4"])


def test_onslow_starts_each_day_where_the_last_ended(onslow):
    d1, d2 = onslow
    end = d1.changes[0].storage(d1.result)["Storage (GWh)"].iloc[-1]
    assert d1.changes[0].storage(d1.result)["Pump (MW)"].sum() > 0  # it did something on day 1
    assert d2.changes[0].start_gwh == pytest.approx(end, abs=GWH)
    s = onslow.table(lambda d: d.changes[0].storage(d.result))
    assert list(s.Day.astype(str)) == list(DAYS)


def test_unchanged_changes_carry_over(wind):
    assert wind[0].changes == wind[1].changes


def test_storage_change_is_cumulative_across_days(wind):
    from vspd_tools import hydro

    t = wind.storage_change(by="scheme")
    per_day = [hydro.storage_change(d.compare(), "scheme").set_index("scheme")["dStorage (GWh)"] for d in wind]
    end = t[t.Day == t.Day.max()].set_index("scheme")["dStorage (GWh)"]
    total = per_day[0].add(per_day[1], fill_value=0)
    assert end.sort_index().to_numpy() == pytest.approx(total.reindex(end.index).sort_index().to_numpy(), abs=GWH)


def test_free_generation_keeps_water(wind):
    # a zero-price generator displaces dearer plant: no scheme draws its lakes down for it
    t = wind.storage_change(by="scheme")
    end = t[t.Day == t.Day.max()]["dStorage (GWh)"]
    assert (end >= -GWH).all() and end.sum() > 0
