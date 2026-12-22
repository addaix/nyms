# About this build

This documentation was built on **2026-12-22 04:53 UTC** from commit 1e08b31 on branch main, for **nyms 0.0.71** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 1e08b31b65d0b52048d0dc38b12d5fb71a32523c |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/nyms           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/nyms                                                                   |
| Run          | 50975554459                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 1e08b31b65d0b52048d0dc38b12d5fb71a32523c (in the history of the built commit) |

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

Latest release: 0.0.71, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/addaix/nyms && cd nyms
git checkout 1e08b31b65d0b52048d0dc38b12d5fb71a32523c
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
