"""Grid planning: lines and transformers, their security constraints, upgrades and new branches.

In vSPD every line, transformer (each winding of a three-winding one) and HVDC pole is a branch
between two buses, with forward and backward capacity (MW), resistance (per unit on 100 MVA; the
loss model) and susceptance (-1/X per unit; the DC power flow, vSPDsolve.gms line 470).
Transformers are named '<substation>_T<n>.<winding>', e.g. 'ATI_T1.T1', 'ANI_T1.L1'.

A branch's own capacity is often not what limits it: security constraints (branch group
constraints: stability, N-1 and transformer limits, e.g. 'RDF_T3&T4_P_1') put limits on weighted
sums of branch flows.  Upgrading a branch therefore usually means reviewing its constraints too:
:func:`constraints_on` lists them and ``ConstraintLimit`` changes them.  :func:`binding` (in
:mod:`vspd_tools.analysis`) shows which branches and constraints bind in a run and their price.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from . import gdx
from .changes import Change, _check
from .inputs import Inputs

TRANSFORMER = r"_[A-Z]*T\d+[A-Z]?\."  # naming convention, e.g. 'ATI_T1.T1', 'BRY_T5.M5', 'RDF_T4A.T4A'
DEFN, PARAM = "i_dateTimeBranchDefn", "i_dateTimeBranchParameter"
DEFN_COLS, PARAM_COLS = ["ca", "dt", "br", "b1", "b2"], ["ca", "dt", "br", "par", "value"]


def branches(inp: Inputs) -> pd.DataFrame:
    """One row per branch: from and to bus, kind (line | transformer | HVDC), largest forward and
    backward capacity in the day, and median resistance and susceptance."""
    d = inp.branch_defn.drop_duplicates("br").set_index("br")[["b1", "b2"]]
    p = inp.branch_parameters.groupby(["br", "par"])["value"]
    caps = p.max().unstack().reindex(columns=["forwardCap", "backwardCap", "HVDCbranch"])
    rx = p.median().unstack().reindex(columns=["resistance", "susceptance"])
    t = d.join(caps).join(rx)
    t["kind"] = "line"
    t.loc[t.index.str.contains(TRANSFORMER), "kind"] = "transformer"
    t.loc[t.HVDCbranch.fillna(0) > 0, "kind"] = "HVDC"
    return t.drop(columns="HVDCbranch").rename_axis("branch").reset_index()


def constraints_on(inp: Inputs, branch: str) -> pd.DataFrame:
    """Branch group constraints that include ``branch``: constraint, factor, sense, limit (median MW)."""
    f = inp.branch_constraint_factors
    f = f[f.br == branch].groupby("c")["value"].median().rename("factor")
    rhs = inp.records("i_dateTimeBranchConstraintRHS", ["ca", "dt", "c", "par", "value"])
    rhs = rhs[rhs.c.isin(f.index)].groupby(["c", "par"])["value"].median().unstack()
    out = pd.DataFrame(f).join(rhs.reindex(columns=["cnstrSense", "cnstrLimit"]))
    return out.rename(columns={"cnstrSense": "sense", "cnstrLimit": "limit"}).rename_axis("constraint").reset_index()


def _constraint_warning(inp: Inputs, branch: str) -> list[str]:
    c = constraints_on(inp, branch)
    if not len(c):
        return []
    names = ", ".join(c.constraint[:8]) + (", ..." if len(c) > 8 else "")
    return [f"{branch} is in {len(c)} security constraint(s), which may still limit it: {names} "
            "(see grid.constraints_on; change them with ConstraintLimit)"]


@dataclass
class BranchUpgrade(Change):
    """Upgrade a line or transformer by ``factor`` in every case, as if ``factor`` identical
    circuits ran in parallel (2 = a second circuit): capacity x factor, resistance / factor,
    susceptance x factor.  Lower impedance draws more flow onto the branch, as in reality.
    GDX route, because ratings differ between cases."""

    branch: str
    factor: float = 2.0

    def validate(self, inp: Inputs) -> list[str]:
        _check(inp, branch=self.branch)
        if self.factor <= 0:
            raise ValueError(f"{self.branch}: factor must be > 0")
        return _constraint_warning(inp, self.branch)

    def needs_gdx(self, inp: Inputs) -> bool:
        return True

    def edit_gdx(self, c, inp: Inputs) -> list[str]:
        p = gdx.records(c, PARAM, PARAM_COLS)
        scale = {"forwardCap": self.factor, "backwardCap": self.factor, "susceptance": self.factor,
                 "resistance": 1 / self.factor}
        m = p.br == self.branch
        p.loc[m, "value"] *= p.loc[m, "par"].map(scale).fillna(1.0)
        gdx.set_records(c, PARAM, p)
        return []


@dataclass
class NewBranch(Change):
    """A new AC line or transformer ``name`` between the buses of ``from_node`` and ``to_node``
    (each node's main bus: its largest allocation factor), in every case where both exist.

    capacity: MW, both directions.  resistance, reactance: per unit on 100 MVA (a 220 kV line of
    100 km is roughly R 0.01, X 0.08; compare similar branches with :func:`branches`).
    Loss tranches as most AC branches (6).  New branches are in no security constraint.
    """

    name: str
    from_node: str
    to_node: str
    capacity: float
    resistance: float
    reactance: float
    loss_tranches: int = 6

    def validate(self, inp: Inputs) -> list[str]:
        _check(inp, node=self.from_node)
        _check(inp, node=self.to_node)
        if self.name in inp.branches:
            raise ValueError(f"branch {self.name!r} already exists in {inp.path.name}; choose another name")
        if self.capacity <= 0 or self.reactance <= 0 or self.resistance < 0:
            raise ValueError(f"{self.name}: capacity and reactance must be > 0, resistance >= 0")
        e = self._ends(inp)
        if not len(e):
            raise ValueError(f"{self.name}: {self.from_node} and {self.to_node} are never in the same case")
        if (e.b1 == e.b2).any():
            raise ValueError(f"{self.name}: {self.from_node} and {self.to_node} are on the same bus")
        return []

    def _ends(self, inp: Inputs) -> pd.DataFrame:
        """(ca, dt, b1, b2): each node's main bus in every case where both are present."""
        f = inp.node_bus_factors.sort_values("value").drop_duplicates(["ca", "dt", "n"], keep="last")
        a = f[f.n == self.from_node][["ca", "dt", "b"]].rename(columns={"b": "b1"})
        b = f[f.n == self.to_node][["ca", "dt", "b"]].rename(columns={"b": "b2"})
        return a.merge(b, on=["ca", "dt"])

    def needs_gdx(self, inp: Inputs) -> bool:
        return True

    def edit_gdx(self, c, inp: Inputs) -> list[str]:
        e = self._ends(inp).assign(br=self.name)
        gdx.set_records(c, DEFN, pd.concat([gdx.records(c, DEFN, DEFN_COLS), e[DEFN_COLS]], ignore_index=True))
        par = {"forwardCap": self.capacity, "backwardCap": self.capacity, "resistance": self.resistance,
               "susceptance": -1.0 / self.reactance, "numLossTranches": float(self.loss_tranches)}
        new = pd.concat([e[["ca", "dt", "br"]].assign(par=k, value=v) for k, v in par.items()], ignore_index=True)
        gdx.set_records(c, PARAM, pd.concat([gdx.records(c, PARAM, PARAM_COLS), new], ignore_index=True))
        return []
