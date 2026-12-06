"""vSPD solves with Onslow-like pumped hydro at ROX2201: pumps on a wet day, generates on a dry one."""
import pytest

pytestmark = pytest.mark.solve

TOL = 0.01


@pytest.fixture(scope="module")
def onslow_runs(cfg):
    from vspd_tools import PumpedHydro, Scenario

    ph = PumpedHydro("ROX2201")
    return {day: (ph, Scenario(day, [tp]).run(cfg, f"test_ph_base_{tp}"), Scenario(day, [tp]).add(ph).run(cfg, f"test_ph_{tp}"))
            for day, tp in (("2025-10-19", "TP4"), ("2025-08-22", "TP36"))}


def test_pumps_when_price_is_low(onslow_runs):
    ph, base, res = onslow_runs["2025-10-19"]
    s = ph.storage(res)
    assert s["Pump (MW)"].item() > 0 and s["Generation (MW)"].item() == 0
    p = res.prices()
    assert p.loc[p.Node == "ROX2201", "Price"].item() <= ph.pump_below + TOL
    assert s["Storage (GWh)"].item() > ph.start_gwh
    from vspd_tools import analysis

    m = analysis.marginal(res)  # the pump's bid sets the price (read from the edited GDX)
    assert set(m[m.Name == ph.bid].sets_price) == {"bid"}


def test_generates_when_price_is_high_and_lowers_it(onslow_runs):
    ph, base, res = onslow_runs["2025-08-22"]
    s = ph.storage(res)
    assert s["Generation (MW)"].item() > 0 and s["Pump (MW)"].item() == 0
    c = res.compare(base).prices()
    assert c.loc[c.Node == "ROX2201", "dPrice"].item() < 0
