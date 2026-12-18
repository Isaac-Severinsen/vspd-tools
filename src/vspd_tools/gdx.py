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


def system_dir(gams_dir: str | Path | None = None) -> Path | None:
    """A GAMS system directory for ``gams.transfer``: ``gams_dir`` if it exists, else the one in
    the ``gamspy_base`` package (GDX files without a GAMS install), else None (gams.transfer
    then looks for a GAMS install itself)."""
    if gams_dir and Path(gams_dir).is_dir():
        return Path(gams_dir)
    try:
        import gamspy_base
    except ImportError:
        return None
    return Path(gamspy_base.directory)


def container(gams_dir: str | Path | None = None):
    """An empty ``gams.transfer.Container`` (see :func:`system_dir`)."""
    import gams.transfer as gt

    d = system_dir(gams_dir)
    try:
        return gt.Container(system_directory=str(d) if d else None)
    except Exception as e:
        raise RuntimeError("reading or writing GDX files needs GAMS or, without it, "
                           "pip install gamspy_base==<your gamsapi version>") from e


def load(path: str | Path, gams_dir: str | Path | None = None, symbols: list[str] | None = None):
    """Load a GDX into a ``gams.transfer.Container`` (all symbols unless ``symbols`` given)."""
    c = container(gams_dir)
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
    c.write(str(path), eps_to_zero=False)  # keep EPS (an explicit 0 to vSPD); the default drops it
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


# --------------------------------------------------------------------------- demand bids
# The four symbols a dispatchable demand bid needs (vSPDsolve.gms lines 329-330, 604-609).
# Bid and trader names are open sets (bd(*), trdr(*)), so new names need no declaration.
# A bid only counts if bidParameter 'dispatchable' = 1.
BID_SYMBOLS: dict[str, list[str]] = {
    "i_dateTimeBidNode": ["ca", "dt", "bd", "n"],
    "i_dateTimeBidTrader": ["ca", "dt", "bd", "trdr"],
    "i_dateTimeBidParameter": ["ca", "dt", "bd", "par", "value"],
    "i_dateTimeEnergyBid": ["ca", "dt", "bd", "blk", "cmp", "value"],
}


def records(c, sym: str, cols: list[str]) -> pd.DataFrame:
    """Records of ``sym`` in a loaded container with columns ``cols``; labels as str."""
    r = c[sym].records
    r = pd.DataFrame(columns=cols) if r is None else r.iloc[:, :len(cols)].set_axis(cols, axis=1)
    return r.astype({k: str for k in cols if k != "value"})


def set_records(c, sym: str, df: pd.DataFrame) -> None:
    c[sym].setRecords(df.reset_index(drop=True))


def bid_records(c) -> dict[str, pd.DataFrame]:
    """The bid symbols of a loaded container as DataFrames with the columns of BID_SYMBOLS."""
    return {sym: records(c, sym, cols) for sym, cols in BID_SYMBOLS.items()}


def set_bid_records(c, recs: dict[str, pd.DataFrame]) -> None:
    for sym, cols in BID_SYMBOLS.items():
        c[sym].setRecords(recs[sym][cols].reset_index(drop=True))


