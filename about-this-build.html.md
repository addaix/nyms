# About this build

This documentation was built on **2026-12-21 22:59 UTC** from commit a484fb0 on branch main, for **nyms 0.0.63** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.63) is ahead of the latest release on PyPI (0.0.62): these docs describe unreleased code.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | a484fb05e4aad4cb8c099f6c65feefadcd903d97 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/nyms           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/nyms                                                                   |
| Run          | 50919713249                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 61568b9884585b53f77c541407c960c7c03d7dad (in the history of the built commit) |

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

Latest release: 0.0.62, older than the documented version (0.0.63).

## Reproduce

```bash
git clone https://github.com/addaix/nyms && cd nyms
git checkout a484fb05e4aad4cb8c099f6c65feefadcd903d97
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
