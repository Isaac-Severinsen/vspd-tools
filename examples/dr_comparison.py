"""Industrial DR bidding in the market vs reacting to last TP's price outside it.

    python examples/dr_comparison.py --day 2023-11-01                 # whole day (~15 min)
    python examples/dr_comparison.py --day 2023-11-01 --periods 4     # first 4 TPs, quick look

Writes <runs_dir>/dr_<day>_per_tp.csv and _totals.csv and prints the totals.
See vspd_tools.dr for the rules.
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path

import pandas as pd

from vspd_tools import Config, Scenario, dr


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="vspd.toml")
    ap.add_argument("--day", default="2023-11-01")
    ap.add_argument("--sites", default=str(Path(__file__).with_name("dr_sites.csv")))
    ap.add_argument("--periods", type=int, default=48, help="solve TP1..TPn")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("vspd_tools.run").setLevel(logging.WARNING)
    logging.getLogger("vspd_tools.scenario").setLevel(logging.ERROR)  # PRSS/NCL notes, once per TP

    cfg = Config.from_toml(a.config)
    sites = dr.read_sites(a.sites)
    tag = a.day.replace("-", "")
    periods = [f"TP{i}" for i in range(1, a.periods + 1)]

    base = Scenario(a.day, periods).run(cfg, f"dr_{tag}_base")
    bid = dr.bidding_scenario(a.day, sites, periods).run(cfg, f"dr_{tag}_bidding")
    off_tp, off_dec = dr.off_market(cfg, a.day, sites, f"dr_{tag}_offmarket", periods, base.prices(), timeout=600)

    per_tp, tot = dr.compare(base.tp_nodes(), {"bidding": (bid.tp_nodes(), dr.bidding_dispatch(bid, sites)),
                                                "off-market": (off_tp, off_dec)}, sites)
    per_tp.to_csv(cfg.runs_dir / f"dr_{tag}_per_tp.csv", index=False)
    tot.to_csv(cfg.runs_dir / f"dr_{tag}_totals.csv")
    try:
        from vspd_tools.plots import dr_comparison

        dr_comparison(per_tp, cfg.runs_dir / f"dr_{tag}.png", f"{a.day}: DR sites bidding vs reacting to last TP price")
    except ImportError:
        print("pip install vspd-tools[plots] for a chart")
    pd.set_option("display.width", 200)
    print("\nper TP (load-weighted average price $/MWh, DR MW):")
    print(per_tp.pivot(index="Period", columns="scenario", values=["avg_price", "dr_mw"])
          .reindex(periods).round(1).to_string())
    print("\ntotals ($, MWh):")
    print(tot.round(0).to_string())


if __name__ == "__main__":
    main()