def add_bid_mw(recs: dict[str, pd.DataFrame], cases: pd.DataFrame, bid: str, node: str, trader: str,
               mw: float, price: float, blk: str = "t1") -> dict[str, pd.DataFrame]:
    """Add ``mw`` at ``price`` to ``bid`` (tranche ``blk``) in each (ca, dt) of ``cases``.

    The bid is created where it does not exist (node, trader, dispatchable = 1).  Where it
    exists, ``mw`` is added to the tranche's limitMW; the price must then be the same.
    Pure pandas: returns new record tables.
    """
    key = cases[["ca", "dt"]].astype(str).drop_duplicates().assign(bd=bid)
    have = recs["i_dateTimeBidNode"].merge(key, on=["ca", "dt", "bd"])
    if len(have) and set(have.n) != {node}:
        raise ValueError(f"bid {bid!r} exists at node(s) {sorted(set(have.n))}, not {node!r}")
    new = {"i_dateTimeBidNode": key.assign(n=node), "i_dateTimeBidTrader": key.assign(trdr=trader),
           "i_dateTimeBidParameter": key.assign(par="dispatchable", value=1.0)}
    unique = {"i_dateTimeBidNode": ["ca", "dt", "bd"], "i_dateTimeBidTrader": ["ca", "dt", "bd"],
              "i_dateTimeBidParameter": ["ca", "dt", "bd", "par"]}
    out = {s: pd.concat([recs[s], new[s]]).drop_duplicates(unique[s]) for s in new}  # existing rows win

    eb = recs["i_dateTimeEnergyBid"]
    k = ["ca", "dt", "bd", "blk"]
    tr = key.assign(blk=blk)
    old = eb.merge(tr, on=k).pivot_table(index=k, columns="cmp", values="value").reset_index()
    if len(old) and "price" in old and (old["price"].sub(price).abs() > 1e-9).any():
        raise ValueError(f"bid {bid!r} tranche {blk} already has a different price")
    lim = tr.merge(old, on=k, how="left")
    lim["limitMW"] = lim.get("limitMW", pd.Series(0.0, index=lim.index)).fillna(0.0) + mw
    rows = pd.concat([lim[k].assign(cmp="limitMW", value=lim["limitMW"].values),
                      lim[k].assign(cmp="price", value=float(price))])
    rest = eb.merge(tr, on=k, how="left", indicator=True).query("_merge == 'left_only'").drop(columns="_merge")
    out["i_dateTimeEnergyBid"] = pd.concat([rest, rows], ignore_index=True)
    return out


BID_RESIDUAL_MW = 1e-3  # MW left in a node's bids by scale_node_bids


def scale_node_bids(recs: dict[str, pd.DataFrame], cases: pd.DataFrame, node: str,
                    mw: float) -> tuple[dict[str, pd.DataFrame], float]:
    """Change the total limitMW of all bids at ``node`` by ``mw`` (< 0), proportionally.

    Applied in each (ca, dt) of ``cases``.  The bids keep at least ``BID_RESIDUAL_MW`` in total:
    vSPD ignores a node's fixed demand only while its bids total more than 0 MW
    (vSPDsolve.gms line 752), so cutting them to 0 would bring back the node demand together
    with the demand override, i.e. negative load.  Returns the new records and the largest MW
    that could not be removed (0 if the full change was applied).
    """
    at = recs["i_dateTimeBidNode"].merge(cases[["ca", "dt"]].astype(str).drop_duplicates(), on=["ca", "dt"])
    at = at[at.n == node][["ca", "dt", "bd"]]
    eb = recs["i_dateTimeEnergyBid"].copy()
    lim = eb.merge(at, on=["ca", "dt", "bd"], how="left", indicator=True)["_merge"].eq("both").values
    lim &= (eb["cmp"] == "limitMW").values
    tot = eb[lim].groupby(["ca", "dt"])["value"].sum()
    f = ((tot + mw).clip(lower=BID_RESIDUAL_MW) / tot).clip(upper=1).fillna(0)
    short = float((-(tot + mw)).clip(lower=0).max()) if len(tot) else -mw
    idx = eb.index[lim]
    eb.loc[idx, "value"] = eb.loc[idx, "value"] * f.reindex(pd.MultiIndex.from_frame(eb.loc[idx, ["ca", "dt"]])).values
    return {**recs, "i_dateTimeEnergyBid": eb}, short


# --------------------------------------------------------------------------- new pnodes
# An existing bid pnode such as 'STK0331 SZR0' (SolarZero) is: a label in i_node, mapped in
# i_dateTimeNodeBus / i_dateTimeNodeBusAllocationFactor to the same bus(es) as its host node
# 'STK0331' in every case, and nothing else (no node parameters, so the host's load is untouched).
PNODE_SYMBOLS: dict[str, list[str]] = {
    "i_dateTimeNodeBus": ["ca", "dt", "n", "b"],
    "i_dateTimeNodeBusAllocationFactor": ["ca", "dt", "n", "b", "value"],
}


