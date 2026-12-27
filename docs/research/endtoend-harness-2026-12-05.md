# End-to-end harness: local pseudonymisation, cloud reasoning (nyms#31)

`misc/eval/endtoend.py` runs synthetic documents (the two fixtures in `tests/fixtures` and the comms messages in `misc/eval/data`, 57 today) through pseudonymise, a cloud-model task and `reidentify`, and scores each task against the same task on the original text, with the date shift on (`Policy.narrative()`) and off (dates replaced by a token).

**The offline path**, with the built-in *fake* cloud model (a rule-based stand-in: summary = first two sentences, deadlines = the dates it reads, reply = a greeting plus a copy). `python misc/eval/endtoend.py` gave, on the 54 documents of early December:

| policy | summary | deadlines | reply | kept_names | leaks | unmatched |
|---|---|---|---|---|---|---|
| shift | 0.992 | 0.963 | 0.982 | 0.932 | 0 | 0 |
| token | 0.992 | 0.907 | 0.982 | 0.932 | 0 | 0 |

This shows the plumbing round-trips (no value nyms replaced was still in the text sent, no token was left unmatched) and that moving dates back recovers deadlines better than tokenising them, for a model that copies what it reads. It is a ceiling, not a measurement of any real model: a real model paraphrases, reorders and invents, which is what the scores are for.

**The full run, with its noise floor (2026-12-27).** Claude Haiku (the `haiku` alias of the Claude Code CLI, Haiku 5.5 that day, on a subscription), deterministic detection, `--floor`, on the 54 documents the set held on 21 December (the two fixtures and 52 messages): 648 calls, 27 minutes, no failed call. The `floor` row is the model against itself: the same task asked twice on the original text. The CLI adds context of its own to every call (the date, for one), in all rows alike, so the differences between rows are safer to reuse than the scores themselves.

| policy | summary | deadlines | reply | kept_names | leaks | unmatched | documents |
|---|---|---|---|---|---|---|---|
| shift | 0.619 | 0.963 | 0.562 | 0.821 | 0 | 0 | 54 |
| token | 0.609 | 0.981 | 0.551 | 0.875 | 0 | 2 | 54 |
| **floor** | **0.661** | **0.963** | **0.598** | | | | 54 |

In 23 of the 54 documents nothing was replaced, so there the model got the original text and the scores hold only its own variation. The cost of pseudonymising is read on the other 31, as the difference to the floor, paired by document, with a 95% bootstrap interval:

| 31 changed documents | summary | reply |
|---|---|---|
| floor | 0.661 | 0.582 |
| shift, difference | -0.075 [-0.125, -0.024] | -0.054 [-0.103, -0.004] |
| token, difference | -0.081 [-0.139, -0.028] | -0.061 [-0.102, -0.023] |

On the 23 unchanged documents every such interval contains 0, as it should.

What it says:

- **Pseudonymising has a measurable cost: 5 to 8 points of word overlap** where something was replaced. The model agrees with itself at only 0.66 on summaries and 0.58 on replies, so most of the distance from 1.0 is its own rewording. Word overlap does not say whether an answer got worse, only that it differs more.
- **Shift or token: no difference shown** on summaries (+0.006 [-0.032, +0.047]) or replies (+0.006 [-0.034, +0.047]).
- **Deadlines are barely tested.** Only 5 of the 54 documents hold a date the parser reads, and all three rows get those five right. The few misses are answers on texts without such a date, in the floor row too. This run cannot rank `shift` against `token`, and neither could the 20-document run below.
- **Names: no loss shown.** `kept_names` is 1.0 by definition for the 29 documents in which no name was replaced. On the other 25 a reply addresses 0.614 (shift) and 0.731 (token) of the replaced names, against 0.598 for the reply to the original text.
- **Every token the model wrote back was restored.** The two `unmatched` are blanks the model left for the writer to fill in (`[YOUR NAME]`, `[DIT NAVN]`), not tokens of nyms.
- **`leaks` counts replaced values only**: it counts the documents in which a value nyms replaced is still in the text sent, and there were none. A value the policy keeps, one the detectors miss, or a date that was moved is not in this column, so 0 does not mean that the text holds no personal data. What detection misses is measured in [detectors-measured-2026-12-02.md](detectors-measured-2026-12-02.md): on these messages, with the code of 2 December, deterministic detection alone had a recall of 0.417, and adding a model detector raised it to between 0.854 and 0.979. More detection also means more tokens for the model to carry, so the cost above holds for this set-up only.

**A first real run, 20 documents (2026-12-10).** `python misc/eval/endtoend.py --cloud aix:claude-cli/haiku --limit 20` (Claude Haiku through the Claude Code CLI on a subscription, no API key; the first 20 documents: the two fixtures and 18 comms messages; 240 calls, about 15 minutes), deterministic detection:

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

- **No replaced value was sent and nothing was left unrestored**, in either run and under either policy: no value nyms replaced was still in the text the model got, and every token the model wrote back was put back by `reidentify`.
- **The model keeps the people.** A reply drafted on the pseudonymised text still addresses about 85% of the names replaced in the document (1.0 when there is none), against 93% for the copying fake (79% to 91% with the local detector, which masks more and so leaves the model more tokens to carry through).
- **Summary and reply scores are not a loss measure on their own.** They compare two free-text answers of a model that words the same answer differently each time; the floor was not measured in this run, so 0.64 and 0.53 are upper-bounded by that noise, not by pseudonymisation. The two policies are within noise of each other on both.
- **Dates: tokens did as well as shifted dates here** (1.0 against 0.9). With 20 documents, a 0.1 difference is one or two documents; the fake's opposite result (shift better) holds for a model that copies, and this run does not settle it for a model that rewrites dates.

**To run it again.** `--floor` adds the `floor` row, and the answers on the original text are asked once per document and task rather than once per policy: 12 calls per document. The set has grown to 59 documents since, so a full run is now 708 calls; its scores are not those of the 54 above. The floor was not measured with a model detector.

The harness needed one fix to reach a real model: it points `HOME` at a temporary folder so nyms touches no user data, and that also hid the Claude Code CLI's login; the cloud backend now runs each call with the environment it was created in.

**Scores** are deterministic (content-word F1 for summaries and replies, set F1 over parsed dates for deadlines, the fraction of person names a reply still addresses), so a later run is comparable.
