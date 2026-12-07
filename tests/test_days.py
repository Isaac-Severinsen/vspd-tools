from datetime import date

import pandas as pd

from vspd_tools import Change, days


def test_storage_change_accumulates_across_days(monkeypatch):
    per_day = {1: [0.5, 0.25], 2: [-1.0, 2.0]}  # dGWh by day, for TP1, TP2
    monkeypatch.setattr(days.hydro, "storage_change", lambda cmp, by: pd.DataFrame(
        {"Period": ["TP1", "TP2"], "scheme": "Waitaki", "dGWh": per_day[cmp]}))
    d = days.Days(days.Day(date(2025, 1, i), [], None, None) for i in (1, 2))
    monkeypatch.setattr(days.Day, "compare", lambda self: self.day.day)
    t = d.storage_change(by="scheme")
    assert list(t.columns[:2]) == ["Day", "Period"]
    assert list(t["dStorage (GWh)"]) == [0.5, 0.75, -0.25, 1.75]


def test_a_change_is_the_same_the_next_day_by_default():
    ch = Change()
    assert ch.next_day(None) is ch
