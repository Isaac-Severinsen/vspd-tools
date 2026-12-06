"""New generation: a wind farm (output from a profile) and a geothermal station (baseload).

    python examples/new_generator.py 2025-03-21
    python examples/new_generator.py 2025-03-21 --wind-node LTN2201 --wind-mw 100 --profile wind.csv

--profile is a CSV with columns Period (TP1..TP48) and MW, e.g. from renewables.ninja; without it
the farm makes 35% of capacity all day.  Wind offers at $0 and can't exceed the profile;
geothermal offers at $0.01 and runs flat out.  Each gets its own pnode on the node's bus.
"""
import pandas as pd
from common import base, setup, summary

from vspd_tools import NewGenerator, Scenario

a, cfg, periods, tag = setup(__doc__, "2025-03-21", wind_node=(str, "LTN2201", "node"), wind_mw=(float, 100.0, "MW"),
                             profile=(str, None, "CSV of Period, MW"), geo_node=(str, "WRK2201", "node"),
                             geo_mw=(float, 50.0, "MW"))
b = base(cfg, a.day, periods, tag)
if a.profile:
    profile = pd.read_csv(a.profile).set_index("Period").MW.to_dict()
else:
    profile = {f"TP{i}": 0.35 * a.wind_mw for i in range(1, 49)}
wind = NewGenerator(a.wind_node, [(a.wind_mw, 0)], name=f"{a.wind_node} WND0", intermittent=True, profile=profile)
geo = NewGenerator(a.geo_node, [(a.geo_mw, 0.01)], name=f"{a.geo_node} GEO0")
res = Scenario(a.day, periods).add(wind, geo).run(cfg, f"newgen_{tag}")

o = res.tp_offers()
print(o[o.Offer.isin([wind.offer, geo.offer])].pivot(index="Period", columns="Offer", values="Generation (MW)")
      .reindex(res.periods).round(1).to_string())
summary(res, b, f"{a.wind_mw:g} MW wind at {a.wind_node} and {a.geo_mw:g} MW geothermal at {a.geo_node}, {a.day}",
        f"newgen_{tag}.png")
