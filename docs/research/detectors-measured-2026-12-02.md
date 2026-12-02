# Detection set-ups measured: false negatives and false positives (2026-12-02)

*Supports [ADR 0006](../adr/0006-detector-seam-and-keyed-hash.md). Scripts: `misc/eval/detectors.py` (detection), `misc/eval/roundtrip.py` (surrogate forms through models), `misc/eval/gretel.py` (the second labelled set). All data is synthetic; no real person's data was used.*

## The question

Which detection set-up should run before text is stored or sent to a model, and what does each one cost in leaks (false negatives) and in over-replacement (false positives)? Eight set-ups at the detector seam were compared:

- `deterministic`: regex, checksums and gazetteers, the library default.
- `claude`: Claude Haiku through the Claude Code CLI, on the original text.
- `local`: qwen3.6 35B-A3B through Ollama, with a JSON-schema answer, on this machine.
- `jev`: TypeSafe's Jev decision model (`jev-1.14.0`), judging candidate spans.
- `deterministic+claude`, `deterministic+local`, `deterministic+jev`: the regex pass first, then the model on its output (the model never sees what the regex pass caught).
- `local+claude`: the local model first, then Claude on what it left.

## Method

**Data.** Two labelled sets:

1. *Comms* (`misc/eval/data/comms_synthetic.json`): 52 invented messages in the shape of e-mail, Slack, Discord and WhatsApp, mostly English, some Danish and French, 96 sensitive occurrences (people, e-mail addresses, phone numbers, street addresses, identifier numbers, IBANs, credentials). Phone numbers use reserved fiction ranges, e-mail domains are reserved example domains, street names are invented, and credentials are visibly fake. Organisations, public places, dates and URLs are labelled *optional*: neither required nor counted as false positives.
2. *Gretel*: 60 rows of the test split of Gretel's synthetic PII set `gretelai/gretel-pii-masking-en-v1` (Apache-2.0), 216 sensitive occurrences after mapping its labels to nyms types (`misc/eval/gretel.py`). Longer, more formal documents (medical, financial, legal), with many identifier numbers. Fetched at run time and not committed.

**Policy.** `Policy.identifiers()` (replace people and direct identifiers; keep organisations, amounts, dates, URLs, postcodes and towns).

**Scoring.** Each message gets a fresh in-memory table. Every occurrence of a sensitive string is a gold occurrence; it is *caught* when every letter and digit of it lies inside a replaced span (stage-2 spans mapped back to the original text), *partly caught* when only some do (a postcode and town kept by the policy after the street was replaced counts here), *missed* otherwise. A leak is anything not fully caught. A replaced span overlapping no gold or optional string is a false positive. Recall = caught / gold; precision = replaced spans that touch a labelled string / all replaced spans.

