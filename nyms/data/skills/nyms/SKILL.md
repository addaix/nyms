---
name: nyms
description: Pseudonymise documents before any of their content reaches an AI model, re-identify the model's answer, and check that nothing leaks, with the nyms package (Danish and English; CPR, CVR, names, addresses, phone, e-mail, IBAN, amounts, credentials). Use whenever a user wants to send personal, legal, medical or financial documents to an AI, asks to "anonymise", "redact", "remove names", "mask the CPR numbers", "de-identify", "pseudonymise", "protect privacy before sending to ChatGPT/Claude", or when you are about to paste someone else's personal data into a prompt. Also use to put the real names back into an answer ("re-identify", "restore the names").
metadata:
  audience: users
---

# nyms: pseudonymise, send, re-identify, check

The deterministic pass runs **before** any content reaches a model. That order is the point: the model only ever sees surrogates for what the pass caught.

## The loop

```bash
nyms pseudonymise --path <file> --project <project> --names "<Party One>,<Party Two>" --out <file>.pseud.md
```

1. **Pick a project name** and keep it for the whole matter (`case-2026`, `tenancy-dispute`). The project is the unit of consistency: the same person is `[PERSON_1]` in every document, and the mapping and key are stored per project (`~/.local/share/nyms/<project>/`, `~/.config/nyms/keys/<project>.key`).
2. **Pass the names you know** with `--names`: the parties, their lawyers, the company. No detector can know them; the list makes them certain.
3. **Read the report** the command returns: `replaced_by_type`, and `kept`, the spans it detected but left (dates, postcodes, URLs under the default policy). If something in `kept` should go, rerun with `--policy strict`, or pass it in `--names`.
4. **Send the `.pseud.md` file**, never the original. Before sending any other text you wrote about the matter, run `nyms check "<text>" --project <project>` (or `--path <file>`); a non-empty `leaks` list is a stop.
5. **Re-identify the answer**: `nyms reidentify --path <answer file> --project <project>`. The result lists `unmatched` tokens (ones the model invented); tell the user about them rather than guessing.

From Python, the same four verbs are `Pseudonymiser(project, names=[...]).pseudonymise / reidentify / check / detect`; `store={}` keeps a run in memory.

## Per project: detection and surrogate form

Set them once, before the project's first document (the table keeps every form it issued):

```bash
nyms configure --project <project> --detection deterministic+claude --strategy keyed-hash --encrypt
```

- `--detection`: `deterministic` (default; nothing leaves the machine), `local` (an Ollama model on this machine), `deterministic+claude` (Claude sees only what the regex pass left), `local+claude`, `claude`, `jev`, `deterministic+local`, `deterministic+jev`. On chat and e-mail text the deterministic pass alone catches far less (about 4 in 10 sensitive items in the measurement) than a model pass (about 97 to 99 in 100). Say which one ran, and that a model pass sends text to its provider.
- `--policy narrative` replaces the identifiers and shifts every date by one keyed offset (written the same way; intervals kept); re-identification shifts the model's dates back, computed ones included. Use it for a story told over time. Tell the user that one known real date reveals the offset, and that a real date the model brings in from outside (a statute's) comes back wrong.
- `--strategy keyed-hash` issues `##PERSON_3f9a1c2b7d##`: the same token on any machine with the project key, and restorable by a plain find-and-replace over `nyms.text.table(project)`.

Programs call one function per direction: `nyms.text.pseudonymise_text(text, project=...)`, `pseudonymise_texts(texts, ...)`, `reidentify_text(text, project=...)`; `unmatched_tokens(text)` lists what could not be placed. Put `nyms.text.MODEL_INSTRUCTION` in the prompt of any model that reads pseudonymised text: without it, models drop tokens when they summarise.

## What to tell the user

- "Pseudonymised, not anonymous." The mapping store and key re-identify everything; whoever has them has the originals. Never say "anonymised".
- What the pass does not catch: names it has never seen and the heuristic misses, roles, rare facts and relationships that identify someone without any identifier, inflected compounds, OCR noise. Offer `nyms detect --path <file>` to show every span and the decision, so the user can review before sending.
- Surrogate forms: the default `[PERSON_1]` is what models alter least; `--strategy keyed-words` gives readable pseudonyms (`Alder Brook`) that are the same on any machine with the key; `--aliases "Acme ApS=the landlord"` lets the user pick.

## Never

- Never send the original when a pseudonymised copy exists; never paste `nyms mapping` output or the mapping directory into a prompt, an issue or a chat.
- Never claim a numeric privacy guarantee. Report coverage: counts by type, what was kept, which detectors ran.
- Never resolve an `unmatched` token by guessing which person it is.
