# About this build

This documentation was built on **2026-12-22 07:15 UTC** from commit 85aa0cb on branch main, for **nyms 0.0.74** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.74) is behind the latest release on PyPI (0.0.75): `pip install nyms` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 85aa0cbb05b33f5e878336219ff2761b2c1be995 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/nyms           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/nyms                                                                   |
| Run          | 50997838290                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 85aa0cbb05b33f5e878336219ff2761b2c1be995 (in the history of the built commit) |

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

Latest release: 0.0.75, newer than the documented version (0.0.74).

## Reproduce

```bash
git clone https://github.com/addaix/nyms && cd nyms
git checkout 85aa0cbb05b33f5e878336219ff2761b2c1be995
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
