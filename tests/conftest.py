import os
from pathlib import Path

import pytest

DATA = Path(__file__).parent / "data"


@pytest.fixture
def settings_text() -> str:
    """vSPDsettings.inc as shipped with vSPD 5.0.2."""
    return (DATA / "vSPDsettings.inc").read_text()


@pytest.fixture
def cfg():
    """Real configuration for GAMS-dependent tests (set VSPD_CONFIG=path/to/vspd.toml)."""
    from vspd_tools import Config

    path = os.environ.get("VSPD_CONFIG")
    if not path:
        pytest.skip("VSPD_CONFIG not set")
    return Config.from_toml(path)
