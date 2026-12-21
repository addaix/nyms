# About this build

This documentation was built on **2026-12-21 00:14 UTC** from commit 8e976a2 on branch main, for **nyms 0.0.51** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 8e976a2fbbf7adc5a4f8a24db614f0c4d9e9d982 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/nyms           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/nyms                                                                   |
| Run          | 50699303748                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 8e976a2fbbf7adc5a4f8a24db614f0c4d9e9d982 (in the history of the built commit) |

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

Latest release: 0.0.51, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/addaix/nyms && cd nyms
git checkout 8e976a2fbbf7adc5a4f8a24db614f0c4d9e9d982
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
