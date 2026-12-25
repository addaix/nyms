# nyms

Reversible pseudonymisation of text before it reaches an AI. A deterministic (non-AI) pass finds personal and sensitive identifiers in Danish and English text, replaces them with surrogates, remembers the mapping per project so the same person is `[PERSON_1]` in every document, and puts the originals back into whatever the AI answers.

```bash
pip install nyms            # add "nyms[crypto]" for an encrypted mapping store
```

```python
from nyms import Pseudonymiser

p = Pseudonymiser("case-2026", names=["Rasmus Østergaard Jensen"])
r = p.pseudonymise("Rasmus Jensen (CPR 010190-1234) skylder 12.500 kr. Rasmus Jensens advokat ringede.")
r.text
# '[PERSON_1] (CPR [CPR_1]) skylder [AMOUNT_1]. [PERSON_1]s advokat ringede.'
p.reidentify("Svar: [PERSON_1] skal betale [AMOUNT_1].").text
# 'Svar: Rasmus Jensen skal betale 12.500 kr.'
p.check("Rasmus Jensen bor her")      # what would leak if this were sent
# ['Rasmus Jensen']
```

The same four verbs from the shell:

```bash
nyms pseudonymise --path letter.md --project case-2026 --names "Rasmus Østergaard Jensen" --out letter.pseud.md
nyms reidentify --path answer.md --project case-2026 --out answer.clear.md
nyms check --path draft.md --project case-2026       # {"ok": false, "leaks": [...]} if an original is in it
nyms detect "Rasmus Jensen, tlf. 12 34 56 78"        # every span and the policy's decision; nothing stored
nyms readable 010190-1234 --project case-2026        # a keyed hash as two readable words
```

Content is positional text or `--path` (a file, or `-` for stdin), never guessed from one another.

```bash
```

`r.report` says what was replaced (by type and by detector), what was detected and kept (dates, postcodes and URLs, under the default policy) and which detectors ran, and ends with the caveat that this is pseudonymisation, not anonymisation.

## What it finds

Danish: CPR numbers (the date part must be valid; the pre-2007 modulus-11 check only raises confidence, because numbers issued since October 2007 need not pass it), CVR numbers (modulus-11 and context), DK VAT numbers, phone numbers, bank account numbers (registreringsnummer and kontonummer), IBAN (mod-97), street addresses with floor and postcode, postcode and town, amounts (`12.500 kr.`, `DKK 12.500`, `36.000,-`), dates, court and journal numbers. English: addresses, phone numbers, amounts (`£4,250.00`, `$5,000`), dates. Both: e-mail, URLs, IBAN, credentials (API keys, tokens, private keys), organisation names by legal form (`ApS`, `A/S`, `Ltd`, `GmbH`), names after a title (`Hr.`, `advokat`, `Mr`, `Dr`), names from a bundled Danish and English first-name list (with Statistics Denmark’s most common Danish first names), its most common Danish surnames also when they stand alone (`Ifølge Pedersen`; the word before one stays, as nothing says whether it is a name), names you pass in (`names=`), and a low-confidence heuristic for capitalised sequences.

Once a value has been replaced anywhere in a project, every later occurrence is replaced too, including a Danish genitive (`Rasmus Jensens` becomes `[PERSON_1]s`), ALL-CAPS headings, and a surname or first name alone when it identifies exactly one known person (`Jensen blev` becomes `[PERSON_1] blev`, and `M. Holm` does when that person is Mette Holm). One that several known people share stands for itself (`Jensen` gets a token of its own). An identifier inside something the policy keeps (a CPR number in a URL) is still replaced. Pseudonymising already pseudonymised text changes nothing.

It does not find: names it has never seen and the heuristic misses, roles and rare facts that identify without an identifier, inflected compounds, OCR-damaged identifiers. The report’s `kept` list and the `check` command exist so a reader sees what stayed.

Known limits, each pinned by a test (`tests/test_leftover_dates_and_names.py`):

