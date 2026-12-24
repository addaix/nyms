# About this build

This documentation was built on **2026-12-24 14:12 UTC** from commit 377d3df on branch main, for **nyms 0.0.92** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.92) is behind the latest release on PyPI (0.0.93): `pip install nyms` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 377d3df370ccad8af46c6c0c1a2f6448f2a70fc6 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/nyms           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/nyms                                                                   |
| Run          | 51600676945                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 377d3df370ccad8af46c6c0c1a2f6448f2a70fc6 (in the history of the built commit) |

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

Latest release: 0.0.93, newer than the documented version (0.0.92).

## Reproduce

```bash
git clone https://github.com/addaix/nyms && cd nyms
git checkout 377d3df370ccad8af46c6c0c1a2f6448f2a70fc6
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
