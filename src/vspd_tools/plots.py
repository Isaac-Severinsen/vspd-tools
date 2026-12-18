"""Plots (optional: ``pip install vspd-tools[plots]``)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

# Reference palette (dataviz skill): base is the neutral reference, scenarios take slots 1, 2, ...
BASE = "#666666"
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"]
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
    ax1.plot(lc.tp, lc.avg_price_base, color=BASE, lw=2, ls="--", label="Base")
    ax1.plot(lc.tp, lc.avg_price, color=SERIES[0], lw=2, label="Scenario")
    _price_axis(ax1, pd.concat([lc.avg_price_base, lc.avg_price]))
    schemes = sorted(st.scheme.unique(), key=lambda s: -st[st.scheme == s]["dGWh"].abs().sum())
    for s, c in zip(schemes, SERIES[1:]):  # the largest changes, in colours other than the scenario's
        x = st[st.scheme == s].sort_values("tp")
        ax2.plot(x.tp, x["dStorage (GWh)"], color=c, lw=2, label=s)
    ax2.axhline(0, color="#999999", lw=0.8)
    ax2.set_ylabel("Lake storage vs base\n(GWh, cumulative)", color=TEXT)
    ax2.set_xlabel("Trading period", color=TEXT)
    ax2.set_xlim(lc.tp.min() - 0.5, lc.tp.max() + 0.5)
    for ax in (ax1, ax2):
        _style(ax)
        ax.legend(frameon=False, fontsize=9, loc="best")
    mwh = lc.MWh.sum()
    note = (f"Load-weighted price ${lc.cost_base.sum() / mwh:,.2f} → ${lc.cost.sum() / mwh:,.2f}/MWh; "
            f"the base day's load pays {lc.dcost.sum() / 1e6:+,.2f} $m")
    ax1.set_title(note, loc="left", color="#666666", fontsize=9.5)
    if title:
        fig.suptitle(title, x=0.01, ha="left", color=TEXT, fontsize=13)
    fig.tight_layout()
    if path:
        fig.savefig(path, dpi=150)
    return fig


DIVERGING = ["#0f4a96", "#338ced", "#efefef", "#ec4647", "#a32122"]  # blue <-> red, gray midpoint


def dr_days(per_tp: pd.DataFrame, path: str | Path | None = None, title: str = "", strike: float | None = None,
            scenario: str = "bidding"):
    """A DR study over many days (``examples/dr_month.py``'s per-TP table, base and one scenario).
    Four panels on a shared day axis: daily price, base and scenario; DR MW per day and TP;
    change in price per day and TP; cumulative saving to other load and to the DR sites ($m)."""
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm
    from matplotlib.ticker import FuncFormatter

    d = per_tp.assign(day=pd.to_datetime(per_tp.day), tp=per_tp.Period.str[2:].astype(int))
    m = d[d.scenario == "base"].merge(d[d.scenario == scenario], on=["day", "tp"], suffixes=("_base", ""))
    days = sorted(m.day.unique())
    x = range(len(days))
    daily = m.groupby("day")[["avg_price_base", "avg_price"]].mean()
    grid = lambda col: m.pivot(index="tp", columns="day", values=col).reindex(columns=days)  # noqa: E731
    mw, dp = grid("dr_mw"), grid("avg_price") - grid("avg_price_base")
    cum = m.groupby("day").agg(others=("others_cost_base", "sum"), o=("others_cost", "sum"), dr=("dr_saving", "sum"))
    cum = pd.DataFrame({"Other load": (cum.others - cum.o).cumsum() / 1e6, "DR sites": cum.dr.cumsum() / 1e6})

    fig = plt.figure(figsize=(11, 11))
    gs = fig.add_gridspec(4, 2, width_ratios=[40, 1], height_ratios=[3, 2.6, 2.6, 2.4], hspace=0.28, wspace=0.03)
    axs = [fig.add_subplot(gs[i, 0]) for i in range(4)]
    cmap = LinearSegmentedColormap.from_list("div", DIVERGING)

    a = axs[0]
    a.plot(x, daily.avg_price_base, color=BASE, lw=2, ls="--", marker="o", ms=4, label="Base")
    a.plot(x, daily.avg_price, color=SERIES[0], lw=2, marker="o", ms=4, label="With DR bidding")
    if strike is not None:
        a.axhline(strike, color="#999999", lw=1, ls=":")
        a.annotate(f"strike ${strike:,.0f}", (0, strike), xytext=(-4, -3), textcoords="offset points",
                   color="#666666", fontsize=8, va="top", ha="left")
    a.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"${v:,.0f}"))
    a.set_ylabel("Price, daily mean of\nload-weighted TP price ($/MWh)", color=TEXT)
    a.legend(frameon=False, fontsize=9, loc="upper right")

    lim = max(abs(mw.min().min()), mw.max().max(), 1)
    plim = max(dp.abs().stack().quantile(0.98), 1)  # the extremes saturate rather than wash out the rest
    for a, z, norm, label in ((axs[1], mw, TwoSlopeNorm(0, -lim, lim), "DR, net MW\n(− curtailed, + extra load)"),
                              (axs[2], dp, TwoSlopeNorm(0, -plim, plim), "Price change\n($/MWh)")):
        im = a.imshow(z.to_numpy(), aspect="auto", cmap=cmap, norm=norm, interpolation="nearest",
                      extent=(-0.5, len(days) - 0.5, z.index.max() + 0.5, z.index.min() - 0.5))
        a.set_ylabel("Trading period", color=TEXT)
        a.set_yticks([1, 12, 24, 36, 48])
        cb = fig.colorbar(im, cax=fig.add_subplot(gs[axs.index(a), 1]), extend="both" if a is axs[2] else "neither")
        cb.set_label(label, color=TEXT, fontsize=9)
        cb.outline.set_visible(False)
        cb.ax.tick_params(labelsize=8, colors=TEXT)

    a = axs[3]
    for (name, s), c, dy in zip(cum.items(), SERIES, (-10, 8)):  # other load's label below its line
        a.plot(x, s, color=c, lw=2)
        a.annotate(f"{name}: ${s.iloc[-1]:,.1f}m", (len(days) - 1, s.iloc[-1]), xytext=(-8, dy),
                   textcoords="offset points", ha="right", va="top" if dy < 0 else "bottom", color=TEXT, fontsize=9)
        a.plot(len(days) - 1, s.iloc[-1], "o", color=c, ms=6)
    a.axhline(0, color="#999999", lw=0.8)
    a.set_ylabel("Saving vs base,\ncumulative ($m)", color=TEXT)

    for a in axs:
        a.set_xlim(-0.5, len(days) - 0.5)
        a.set_xticks(list(x)[::2])
        a.set_xticklabels([f"{pd.Timestamp(t):%d %b}" for t in days[::2]] if a is axs[3] else [], rotation=0)
        a.tick_params(colors=TEXT, labelsize=9)
        if a in (axs[0], axs[3]):
            _style(a)
        else:
            for s in a.spines.values():
                s.set_visible(False)
    if title:
        axs[0].set_title(title, loc="left", color=TEXT, fontsize=13)
    if path:
        fig.savefig(path, dpi=150, bbox_inches="tight")
    return fig
