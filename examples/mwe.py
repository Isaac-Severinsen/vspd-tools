"""Minimal working example: solve one day with vSPD, then the same day with an override.

    python examples/mwe.py --config vspd.toml --day 2025-03-21 --node OTA2201 --mw 50

1. downloads Pricing_<day>.gdx from EMI if it is not already in data_dir;
2. run "<day>_base":     the day as published;
3. run "<day>_override": the same day with +<mw> MW demand at <node> in every interval,
   via an override GDX (vSPD's built-in mechanism);
4. optional (--gdx-edit) run "<day>_gdxedit": the same change written into a copy of
   the input GDX.  Its results should match step 3 - a check of the GDX-edit route that
   demand response will use;
5. prints the price change at <node>.
"""
from __future__ import annotations

import argparse
import logging
from datetime import date

import pandas as pd

from vspd_tools import Config, emi, execute, gdx, overrides, prepare_run, results


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="vspd.toml")
    ap.add_argument("--day", default="2025-03-21")
    ap.add_argument("--node", default="OTA2201")
    ap.add_argument("--mw", type=float, default=50.0)
    ap.add_argument("--periods", nargs="*", help="e.g. TP1 TP2 (default: all)")
    ap.add_argument("--gdx-edit", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")

    cfg = Config.from_toml(a.config)
    day = date.fromisoformat(a.day)
    src = emi.download(day, cfg.data_dir)
    tag = day.strftime("%Y%m%d")
    change = pd.DataFrame({"dt": ["All"], "n": [a.node], "addMW": [a.mw]})

    base = execute(cfg, prepare_run(cfg, f"{tag}_base", [src], periods=a.periods, overwrite=True))

    ovrd = overrides.write_override(cfg.runs_dir / f"ovrd_{tag}.gdx", cfg.gams_dir,
                                    demand_overrides=overrides.demand_increment(change))
    ovr = execute(cfg, prepare_run(cfg, f"{tag}_override", [src], override_gdx=ovrd,
                                   periods=a.periods, overwrite=True))
    runs = {"override": ovr}

    if a.gdx_edit:
        c = gdx.load(src, cfg.gams_dir)
        gdx.add_node_demand(c, change)
        edited = gdx.write(c, cfg.runs_dir / "_edited" / src.name)  # same stem -> same case name
        runs["gdxedit"] = execute(cfg, prepare_run(cfg, f"{tag}_gdxedit", [edited],
                                                   periods=a.periods, overwrite=True))

    keys = ["CaseID", "DateTime", "Node"]
    b = results.read_report(base.output_dir, base.name, "NodeResults_TP")
    for label, r in runs.items():
        o = results.read_report(r.output_dir, r.name, "NodeResults_TP")
        print(f"\n{label} - base at {a.node} (the load delta should equal {a.mw} MW):")
        for col in ("Load (MW)", "Price ($/MWh)"):
            d = results.compare(b, o, keys, col)
            print(f"  {col:14s}", d.loc[d["Node"] == a.node, "delta"].describe().round(3).to_dict())

if __name__ == "__main__":
    main()
