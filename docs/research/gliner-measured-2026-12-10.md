# GLiNER measured on both labelled sets (2026-12-10)

*Supports addaix/nyms#20. Same method, sets, policy and scoring as [detectors-measured-2026-12-02.md](detectors-measured-2026-12-02.md); script `misc/eval/detectors.py`. All data is synthetic.*

## Set-up

- Model: `urchade/gliner_multi_pii-v1` (the `gliner` factory's default, Apache-2.0; an mDeBERTa-v3-base backbone, a 1.16 GB download on first use), `gliner` 0.2.30, torch 2.15, CPU only, on an Apple M1 Max. The threshold and labels are the detector's defaults (`nyms/span_detect.py`).
- Code: main at d006dd1 (the `gliner` rows do not depend on the deterministic pass; the comms `deterministic` and `deterministic+gliner` rows were re-run on it).
- Runs: one per set-up and set. `gliner+claude` was not run: it costs one Claude call per chunk, and the comparison it would add (whether Claude cleans up after GLiNER as it does after the regex pass) is left for a run that may spend.

## Results

### Comms set (52 messages, 96 sensitive occurrences)

| detection | recall | missed + partial | false positives | precision | seconds / message |
|---|---|---|---|---|---|
| `deterministic` | 0.417 | 49 + 7 | 0 | 1.000 | 0.02 |
| `gliner` | 0.854 | 13 + 1 | 10 | 0.903 | 0.64 |
| `deterministic+gliner` | 0.917 | 6 + 2 | 11 | 0.912 | 0.64 |

By type for `deterministic+gliner`: people 57 of 57, phones 9 of 9, IBANs 3 of 3, addresses 6 of 7, e-mail 5 of 6, credentials 5 of 7, identifier numbers 3 of 7. GLiNER alone found 55 of the 57 people (missed: "Rafferty" alone, "B. de Wilde"), the deterministic pass 23 of them. The set holds only 8 Danish person names (in 3 messages), which GLiNER found though its model card names no Danish: too few to call it a Danish model, and in a probe it also took "Kunden" (the customer) for a person.

### Gretel set (60 documents, 216 sensitive occurrences)

| detection | recall | missed + partial | false positives | precision | seconds / document |
|---|---|---|---|---|---|
| `deterministic` | 0.278 | 133 + 23 | 18 | 0.816 | 0.03 |
| `gliner` | 0.514 | 103 + 2 | 10 | 0.909 | 0.59 |
| `deterministic+gliner` | 0.477 | 98 + 15 | 28 | 0.817 | 0.62 |

GLiNER alone found 49 of 51 people, 18 of 19 addresses, 13 of 14 phones, all 21 e-mail addresses, and 9 of 109 identifier numbers. The identifier numbers (`MRN-293104`, `EMP730359`, social security and card numbers) are what keeps recall near one half on this set; in the 2026-12-02 runs only the set-ups with a large model (`claude`, `local`, and `jev`, which judges rather than generates) went well past it.

The seconds include loading the model once per run; after loading, a message took 0.22 to 0.27 s.

## What it shows

- **On names, phones and addresses GLiNER is close to the generative models, faster, and with nothing leaving the machine.** `deterministic+gliner` on the comms set (0.917) sits between `deterministic+local` (0.885) and `deterministic+claude` (0.979) of the 2026-12-02 runs, at 0.64 s a message against 1.9 and 7.8 (a third and a twelfth of their time); `local` alone (0.969 on comms, 3.1 s) recalls more.
- **It does not read identifier numbers.** 9 of 109 on Gretel; the regex pass adds the ones it has patterns for. A deployment that must catch case and record numbers still needs patterns for them, or a model that generates.
- **Most of its false positives are pronouns and roles taken for people** ("I", "me", "you", "everyone", "Customer", "employee", "IT manager"). Replacing them is harmless to privacy and visible in the output; a stop list of pronouns and role nouns for the `gliner` detector's PERSON label would remove most of them (addaix/nyms#77). The list landed as `GlinerDetector(stop_words=...)`, default `PERSON_STOP_WORDS`, and the pronouns that are also names as `lower_case_stop_words` (dropped only when written in lower case, addaix/nyms#98); its measurement on both sets is addaix/nyms#94.
- **On Gretel, after the regex pass GLiNER leaves more partial matches** (0.514 alone, 0.477 after; addresses 18 of 19 alone, 10 of 19 after, partials 2 to 15): as with the local model, once the regex pass has replaced part of a document the model sees tokens beside fragments, and the chain inherits the regex pass's heading false positives (18 of its 28). On the comms set the chain is better (0.917 against 0.854), because the regex pass catches IBANs and phone formats GLiNER misses.

## Limits

- Small sets, one run each: 52 messages (96 occurrences) and 60 documents (216). A difference of a few occurrences, such as `gliner` against `deterministic+gliner` on Gretel (about 8 of 216), is within what another sample could reverse.
- Eight Danish person names in all: the result says GLiNER can find Danish names, not how well.
- Synthetic data, English-heavy; the model's threshold and labels were not tuned.

## Recommendation

For text that must not leave the machine and with no LLM server to run, `deterministic+gliner` is the set-up to use on messages: it needs only the `gliner` extra and a CPU. Where a local LLM server is available, `local` recalls more (0.969 on comms) at about five times the time. On long formal documents `gliner` alone and `deterministic+gliner` are close to each other and well below `claude` and `local` (0.95 and above on Gretel). Neither GLiNER set-up replaces patterns for identifier numbers. Next steps, as issues: the PERSON stop list (addaix/nyms#77), and a `gliner+claude` run when spending on it is wanted (addaix/nyms#78).
