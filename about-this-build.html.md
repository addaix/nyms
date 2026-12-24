# About this build

This documentation was built on **2026-12-24 14:28 UTC** from commit 6c7a393 on branch main, for **nyms 0.0.93** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.93) is behind the latest release on PyPI (0.0.94): `pip install nyms` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 6c7a393285ff63d9b222166dcf908dc5df33738f |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/nyms           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/nyms                                                                   |
| Run          | 51603528847                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 6c7a393285ff63d9b222166dcf908dc5df33738f (in the history of the built commit) |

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

Latest release: 0.0.94, newer than the documented version (0.0.93).

## Reproduce

```bash
git clone https://github.com/addaix/nyms && cd nyms
git checkout 6c7a393285ff63d9b222166dcf908dc5df33738f
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
