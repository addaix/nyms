# GLiNER measured on both labelled sets (2026-12-10)

*Supports addaix/nyms#20. Same method, sets, policy and scoring as [detectors-measured-2026-12-02.md](detectors-measured-2026-12-02.md); script `misc/eval/detectors.py`. All data is synthetic.*

## Set-up

- Model: `urchade/gliner_multi_pii-v1` (the `gliner` factory's default, Apache-2.0), `gliner` 0.2.30, torch 2.15, CPU only, on an Apple M1 Max. The threshold and labels are the detector's defaults (`nyms/span_detect.py`).
- Code: the `danish-names` branch of addaix/nyms#74 at 501572f (the deterministic pass includes its Danish surnames; GLiNER alone does not depend on it).
- Runs: one per set-up and set. `gliner+claude` was not run: it costs one Claude call per chunk, and the comparison it would add (whether Claude cleans up after GLiNER as it does after the regex pass) is left for a run that may spend.

## Results

### Comms set (52 messages, 96 sensitive occurrences)

| detection | recall | missed + partial | false positives | precision | seconds / message |
|---|---|---|---|---|---|
| `deterministic` | 0.448 | 45 + 8 | 0 | 1.000 | 0.02 |
| `gliner` | 0.854 | 13 + 1 | 10 | 0.903 | 0.64 |
| `deterministic+gliner` | 0.917 | 6 + 2 | 11 | 0.913 | 0.64 |

By type for `deterministic+gliner`: people 57 of 57, phones 9 of 9, IBANs 3 of 3, addresses 6 of 7, e-mail 5 of 6, credentials 5 of 7, identifier numbers 3 of 7. GLiNER alone found 55 of the 57 people (missed: "Rafferty" alone, "B. de Wilde"), the Danish and French ones included, though its model card names no Danish.

### Gretel set (60 documents, 216 sensitive occurrences)

| detection | recall | missed + partial | false positives | precision | seconds / document |
|---|---|---|---|---|---|
| `deterministic` | 0.278 | 133 + 23 | 18 | 0.816 | 0.03 |
| `gliner` | 0.514 | 103 + 2 | 10 | 0.909 | 0.59 |
| `deterministic+gliner` | 0.477 | 98 + 15 | 28 | 0.817 | 0.62 |

GLiNER alone found 49 of 51 people, 18 of 19 addresses, 13 of 14 phones, all 21 e-mail addresses, and 9 of 109 identifier numbers. The identifier numbers (`MRN-293104`, `EMP730359`, social security and card numbers) are what keeps recall near one half on this set, as for every set-up without a model that generates.

## What it shows

- **On names, phones and addresses GLiNER is close to the generative models, at a tenth of their time and with nothing leaving the machine.** `deterministic+gliner` on the comms set (0.917) sits between `deterministic+local` (0.885) and `deterministic+claude` (0.979) of the 2026-12-02 runs, at 0.64 s a message against 1.9 and 7.8.
- **It does not read identifier numbers.** 9 of 109 on Gretel; the regex pass adds the ones it has patterns for. A deployment that must catch case and record numbers still needs patterns for them, or a model that generates.
- **Its false positives are pronouns and roles taken for people** ("I", "me", "you", "everyone", "Customer", "employee", "IT manager"). Replacing them is harmless to privacy and visible in the output; a stop list of pronouns and role nouns for the `gliner` detector's PERSON label would remove most of them.
- **On Gretel the regex pass first makes GLiNER worse** (0.514 alone, 0.477 after): as with the local model, once the regex pass has replaced part of a document the model sees tokens beside fragments and leaves more partial, and the chain inherits the regex pass's heading false positives (18 of its 28). On the comms set the chain is better (0.917 against 0.854), because the regex pass catches IBANs and phone formats GLiNER misses.

## Recommendation

For text that must not leave the machine, `deterministic+gliner` is the strongest set-up measured on messages, and `gliner` alone is better on long formal documents. Neither replaces patterns for identifier numbers. Next steps, as issues: a PERSON stop list for pronouns and roles in the `gliner` detector, and a `gliner+claude` run when spending on it is wanted.
