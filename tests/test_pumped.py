import pandas as pd
import pytest

from vspd_tools import PumpedHydro


class FakeResult:
    def __init__(self, pump, gen):
        self.periods = [f"TP{i + 1}" for i in range(len(pump))]
        self._b = pd.DataFrame({"Period": self.periods, "Bid": "ROX2201 ONSP", "Cleared Bid (MW)": pump})
        self._o = pd.DataFrame({"Period": self.periods, "Offer": "ROX2201 ONS0", "Generation (MW)": gen})

    def tp_bids(self):
        return self._b

    def tp_offers(self):
        return self._o


def test_storage_counts_pump_efficiency_and_follows_the_day():
    ph = PumpedHydro("ROX2201", capacity_gwh=100, start_full=0.5)
    s = ph.storage(FakeResult([1000.0, 0.0, 0.0], [0.0, 0.0, 400.0])).set_index("Period")
    assert s.loc["TP1", "dGWh"] == pytest.approx(0.425)  # 1000 MW x 0.5 h x 0.85
    assert s.loc["TP3", "Storage (GWh)"] == pytest.approx(50 + 0.425 - 0.2)


def test_mw_capped_so_a_day_cannot_overfill_or_empty():
    full = PumpedHydro("ROX2201", capacity_gwh=10, start_full=0.9)  # 1 GWh room, 9 GWh left
    pump, gen = full._mw()
    assert pump == pytest.approx(1000 / (24 * 0.85)) and gen == pytest.approx(9000 / 24)
    assert PumpedHydro("ROX2201", start_full=0.0)._mw()[1] == 0
    assert [type(p).__name__ for p in PumpedHydro("ROX2201", start_full=1.0)._parts()] == ["NewGenerator"]


def test_names_and_threshold_check():
    ph = PumpedHydro("ROX2201")
    assert (ph.offer, ph.bid, ph.start_gwh) == ("ROX2201 ONS0", "ROX2201 ONSP", 9000)
    with pytest.raises(ValueError, match="below"):
        PumpedHydro("ROX2201", pump_below=300).validate(None)


def test_downstream_station_adds_to_offer_and_bid_but_not_to_storage():
    ph = PumpedHydro("ROX2201", downstream=0.1)
    gen, dr = ph._parts()
    assert gen.tranches == [(1100.0, 200.0)] and dr.tranches == [(1000 * (1 + 0.1 * 0.85), 15.0)]
    s = ph.storage(FakeResult([1085.0, 0.0], [0.0, 1100.0])).set_index("Period")
    assert s["Pump (MW)"].tolist() == pytest.approx([1000, 0]) and s["Generation (MW)"].tolist() == pytest.approx([0, 1000])
    assert s["Downstream (MW)"].tolist() == pytest.approx([-85, 100])
    assert s.loc["TP2", "Storage (GWh)"] == pytest.approx(9000 + 0.425 - 0.5)
