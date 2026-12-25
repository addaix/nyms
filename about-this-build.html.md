# About this build

This documentation was built on **2026-12-25 05:21 UTC** from commit b6566f2 on branch main, for **nyms 0.0.97** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.97) is behind the latest release on PyPI (0.0.98): `pip install nyms` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | b6566f211c8fc2d2c3a34ac6397892755061d35e |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/nyms           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/nyms                                                                   |
| Run          | 51729708858                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | b6566f211c8fc2d2c3a34ac6397892755061d35e (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.32  |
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

Latest release: 0.0.98, newer than the documented version (0.0.97).

## Reproduce

```bash
git clone https://github.com/addaix/nyms && cd nyms
git checkout b6566f211c8fc2d2c3a34ac6397892755061d35e
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
