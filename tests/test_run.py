import dataclasses
import json
import re
import shutil

import pytest

from vspd_tools import Config, prepare_run
from vspd_tools.run import edit_settings, gams_list


def test_edit_settings_globals_and_scalars(settings_text):
    out = edit_settings(settings_text, {"runName": "abc", "vSPDinputOvrdData": "'ovr'", "useReserveModel": 0})
    assert re.search(r"^\$setglobal runName\s+abc\s*$", out, re.M)
    assert re.search(r"^\$setglobal vSPDinputOvrdData\s+'ovr'\s+!Name of override file", out, re.M)
    assert re.search(r"^Scalar useReserveModel\s+/ 0 /\s+;", out, re.M)
    # nothing else changes
    assert len(out.splitlines()) == len(settings_text.splitlines())
    assert out.count("\n") == settings_text.count("\n")


def test_edit_settings_rejects_unknown(settings_text):
    with pytest.raises(KeyError):
        edit_settings(settings_text, {"notASetting": 1})


def test_gams_list_matches_legacy_format():
    # legacy update_file_list_v5(override=True) wrote "/\n'name'\n/\n"
    assert gams_list(["Pricing_20250321"]) == "/\n'Pricing_20250321'\n/\n"


@pytest.fixture
def fake_cfg(tmp_path, settings_text):
    prog = tmp_path / "vspd" / "Programs"
    prog.mkdir(parents=True)
    (prog / "vSPDsettings.inc").write_text(settings_text)
    for f in ("runvSPD.gms", "vSPDfileList.inc", "vSPDtpsToSolve.inc", "pyGAMS.ipynb"):
        (prog / f).write_text("x")
    (prog / "lst").mkdir()
    data = tmp_path / "data"
    data.mkdir()
    (data / "Pricing_20250321.gdx").write_bytes(b"gdx")
    (data / "ovr.gdx").write_bytes(b"gdx")
    (tmp_path / "gams").mkdir()
    (tmp_path / "gams" / "gams.exe").write_text("x")
    return Config(tmp_path / "store", tmp_path / "runs", tmp_path / "gams", tmp_path / "vspd")


def test_prepare_run_layout(fake_cfg):
    run = prepare_run(fake_cfg, "r1", [fake_cfg.runs_dir.parent / "data" / "Pricing_20250321.gdx"],
                      override_gdx=fake_cfg.runs_dir.parent / "data" / "ovr.gdx", periods=["TP1", "TP2"])
    p = run.programs
    assert (run.root / "Input" / "Pricing_20250321.gdx").exists()
    assert (run.root / "Override" / "ovr.gdx").exists()
    assert (p / "vSPDfileList.inc").read_text() == "/\n'Pricing_20250321'\n/\n"
    assert (p / "vSPDtpsToSolve.inc").read_text() == "/\nTP1\nTP2\n/\n"
    s = (p / "vSPDsettings.inc").read_text()
    assert "$setglobal runName                       r1" in s
    assert "vSPDinputOvrdData             'ovr'" in s
    assert not (p / "pyGAMS.ipynb").exists() and not (p / "lst").exists()
    assert json.loads((run.root / "run.json").read_text())["override"] == "ovr"
    # the source install is untouched
    assert "runName                       Testing" in (fake_cfg.vspd_dir / "Programs" / "vSPDsettings.inc").read_text()


def test_prepare_run_no_override_and_overwrite(fake_cfg):
    gdx = [fake_cfg.runs_dir.parent / "data" / "Pricing_20250321.gdx"]
    run = prepare_run(fake_cfg, "r2", gdx)
    assert "vSPDinputOvrdData             ''" in (run.programs / "vSPDsettings.inc").read_text()
    with pytest.raises(FileExistsError):
        prepare_run(fake_cfg, "r2", gdx)
    prepare_run(fake_cfg, "r2", gdx, overwrite=True)


def test_pre_rtp_gdx_needs_vspd3_dir_and_uses_it(fake_cfg):
    fp = fake_cfg.runs_dir.parent / "data" / "FP_20200106_F.gdx"
    fp.write_bytes(b"gdx")
    with pytest.raises(ValueError, match="vspd3_dir"):
        prepare_run(fake_cfg, "r3", [fp])
    v3 = fake_cfg.vspd_dir.parent / "vspd3"
    shutil.copytree(fake_cfg.vspd_dir, v3)
    (v3 / "Programs" / "only_in_3.gms").write_text("x")
    cfg3 = dataclasses.replace(fake_cfg, vspd3_dir=v3)
    assert (prepare_run(cfg3, "r3", [fp], overwrite=True).programs / "only_in_3.gms").exists()  # r3 was staged
    assert not (prepare_run(cfg3, "r4", [fake_cfg.runs_dir.parent / "data" / "Pricing_20250321.gdx"]).programs / "only_in_3.gms").exists()
    with pytest.raises(ValueError, match="one run"):
        prepare_run(cfg3, "r5", [fp, fake_cfg.runs_dir.parent / "data" / "Pricing_20250321.gdx"])


