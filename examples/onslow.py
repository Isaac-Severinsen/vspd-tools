"""Onslow pumped hydro at Roxburgh against the base, for one day.

    python examples/onslow.py 2025-10-19            # wet: low prices, Onslow pumps
    python examples/onslow.py 2025-08-22 --start 0.5

Prints the reservoir through the day, prices and other lakes' storage vs base.  Every
PumpedHydro parameter (MW, prices, efficiency, size) can be changed below.

Onslow pumps from and releases into Lake Roxburgh, so its water also passes Roxburgh station:
ROXBURGH is about Roxburgh's head (~47 m) over Onslow's (~600 m: Lake Onslow at ~700 m above sea
level, Lake Roxburgh at ~130 m; the University of Canterbury quotes ~650 m), both approximate.
"""
from common import base, setup, summary

from vspd_tools import PumpedHydro, Scenario, hydro

ROXBURGH = 47 / 600  # MWh at Roxburgh from the water of 1 MWh of Onslow storage

a, cfg, periods, tag = setup(__doc__, "2025-10-19", start=(float, 0.75, "reservoir fraction full at the start"))
onslow = PumpedHydro("ROX2201", pump_mw=1000, gen_mw=1000, pump_below=15, generate_above=200,
                     capacity_gwh=12000, start_full=a.start, pump_efficiency=0.85, downstream=ROXBURGH)
b = base(cfg, a.day, periods, tag)
res = Scenario(a.day, periods).add(onslow).run(cfg, f"onslow_{tag}")

st = onslow.storage(res)
print(st.round(2).to_string(index=False))
print(f"\nOnslow: pumped {st['Pump (MW)'].sum() / 2:,.0f} MWh, generated {st['Generation (MW)'].sum() / 2:,.0f} MWh, "
      f"storage {onslow.start_gwh:,.1f} -> {st['Storage (GWh)'].iloc[-1]:,.2f} GWh")
lakes = hydro.storage_change(res.compare(b), by="scheme").groupby("scheme")["dGWh"].sum()
print("Other lakes vs base (GWh, + = water kept):", lakes[lakes.abs() > 0.0005].round(3).to_dict())
summary(res, b, f"Onslow at ROX2201, {a.day}", f"onslow_{tag}.png")
