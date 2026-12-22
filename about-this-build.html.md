# About this build

This documentation was built on **2026-12-22 01:18 UTC** from commit 02b0904 on branch main, for **nyms 0.0.65** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 02b0904ae7c247f0bfb2d4927730c327010e2301 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/nyms           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/nyms                                                                   |
| Run          | 50942991506                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 02b0904ae7c247f0bfb2d4927730c327010e2301 (in the history of the built commit) |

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

Latest release: 0.0.65, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/addaix/nyms && cd nyms
git checkout 02b0904ae7c247f0bfb2d4927730c327010e2301
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
