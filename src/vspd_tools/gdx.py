"""Read and amend vSPD input GDX files with GAMS Transfer.

Overrides (see :mod:`vspd_tools.overrides`) are enough for simple what-ifs.  For demand
response we change the input GDX itself, so the modified day is a normal vSPD input and
can be combined with an override file if needed.

Demand in a vSPD 5 *Pricing* GDX is ``i_dateTimeNodeParameter(caseID, dateTime, node,
nodePar)`` with ``nodePar = 'demand'``.  vSPD reads it into ``requiredLoad``.

Caveats (from vSPDsolve.gms, vSPD 5.0.2):
* With ``dailymode = 0`` RTD cases recompute ``requiredLoad`` from ``initialLoad`` and the
  island scaling factor, so an edit to 'demand' alone is overwritten.  Keep the default
  ``dailymode = 1`` for GDX demand edits.
* ``requiredLoad`` is set to 0 at nodes that carry a non-difference dispatchable demand bid.
"""
from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)

NODE_PARAM = "i_dateTimeNodeParameter"
NODE_BUS = "i_dateTimeNodeBus"
_COLS = ["ca", "dt", "n", "par", "value"]


def load(path: str | Path, gams_dir: str | Path, symbols: list[str] | None = None):
    """Load a GDX into a ``gams.transfer.Container`` (all symbols unless ``symbols`` given)."""
    import gams.transfer as gt

    c = gt.Container(system_directory=str(gams_dir))
    c.read(str(path), symbols=symbols)
    return c


def node_demand(c) -> pd.DataFrame:
    """Node demand records as a DataFrame with columns ca, dt, n, demand (strings + float)."""
    rec = _records(c)
    d = rec[rec["par"] == "demand"].drop(columns="par").rename(columns={"value": "demand"})
    return d.reset_index(drop=True)


def add_node_demand_records(rec: pd.DataFrame, changes: pd.DataFrame,
                            nodes: pd.DataFrame | None = None) -> pd.DataFrame:
    """Pure-pandas core of :func:`add_node_demand` (testable without GAMS).

    rec:     i_dateTimeNodeParameter records with columns ca, dt, n, par, value (strings).
    changes: columns dt, n, addMW.  dt = 'All' applies to every dateTime of the day.
             The change is applied to every caseID that contains the (dt, n) pair.
    nodes:   the valid (ca, dt, n) triples.  vSPD's node set is every node with a bus in
             i_dateTimeNodeBus (vSPDsolve.gms ``node(ca,dt,n)``); many such nodes (e.g. HEP1101)
             have no i_dateTimeNodeParameter records at all.  Default: the nodes in ``rec``.
    Returns new records.  Raises KeyError if a (dt, n) pair is not a node.
    Nodes without a 'demand' record (zero demand) get one.  Resulting negative demand is
    kept (as vSPD would receive it) but logged as a warning.
    """
    ch = changes.assign(dt=changes["dt"].astype(str), n=changes["n"].astype(str))
    if nodes is None:
        nodes = rec[["ca", "dt", "n"]]
    nodes = nodes[["ca", "dt", "n"]].astype(str).drop_duplicates()
    every = ch[ch["dt"] == "All"].drop(columns="dt").merge(nodes, on="n")
    some = ch[ch["dt"] != "All"].merge(nodes, on=["dt", "n"])
    tgt = pd.concat([every, some]).groupby(["ca", "dt", "n"], as_index=False)["addMW"].sum()

    known_n = set(nodes["n"])
    known_dtn = set(zip(nodes["dt"], nodes["n"]))
    missing = sorted({(d, n) for d, n in zip(ch["dt"], ch["n"])
                      if n not in known_n or (d != "All" and (d, n) not in known_dtn)})
    if missing:
        raise KeyError(f"(dt, n) pairs not in GDX: {missing[:10]}")

    is_d = rec["par"] == "demand"
    dem = rec[is_d].merge(tgt, on=["ca", "dt", "n"], how="outer")
    dem["par"] = "demand"
    dem["value"] = dem["value"].fillna(0.0) + dem["addMW"].fillna(0.0)
    neg = dem[(dem["value"] < 0) & dem["addMW"].notna()]  # the GDX has negative demand of its own
    if len(neg):
        log.warning("%d changed node demand records are negative (min %.3f MW)",
                    len(neg), neg["value"].min())
    out = pd.concat([rec[~is_d], dem[_COLS]], ignore_index=True)
    return out.sort_values(["ca", "dt", "n", "par"], kind="stable").reset_index(drop=True)


def add_node_demand(c, changes: pd.DataFrame) -> None:
    """Add ``changes.addMW`` to node demand in a loaded container (in place)."""
    nodes = None
    if NODE_BUS in c and c[NODE_BUS].records is not None:
        nodes = c[NODE_BUS].records.iloc[:, :3].set_axis(["ca", "dt", "n"], axis=1)
    else:
        log.warning("%s not loaded: only nodes with %s records can be changed", NODE_BUS, NODE_PARAM)
    new = add_node_demand_records(_records(c), changes, nodes)
    sym = c[NODE_PARAM]
    sym.setRecords(new.rename(columns=dict(zip(_COLS, sym.records.columns))))
    log.info("changed demand at %d (dt, n) pairs", changes[["dt", "n"]].drop_duplicates().shape[0])


def write(c, path: str | Path) -> Path:
    """Write the container to ``path``; the file stem becomes the vSPD case name."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    c.write(str(path))
    return path


def _records(c) -> pd.DataFrame:
    rec = c[NODE_PARAM].records
    if rec is None or rec.shape[1] != 5:
        raise ValueError(f"{NODE_PARAM} is missing or not 4-dimensional; is this a vSPD 5 Pricing GDX?")
    rec = rec.copy()
    rec.columns = _COLS
    for k in _COLS[:4]:
        rec[k] = rec[k].astype(str)
    return rec
