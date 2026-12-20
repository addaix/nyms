# About this build

This documentation was built on **2026-12-20 23:20 UTC** from commit cc3f19c on branch main, for **nyms 0.0.47** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.47) is behind the latest release on PyPI (0.0.48): `pip install nyms` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | cc3f19c264bc59b605edf926666741fa8a2efebb |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/nyms           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/nyms                                                                   |
| Run          | 50693824625                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | cc3f19c264bc59b605edf926666741fa8a2efebb (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.26  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                                         |
|---------------|-----------------------------------------|
| theme         | auto (Sphinx theme pydata_sphinx_theme) |
| accent        | #7f4b00                                 |
| api_generator | autosummary                             |
| ignore        | tests/, scrap/, examples/               |
| agent_outputs | true                                    |
| aggregates    | md                                      |
| ai_artifacts  | true                                    |

## Package on PyPI

Latest release: 0.0.48, newer than the documented version (0.0.47).

## Reproduce

```bash
git clone https://github.com/addaix/nyms && cd nyms
git checkout cc3f19c264bc59b605edf926666741fa8a2efebb
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