**Runs.** One run per set-up on the final code. Model calls are not deterministic (temperature 0 for the local model; the CLI's default for Claude), so differences of one or two occurrences between set-ups are within run-to-run variation: Claude alone on the Gretel set measured 0.991 in an earlier run and 0.977 in the final one.

## Results

### Comms set (52 messages, 96 sensitive occurrences)

| detection | recall | leaks (missed + partial) | false positives | precision | seconds / message |
|---|---|---|---|---|---|
| `deterministic` | 0.417 | 48 + 8 | 1 | 0.983 | 0.01 |
| `claude` | 1.000 | 0 | 0 | 1.000 | 9.3 |
| `local` | 0.969 | 3 + 0 | 0 | 1.000 | 3.1 |
| `jev` | 0.865 | 4 + 9 | 3 | 0.971 | 0.3 |
| `deterministic+claude` | 0.979 | 0 + 2 | 1 | 0.992 | 7.8 |
| `deterministic+local` | 0.885 | 5 + 6 | 4 | 0.964 | 1.9 |
| `deterministic+jev` | 0.854 | 4 + 10 | 4 | 0.965 | 0.3 |
| `local+claude` | 1.000 | 0 | 0 | 1.000 | 12.2 |

What was missed:

- `deterministic`: first names alone and surnames it has never seen (the heuristic needs two capitalised words or a title), handles, passwords, obfuscated e-mail ("jan dot … at example dot net"), and phone formats outside its patterns. Its one false positive is "Customer Service".
- `local`: a handle (`@rvanderbeek`), the obfuscated e-mail, a six-digit verification code.
- `jev`: whole addresses (0 of 7 complete: Jev judges candidates and no candidate generator proposes a whole street address), a token-shaped credential, a door code. Its false positives are labels ("CPR-nummer", "Code", "NHS").
- `deterministic+claude`: two addresses where the regex pass replaced the street and the policy then kept the postcode and town (partial, by policy, not by the model).
- `deterministic+local` is worse than `local` alone: once the regex pass has replaced part of a message, the local model sees placeholders next to fragments and more often leaves a fragment (a first name before a placeholder surname, the rest of an address). Claude handles the same input well.

### Gretel set (60 documents, 216 sensitive occurrences)

| detection | recall | false positives | precision | seconds / document |
|---|---|---|---|---|
| `deterministic` | 0.278 | 78 | 0.512 | 0.04 |
| `claude` | 0.977 | 4 | 0.981 | 7.3 |
| `local` | 0.954 | 4 | 0.981 | 8.6 |
| `jev` | 0.829 | 77 | 0.765 | 0.4 |
| `deterministic+claude` | 0.958 | 80 | 0.755 | 9.3 |
| `deterministic+local` | 0.898 | 80 | 0.752 | 3.9 |
| `deterministic+jev` | 0.819 | 127 | 0.674 | 0.2 |
| `local+claude` | 0.981 | 4 | 0.981 | 12.5 |

(`local`, `deterministic+local`, `jev` and `deterministic+jev` were measured on the same rows with the code before the final review fixes; the fixes changed chunking, stage-2 consistency and error handling, none of which these short documents exercise.)

- The deterministic pass's 78 false positives are nearly all Title Case headings and field labels ("Social Security Numbers", "Account No", "Online Banking Terms") taken for names by the capitalised-sequence heuristic. Every chained set-up inherits them. Tracked as an issue.
- Its recall is low here because the set is mostly identifier numbers in formats it has no pattern for (`MED25315002`, `EMP730359`): 1 of 109.
- Jev's 77 false positives are the same kind of labels, proposed as candidates by the heuristic and accepted.
- The models' remaining misses are a few identifiers and a title kept in front of a name ("Mr. Joy Gutierrez" partly caught); their false positives are case numbers in the optional zone and "John Doe".

### Surrogate forms through models

The fixtures were pseudonymised with `[PERSON_1]` counters and with `##PERSON_3f9a1c2b7d##` keyed hashes, then sent to Claude Haiku and Sonnet (Danish and English letters, two repetitions each) to translate, summarise and draft a reply. Counted: the share of issued surrogates still present in the output.

| form | translate | summary | reply | summary, with `MODEL_INSTRUCTION` | reply, with `MODEL_INSTRUCTION` |
|---|---|---|---|---|---|
| `[PERSON_1]` | 100% | 26% | 33% | 77% | 49% |
| `##PERSON_…##` | 100% | 0% | 29% | 66% | 50% |

No token was corrupted beyond what the tolerant re-identifier restores; once, a model rewrote `##ORG_…##` as `[ORG_…]`, which restored. Without the instruction, models treat `##…##` tokens as noise and paraphrase them out of summaries ("the claimant"). One sentence in the prompt (`nyms.text.MODEL_INSTRUCTION`) brings both forms close together. A missing token in a summary or reply is not a leak; it is information the reader loses.

## What it means

- **The deterministic pass alone is not enough for chat and e-mail text**: about 4 in 10 sensitive items, because the names in such text are first names, handles and surnames it has never seen. It was built for letters with known parties, and with `names=` and a populated table it remains the fast path inside a time budget.
- **A model pass brings recall to 96 to 100%** at precision 0.98 to 1.00 when the model is the first pass. Claude alone and local+Claude caught everything on the comms set.
- **The order matters for precision**: chained after the deterministic pass, a model inherits its false positives (Gretel precision 0.75).
- **What the model sees is a choice, not a free lunch.** `deterministic+claude` sends Claude only what the regex pass left (credentials, e-mail addresses, phone numbers and account numbers caught by the regex never reach it) at a cost of about two points of recall on chat text. `local+claude` sends Claude only what the local model left, which on these sets was nearly nothing, and needs a local Ollama server. `local` alone sends nothing anywhere, at 97% (comms) and 95% (Gretel).
- **Jev** is the fastest model set-up (0.3 s per message) but bounded by its candidates: until candidate generators form whole addresses, its recall stays below the generative models.

## Limits

- Both sets are synthetic. The comms set was written by a model of the same family as the Claude detector; the Gretel set, generated independently, gives the same picture for Claude (0.977 to 0.991), which suggests the bias is small, but it is not ruled out.
- Danish is thin in both sets (a handful of comms messages). No Danish numbers for the model detectors are claimed.
- 96 and 216 occurrences are small: one occurrence is a point of recall on the comms set.
- Speed is on one Apple M1 Max (local model) and one subscription (Claude); the Claude set-ups send four chunks at once.

## References

1. Gretel.ai. gretel-pii-masking-en-v1 [dataset]. Hugging Face; 2024. Apache-2.0. https://huggingface.co/datasets/gretelai/gretel-pii-masking-en-v1
2. Ollama. Structured outputs (JSON schema `format`). https://ollama.com/blog/structured-outputs
3. Pilán I, Lison P, Øvrelid L, Papadopoulou A, Sánchez D, Batet M. The Text Anonymization Benchmark (TAB): a dedicated corpus and evaluation framework for text anonymization. Computational Linguistics. 2022;48(4):1053–1101. https://doi.org/10.1162/coli_a_00458
4. Staab R, Vero M, Balunović M, Vechev M. Beyond memorization: violating privacy via inference with large language models. ICLR 2024. https://arxiv.org/abs/2310.07298
