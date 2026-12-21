# About this build

This documentation was built on **2026-12-21 00:18 UTC** from commit 659bdeb on branch main, for **nyms 0.0.53** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.53) is ahead of the latest release on PyPI (0.0.52): these docs describe unreleased code.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 659bdeb449bb9b3357bf20fad1a78822f3ec8fd5 |
| Branch              | main                                     |
| Tags at this commit | 0.0.53                                   |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/nyms           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/nyms                                                                   |
| Run          | 50699676308                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | e016b4122f2f57cb342ee58e68ce0eaf529bc499 (in the history of the built commit) |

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

Latest release: 0.0.52, older than the documented version (0.0.53).

## Reproduce

```bash
git clone https://github.com/addaix/nyms && cd nyms
git checkout 659bdeb449bb9b3357bf20fad1a78822f3ec8fd5
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
