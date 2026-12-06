"""Electrifying industrial process heat as fixed load: an electrode boiler at a dairy factory.

    python examples/industrial_load.py 2025-03-21 --node EDN0331 --mw 20
    python examples/industrial_load.py 2025-03-21 --tps 4        # first 4 TPs only, quick

The boiler runs whatever the price (DemandChange, vSPD's own override).  For a boiler that only
runs when power is cheap see dr_plant.py; for many sites, dr_comparison.py.
"""
from common import base, setup, summary

from vspd_tools import DemandChange, Scenario

a, cfg, periods, tag = setup(__doc__, "2025-03-21", node=(str, "EDN0331", "GXP or node"), mw=(float, 20.0, "MW"))
b = base(cfg, a.day, periods, tag)
res = Scenario(a.day, periods).add(DemandChange(a.node, a.mw)).run(cfg, f"load_{a.node}_{a.mw:g}_{tag}")

p = res.compare(b).prices()
p = p[p.Node == a.node].set_index("Period")
print(p[["Price_base", "Price", "dPrice"]].round(2).to_string())
mwh = a.mw * 0.5 * len(p)
print(f"\nthe boiler uses {mwh:,.0f} MWh and pays ${(p.Price * a.mw * 0.5).sum():,.0f} "
      f"(${(p.Price * a.mw * 0.5).sum() / mwh:.2f}/MWh); at base prices it would pay ${(p.Price_base * a.mw * 0.5).sum():,.0f}")
summary(res, b, f"+{a.mw:g} MW at {a.node}, {a.day}", f"load_{a.node}_{tag}.png")
