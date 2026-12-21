# About this build

This documentation was built on **2026-12-21 22:37 UTC** from commit 0baa517 on branch main, for **nyms 0.0.61** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.61) is behind the latest release on PyPI (0.0.62): `pip install nyms` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 0baa517268392c25e5ade988bf070ded79a71db9 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/nyms           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/nyms                                                                   |
| Run          | 50915937752                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 0baa517268392c25e5ade988bf070ded79a71db9 (in the history of the built commit) |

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

Latest release: 0.0.62, newer than the documented version (0.0.61).

## Reproduce

```bash
git clone https://github.com/addaix/nyms && cd nyms
git checkout 0baa517268392c25e5ade988bf070ded79a71db9
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
