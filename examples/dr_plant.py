"""A new demand-response plant bidding in the market: an electrode boiler that runs only when
the price at its node is at or below its strike (otherwise the factory burns coal or gas).

    python examples/dr_plant.py 2025-03-21 --node EDN0331 --mw 20 --strike 150
    python examples/dr_plant.py 2025-08-22 --strike 150 --tps 8

DispatchableDemand adds a bid on a new pnode on the node's bus, so vSPD decides when it runs.
Both the boiler's MW and its effect on the price come out of the solve.
"""
from common import base, setup, summary

from vspd_tools import DispatchableDemand, Scenario

a, cfg, periods, tag = setup(__doc__, "2025-03-21", node=(str, "EDN0331", "GXP or node"),
                             mw=(float, 20.0, "MW"), strike=(float, 150.0, "$/MWh"))
b = base(cfg, a.day, periods, tag)
dr = DispatchableDemand(a.node, [(a.mw, a.strike)])  # name defaults to '<node> DR'
res = Scenario(a.day, periods).add(dr).run(cfg, f"drplant_{a.node}_{a.strike:g}_{tag}")

bids = res.tp_bids()
bid = bids[bids.Bid == dr.pnode].set_index("Period")["Cleared Bid (MW)"]
p = res.compare(b).prices()
p = p[p.Node == a.node].set_index("Period")
t = p[["Price_base", "Price"]].assign(boiler_mw=bid).sort_index(key=lambda i: i.str[2:].astype(int))
print(t.round(2).to_string())
mwh = (t.boiler_mw * 0.5).sum()
cost = (t.boiler_mw * t.Price * 0.5).sum()
print(f"\nthe boiler ran {mwh:,.0f} of {a.mw * 0.5 * len(t):,.0f} possible MWh"
      + (f" at an average ${cost / mwh:.2f}/MWh" if mwh else ""))
summary(res, b, f"{a.mw:g} MW DR plant at {a.node} bidding ${a.strike:g}, {a.day}", f"drplant_{a.node}_{tag}.png")
