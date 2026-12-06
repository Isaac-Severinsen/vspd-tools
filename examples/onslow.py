"""Onslow pumped hydro at Roxburgh against the base, for one day.

    python examples/onslow.py 2025-10-19            # wet: low prices, Onslow pumps
    python examples/onslow.py 2025-08-22 --start 0.75

Prints the reservoir through the day, prices and lake storage vs base, and saves
onslow_<day>.png (needs matplotlib).  All PumpedHydro parameters can be changed below.
"""
import argparse
import logging

from vspd_tools import Config, PumpedHydro, Scenario, hydro

p = argparse.ArgumentParser()
p.add_argument("day")
p.add_argument("--start", type=float, default=0.75, help="reservoir fraction full at the start")
p.add_argument("--config", default="vspd.toml")
a = p.parse_args()
logging.basicConfig(level=logging.INFO, format="%(message)s")

cfg = Config.from_toml(a.config)
tag = a.day.replace("-", "")
onslow = PumpedHydro("ROX2201", pump_mw=1000, gen_mw=1000, pump_below=15, generate_above=200,
                     capacity_gwh=12000, start_full=a.start, pump_efficiency=0.85)
base = Scenario(a.day).run(cfg, f"onslow_{tag}_base")
res = Scenario(a.day).add(onslow).run(cfg, f"onslow_{tag}")
for w in res.warnings:
    print("warning:", w)

st = onslow.storage(res)
cmp = res.compare(base)
lc = cmp.load_cost()
lakes = hydro.storage_change(cmp, by="scheme").groupby("scheme")["dGWh"].sum()
print(st.round(2).to_string(index=False))
print(f"\nOnslow: pumped {st['Pump (MW)'].sum() / 2:,.0f} MWh, generated {st['Generation (MW)'].sum() / 2:,.0f} MWh, "
      f"storage {onslow.start_gwh:,.1f} -> {st['Storage (GWh)'].iloc[-1]:,.2f} GWh")
print(f"Load-weighted price: base ${lc.cost_base.sum() / (lc.cost_base / lc.avg_price_base).sum():.2f}, "
      f"with Onslow ${lc.cost.sum() / (lc.cost / lc.avg_price).sum():.2f}; load pays {lc.dcost.sum() / 1e6:+.2f} $m")
print("Other lakes vs base (GWh, + = water kept):", lakes[lakes.abs() > 0.0005].round(3).to_dict())
try:
    from vspd_tools.plots import comparison
    comparison(cmp, f"onslow_{tag}.png", f"Onslow at ROX2201, {a.day}")
    print(f"saved onslow_{tag}.png")
except ImportError:
    pass
