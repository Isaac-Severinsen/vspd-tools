"""LNG imports: gas at a fixed price in unlimited volume, so the gas-fired units offer all their
capacity at cost (SRMC = heat rate x fuel price + VOM, or LRMC with --basis lrmc).

    python examples/lng.py 2025-08-22 --gj 50
    python examples/lng.py 2025-08-22 --gj 20 --carbon 70 --tps 8

Units: Huntly 1, 2, 4 (Rankine), 5 (CCGT), 6 (OCGT), Stratford peakers, McKee, Junction Road
(thermal.LNG; not TCC).  Costs are from MBIE's 2020 thermal stack update; see thermal.py.
"""
from common import base, setup, summary

from vspd_tools import FuelCostOffers, Scenario, thermal

a, cfg, periods, tag = setup(__doc__, "2025-08-22", gj=(float, 50.0, "fuel price, $/GJ"),
                             carbon=(float, 0.0, "carbon price on top of the fuel, $/t CO2"),
                             basis=(str, "srmc", "srmc or lrmc"))
print(thermal.costs(a.gj, thermal.LNG, a.carbon)[["heat_rate", "vom", "srmc", "lrmc"]].round(1).to_string())
b = base(cfg, a.day, periods, tag)
lng = FuelCostOffers(a.gj, carbon_price=a.carbon, basis=a.basis)
res = Scenario(a.day, periods).add(lng).run(cfg, f"lng_{a.gj:g}_{a.basis}_{tag}")

o = res.compare(b).tp_offers()
o = o[o.Offer.isin(lng.prices())]
print("\nMWh by unit, base and LNG:")
print((o.groupby("Offer")[["Generation (MW)_base", "Generation (MW)"]].sum() * 0.5).round(0).to_string())
summary(res, b, f"LNG at ${a.gj:g}/GJ ({a.basis}), {a.day}", f"lng_{a.gj:g}_{tag}.png")
