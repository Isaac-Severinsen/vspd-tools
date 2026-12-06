"""Plots (optional: ``pip install vspd-tools[plots]``)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

# Reference palette (dataviz skill): base is the neutral reference, scenarios take slots 1, 2, ...
BASE = "#666666"
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]
TEXT, GRID = "#191919", "#e6e6e6"


def _price_axis(ax, prices):
    """$ ticks; log scale when prices span more than 10x (spikes), else linear (e.g. near $0)."""
    from matplotlib.ticker import FuncFormatter

    lo, hi = prices.min(), prices.max()
    log = lo >= 1 and hi / lo > 10
    if log:
        ax.set_yscale("log")
        ax.yaxis.set_minor_formatter(FuncFormatter(lambda v, _: f"${v:,.0f}" if str(int(v))[0] in "25" else ""))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"${v:,.0f}" if hi >= 20 else f"${v:,.1f}"))
    ax.set_ylabel("Price, load-weighted ($/MWh" + (", log)" if log else ")"), color=TEXT)


def _style(ax):
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color("#999999")
    ax.tick_params(colors=TEXT, labelsize=9)


def dr_comparison(per_tp: pd.DataFrame, path: str | Path | None = None, title: str = ""):
    """Two panels from ``dr.compare``'s per-TP table: load-weighted price (log scale, every
    scenario) and DR MW (scenarios with DR).  Saves to ``path`` if given; returns the figure."""
    import matplotlib.pyplot as plt

    d = per_tp.assign(tp=per_tp.Period.str[2:].astype(int))
    labels = list(dict.fromkeys(d.scenario))
    colors = {lab: BASE if lab == "base" else SERIES[i % len(SERIES)]
              for i, lab in enumerate(x for x in labels if x != "base")} | {"base": BASE}
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(9, 6.5), sharex=True, height_ratios=[3, 2])
    for lab in labels:
        s = d[d.scenario == lab].sort_values("tp")
        ax1.plot(s.tp, s.avg_price, color=colors[lab], lw=2, ls="--" if lab == "base" else "-", label=lab)
        if lab != "base":
            ax2.step(s.tp, s.dr_mw, where="mid", color=colors[lab], lw=2, label=lab)
    _price_axis(ax1, d.avg_price)
    ax2.axhline(0, color="#999999", lw=0.8)
    ax2.set_ylabel("DR sites, net MW\n(+ on, − curtailed)", color=TEXT)
    ax2.set_xlabel("Trading period", color=TEXT)
    ax2.set_xlim(d.tp.min() - 0.5, d.tp.max() + 0.5)
    for ax in (ax1, ax2):
        _style(ax)
        ax.legend(frameon=False, fontsize=9, loc="upper left")
    if title:
        ax1.set_title(title, loc="left", color=TEXT, fontsize=12)
    fig.tight_layout()
    if path:
        fig.savefig(path, dpi=150)
    return fig


def comparison(cmp, path: str | Path | None = None, title: str = ""):
    """Any scenario against its base: load-weighted price per TP (base dashed, log scale) and the
    cumulative change in lake storage by hydro scheme (GWh, + = water kept)."""
    import matplotlib.pyplot as plt

    from .hydro import storage_change

    lc = cmp.load_cost().assign(tp=lambda d: d.Period.str[2:].astype(int)).sort_values("tp")
    st = storage_change(cmp, by="scheme").assign(tp=lambda d: d.Period.str[2:].astype(int))
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(9, 6.5), sharex=True, height_ratios=[3, 2])
    ax1.plot(lc.tp, lc.avg_price_base, color=BASE, lw=2, ls="--", label="base")
    ax1.plot(lc.tp, lc.avg_price, color=SERIES[0], lw=2, label="scenario")
    _price_axis(ax1, pd.concat([lc.avg_price_base, lc.avg_price]))
    schemes = sorted(st.scheme.unique(), key=lambda s: -st[st.scheme == s]["dGWh"].abs().sum())
    for i, s in enumerate(schemes[:len(SERIES)]):  # largest changes; the rest are small
        x = st[st.scheme == s].sort_values("tp")
        ax2.plot(x.tp, x["dStorage (GWh)"], color=SERIES[i], lw=2, label=s)
    ax2.axhline(0, color="#999999", lw=0.8)
    ax2.set_ylabel("Lake storage vs base\n(GWh, cumulative)", color=TEXT)
    ax2.set_xlabel("Trading period", color=TEXT)
    ax2.set_xlim(lc.tp.min() - 0.5, lc.tp.max() + 0.5)
    for ax in (ax1, ax2):
        _style(ax)
        ax.legend(frameon=False, fontsize=9, loc="best")
    if title:
        ax1.set_title(title, loc="left", color=TEXT, fontsize=12)
    fig.tight_layout()
    if path:
        fig.savefig(path, dpi=150)
    return fig
