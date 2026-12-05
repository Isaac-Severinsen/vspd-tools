"""Read the CSV reports vSPD writes to ``Output/<runName>/<runName>_<Report>.csv``."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

# Report names written by vSPDreportSetup.gms (vSPD 5.0.2, opMode SPD).
REPORTS = (
    "SummaryResults_TP", "IslandResults_TP", "BusResults_TP", "NodeResults_TP",
    "PublishedEnergyPrices_TP", "PublishedReservePrices_TP", "OfferResults_TP",
    "BidResults_TP", "ReserveResults_TP", "RiskResults_TP", "BranchResults_TP",
    "BrConstraintResults_TP", "MNodeConstraintResults_TP",
)


def report_path(output_dir: str | Path, run_name: str, report: str) -> Path:
    return Path(output_dir) / f"{run_name}_{report}.csv"


def read_report(output_dir: str | Path, run_name: str, report: str) -> pd.DataFrame:
    """One report as a DataFrame, with column names stripped of whitespace."""
    df = pd.read_csv(report_path(output_dir, run_name, report))
    df.columns = df.columns.str.strip()
    return df
