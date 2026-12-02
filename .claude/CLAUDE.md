# nyms: agent map

Seams (one keyword argument each, ADR 0001, 0006): `detectors` and `post_detectors` (the detector seam: regex/checksum/gazetteer by default; model detectors in `nyms/model_detect.py`: Claude via `aix.claude_cli`, local Ollama, Jev; named combinations in `nyms/detection.py`), `policy` (default preset), `strategy` (`Counter`, `[PERSON_1]`; `KeyedHash`, `##PERSON_3f9a1c2b7d##`), `store` (`dol.JsonFiles` under the user data dir), `key` (env var, key file). Per-project choices: `nyms/settings.py` (`nyms configure`). Functions other programs call: `nyms/text.py` (`pseudonymise_text(s)`, `reidentify_text`, `restore`). Surfaces built: Python facade, CLI (`cw` over `nyms/tools.py`), shipped skill. Not built: MCP, HTTP. Measurement: `misc/eval/detectors.py` (FN/FP per detection set-up), `misc/eval/roundtrip.py` (surrogate forms through LLMs).

Dev skill: `nyms-dev-deidentification` (`skills/`), the index to `docs/research/` and `docs/adr/`. Shipped skill: `nyms` (`nyms/data/skills/`). Both are linked from `.claude/skills/`.

Rules: say pseudonymise, never anonymise. Fixtures are synthetic; no real data in this public repo. Never relax the leakage, round-trip, consistency and prefix-safety tests. A new detector needs a taxonomy entry, a fixture value and an `expected.json` line.