- A first name of two letters is not found alone (`Bo`). Pass such names in `names=`.
- A place or a firm with two particles is replaced as a person (`Costa de la Luz`). It comes back exactly, unless its last word also stands alone.
- An unknown first name before a known surname: with `Mette Vexholt` known, `Then Zorb Vexholt came` becomes `Then Zorb [PERSON_1] came`, so `Zorb` stays and the text comes back with `Zorb Mette Vexholt`.
- A firm without a legal form or a firm word (`Nordlys Tandklinik`), above an address and greeted in the letter, is replaced as a person.
- Where dates are replaced (`strict`, and `narrative` for one without a year), counts beside a day and month read as more days: `On 3 March, 12 and 14 year olds came` becomes `On [DATE_1] year olds came`, and `12,5 og 7. marts` becomes `[DATE_1]`. Both come back exactly. Three days or more written without blanks do not: `3,5,6 and 7 March` becomes `3,5,6 and [DATE_1]`.
- A known surname that is a month is a month only before a year and after a day or a word only dates follow (`In May 2024`, `3 May 2024`); elsewhere it is replaced as the name (`On 12 May` and `from May 2024` under `default`, when `Hans May` is known).

## Choosing what is sensitive

A `Policy` decides after detection, so the report can say what it saw and kept. `Policy.default()` replaces credentials, persons, CPR, e-mail, phone, addresses, IBAN, bank accounts, case numbers, CVR, organisations and amounts; `Policy.identifiers()` leaves amounts and organisations; `Policy.strict()` replaces everything detected, dates and postcodes included. `include`, `exclude`, per-type `min_score`, `allow` (never replace) and `deny` (always replace) lists refine any of them. The taxonomy behind the types, with tiers and the equivalent Presidio, Google DLP and HIPAA names, is `nyms.taxonomy.ENTITY_TYPES`.

### Dates, places, amounts: shift or coarsen instead of replace

A date tells a model the chronology; replacing it by `[DATE_1]` loses that, keeping it keeps a cue that links the story to a public record. `Policy.narrative()` replaces the identifiers and **shifts every date** by one number of days derived from the project key, written the way it was written:

```python
from nyms import Pseudonymiser, Policy

p = Pseudonymiser("dispute", policy=Policy.narrative(), names=["Hans Jensen"])
r = p.pseudonymise("Hans Jensen got the notice on 3 March 2023 and replied on 20.03.2023.")
r.text   # '[PERSON_1] got the notice on 11 November 2022 and replied on 28.11.2022.'  (with an offset of -112 days; it depends on the key)
p.reidentify("[PERSON_1] must answer by 10 December 2022.").text
         # 'Hans Jensen must answer by 1 April 2023.'  a date the model computed shifts back too
```

Intervals and order survive, and `quasi_scope=` gives each matter its own offset (100 to 400 days either way; the year does not always change). A date nyms cannot move safely (no year, a range, one only a model found) is replaced by a surrogate instead. One known real date reveals the offset for the whole scope, so this lowers risk, it does not remove it; and a real date the model brings in from outside comes back moved. `actions={"DATE": "month"}` (or `"year"`) generalises instead, irreversibly. `nyms.quasi` also holds `k_anonymity`, `uniqueness`, `bucket` and `generalise` for records. `actions={"PHONE": "mask"}` (also CPR, EMAIL, IBAN, BANK_ACCOUNT, ID_NUMBER, CASE_ID) writes an identifier as `*`, keeping separators and, for an IBAN, a bank account and a phone number, the last four characters; it is irreversible and reported as such. An entity type registered with `special_category=True` (GDPR Art. 9) is replaced by every preset whatever its tier, and `report["special_category"]` counts such spans. Design and limits: [ADR 0007]().

### Which model may see which data

`nyms.routes` reads a small table of data classes (public, internal, personal, special) against model routes (local, confidential computing, your own tenant, a contracted cloud provider, a public cloud), each cell `send`, `pseudonymise` (send only the pseudonymised text) or `forbid`, with the controls each class requires:

```python
from nyms.routes import check_route

check_route("personal", "contracted_cloud", controls={"processing_agreement"})
# RouteDecision(allowed=False, pseudonymise=True, rule='pseudonymise', missing=('lawful_basis_recorded', ...))
```

The table is data (`nyms/data/routes.json`); pass your own scheme with `table=`. The research behind it: [privacy-toolkit-2026-12-04]().

## Choosing the surrogates

| Strategy                       | Example                                 | When                                                                                                                                         |
|--------------------------------|-----------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------|
| `Counter()` (default)          | `[PERSON_1]`, `[CPR_2]`                 | the form LLMs alter least in the one published benchmark; numbered per project                                                               |
| `KeyedWords(key)`              | `Alder Brook`, `[CPR:mustard-suitcase]` | the same surrogate on any machine that has the key, no shared store needed; readable                                                         |
| `KeyedHash(key)`               | `##PERSON_3f9a1c2b7d##`                 | a delimited keyed hash: the same token in every process and on every machine with the key, restored by plain find-and-replace over the table |
| `RandomWords()`                | `Lunar Cobweb`                          | a classic tokenisation vault: random, readable, no key                                                                                       |
| `Aliases({...}, fallback=...)` | `the landlord`                          | you choose the pseudonym for some values yourself                                                                                            |

