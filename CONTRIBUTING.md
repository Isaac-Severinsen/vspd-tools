# Contributing

## Setup

Follow the [install steps](README.md#install), but install the development extras and the git
hooks:

```
pip install "gamsapi[transfer]==50.5.0" -e .[dev,plots]
pre-commit install
```

Commit and push with the venv activated: the hooks run whatever `pytest` is on `PATH`.

## Tests

| Level | Marker | Needs | Runs |
|---|---|---|---|
| Unit: pure pandas on record tables | (none) | nothing | every commit (hook) and GitHub CI |
| GDX round trips | `gams` | GAMS libraries | every push (hook) |
| vSPD solves: a few trading periods of real days | `solve` | GAMS with CPLEX, `vspd.toml`; `vspd3_dir` for days before Nov 2022 | every push (hook) |
| Downloads | `network` | internet | locally |

```
pytest -m "not solve and not network"   # unit
pytest -m "solve or gams" -n 4 --dist loadfile   # what the push hook runs (a few minutes)
```

GitHub has no GAMS, so the push hook is where solves are checked. If a solve test fails, fix the
cause rather than pushing with `--no-verify`. The solve tests check behaviour, not just that a run
finishes:

* an unchanged scenario reproduces the base exactly;
* +X MW at a node gives +X MW of load there;
* the override route and the GDX route give the same prices;
* a zero-price generator never raises its node's price;
* the base dispatch equals SPD's published dispatch.

A new change gets a unit test of its records and a solve test of its effect.

## House rules

1. **Never edit vSPD's code.** Each run gets a copy of `Programs/`. Only the copies of the
   settings files (`vSPDsettings.inc`, `vSPDfileList.inc`, `vSPDtpsToSolve.inc`) are changed.
2. **Never modify an input GDX file.** GDX edits are written to a copy in the run's folder.
3. **Prices come from vSPD runs** (or the EA's published prices), never from reading a
   merit-order stack.
4. **Validate against vSPD.** The reference for a scenario is vSPD's solve of the same day
   unchanged, to within $0.01/MWh and 0.01 MW.
5. **Reproduce existing behaviour.** Where a result looks wrong, raise an issue explaining why
   rather than quietly changing it. `docs/legacy_audit.md` lists what the original notebook code
   did and the issues already flagged.
6. **Keep it small.** Short functions over branching ones, one change per commit with a message
   that says why.

## Adding a change

A change is a dataclass subclassing `Change` (`src/vspd_tools/changes.py`), with up to four
methods:

```python
@dataclass
class MyChange(Change):
    node: str
    mw: float

    def validate(self, inp):          # raise ValueError for errors; return a list of warnings
        ...
    def override_records(self, inp):  # {override symbol: records}, for vSPD's override route
        ...
    def needs_gdx(self, inp):         # True if edit_gdx changes the GDX copy
        ...
    def edit_gdx(self, c, inp):       # edit the loaded GDX copy in place; return warnings
        ...
```

Use the override route where vSPD's overrides can express the change (`vSPD_Overrides/howtoread.inc`
lists them). Edit the GDX for anything else: new plant, new bids, network changes. Write records
with 5.x symbol and label names (`i_dateTimeEnergyOffer`, `limitMW`); on days before Nov 2022,
`pre_rtp.py` translates them for vSPD 3.1.0. `Scenario` merges the records of all changes,
writes one override GDX and one edited GDX copy, and records everything in the run's
`scenario.json`.

Good examples to copy: `OfferChange` (override only), `DispatchableDemand` (GDX only),
`DemandChange` (both), and `PumpedHydro` (made of other changes).

## Layout

See [Internals](docs/internals.md#layout).
