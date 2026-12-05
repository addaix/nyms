# End-to-end harness: local pseudonymisation, cloud reasoning (nyms#31)

`misc/eval/endtoend.py` runs synthetic documents (the three fixtures in `tests/fixtures` and the 52 comms messages in `misc/eval/data`) through pseudonymise, a cloud-model task and `reidentify`, and scores each task against the same task on the original text, with the date shift on (`Policy.narrative()`) and off (dates replaced by a token).

**What was run here.** Only the offline path, with the built-in *fake* cloud model (a rule-based stand-in: summary = first two sentences, deadlines = the dates it reads, reply = a greeting plus a copy). `python misc/eval/endtoend.py` gave, on 54 documents:

| policy | summary | deadlines | reply | kept_names | leaks | unmatched |
|---|---|---|---|---|---|---|
| shift | 0.992 | 0.963 | 0.982 | 0.932 | 0 | 0 |
| token | 0.992 | 0.907 | 0.982 | 0.932 | 0 | 0 |

This shows the plumbing round-trips (no original reached the model, no token was left unmatched) and that moving dates back recovers deadlines better than tokenising them, for a model that copies what it reads. It is a ceiling, not a measurement of any real model: a real model paraphrases, reorders and invents, which is what the scores are for.

**What was not run.** The real cloud run (`--cloud aix:<model>`) and a local detection model (`--detection deterministic+local`): both need a provider or a model server that is not part of this build, and a cloud call is a spend the owner decides. The run is one command, in the private manual task filed for it.

**Scores** are deterministic (content-word F1 for summaries and replies, set F1 over parsed dates for deadlines, the fraction of person names a reply still addresses), so a later run is comparable.