`KeyedWords` is an HMAC-SHA-256 under the project key rendered as words from the EFF short wordlist (1,296 words, 10.3 bits each). The renderer stands alone as `nyms.readable(value, key=...)` and `nyms readable`. There is no unkeyed option: a plain hash of a CPR number is undone by enumerating the ten billion candidates.

Re-identification is tolerant of what models do to bracketed tokens (case, spacing, a dropped bracket, a genitive after it); name-shaped surrogates and aliases are matched exactly, so ordinary prose is left alone. It never guesses: tokens it did not issue come back in `unmatched`.

## Choosing the detection

What decides “this is sensitive” is a seam too, with two slots: `detectors` run on the original text, `post_detectors` run on the text the first slot already pseudonymised, so a model there never sees what the deterministic pass caught. Named set-ups fill both:

| detection                        | first pass (sees the original)                                       | second pass (sees surrogates)   | what leaves the machine, and to whom                                                                                                                                                                                                                                                                                                                                                                                          |
|----------------------------------|----------------------------------------------------------------------|---------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `deterministic` (default)        | regex, checksums, gazetteers                                         | none                            | nothing                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `local`                          | a local model through Ollama (JSON-schema output)                    | none                            | nothing (a server on another host is refused unless `allow_remote=True`)                                                                                                                                                                                                                                                                                                                                                      |
| `local+claude`                   | a local model                                                        | Claude                          | what the local model left, to Anthropic                                                                                                                                                                                                                                                                                                                                                                                       |
| `deterministic+claude`           | regex, checksums, gazetteers                                         | Claude                          | what the regex pass left, to Anthropic                                                                                                                                                                                                                                                                                                                                                                                        |
| `deterministic+local`            | regex, checksums, gazetteers                                         | a local model                   | nothing                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `deterministic+jev`              | regex, checksums, gazetteers                                         | Jev judging candidate spans     | what the regex pass left, to TypeSafe (US)                                                                                                                                                                                                                                                                                                                                                                                    |
| `claude`, `jev`                  | the model alone                                                      | none                            | the original text, to Anthropic or TypeSafe                                                                                                                                                                                                                                                                                                                                                                                   |
| `gliner`, `deterministic+gliner` | a GLiNER span model on this machine (alone, or after the regex pass) | none, or GLiNER                 | nothing; needs the `gliner` extra; prefer `deterministic+gliner` (the model cannot report an entity longer than a dozen words); the default model’s card lists no Danish, yet it found the few Danish names of the test set; measured in `docs/research/gliner-measured-2026-12-10.md` (people, phones and addresses near the generative models in about a fifth of the local model’s time; identifier numbers mostly missed) |

Claude is reached through the Claude Code CLI on your own subscription, so Anthropic’s terms for your account apply (on a consumer plan, check whether your data may be used for training). The text goes once per chunk of about 6,000 characters. Jev receives each chunk once per batch of 48 candidate spans, under TypeSafe’s terms, hosted in the US.

```python
from nyms.detection import detection_detectors
detectors, post = detection_detectors("deterministic+claude")
p = Pseudonymiser("case-2026", detectors=detectors, post_detectors=post)
```

