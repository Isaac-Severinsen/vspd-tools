"""Machine-specific paths, kept in one TOML file (default ``vspd.toml``).

The legacy code hard-coded ``C:/GAMS/47``, ``C:/vSPD-5.0.2`` and ``H:/Isaac/...``
in several places; here they are read once from config.
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    gams_dir: Path  # GAMS system directory, e.g. C:/GAMS/50
    vspd_dir: Path  # pristine vSPD install (contains Programs/); only ever read
    data_dir: Path  # local GDX store: <data_dir>/GDX/<year>/<file>.gdx
    runs_dir: Path  # one sub-folder per run is created here
    vspd3_dir: Path | None = None  # vSPD 3.1.0 install, for days before 1 Nov 2022 (FP_*.gdx)

    @classmethod
    def from_toml(cls, path: str | Path = "vspd.toml") -> Config:
        with open(path, "rb") as f:
            raw = tomllib.load(f)["paths"]
        return cls(**{k: Path(raw[k]) for k in ("gams_dir", "vspd_dir", "data_dir", "runs_dir", "vspd3_dir") if k in raw})

    @property
    def gams_exe(self) -> Path:
        return self.gams_dir / "gams.exe"
