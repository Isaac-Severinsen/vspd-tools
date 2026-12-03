import pandas as pd
from conftest import DATA

from vspd_tools.run import solve_problems

LIC_LOG = "*** IBM ILOG CPLEX is not included in your license\n*** LICENSE ERROR: (see above)\n"


def test_license_failure_detected():
    # real SummaryResults from the 2 Dec 2026 MWE run where CPLEX was not licensed
    summary = pd.read_csv(DATA / "summary_license_error.csv")
    p = solve_problems(LIC_LOG * 6, summary)
    assert any("LICENSE ERROR" in s for s in p)
    assert any("6 of 6 intervals" in s for s in p)


def test_good_run_passes():
    summary = pd.DataFrame({"SolveStatus (1=OK)": [1.0, 1.0]})
    assert solve_problems("*** Status: Normal completion\n", summary) == []


def test_missing_summary():
    assert solve_problems("", None) == ["no SummaryResults_TP report"]