A name that several known people share (`Jensen`) is shown to the model pass as it is, because it may be part of a name nobody knows yet (`Zorb Jensen`). So is a known person’s surname or first name with another capitalised word beside it that nothing replaced (`Zorb Vexholt`, where Mette Vexholt is known), and a trade joined to a surname (`Bager-Lund`). What the model does not report is replaced after it. The Claude pass needs the `claude` extra (`nyms[claude]`): it goes through [aix](https://github.com/thorwhalen/aix)’s isolated `claude -p` call (no API key, no tools, no session kept). Ollama needs only a running server on this machine (`OLLAMA_HOST`; model `qwen3.6:35b-a3b-coding` by default). Jev reads `TYPESAFE_API_KEY`. A model pass that fails raises `nyms.errors.DeidentificationError` and returns nothing partial. Measured false-negative and false-positive rates of each set-up, on a synthetic labelled set of e-mail and chat messages, are in [`docs/research/detectors-measured-2026-12-02.md`](); the evaluation reruns with `python misc/eval/detectors.py`.

## Whole folders

```bash
nyms pseudonymise-tree notes/ --out notes-shared/ --project case42 --names "Hans Jensen"
nyms reidentify-tree answer/ --out answer-restored/ --project case42
```

The output is a new folder: the UTF-8 text files rewritten under one project (and each `.docx` read as text, written as `<name>.docx.txt`; the document itself, its pictures and properties stay behind; each `.pdf` likewise, as `<name>.pdf.txt`, with the `pdf` extra: `pip install 'nyms[pdf]'`, one way only, and check its text, since a PDF may place letters one by one), names of files and folders included, and `nyms-manifest.json` (path, hash and span count of each file written, and salted digests of the mapping and key it was written under, keyed with the project’s key or a secret kept beside its mapping, never a value or the project’s size, so `reidentify-tree` says when the mapping has changed since: `"mapping": "changed"`, `"other key"` or `"no key"`, with a warning). Anything else is left out, never copied: other suffixes (e-mail and HTML included), JSON or YAML with `\u` escapes, non-UTF-8, hidden files, links. **Check file names before sharing**: a name no detector can read there (`HansJensen.txt`) stays. Names come back as they were written (`Jensen, Hans.md`): for that the manifest also says which words of a value a token stood for, in what letter case and with which separators, never the words. In a Markdown file, names in link and image targets, URLs and one-word code spans follow the same rule (`scans/hans-jensen.png`, `Hans%20Jensen.pdf`), so a link to a file of the folder still points at it, and come back as they were. Restored files are readable by you only. From Python and for the exact rules: `nyms.tree`.

## For other programs: one function per direction

A program that stores or sends text needs a project name and two functions. The project’s settings decide detection, surrogate form, policy and encryption, so every caller of a project issues the same surrogates:

```python
from nyms.text import pseudonymise_text, pseudonymise_texts, reidentify_text

safe = pseudonymise_text(message, project="mail")             # before storing or sending
safe_batch = pseudonymise_texts(messages, project="mail")     # one model call per chunk, not per message
query = pseudonymise_text("ada@example.org", project="mail", learn=False)   # same token, nothing written
clear = reidentify_text(model_answer, project="mail")         # for the person who reads it
```

```bash
nyms configure --project mail --strategy keyed-hash --policy identifiers --detection deterministic+claude --encrypt
cat message.txt | nyms pseudonymise-text --path - --project mail
cat answer.txt | nyms reidentify-text --path - --project mail
```

Both write the text and nothing else: no line break is added, except on a terminal.

`detection="deterministic"` overrides the project’s detection for one call where a model call would be too slow. `nyms.text.restore(text, table)` is the plain find-and-replace for anyone holding an exported `{surrogate: original}` table (`nyms.text.table(project)`), and `nyms.text.unmatched_tokens(text)` lists tokens left that the project never issued.

## For agent hosts: an MCP server

`pip install nyms[mcp]`, then `python -m nyms.mcp_server --project <name> [--root <folder>]` serves MCP over stdio (or `nyms.mcp_server.mk_server(...)` in code). It has its own allow-list, because `nyms.tools` is not safe to hand to a model as is (`path=` reads any file, `out=` writes any file, and `reidentify`, `check` and `mapping` return the originals).

- Exposed: `pseudonymise(text)` (pseudonymised text, under the settings of the one project fixed at start-up: the model cannot choose the project, detection or strategy) and `detect(text, names, policy)` (the spans found by the deterministic pass; nothing is stored).
- Exposed only with `--root`: `pseudonymise_file(path)` and `detect_file(path)`, which read one UTF-8 file under that folder (a path resolving outside it, through `..` or a symlink, is refused; files over 1 MB are refused; `detect_file` returns positions, types and actions, never the matched text). Nothing is ever written to a path.
- Never exposed: `reidentify`, `reidentify_text`, `check`, `mapping`, `readable`, `configure`, `settings`, and every `out=`. Re-identification stays with the host, through the CLI or `nyms.text`. One limit is inherent to stable surrogates: a caller of `pseudonymise` can test a guess (a candidate name that comes back as a known surrogate was in the table). Errors returned to the model name the kind of failure only, never a path or a value.

## Where the mapping and the key live

The mapping store (surrogate, original, type) is the key to the text. By default it is a set of JSON files under `~/.local/share/nyms/<project>/mapping/`, and the project key is 32 random bytes in `~/.config/nyms/keys/<project>.key` (mode 0600), created on first use; `NYMS_KEY` in the environment overrides it (one key for every project, so keyed tokens can be linked across projects), or `NYMS_ROOT_KEY` does with a separate key derived for each project, and `Pseudonymiser(..., key=...)` accepts any bytes. With `pip install "nyms[crypto]"` and `encrypt=True` the records are Fernet-encrypted under the key before they hit disk; without it they are plaintext in your user directory, which is the trade-off of needing no dependency. Lose the store and `[PERSON_1]` cannot be reversed; lose the key and an encrypted store cannot be read. Back both up, apart from each other.

Beside `mapping/`, the folder `written/` holds how each of the latest texts (up to 2,000) wrote its values (`Mette Holm`, then `Holm`), so that `reidentify` gives that text back as it was, also after the project is opened again (the files of a folder count as texts). Any other text, a model’s answer say, gets the stored originals, and so does a text whose output another one gave too (`Holm kom` after `Mette Holm kom`). It is as private as the mapping: the same permissions, encrypted when the mapping is. When you remove or correct a person’s record in `mapping/`, delete `written/` too: it may be deleted at any time, and is made again; every text then gets the stored originals.

A surname alone, in a text that never has the name in full (`Holm ringede`), comes back alone too, as long as the project knows of no other text with the same output. It gets the full name when the text is only a token and marks (`Holm.`), when the project has dropped a text with that output (it remembers the last 20,000 it dropped), and when nothing is kept in `written/` (a `store=` of your own and no `forms_store=`). The project cannot know of a text whose entry you deleted, one that version 0.0.99 or earlier dropped or never noted, or one pseudonymised with `learn=False`: if such a text had the full name and a later one with the surname alone gives the same output, both come back with the surname alone.

Moving a project from `NYMS_KEY` to `NYMS_ROOT_KEY` changes its key. An encrypted store, and dates or amounts moved under the old key, are then no longer readable. With the default store nyms refuses rather than returning wrong values; with your own `store=` there is no such check, and shifted dates and scaled amounts come back silently wrong. So finish re-identifying with `NYMS_KEY`, or keep it for that project, and use the root key for new projects.

The first time the root key is used for a project, nyms leaves a small marker beside where its key file would be (`<project>.root`; it holds no key, only a salted scrypt check of it). With it, a run that lacks `NYMS_ROOT_KEY` stops instead of making a random key, a run that has it stops when a key file has appeared since, and a run with another root key than the project was made with stops instead of issuing tokens that no longer match. If the config folder cannot be written there is no marker, and no such check.

Give `NYMS_ROOT_KEY` (or `NYMS_KEY`) a random value, not one you typed: a pseudonymised folder’s manifest holds a check of the key, from which a typed one can be guessed. `python -c "import secrets; print(secrets.token_hex(32))"` makes one, and nyms warns when the one set looks typed.

Any `MutableMapping` works as the store (`store=`), so [dol](https://github.com/i2mint/dol) backends (SQLite, S3) drop in, and `store={}` keeps a run in memory. What `written/` holds goes to a second one, `forms_store=`, which has to iterate oldest first, as a dict does; without it, it is kept in memory only. `encrypt=True` covers the default stores only.

## For AI agents

`nyms` ships a skill for coding agents, in [Agent Skills](https://agentskills.io) format:

```bash
gh skill install thorwhalen/nyms nyms --agent claude-code     # or copilot, cursor, codex, gemini
```

| Skill   | Use it to                                                                                              |
|---------|--------------------------------------------------------------------------------------------------------|
| `nyms`  | pseudonymise documents before they reach a model, re-identify the answer, and check that nothing leaks |

The skill folder also ships inside the wheel: `python -c "import nyms, os; print(os.path.join(nyms.__path__[0], 'data', 'skills'))"`.

## Design

The research behind the design (terminology and regulation, detection libraries and methods, surrogates and key management, pipeline architecture) is in [`docs/research/`](), with a [synthesis](); the decisions are in [`docs/adr/`](). Six seams, each one keyword argument of `Pseudonymiser`: `detectors`, `post_detectors`, `policy`, `strategy`, `store`, `key`. The model-based detectors (`nyms.model_detect`: Claude, a local Ollama model, Jev) are ordinary detectors, usable in either slot; `nyms.detection` names the combinations and `nyms.settings` stores a project’s choice.

The EFF wordlist is CC BY 3.0 (see `nyms/data/wordlists/NOTICE.md`). Everything else is MIT.
