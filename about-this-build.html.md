# About this build

This documentation was built on **2026-12-22 02:44 UTC** from commit 00e7bbb on branch main, for **nyms 0.0.69** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.69) is behind the latest release on PyPI (0.0.70): `pip install nyms` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 00e7bbb95a034dd320764a96b019a7d959c1834c |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/nyms           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/nyms                                                                   |
| Run          | 50956190580                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 00e7bbb95a034dd320764a96b019a7d959c1834c (in the history of the built commit) |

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

Latest release: 0.0.70, newer than the documented version (0.0.69).

## Reproduce

```bash
git clone https://github.com/addaix/nyms && cd nyms
git checkout 00e7bbb95a034dd320764a96b019a7d959c1834c
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
