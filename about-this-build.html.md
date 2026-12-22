# About this build

This documentation was built on **2026-12-22 14:28 UTC** from commit 3024ae9 on branch main, for **nyms 0.0.82** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.82) is behind the latest release on PyPI (0.0.83): `pip install nyms` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 3024ae90e214a270c967a106c953e9c985d19712 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/nyms           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/nyms                                                                   |
| Run          | 51081789199                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 3024ae90e214a270c967a106c953e9c985d19712 (in the history of the built commit) |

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

Latest release: 0.0.83, newer than the documented version (0.0.82).

## Reproduce

```bash
git clone https://github.com/addaix/nyms && cd nyms
git checkout 3024ae90e214a270c967a106c953e9c985d19712
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