def test_prepare_run_forces_spd_mode(fake_cfg):
    # an install left in DPS mode (as the vSPD 5.0.6 copy on the new PC was) still runs as SPD
    s = fake_cfg.vspd_dir / "Programs" / "vSPDsettings.inc"
    s.write_text(s.read_text().replace("opMode                          SPD", "opMode                          DPS"))
    gdx = [fake_cfg.runs_dir.parent / "data" / "Pricing_20250321.gdx"]
    out = (prepare_run(fake_cfg, "r4", gdx).programs / "vSPDsettings.inc").read_text()
    assert re.search(r"^\$setglobal opMode\s+SPD\s+! SPD for normal SPD run;", out, re.M)
    out = (prepare_run(fake_cfg, "r5", gdx, settings={"opMode": "DPS"}).programs / "vSPDsettings.inc").read_text()
    assert re.search(r"^\$setglobal opMode\s+DPS\s+!", out, re.M)


def test_stage_names_downloaded_inputs_and_install_fetches_them(fake_cfg, monkeypatch):
    from vspd_tools import run as run_mod

    store = fake_cfg.data_dir / "GDX" / "2025"
    store.mkdir(parents=True)
    (store / "Pricing_20250321.gdx").write_bytes(b"day")
    edited = fake_cfg.runs_dir.parent / "data" / "Pricing_20250321.gdx"
    r = run_mod.stage(fake_cfg, "s1", [store / "Pricing_20250321.gdx"], periods=["TP3"])
    assert not (r.root / "Input" / "Pricing_20250321.gdx").exists() and not r.programs.exists()
    assert run_mod.stage(fake_cfg, "s2", [edited]).root.joinpath("Input", "Pricing_20250321.gdx").read_bytes() == b"gdx"
    fetched = []
    monkeypatch.setattr("vspd_tools.emi.download", lambda day, d: fetched.append(day) or store / "Pricing_20250321.gdx")
    moved = fake_cfg.runs_dir.parent / "elsewhere"
    r.root.rename(moved)  # a run folder carried to another machine
    r = run_mod.install(fake_cfg, run_mod.Run.load(moved))
    assert [str(d) for d in fetched] == ["2025-03-21"] and (moved / "Input" / "Pricing_20250321.gdx").read_bytes() == b"day"
    assert (r.programs / "vSPDtpsToSolve.inc").read_text() == "/\nTP3\n/\n"
    assert "$setglobal runName                       s1" in (r.programs / "vSPDsettings.inc").read_text()


def test_config_needs_no_gams_or_vspd(tmp_path):
    (tmp_path / "vspd.toml").write_text(f"[paths]\ndata_dir = '{tmp_path}'\nruns_dir = '{tmp_path}'\n")
    cfg = Config.from_toml(tmp_path / "vspd.toml")
    assert cfg.gams_dir is None and not cfg.can_solve


def _fake_run(tmp_path, returncode=0):
    root = tmp_path / "r"
    for f in ["Programs/runvSPD.gms", "Input/x.gdx", "gams.log", "run.json"] + [
            f"Output/r/r_{rep}.csv" for rep in ("NodeResults_TP", "BranchResults_TP", "BusResults_TP")]:
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_text("x" * 10)
    (root / "run.json").write_text(json.dumps({"returncode": returncode}))
    return root


def test_prune_drops_the_vspd_copy_log_and_big_reports(tmp_path):
    from vspd_tools import prune

    root = _fake_run(tmp_path)
    assert prune(root) == 40
    left = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    assert left == ["Input/x.gdx", "Output/r/r_NodeResults_TP.csv", "run.json"]
    assert prune(root, inputs=True) == 10 and not (root / "Input").exists()


def test_prune_refuses_an_unfinished_run(tmp_path):
    from vspd_tools import prune

    with pytest.raises(ValueError, match="did not finish"):
        prune(_fake_run(tmp_path, returncode=None))
