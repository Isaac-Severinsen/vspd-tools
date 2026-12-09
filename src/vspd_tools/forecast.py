"""Price forecasts for participants acting outside the market: what a site expected a TP's price to be.

A site's own forecast is better than the published schedules but worse than hindsight, so it is
modelled as a blend of the two (:func:`blend`)::

    F = actual + alpha * (PRSS - actual)       alpha = 0: perfect foresight, 1: the PRSS forecast

``actual`` is the base run's TP price (``Result.prices()``); PRSS comes from :func:`prss_at_lead`.
Blending keeps the timing and bias of the real forecast errors (missed wind, demand surprises).

PRSS runs are made every 30 minutes and cover the TP in progress and the next 7. Runs are matched
to TPs by position, not clock time, so days with 46 or 50 TPs (daylight saving) work.
"""
from __future__ import annotations

import pandas as pd


def prss_at_lead(prss: pd.DataFrame, lead: int = 1) -> pd.DataFrame:
    """The latest forecast of each (Date, Period, Node) made at least ``lead`` TPs ahead.

    prss: ``emi.forecast_prices('PRSS', ...)`` rows (Node, Date, Period, Price, RunTime); include
          the day before the first target day, whose late runs forecast its early TPs.
    lead: 1 = the run made during the previous TP (about 27 minutes before the TP starts).
          Where runs are missing an older one is used, and the Lead column says so; TPs no run
          covers that far ahead are absent.
    Returns Date, Period, Node, Price, Lead (TPs ahead the forecast was made).
    """
    keys = prss[["Date", "Period"]].drop_duplicates()
    keys = keys.assign(n=keys.Period.str[2:].astype(int)).sort_values(["Date", "n"])
    keys["pos"] = range(len(keys))
    p = prss.merge(keys[["Date", "Period", "pos"]], on=["Date", "Period"])
    p["Lead"] = p.pos - p.groupby("RunTime").pos.transform("min")  # a run's first TP is the one in progress
    p = p[p.Lead >= lead].sort_values("RunTime").drop_duplicates(["Date", "Period", "Node"], keep="last")
    return p.sort_values(["pos", "Node"])[["Date", "Period", "Node", "Price", "Lead"]].reset_index(drop=True)


def blend(actual: pd.DataFrame, forecast: pd.DataFrame, alpha: float) -> pd.DataFrame:
    """Per Period and Node: Actual, PRSS and Forecast = Actual + alpha * (PRSS - Actual).

    actual: Period, Node, Price (one day, e.g. ``base.prices()``).
    forecast: Period, Node, Price for the same day (e.g. ``prss_at_lead`` rows of that Date).
    Forecast is NaN where PRSS is missing.
    """
    a = actual[["Period", "Node", "Price"]].rename(columns={"Price": "Actual"})
    f = forecast[["Period", "Node", "Price"]].rename(columns={"Price": "PRSS"})
    out = a.merge(f, on=["Period", "Node"], how="left")
    return out.assign(Forecast=out.Actual + alpha * (out.PRSS - out.Actual))
