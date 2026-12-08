"""dr_comparison.py over a range of days, several days at once: base and DR bidding
(``--off-market`` adds DR reacting to last TP's price).  Resumable: a day whose
results are already written is skipped.

    python examples/dr_month.py 2025-05-01 2025-05-31 --site Tiwai --workers 4

Writes <runs_dir>/<tag>/<day>_per_tp.csv and _totals.csv per day, then <tag>_per_tp.csv and
<tag>_totals.csv (the days summed; max_price the highest) for the whole range.  A whole day
takes about 25 minutes and 270 MB of run folders (35 minutes and 2 GB with ``--off-market``).
"""
from __future__ import annotations

import argparse
import logging
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from vspd_tools import Config, Scenario, dr


def one_day(config: str, day: str, sites_csv: str, site: str, out: str, periods: list[str] | None,
            off_market: bool) -> str:
    logging.basicConfig(level=logging.WARNING, format=f"%(asctime)s {day} %(levelname)s %(message)s", force=True)
    cfg = Config.from_toml(config)
    sites = [s for s in dr.read_sites(sites_csv) if site.lower() in s.site.lower()]
    tag = f"{Path(out).name}_{day.replace('-', '')}"
    base = Scenario(day, periods).run(cfg, f"{tag}_base")
    bid = dr.bidding_scenario(day, sites, periods).run(cfg, f"{tag}_bidding")
    scenarios = {"bidding": (bid, dr.bidding_dispatch(bid, sites))}
    if off_market:
        scenarios["off-market"] = dr.off_market(cfg, day, sites, f"{tag}_offmarket", base, periods, timeout=900)
    per_tp, tot = dr.compare(base, scenarios, sites)
    per_tp.assign(day=day).to_csv(Path(out) / f"{day}_per_tp.csv", index=False)
    tot.assign(day=day).to_csv(Path(out) / f"{day}_totals.csv")
    return day


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("first")
    ap.add_argument("last")
    ap.add_argument("--site", default="", help="only sites whose name contains this (default all)")
    ap.add_argument("--sites", default=str(Path(__file__).with_name("dr_sites.csv")))
    ap.add_argument("--periods", type=int, help="solve TP1..TPn only (a quick test)")
    ap.add_argument("--off-market", action="store_true", help="also solve sites reacting to last TP's price (slow)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--config", default="vspd.toml")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    cfg = Config.from_toml(a.config)
    first, last = date.fromisoformat(a.first), date.fromisoformat(a.last)
    periods = [f"TP{i}" for i in range(1, a.periods + 1)] if a.periods else None
    name = ("test_" if periods else "") + f"dr_{a.site.lower() or 'all'}_{first:%Y%m%d}-{last:%Y%m%d}"
    out = Path(cfg.runs_dir) / name
    out.mkdir(parents=True, exist_ok=True)
    days = [str(first + timedelta(i)) for i in range((last - first).days + 1)]
    todo = [d for d in days if not (out / f"{d}_totals.csv").exists()]
    logging.info("%s: %d days, %d to solve", name, len(days), len(todo))

    with ProcessPoolExecutor(a.workers) as pool:
        jobs = {pool.submit(one_day, str(Path(a.config).resolve()), d, a.sites, a.site, str(out), periods, a.off_market): d for d in todo}
        for f in as_completed(jobs):
            try:
                logging.info("done %s", f.result())
            except Exception:
                logging.error("FAILED %s\n%s", jobs[f], traceback.format_exc())

    done = [d for d in days if (out / f"{d}_totals.csv").exists()]
    per_tp = pd.concat([pd.read_csv(out / f"{d}_per_tp.csv") for d in done], ignore_index=True)
    tot = pd.concat([pd.read_csv(out / f"{d}_totals.csv") for d in done], ignore_index=True)
    agg = tot.drop(columns="day").groupby("scenario", sort=False).agg(
        {c: "max" if c == "max_price" else "sum" for c in tot.columns if c not in ("scenario", "day")})
    per_tp.to_csv(out.with_name(f"{name}_per_tp.csv"), index=False)
    agg.to_csv(out.with_name(f"{name}_totals.csv"))
    print(f"\n{len(done)} of {len(days)} days solved ({', '.join(sorted(set(days) - set(done))) or 'none missing'})")
    print(agg.round(0).to_string())
    try:
        from vspd_tools.plots import dr_days
    except ImportError:
        return
    sites = ", ".join(s.site for s in dr.read_sites(a.sites) if a.site.lower() in s.site.lower())
    dr_days(per_tp, out.with_name(f"{name}.png"), f"{sites}: DR bidding, {first:%d %b} to {last:%d %b %Y}")
    print("chart:", out.with_name(f"{name}.png"))


if __name__ == "__main__":
    main()
