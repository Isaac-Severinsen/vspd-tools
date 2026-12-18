# vspd-tools

[![ci](https://github.com/Isaac-Severinsen/vspd-tools/actions/workflows/ci.yml/badge.svg)](https://github.com/Isaac-Severinsen/vspd-tools/actions/workflows/ci.yml)

Python tools for counterfactual studies with [vSPD](https://github.com/ElectricityAuthority/vSPD),
the Electricity Authority's replica of SPD, New Zealand's electricity market clearing engine.
Describe a change to a real market day and solve it. The changes can be more load, a demand
response plant, a new generator, pumped storage, cheaper gas, or a new or upgraded line. Then
read the scenario against vSPD's solve of the same day unchanged.

```python
from vspd_tools import Config, Scenario, DispatchableDemand

cfg = Config.from_toml("vspd.toml")
base = Scenario("2025-08-22").run(cfg, "base")
dr = Scenario("2025-08-22").add(DispatchableDemand("EDN0331", [(20, 150)])).run(cfg, "dr")
dr.compare(base).load_cost()     # per trading period: what the day's load pays, base vs scenario
```

![100 MW of wind and 50 MW of geothermal added to 21 March 2025: prices and hydro storage against the base](docs/gallery/newgen_20250321.png)

**See the [gallery](docs/gallery.md)** for every example on a whole day: new load, demand
response bidding vs reacting to price, new generation, LNG, pumped hydro and transmission.

* **One API for every change.** Each change checks itself against the day's data (a misspelt
  node raises an error instead of being ignored by vSPD). Then the scenario uses vSPD's own
  override mechanism or edits a copy of the input GDX, whichever the change needs. vSPD's code
  and the original input files are never edited.
* **Results against a base.** Prices, load, generation, cost to load and lake storage, scenario
  against base.
* **Reading the output.** Binding constraints, which offers set the price, and hydro block
  dispatch. These also work on runs made without this package.
* **Days before real-time pricing too.** Days from 1 Nov 2022 run on vSPD 5.0.x. Earlier days run
  on vSPD 3.1.0 through the same API. The EMI archive goes back to 2009; days from 2020 to 2022 are
  tested. Input files are downloaded from the EA's EMI datasets as needed.
* **Set up anywhere, solve elsewhere.** Only the solve needs GAMS and vSPD. Prepare runs on a
  laptop, solve them on another PC with `vspd-tools solve`, and read the results back.
* **Reproducible runs.** Each run gets its own folder with a copy of vSPD's `Programs/`, its
  inputs, outputs, a GAMS log, and a manifest of the changes and settings.

## Install

You need:

* GAMS with CPLEX, and a licence able to compile vSPD (tested with GAMS 50.5);
* vSPD 5.0.x (tested with 5.0.6);
* optionally, vSPD 3.1.0, for days before 1 Nov 2022.

vSPD is published by the Electricity Authority and is not included here.

```
git clone https://github.com/Isaac-Severinsen/vspd-tools && cd vspd-tools
python -m venv .venv && .venv\Scripts\activate
pip install "gamsapi[transfer]==50.5.0" -e .[plots]   # gamsapi must match your GAMS version
copy vspd.toml.example vspd.toml                      # then set the paths in it
```

`vspd.toml` names your GAMS folder, your vSPD install(s), a folder for downloaded input files
(about 40 MB a day), and a folder for runs.

**No GAMS on this machine?** Scenarios can still be checked and prepared here, and solved on a PC
that has GAMS and vSPD with `vspd-tools solve`. Install `gamspy_base` (matching `gamsapi`) for
the GDX libraries; see [Laptop and solver PC](docs/remote.md).

## Documentation

| Page | What it covers |
|---|---|
| [Gallery](docs/gallery.md) | Charts from every example, each run on a whole day |
| [Examples](examples/README.md) | One runnable script per use case: industrial load, DR plants, Onslow, LNG, new generators, transmission, reading a day |
| [Scenarios and changes](docs/scenarios.md) | `Scenario`, every change, how results are compared with the base, lake storage, grid planning |
| [Reading the output](docs/analysis.md) | Binding constraints, price setters, block dispatch, forecast schedules |
| [Rebidding and demand response](docs/rebidding.md) | Solving a day period by period with rebidders; DR bidding vs reacting to price |
| [Days before 1 Nov 2022](docs/pre_rtp.md) | vSPD 3.1.0 and the old input format |
| [Laptop and solver PC](docs/remote.md) | Set up scenarios without GAMS or vSPD, solve them on another PC with `vspd-tools solve` |
| [Internals](docs/internals.md) | Lower-level functions and the package layout |
| [Other machines](docs/other_machines.md) | Installing without admin rights or internet; `setup_check.py`; long batches |
| [Contributing](CONTRIBUTING.md) | Development setup, tests, adding a change, house rules |
| [Changelog](CHANGELOG.md) | What changed in each version |

## Things to know

* **Always compare with a base.** vSPD reproduces final prices, but on its own a single
  scenario tells you little. Read the difference from vSPD's solve of the same unchanged day.
* **Big changes meet ramp limits.** vSPD starts each interval from what actually happened, so a
  large change made at once can be held back by a ramp constraint (e.g. on the HVDC) that a
  gradual change would not meet. `analysis.binding` shows these.
* **Since real-time pricing, a day is many cases.** A day holds mostly 5-minute RTD cases, plus
  PRSS cases. Results are per case; trading-period prices weight each case by the seconds it
  priced, as final pricing does.
* **A demand bid at a node removes that node's fixed load.** That is vSPD's rule.
  `DispatchableDemand` therefore puts its bid on a new pnode of its own.
* **vSPD sees one interval at a time.** It does not know about reservoirs, unit commitment or
  start-up costs. Lake storage is tracked after the solve. Rebidders can feed it back in.

## Tests

```
pytest -m "not solve and not network"   # unit tests: no GAMS needed (what GitHub CI runs)
pytest -m solve -n 4 --dist loadfile    # vSPD solves (needs GAMS and vspd.toml; a few minutes)
```

See [CONTRIBUTING](CONTRIBUTING.md) for the git hooks and test levels.

## Licence

MIT (see [LICENSE](LICENSE)). vSPD itself is published by the Electricity Authority and is not part
of this package. `tests/data/vSPDsettings.inc` is a copy of the vSPD 5.0.2 settings file, included as
a test fixture.
