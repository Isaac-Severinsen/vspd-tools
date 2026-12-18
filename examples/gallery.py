"""Run every example on its whole default day, a few at once, and copy the charts to docs/gallery/.

    python examples/gallery.py [--workers 4] [--config vspd.toml]

Takes about an hour on a 12-core PC.  Solve the base days first (the examples share them):
``vspd-tools solve`` on folders made by ``Scenario(day).prepare(cfg, "base_<YYYYMMDD>")``,
or let the first example of each day make it.  Each example's printed output goes to
<runs_dir>/gallery_<example>.txt.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from vspd_tools import Config

HERE = Path(__file__).parent
OUT = HERE.parent / "docs" / "gallery"
# example, its arguments, the charts it writes (in runs_dir)
EXAMPLES = [
    ("industrial_load", [], ["load_EDN0331_20250321.png"]),
    ("dr_plant", ["2025-05-19"], ["drplant_EDN0331_20250519.png"]),  # prices cross its $150 strike
    ("new_generator", [], ["newgen_20250321.png"]),
    ("lng", [], ["lng_50_20250822.png"]),
    ("onslow", [], ["onslow_20251019.png"]),
    ("transmission", [], ["grid_upgrade_20231101.png"]),
    ("market_output", [], []),
    ("dr_comparison", [], ["dr_20231101.png"]),
]


def run(example: str, args: list[str], cfg: Config, config: str) -> tuple[str, int]:
    p = subprocess.run([sys.executable, str(HERE / f"{example}.py"), *args, "--config", config],
                       capture_output=True, text=True, cwd=HERE.parent)
    (Path(cfg.runs_dir) / f"gallery_{example}.txt").write_text(p.stdout + p.stderr)
    return example, p.returncode


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--config", default="vspd.toml")
    a = ap.parse_args()
    cfg = Config.from_toml(a.config)
    OUT.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(a.workers) as pool:
        for ex, rc in pool.map(lambda e: run(e[0], e[1], cfg, str(Path(a.config).resolve())), EXAMPLES):
            print(f"{ex}: {'ok' if rc == 0 else f'FAILED ({rc}), see gallery_{ex}.txt in runs_dir'}")
    for _, _, charts in EXAMPLES:
        for pattern in charts:
            for p in Path(cfg.runs_dir).glob(pattern):
                shutil.copy2(p, OUT / p.name)
                print("chart:", OUT / p.name)


if __name__ == "__main__":
    main()
