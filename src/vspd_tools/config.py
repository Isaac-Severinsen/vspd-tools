"""Machine-specific paths, kept in one TOML file (default ``vspd.toml``, or ``$VSPD_CONFIG``).

Paths are read once from this file rather than written into the code.  Only ``data_dir`` and
``runs_dir`` are required: a machine without GAMS or vSPD (a laptop) can still check scenarios,
prepare run folders and read results, and solves them on a machine that has both
(see ``docs/remote.md``).
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    data_dir: Path  # local GDX store: <data_dir>/GDX/<year>/<file>.gdx
    runs_dir: Path  # one sub-folder per run is created here
    gams_dir: Path | None = None  # GAMS system directory, e.g. C:/GAMS/50; needed to solve
    vspd_dir: Path | None = None  # pristine vSPD install (contains Programs/); only ever read; needed to solve
    vspd3_dir: Path | None = None  # vSPD 3.1.0 install, for days before 1 Nov 2022 (FP_*.gdx)

    @classmethod
    def from_toml(cls, path: str | Path | None = None) -> Config:
        with open(path or os.environ.get("VSPD_CONFIG") or "vspd.toml", "rb") as f:
            raw = tomllib.load(f)["paths"]
        return cls(**{k: Path(raw[k]) for k in ("gams_dir", "vspd_dir", "data_dir", "runs_dir", "vspd3_dir") if raw.get(k)})

    @property
    def gams_exe(self) -> Path:
        return Path(self.gams_dir or "") / "gams.exe"

    @property
    def can_solve(self) -> bool:
        """GAMS and vSPD are both here."""
        return self.gams_exe.is_file() and self.vspd_dir is not None and (Path(self.vspd_dir) / "Programs").is_dir()

    @property
    def gdx_dir(self) -> Path | None:
        """The GAMS system directory used to read and write GDX files: ``gams_dir`` if it is
        here, else ``gamspy_base``'s (``pip install gamspy_base``, no GAMS install needed)."""
        from .gdx import system_dir
        return system_dir(self.gams_dir)
