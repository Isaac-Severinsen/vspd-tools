import os
from pathlib import Path

import pytest

DATA = Path(__file__).parent / "data"


@pytest.fixture
def settings_text() -> str:
    """vSPDsettings.inc as shipped with vSPD 5.0.2."""
    return (DATA / "vSPDsettings.inc").read_text()


@pytest.fixture(scope="session")
def cfg():
    """Real configuration for GAMS-dependent tests: VSPD_CONFIG, else vspd.toml in the repo root."""
    from vspd_tools import Config

    path = os.environ.get("VSPD_CONFIG") or Path(__file__).parents[1] / "vspd.toml"
    if not Path(path).exists():
        pytest.skip("no vspd.toml (set VSPD_CONFIG=path/to/vspd.toml)")
    return Config.from_toml(path)