def pnode_records(recs: dict[str, pd.DataFrame], pnode: str, host: str) -> dict[str, pd.DataFrame]:
    """Map ``pnode`` to ``host``'s buses, with ``host``'s allocation factors, in every case.

    ``recs`` holds the PNODE_SYMBOLS tables.  Pure pandas: returns new tables.
    """
    if (recs["i_dateTimeNodeBus"].n == pnode).any():
        raise ValueError(f"node {pnode!r} already exists")
    out = {}
    for sym, df in recs.items():
        h = df[df.n == host]
        if not len(h):
            raise ValueError(f"host node {host!r} has no records in {sym}")
        out[sym] = pd.concat([df, h.assign(n=pnode)], ignore_index=True)
    return out


def add_pnode(c, pnode: str, host: str) -> pd.DataFrame:
    """Add ``pnode`` at ``host``'s buses to a loaded container (i_node + node-bus symbols).

    Returns the (ca, dt) pairs where the new pnode exists (those of the host).
    """
    recs = {}
    for sym, cols in PNODE_SYMBOLS.items():
        r = c[sym].records.iloc[:, :len(cols)].set_axis(cols, axis=1)
        recs[sym] = r.astype({k: str for k in cols if k != "value"})
    new = pnode_records(recs, pnode, host)
    for sym, cols in PNODE_SYMBOLS.items():
        c[sym].setRecords(new[sym][cols])
    nodes = c["i_node"].records.iloc[:, 0].astype(str)
    c["i_node"].setRecords(pd.DataFrame({"uni": list(nodes) + [pnode]}))
    h = new["i_dateTimeNodeBus"]
    return h[h.n == pnode][["ca", "dt"]].drop_duplicates().reset_index(drop=True)


# --------------------------------------------------------------------------- new offers
# The symbols an energy offer needs (vSPDsolve.gms lines 335-336, 547-591).  Every offer in a
# Pricing GDX sits on its own pnode named like the offer (e.g. 'KOE1101 NGB0').  Reserve offers
# are optional and not written here.
OFFER_SYMBOLS: dict[str, list[str]] = {
    "i_dateTimeOfferNode": ["ca", "dt", "o", "n"],
    "i_dateTimeOfferTrader": ["ca", "dt", "o", "trdr"],
    "i_dateTimeOfferParameter": ["ca", "dt", "o", "par", "value"],
    "i_dateTimeEnergyOffer": ["ca", "dt", "o", "blk", "cmp", "value"],
}


def add_offer_records(recs: dict[str, pd.DataFrame], offer: str, node: str, trader: str,
                      params: pd.DataFrame, tranches: list[tuple[float, float]]) -> dict[str, pd.DataFrame]:
    """Add a new offer.  ``params``: ca, dt, par, value (one row per case and parameter);
    ``tranches``: [(mw, price), ...] -> t1, t2, ... in every (ca, dt) of ``params``.  Pure pandas."""
    if (recs["i_dateTimeOfferNode"].o == offer).any():
        raise ValueError(f"offer {offer!r} already exists")
    key = params[["ca", "dt"]].drop_duplicates().assign(o=offer)
    blocks = pd.DataFrame([(f"t{i}", c, float(v)) for i, (mw, p) in enumerate(tranches, 1)
                           for c, v in (("limitMW", mw), ("price", p))], columns=["blk", "cmp", "value"])
    new = {"i_dateTimeOfferNode": key.assign(n=node), "i_dateTimeOfferTrader": key.assign(trdr=trader),
           "i_dateTimeOfferParameter": params.assign(o=offer),
           "i_dateTimeEnergyOffer": key.merge(blocks, how="cross")}
    # an empty table (e.g. no offer parameters yet) is left out: pandas will stop ignoring it in concat
    return {s: pd.concat([f for f in (recs[s], new[s][cols]) if len(f)], ignore_index=True) for s, cols in OFFER_SYMBOLS.items()}


def offer_records(c) -> dict[str, pd.DataFrame]:
    out = {}
    for sym, cols in OFFER_SYMBOLS.items():
        r = c[sym].records.iloc[:, :len(cols)].set_axis(cols, axis=1)
        out[sym] = r.astype({k: str for k in cols if k != "value"})
    return out


def set_offer_records(c, recs: dict[str, pd.DataFrame]) -> None:
    for sym, cols in OFFER_SYMBOLS.items():
        c[sym].setRecords(recs[sym][cols].reset_index(drop=True))
