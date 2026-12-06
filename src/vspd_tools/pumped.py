"""Pumped hydro storage, e.g. Onslow: a pump that bids and a generator that offers at one node,
with the reservoir followed through the results.

vSPD decides pumping and generating in each interval from the price at the node: the pump's bid
clears below ``pump_below`` and the generator's offer above ``generate_above``.  The reservoir is
accounting (GWh of electricity it can generate): + pumped MWh x pump efficiency, - generated MWh /
generation efficiency.  vSPD does not see it, so the MW are capped for the run where a whole day
at full pumping or generating would overfill or empty it.  Chain days by starting the next day at
the last day's storage.  Water released into the river below (e.g. Lake Roxburgh) is not added
to the stations downstream.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .changes import Change, DispatchableDemand, NewGenerator
from .inputs import Inputs
from .scenario import HOURS_PER_TP, Result

DAY_HOURS = 24.0


@dataclass
class PumpedHydro(Change):
    """A pumped storage scheme at ``node``.  Defaults: Onslow-sized, 1,000 MW both ways, 12 TWh,
    75% full, pumping below $15/MWh at 85% efficiency, generating above $200/MWh.

    Pnodes: offer '<node> <name>0' and pump bid '<node> <name>P' (e.g. 'ROX2201 ONS0').
    """

    node: str
    pump_mw: float = 1000.0
    gen_mw: float = 1000.0
    pump_below: float = 15.0
    generate_above: float = 200.0
    capacity_gwh: float = 12000.0
    start_full: float = 0.75
    pump_efficiency: float = 0.85
    gen_efficiency: float = 1.0
    name: str = "ONS"

    @property
    def offer(self) -> str:
        return f"{self.node} {self.name}0"

    @property
    def bid(self) -> str:
        return f"{self.node} {self.name}P"

    @property
    def start_gwh(self) -> float:
        return self.start_full * self.capacity_gwh

    def _mw(self) -> tuple[float, float]:
        """Pump and generation MW, capped so that a whole day cannot overfill or empty the reservoir."""
        room, left = self.capacity_gwh - self.start_gwh, self.start_gwh
        pump = min(self.pump_mw, room * 1000 / (DAY_HOURS * self.pump_efficiency))
        gen = min(self.gen_mw, left * 1000 * self.gen_efficiency / DAY_HOURS)
        return pump, gen

    def _parts(self) -> list[Change]:
        pump, gen = self._mw()
        # Start each interval at 0 MW with an effectively free ramp: from 1,000 MW at 9,999 MW/h a
        # 5-minute interval could only fall to 167 MW, so it would generate at any price.
        g = NewGenerator(self.node, [(gen, self.generate_above)], name=self.offer, initial_mw=0.0, ramp_rate=1e5)
        return [p for p, mw in ((g, gen),
                                (DispatchableDemand(self.node, [(pump, self.pump_below)], name=self.bid), pump))
                if mw > 0]

    def validate(self, inp: Inputs) -> list[str]:
        if not (0 < self.pump_efficiency <= 1 and 0 < self.gen_efficiency <= 1 and 0 <= self.start_full <= 1):
            raise ValueError(f"{self.name}: efficiencies must be in (0, 1] and start_full in [0, 1]")
        if self.pump_below >= self.generate_above:
            raise ValueError(f"{self.name}: pump_below must be below generate_above")
        pump, gen = self._mw()
        w = [f"{self.name}: {k} capped at {mw:.0f} MW so the reservoir cannot {why} in a day"
             for k, mw, full, why in (("pumping", pump, self.pump_mw, "overfill"), ("generation", gen, self.gen_mw, "empty"))
             if mw < full]
        return w + [x for p in self._parts() for x in p.validate(inp)]

    def needs_gdx(self, inp: Inputs) -> bool:
        return True

    def edit_gdx(self, c, inp: Inputs) -> list[str]:
        return [x for p in self._parts() for x in p.edit_gdx(c, inp)]

    def storage(self, res: Result) -> pd.DataFrame:
        """Per TP: Pump (MW), Generation (MW), dGWh (+ = stored) and Storage (GWh) at its end."""
        o, b = res.tp_offers(), res.tp_bids()
        t = pd.DataFrame({"Pump (MW)": b[b.Bid == self.bid].set_index("Period")["Cleared Bid (MW)"],
                          "Generation (MW)": o[o.Offer == self.offer].set_index("Period")["Generation (MW)"]})
        t = t.reindex(res.periods).fillna(0.0)
        t["dGWh"] = (t["Pump (MW)"] * self.pump_efficiency - t["Generation (MW)"] / self.gen_efficiency) * HOURS_PER_TP / 1000
        t["Storage (GWh)"] = self.start_gwh + t.dGWh.cumsum()
        return t.rename_axis("Period").reset_index()
