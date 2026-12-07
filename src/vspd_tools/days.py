"""Consecutive days, each solved against its own base, with storage carried from day to day.

    days = run_days(cfg, "2025-10-18", "2025-10-20", [PumpedHydro(...)], "onslow")
    days.storage_change(by="scheme")    # water kept vs base, cumulative across the days
    days.table(lambda d: d.changes[0].storage(d.result))    # Onslow's storage, day by day

vSPD solves one interval at a time, so a day knows nothing of the day before.  ``run_days``
solves the days in order and, after each, asks every change for the next day's version of
itself (``Change.next_day``): ``PumpedHydro`` starts each day at the storage the last day ended
with; other changes stay as they are.  Hydro water kept or used against the base is accounting
done after the solves: the base days' offers are as offered, so water kept on day 1 does not
lower hydro's offers on day 2 (a rebidder can do that, see ``rebid.py``).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd

from . import hydro
from .config import Config
from .scenario import Comparison, Result, Scenario, base_run


@dataclass
class Day:
    day: date
    changes: list   # the changes as solved on this day
    base: Result
    result: Result

    def compare(self) -> Comparison:
        return self.result.compare(self.base)


class Days(list):
    """The solved days, in order (a list of :class:`Day`)."""

    def table(self, fn: Callable[[Day], pd.DataFrame]) -> pd.DataFrame:
        """``fn`` of every day, stacked, with a Day column first."""
        return pd.concat([fn(d).assign(Day=d.day).pipe(lambda t: t[["Day", *t.columns[:-1]]]) for d in self],
                         ignore_index=True)

    def load_cost(self) -> pd.DataFrame:
        return self.table(lambda d: d.compare().load_cost())

    def storage_change(self, by: str = "lake") -> pd.DataFrame:
        """``hydro.storage_change`` of every day, with dStorage (GWh) cumulative since the first
        day's first period."""
        t = self.table(lambda d: hydro.storage_change(d.compare(), by))
        t["dStorage (GWh)"] = t.groupby(by)["dGWh"].cumsum()
        return t


def run_days(cfg: Config, first: str | date, last: str | date, changes: list, name: str,
             periods: list[str] | None = None, timeout: float | None = None) -> Days:
    """Solve ``changes`` on every day from ``first`` to ``last`` (inclusive), as runs
    '<name>_<YYYYMMDD>', each against ``scenario.base_run`` of its day.  ``periods`` (e.g. a
    few TPs, for a test) are solved on every day."""
    first, last = (date.fromisoformat(d) if isinstance(d, str) else d for d in (first, last))
    days = Days()
    for i in range((last - first).days + 1):
        day = first + timedelta(i)
        base = base_run(cfg, day, periods)
        res = Scenario(day, periods).add(*changes).run(cfg, f"{name}_{day:%Y%m%d}", timeout=timeout)
        days.append(Day(day, changes, base, res))
        changes = [ch.next_day(res) for ch in changes]
    return days
