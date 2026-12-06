"""Thermal plant costs, and scenarios where plants offer at cost for a given fuel price (e.g. LNG
imported at $50/GJ in unlimited volume).

Costs are from WSP's 2020 Thermal Generation Stack Update for MBIE (2020 NZD, HHV): heat rate
(Table 3-13), variable O&M (Table 3-15), fixed O&M (Table 3-16), and new-build capital cost
(Table 5-1: OCGT $1,030/kW, CCGT $1,305/kW).  SRMC follows the EA's trading conduct method
(Appendix C): heat rate x fuel price + VOM, with carbon inside the gas price.  The EA uses 10.92
GJ/MWh for the Stratford peakers (Contact's 2021-24 mean; MBIE's 8.907 is "not achievable").
MBIE gives no heat rate for McKee or Junction Road, so they take the Stratford value (also
aeroderivative peakers): an assumption.

LRMC adds fixed O&M and an annuity on capital, spread over the plant's capacity factor.  Capital
is the new-build cost of a like unit; for Huntly's Rankine units it is 0 (sunk, no like-for-like
replacement), so theirs is a going-forward cost.  Capacity factors are rough assumptions; set
them for the question at hand.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import pandas as pd

from .changes import Change, _rows
from .inputs import Inputs

GAS_EF = 0.054  # t CO2/GJ, natural gas, about (NZ GHG inventory, weighted average)


@dataclass(frozen=True)
class Plant:
    offers: tuple[str, ...]
    heat_rate: float        # GJ/MWh (HHV)
    vom: float              # $/MWh
    fom: float              # $/kW/yr
    capex: float = 0.0      # $/kW, new-build cost of a like unit (0 = sunk)
    capacity_factor: float = 0.1

    def srmc(self, fuel_price: float, carbon_price: float = 0.0) -> float:
        """$/MWh.  carbon_price ($/t) is added on top of fuel_price; leave 0 if it includes it."""
        return self.heat_rate * (fuel_price + carbon_price * GAS_EF) + self.vom

    def lrmc(self, fuel_price: float, carbon_price: float = 0.0, wacc: float = 0.08, life: float = 25) -> float:
        """$/MWh: SRMC + (FOM + capital annuity) / MWh per kW per year."""
        crf = wacc / (1 - (1 + wacc) ** -life)
        return self.srmc(fuel_price, carbon_price) + (self.fom + self.capex * crf) / (8.76 * self.capacity_factor)


OCGT, CCGT = 1030.0, 1305.0
PLANTS: dict[str, Plant] = {
    "Huntly 1, 2, 4": Plant(("HLY2201 HLY1", "HLY2201 HLY2", "HLY2201 HLY4"), 10.9, 9.6, 70, 0, 0.3),  # Rankine on gas
    "Huntly 5": Plant(("HLY2201 HLY5",), 7.4, 5.2, 41, CCGT, 0.6),           # e3p CCGT
    "Huntly 6": Plant(("HLY2201 HLY6",), 10.525, 9.7, 19, OCGT),             # P40 OCGT
    "Stratford peakers": Plant(("SFD2201 SFD21", "SFD2201 SFD22"), 10.92, 9.4, 19, OCGT),
    "McKee": Plant(("MKE1101 MKE1",), 10.92, 9.4, 19, OCGT),
    "Junction Road": Plant(("JRD1101 JRD0",), 10.92, 9.4, 19, OCGT),
    "TCC": Plant(("SFD2201 SPL0",), 7.4, 5.2, 41, CCGT, 0.6),
}
LNG = ("Huntly 1, 2, 4", "Huntly 5", "Huntly 6", "Stratford peakers", "McKee", "Junction Road")


def costs(fuel_price: float, plants=tuple(PLANTS), carbon_price: float = 0.0, **lrmc_args) -> pd.DataFrame:
    """Per plant: heat rate, VOM, FOM, capex, capacity factor, SRMC and LRMC ($/MWh)."""
    return pd.DataFrame([{"plant": k, **vars(p), "srmc": p.srmc(fuel_price, carbon_price),
                          "lrmc": p.lrmc(fuel_price, carbon_price, **lrmc_args)}
                         for k, p in ((k, PLANTS[k]) for k in plants)]).drop(columns="offers").set_index("plant")


@dataclass
class FuelCostOffers(Change):
    """``plants`` offer all their capacity at one price, their SRMC or LRMC at ``fuel_price``
    ($/GJ), in place of their own offers: fuel in unlimited volume at a fixed price.

    Capacity is the unit's largest resrvGenMax in the day's GDX.  Units with no MW offered in
    ``period`` (out of service, mothballed) stay out, with a warning; part-day outages are not
    detected, so the unit is offered all day.  vSPD starts each interval from the
    unit's actual output and ramps from there; ``free_ramp`` (default) lifts ramp limits so a
    unit that was off can reach full output, as if it had been committed in advance.  Minimum
    stable load and start-up are not modelled (vSPD has no unit commitment).
    ``capacity_factors`` ({plant: CF}) replace the defaults for LRMC.
    """

    fuel_price: float
    plants: tuple[str, ...] = LNG
    basis: str = "srmc"
    carbon_price: float = 0.0
    free_ramp: bool = True
    capacity_factors: dict[str, float] | None = None
    period: str = "All"

    def prices(self) -> dict[str, float]:
        """Offer -> price ($/MWh)."""
        out = {}
        for k in self.plants:
            p = PLANTS[k]
            if self.capacity_factors and k in self.capacity_factors:
                p = replace(p, capacity_factor=self.capacity_factors[k])
            price = p.srmc(self.fuel_price, self.carbon_price) if self.basis == "srmc" else p.lrmc(self.fuel_price, self.carbon_price)
            out |= dict.fromkeys(p.offers, price)
        return out

    def _capacity(self, inp: Inputs) -> pd.Series:
        p = inp.offer_parameters.merge(inp.cases_in(self.period)[["ca", "dt"]])
        e = inp.energy_offers.merge(inp.cases_in(self.period)[["ca", "dt"]])
        offered = set(e[(e.cmp == "limitMW") & (e.value > 0)].o)  # 0 MW all day = outage
        p = p[(p.par == "resrvGenMax") & p.o.isin(set(self.prices()) & offered)]
        return p.groupby("o")["value"].max()

    def validate(self, inp: Inputs) -> list[str]:
        if self.basis not in ("srmc", "lrmc"):
            raise ValueError(f"basis must be 'srmc' or 'lrmc', not {self.basis!r}")
        unknown = [k for k in self.plants if k not in PLANTS]
        if unknown:
            raise ValueError(f"unknown plants {unknown}; known: {list(PLANTS)}")
        missing = sorted(set(self.prices()) - set(self._capacity(inp).index))
        if len(missing) == len(self.prices()):
            raise ValueError(f"none of {missing} is offered in {inp.path.name}")
        return [f"no MW offered in period {self.period}, so left out: {', '.join(missing)}"] if missing else []

    def override_records(self, inp: Inputs) -> dict[str, pd.DataFrame]:
        cap, price = self._capacity(inp), self.prices()
        e = inp.energy_offers
        blks = e[e.o.isin(cap.index)].groupby("o")["blk"].unique()
        rows = []
        for o, mw in cap.items():
            rows += [(self.period, o, "limitMW", "t1", mw), (self.period, o, "price", "t1", price[o])]
            rows += [(self.period, o, "limitMW", b, 0.0) for b in sorted(set(blks.get(o, [])) - {"t1"})]
        recs = _rows("energy_offer_overrides", *rows)
        if self.free_ramp:
            recs |= _rows("offer_parameter_overrides",
                          *[(self.period, o, k, 9999.0) for o in cap.index for k in ("rampUpRate", "rampDnRate")])
        return recs
