# About this build

This documentation was built on **2026-12-22 06:12 UTC** from commit 81c43ad on branch main, for **nyms 0.0.74** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.74) is ahead of the latest release on PyPI (0.0.73): these docs describe unreleased code.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 81c43ad6b958cc2686e5d5ed4a9f14b224b1b033 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/nyms           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/nyms                                                                   |
| Run          | 50987525650                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 675431402c61295867709abed9dc60c345c1fa37 (in the history of the built commit) |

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

Latest release: 0.0.73, older than the documented version (0.0.74).

## Reproduce

```bash
git clone https://github.com/addaix/nyms && cd nyms
git checkout 81c43ad6b958cc2686e5d5ed4a9f14b224b1b033
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
