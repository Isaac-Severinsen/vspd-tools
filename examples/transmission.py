"""Transmission: upgrade a line, add a new one, and relax the most valuable security constraint.

    python examples/transmission.py 2023-11-01 --tps 22-27    # HVDC pole 2 northward limit binds
    python examples/transmission.py 2025-03-21 --line OHW_OTA1.1 --factor 3

In vSPD a line's rating rarely binds on its own: security constraints (branch groups: N-1
limits, stability limits) bind first, so upgrading a line often changes little until the
constraints that include it are also changed.  This shows all three:
  1. BranchUpgrade: the line rebuilt as `factor` parallel circuits (capacity x, impedance /),
  2. NewBranch: a new 220 kV line between two nodes,
  3. ConstraintLimit: the constraint with the highest total shadow price in the base, +100 MW
     (it should be one limiting flow from above: check grid.constraints_on and its sense).
On many days nothing in the grid binds, and these change little.
"""
from common import base, setup, summary

from vspd_tools import ConstraintLimit, NewBranch, Scenario, analysis, grid

a, cfg, periods, tag = setup(__doc__, "2023-11-01", line=(str, "OHW_OTA1.1", "branch"),
                             factor=(float, 2.0, "upgrade factor"))
b = base(cfg, a.day, periods, tag)
br = grid.branches(b.inputs)
print(br[br.branch == a.line].to_string(index=False))
print("security constraints that include it:\n", grid.constraints_on(b.inputs, a.line).to_string(index=False))

bind = analysis.binding(b)
print("\nbinding in the base (cases, mean $/MWh):")
print(bind.groupby(["kind", "name"])["Price ($/MWh)"].agg(["size", "mean"]).round(2)
      .sort_values("size", ascending=False).head(10).to_string() if len(bind) else "nothing binds")

runs = {"upgrade": grid.BranchUpgrade(a.line, a.factor),
        "new line": NewBranch("OTA_HLY_NEW.1", "OTA2201", "HLY2201", capacity=700, resistance=0.005, reactance=0.04)}
bc = bind[bind.kind == "branch constraint"]
if len(bc):
    top = bc.groupby("name")["Price ($/MWh)"].apply(lambda p: p.abs().sum()).idxmax()
    runs[f"{top} +100 MW"] = ConstraintLimit(top, bc[bc.name == top]["limit (MW)"].max() + 100)
for label, ch in runs.items():
    name = f"grid_{label.split()[0].replace('/', '')}_{tag}"
    res = Scenario(a.day, periods).add(ch).run(cfg, name)
    summary(res, b, f"{label}, {a.day}", f"{name}.png")
    f = res.report("BranchResults_TP").groupby("Branch")["Flow (MW) (From->To)"].apply(lambda x: x.abs().mean())
    f0 = b.report("BranchResults_TP").groupby("Branch")["Flow (MW) (From->To)"].apply(lambda x: x.abs().mean())
    print("largest changes in mean flow (MW):", (f - f0.reindex(f.index).fillna(0)).abs().nlargest(5).round(1).to_dict())
