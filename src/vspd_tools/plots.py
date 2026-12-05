"""Plots (optional: ``pip install vspd-tools[plots]``)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

# Reference palette (dataviz skill): base is the neutral reference, scenarios take slots 1, 2, ...
BASE = "#666666"
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]
TEXT, GRID = "#191919", "#e6e6e6"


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
    ax1.set_yscale("log")
    ax1.set_ylabel("Price, load-weighted ($/MWh, log)", color=TEXT)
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
