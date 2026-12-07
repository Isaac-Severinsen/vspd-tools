"""What vSPD's output says about a day: price setters, binding constraints and block dispatch.

    python examples/market_output.py 2025-08-22 --tps 8

Price setters (analysis.marginal): offers or bids whose tranche price equals the node price, or
equals it plus the island's reserve prices (units carrying reserve or setting the risk).
Binding (analysis.binding): branches and constraints with a shadow price.
Block dispatch (analysis.block_dispatch): hydro owners meeting a chain's total from other
stations than those dispatched, from SPD's own dispatch (EMI), which needs no vSPD run.
"""
import pandas as pd
from common import base, setup

from vspd_tools import analysis, emi

a, cfg, periods, tag = setup(__doc__, "2025-08-22")
b = base(cfg, a.day, periods, tag)
pd.set_option("display.width", 200)

m = analysis.marginal(b)
s = m[m.sets_price.notna()]
print(f"{s.CaseID.nunique()} of {m.CaseID.nunique()} cases have a price setter; by how:",
      s.drop_duplicates(["CaseID", "Name"]).sets_price.value_counts().to_dict())
print("most frequent setters:\n", s.groupby(["Name", "Trader"]).CaseID.nunique().nlargest(10).to_string())

bind = analysis.binding(b)
print("\nbinding (cases, mean $/MWh):\n", bind.groupby(["kind", "name"])["Price ($/MWh)"].agg(["size", "mean"])
      .round(2).sort_values("size", ascending=False).head(10).to_string())

try:
    spd = emi.cleared_offers(pd.Timestamp(a.day).date(), cfg.data_dir)
except FileNotFoundError as e:  # e.g. May-Dec 2021; vSPD's dispatch then stands in for SPD's
    print(f"\n{e}: using the base run's dispatch")
    spd = analysis.dispatch(b)
bd = analysis.block_dispatch(b.inputs, spd)
bd = bd[bd.Period.isin(b.periods)]
print("\nblock dispatch by hydro block (MW; share of intervals with >= 10 MW moved between stations):")
print(bd.groupby(["scheme", "Trader"]).agg(stations=("stations", "max"), dispatched=("dispatched", "mean"),
                                           reallocated=("reallocated", "mean"), net=("net", "mean"),
                                           flagged=("block_dispatch", "mean"),
                                           frequency_keeper=("frequency_keeper", "mean")).round(2).to_string())
