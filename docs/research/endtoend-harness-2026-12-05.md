# End-to-end harness: local pseudonymisation, cloud reasoning (nyms#31)

`misc/eval/endtoend.py` runs synthetic documents (the three fixtures in `tests/fixtures` and the 52 comms messages in `misc/eval/data`) through pseudonymise, a cloud-model task and `reidentify`, and scores each task against the same task on the original text, with the date shift on (`Policy.narrative()`) and off (dates replaced by a token).

**What was run here.** Only the offline path, with the built-in *fake* cloud model (a rule-based stand-in: summary = first two sentences, deadlines = the dates it reads, reply = a greeting plus a copy). `python misc/eval/endtoend.py` gave, on 54 documents:

| policy | summary | deadlines | reply | kept_names | leaks | unmatched |
|---|---|---|---|---|---|---|
| shift | 0.992 | 0.963 | 0.982 | 0.932 | 0 | 0 |
| token | 0.992 | 0.907 | 0.982 | 0.932 | 0 | 0 |

This shows the plumbing round-trips (no original reached the model, no token was left unmatched) and that moving dates back recovers deadlines better than tokenising them, for a model that copies what it reads. It is a ceiling, not a measurement of any real model: a real model paraphrases, reorders and invents, which is what the scores are for.

**A real model (2026-12-10).** `python misc/eval/endtoend.py --cloud aix:claude-cli/haiku --limit 20` (Claude Haiku through the Claude Code CLI on a subscription, no API key; the first 20 documents: the three fixtures and 17 comms messages; 240 calls, about 15 minutes), deterministic detection:

| policy | summary | deadlines | reply | kept_names | leaks | unmatched | documents |
|---|---|---|---|---|---|---|---|
| shift | 0.639 | 0.9 | 0.533 | 0.842 | 0 | 0 | 20 |
| token | 0.656 | 1.0 | 0.52 | 0.85 | 0 | 0 | 20 |

The same run with a local detection model added (`--detection deterministic+local`, Ollama's `qwen3.6:35b-a3b-coding`, the nyms default):

| policy | summary | deadlines | reply | kept_names | leaks | unmatched | documents |
|---|---|---|---|---|---|---|---|
| shift | 0.57 | 0.9 | 0.533 | 0.911 | 0 | 0 | 20 |
| token | 0.574 | 1.0 | 0.501 | 0.794 | 0 | 0 | 20 |

What it says:

- **Nothing leaked and nothing was left unrestored**, in either run and under either policy: no original value reached the model, and every token the model wrote back was put back by `reidentify`.
- **The model keeps the people.** A reply drafted on the pseudonymised text still addresses about 85% of the names the original's reply addresses, against 93% for the copying fake (79% to 91% with the local detector, which masks more and so leaves the model more tokens to carry through).
- **Summary and reply scores are not a loss measure on their own.** They compare two free-text answers of a model that words the same answer differently each time; the floor (the same task run twice on the original text) was not measured, so 0.64 and 0.53 are upper-bounded by that noise, not by pseudonymisation. The two policies are within noise of each other on both.
- **Dates: tokens did as well as shifted dates here** (1.0 against 0.9). With 20 documents, a 0.1 difference is one or two documents; the fake's opposite result (shift better) holds for a model that copies, and this run does not settle it for a model that rewrites dates.

**Not run yet.** The full 54 documents, and a measured noise floor to read the summary and reply scores against. The harness has the floor since nyms#31's second PR: `--floor` adds a `floor` row (each task asked a second time on the original text, scored against the first), and the answers on the original text are asked once per document and task rather than once per policy. The run is `python misc/eval/endtoend.py --cloud aix:claude-cli/haiku --floor --out <file>`: about 650 model calls (54 documents, 3 tasks, 2 policies, the original and the floor).

The harness needed one fix to reach a real model: it points `HOME` at a temporary folder so nyms touches no user data, and that also hid the Claude Code CLI's login; the cloud backend now runs each call with the environment it was created in.

**Scores** are deterministic (content-word F1 for summaries and replies, set F1 over parsed dates for deadlines, the fraction of person names a reply still addresses), so a later run is comparable.
