"""Prepared on a machine without GAMS or vSPD, solved later with vspd-tools solve: same results."""
import dataclasses
import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.solve

DAY, P = "2025-03-21", ["TP1"]
CONFIG = os.environ.get("VSPD_CONFIG") or str(Path(__file__).parents[1] / "vspd.toml")


@pytest.fixture(scope="module")
def laptop(cfg, tmp_path_factory):
    runs = tmp_path_factory.mktemp("laptop_runs")
    return dataclasses.replace(cfg, gams_dir=None, vspd_dir=None, runs_dir=runs)  # GDX files via gamspy_base or GAMS


def test_prepared_then_solved_equals_run_here(cfg, laptop):
    from vspd_tools import DemandChange, DispatchableDemand, Result, Scenario, jobs

    changes = [DemandChange("OTA2201", 50), DispatchableDemand("EDN0331", [(20, 150)])]
    Scenario(DAY, P).prepare(laptop, "base")
    Scenario(DAY, P).add(*changes).prepare(laptop, "sc")
    with pytest.raises(RuntimeError, match="vspd-tools solve"):
        Scenario(DAY, P).run(laptop, "not_here")
    assert jobs.main(["solve", str(laptop.runs_dir / "base"), str(laptop.runs_dir / "sc"), "--workers", "2", "--config", CONFIG]) == 0
    there = Result.load(laptop, "sc").compare(Result.load(laptop, "base")).prices()
    here = Scenario(DAY, P).add(*changes).run(cfg, "test_remote_sc").compare(Scenario(DAY, P).run(cfg, "test_remote_base")).prices()
    assert there.equals(here)


def test_script_job_runs_in_its_folder_with_its_own_runs(laptop, tmp_path):
    from vspd_tools import jobs

    script = tmp_path / "s.py"
    script.write_text("from vspd_tools import Config, Scenario\n"
                      "cfg = Config.from_toml()\n"
                      f"r = Scenario('{DAY}', {P!r}).run(cfg, 'b')\n"
                      "r.prices().to_csv('prices.csv', index=False)\n"
                      "print(open('note.txt').read())\n")
    (tmp_path / "note.txt").write_text("hello")
    job = jobs.script_job(laptop, "job1", script, [tmp_path / "note.txt"])
    assert jobs.status(job) == "prepared"
    p, msg, _ = jobs.solve_one(CONFIG, job)
    assert msg == "solved" and jobs.status(job) == "solved"
    assert (job / "prices.csv").exists() and (job / "runs" / "b" / "run.json").exists()
    assert "hello" in (job / "job.log").read_text()
