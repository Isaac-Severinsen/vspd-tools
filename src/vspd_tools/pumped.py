"""Pumped hydro storage, e.g. Onslow: a pump that bids and a generator that offers at one node,
with the reservoir followed through the results.

vSPD decides pumping and generating in each interval from the price at the node: the pump's bid
clears below ``pump_below`` and the generator's offer above ``generate_above``.  The reservoir is
accounting (GWh of electricity it can generate): + pumped MWh x pump efficiency, - generated MWh /
generation efficiency.  vSPD does not see it, so the MW are capped for the run where a whole day
at full pumping or generating would overfill or empty it.  ``run_days`` chains days, starting
each at the storage the last one ended with (:meth:`PumpedHydro.next_day`).

``downstream``: the scheme pumps from and releases into the river at a station's headpond (Onslow:
Lake Roxburgh), so water released also passes that station, and water pumped is lost to it.  It is
the MWh that station makes from the water of one MWh of storage (about its head / the scheme's
head).  With both at the same node, the offer adds that station's extra output (gen x (1 +
downstream / gen_efficiency)) and the bid its lost output (pump x (1 + downstream x
pump_efficiency)); the headpond is assumed to pass the water on within the TP and the station to
have room for it.  Where the station spills, pumping costs it nothing, so this overstates the bid.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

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
    downstream: float = 0.0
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

    @property
    def _with_downstream(self) -> tuple[float, float]:
        """Factors from the scheme's own pump and generation MW to the node's (with downstream)."""
        return 1 + self.downstream * self.pump_efficiency, 1 + self.downstream / self.gen_efficiency

    def _parts(self) -> list[Change]:
        pump, gen = (mw * f for mw, f in zip(self._mw(), self._with_downstream))
        g = NewGenerator(self.node, [(gen, self.generate_above)], name=self.offer, initial_mw=0.0)
        return [p for p, mw in ((g, gen),
                                (DispatchableDemand(self.node, [(pump, self.pump_below)], name=self.bid), pump))
                if mw > 0]

    def validate(self, inp: Inputs) -> list[str]:
        if not (0 < self.pump_efficiency <= 1 and 0 < self.gen_efficiency <= 1 and 0 <= self.start_full <= 1
                and self.downstream >= 0):
            raise ValueError(f"{self.name}: efficiencies must be in (0, 1], start_full in [0, 1], downstream >= 0")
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

    def next_day(self, res: Result) -> PumpedHydro:
        """The scheme on the next day, starting with the storage this day ended with."""
        end = self.storage(res)["Storage (GWh)"].iloc[-1]
        return replace(self, start_full=min(max(end / self.capacity_gwh, 0.0), 1.0))

    def storage(self, res: Result) -> pd.DataFrame:
        """Per TP: the scheme's own Pump (MW) and Generation (MW), Downstream (MW) (the downstream
        station's extra output, - when pumping), dGWh (+ = stored) and Storage (GWh) at its end."""
        o, b = res.tp_offers(), res.tp_bids()
        fp, fg = self._with_downstream
        t = pd.DataFrame({"Pump (MW)": b[b.Bid == self.bid].set_index("Period")["Cleared Bid (MW)"] / fp,
                          "Generation (MW)": o[o.Offer == self.offer].set_index("Period")["Generation (MW)"] / fg})
        t = t.reindex(res.periods).fillna(0.0)
        t["Downstream (MW)"] = t["Generation (MW)"] * (fg - 1) - t["Pump (MW)"] * (fp - 1)
        t["dGWh"] = (t["Pump (MW)"] * self.pump_efficiency - t["Generation (MW)"] / self.gen_efficiency) * HOURS_PER_TP / 1000
        t["Storage (GWh)"] = self.start_gwh + t.dGWh.cumsum()
        return t.rename_axis("Period").reset_index()
