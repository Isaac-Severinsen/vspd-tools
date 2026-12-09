"""Download input GDX files (and optionally forecast-price zips) for date ranges, e.g. to fill a
machine without internet: run this on a connected PC, then copy <data_dir>/GDX and
<data_dir>/Forecast across.  Files already present are skipped.

    python examples/fetch_days.py 2025-09-01:2025-09-30 2026-02-01:2026-02-28 --forecast PRSS

Forecast zips are per day the schedules were *run*, so the day before each range is fetched too
(early-morning TPs are forecast the evening before).  Days missing from the archive are logged.
"""
from __future__ import annotations

import argparse
import logging
import urllib.error
from datetime import date, timedelta

from vspd_tools import Config, emi


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ranges", nargs="+", help="FIRST:LAST (inclusive) or a single day")
    ap.add_argument("--forecast", nargs="*", default=[], choices=emi.SCHEDULES)
    ap.add_argument("--config", default="vspd.toml")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    cfg = Config.from_toml(a.config)
    for r in a.ranges:
        first, _, last = r.partition(":")
        first, last = date.fromisoformat(first), date.fromisoformat(last or first)
        emi.download_range(first, last, cfg.data_dir)
        for sched in a.forecast:
            for d in range(-1, (last - first).days + 1):
                try:
                    emi.forecast_prices(sched, first + timedelta(d), cfg.data_dir)
                except urllib.error.HTTPError as e:  # the archive has gaps (e.g. PRSS 2025-09-11)
                    logging.warning("no %s for %s (%s)", sched, first + timedelta(d), e.code)
        logging.info("%s done", r)


if __name__ == "__main__":
    main()
