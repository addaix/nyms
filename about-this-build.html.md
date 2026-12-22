# About this build

This documentation was built on **2026-12-22 16:18 UTC** from commit 9dc0d73 on branch main, for **nyms 0.0.86** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.86) is behind the latest release on PyPI (0.0.87): `pip install nyms` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 9dc0d73f18dd32a547be0160c49af615db9d0880 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/nyms           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/nyms                                                                   |
| Run          | 51106342745                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 9dc0d73f18dd32a547be0160c49af615db9d0880 (in the history of the built commit) |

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

Latest release: 0.0.87, newer than the documented version (0.0.86).

## Reproduce

```bash
git clone https://github.com/addaix/nyms && cd nyms
git checkout 9dc0d73f18dd32a547be0160c49af615db9d0880
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
