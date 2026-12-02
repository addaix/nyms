# ADR 0006: model detectors at the detector seam, the keyed-hash surrogate, one function per direction

*2026-12-02 · status: accepted · research: [detectors-measured-2026-12-02](../research/detectors-measured-2026-12-02.md), [detection-libraries-and-methods](../research/detection-libraries-and-methods.md), [surrogate-roundtrip-2026-11-24](../research/surrogate-roundtrip-2026-11-24.md) · extends ADR 0003 and ADR 0004*

## Context

ADR 0003 left the model-based pass as a seam (`post_detectors`) with nothing behind it. Three kinds of model were wanted behind the detector seam, each usable alone or after the deterministic pass: Claude through a Claude Code subscription, a local model with structured output, and Jev (TypeSafe's hosted decision model). Pipelines that keep pseudonymised copies of messages, and agents that send text to a model, also wanted a delimited keyed-hash token (`##<hash>##`) with a table, restorable by a plain find-and-replace, and a text-in, text-out function per direction that they can call with only a project name.

## Decision

**Detectors.** A model detector is an ordinary detector (`text -> list[Span]`), so it goes in either slot: `detectors` (it sees the original) or `post_detectors` (it sees text the first slot already pseudonymised, so it never sees what the deterministic pass caught).

- `ModelDetector(complete)`: a generative model returns the sensitive substrings and their types as JSON; nyms finds them in the text (`locate`: exact, then case- and space-tolerant, word-bounded; a substring found nowhere is dropped; echoed placeholders are ignored). Models are good at copying and bad at offsets, so offsets are never asked for. The backend is a callable `(system, user, schema) -> str`: `claude_complete` (through `aix.claude_cli`, the fleet's isolated `claude -p` call; optional extra `nyms[claude]`) and `ollama_complete` (Ollama `/api/chat`, the JSON schema as `format`, stdlib only). Long text is cut into chunks of about 6,000 characters; the Claude backend sends four at once.
- `JevDetector`: Jev writes no text, so it judges candidates (every deterministic span at any score, capitalised word sequences, @handles, long numbers), one Choice question per candidate, 48 per request. Its recall is bounded by the candidates: it cannot produce a whole address.
- Model types are taxonomy types; a new one, `ID_NUMBER` (tier 1), covers the identifiers a model reports without a national scheme (customer, passport, medical record numbers).
- A model failure raises `DeidentificationError` and returns nothing partial: a silent miss is a leak. Messages never quote the text.
- In stage 2, a kept URL shields its inside (a name inside a link is not replaced, so links survive); no other kept type does, so a model's whole-address span wins over a kept postcode.
- `nyms.detection` names the set-ups as `"<first>[+<then>...]"` over a registry (`deterministic`, `claude`, `local`, `jev`): `deterministic+claude` means the regex pass, then Claude on its output. A new backend is one registry entry.
- The library default stays `deterministic`: the package must not call a network service unless asked.

**Surrogate.** `KeyedHash(key)` issues `##PERSON_3f9a1c2b7d##`: HMAC-SHA-256 of the *normalised* value under the project key, ten hex characters (lengthened on a collision), the type in clear by default (`template="##{digest}##"` drops it). The key is the secret salt; an unkeyed or public-salt hash of a phone number is undone by enumeration, so there is still no unkeyed option. Properties: deterministic across processes and machines that share the key (a search can compute a token without the table: `learn=False`), unique as a substring (so `nyms.text.restore(text, table)` is a plain one-pass find-and-replace), and recognisable by shape (`HASH_TOKEN_RE`), so a token issued elsewhere is never re-detected. The tolerant re-identifier accepts lost or extra `#`, case changes and the bare `TYPE_digest`. `Counter` stays the library default: in the round-trip measurement, models kept more `[PERSON_1]` tokens in summaries than `##…##` tokens (with no instruction, 26% against 0%; with one instruction sentence, 77% against 66%). Neither form was corrupted beyond what the matcher restores.

**Per-project settings and the fleet-facing functions.** `nyms.settings` stores a project's detection, strategy, policy, encryption and model names in `~/.config/nyms/projects/<project>.json` (`nyms configure`). `nyms.text` is the text-in, text-out surface: `pseudonymise_text`, `pseudonymise_texts` (a batch joined with a separator, so a model pass costs one call per chunk rather than one per message), `reidentify_text`, `restore`, `table`, `unmatched_tokens`, and `MODEL_INSTRUCTION`, the sentence that keeps models copying tokens. `learn=False` computes surrogates without writing; `detection=` overrides the project's detection for one call (an agent inside a time budget uses `"deterministic"`).

## Measured (summary; the report has the method and per-type numbers)

On 52 synthetic e-mail and chat messages (96 sensitive occurrences) and 60 rows of Gretel's synthetic PII set (216), under `Policy.identifiers()`:

| detection | recall (comms) | recall (Gretel) | precision (comms / Gretel) | what a model sees |
|---|---|---|---|---|
| `deterministic` | 0.427 | 0.278 | 0.984 / 0.512 | nothing |
| `claude` (Haiku) | 0.990 | 0.991 | 1.000 / 0.981 | the original |
| `deterministic+claude` | 0.969 | 0.968 | 0.991 / 0.756 | what the regex pass left |
| `local` (qwen3.6 35B-A3B) | 0.958 | see report | 1.000 / see report | nothing leaves the machine |
| `jev` | 0.875 | 0.829 | 0.972 / 0.765 | the original (TypeSafe, US) |
| `deterministic+jev` | 0.865 | 0.819 | 0.965 / 0.674 | what the regex pass left |

## Consequences

- A project that pseudonymises before it stores, and before every model call, picks `deterministic+claude` when one model view of the residue is acceptable: credentials, e-mail addresses, phone numbers and account numbers caught by the regex pass never reach the model, and recall is within two to three points of Claude alone. The points lost are mostly policy (a postcode and town kept beside a replaced street; a surname inside a kept organisation name), plus title-cased headings the deterministic name heuristic over-replaces. `local` is the choice when nothing may leave the machine, at four seconds per message on an M1 Max.
- The deterministic pass alone is not enough for chat-style text (43% recall here): it was built for Danish legal letters with known parties. It stays the fast path for calls inside a time budget, where known values from the project's table carry most of the weight.
- Measurements are on synthetic text; the comms set was written by a model of the same family as the Claude detector, which is why the independent Gretel set is reported beside it. Danish is thin in both sets.
