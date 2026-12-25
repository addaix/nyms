> built 2026-12-25 09:01 UTC from 3f26230 (main) · nyms 0.0.102. Details: build_info.json

# index.html.md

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


# api.html.md

# API reference

| [`nyms`](_autosummary/nyms.html.md#module-nyms)   | nyms: reversible pseudonymisation of text before it reaches an AI.   |
|---------------------------------------------------------------------|----------------------------------------------------------------------|


# _autosummary/nyms.html.md

# nyms

nyms: reversible pseudonymisation of text before it reaches an AI.

A deterministic (non-AI) pass detects personal and sensitive identifiers in Danish and English
text, replaces them with surrogates from a configurable strategy, remembers the mapping per
project so the same person is the same pseudonym in every document, and puts the originals
back into whatever the AI answers.

```pycon
>>> from nyms import Pseudonymiser
>>> p = Pseudonymiser(store={})
>>> p.pseudonymise("Mail hans.jensen@example.dk, tlf. 12 34 56 78").text
'Mail [EMAIL_1], tlf. [PHONE_1]'
```

### Functions

| [`default_detectors`](_autosummary/nyms.html.md#nyms.default_detectors)(\*[, names, languages])      | The deterministic detector set.                                                                                       |
|-------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------|
| [`detect`](_autosummary/nyms.html.md#nyms.detect)(text[, detectors])                      | Run *detectors* (default: [`default_detectors()`](_autosummary/nyms.html.md#nyms.default_detectors)) and resolve overlaps. |
| [`gazetteer_detector`](_autosummary/nyms.html.md#nyms.gazetteer_detector)(names, \*[, name, ...])     | A detector for a list of known names (full names or first names), case-insensitive.                                   |
| [`known_values_detectors`](_autosummary/nyms.html.md#nyms.known_values_detectors)(records, \*[, ...])     | Detectors for what a project already knows: its values, their name components, its surrogates.                        |
| [`local_mapping_store`](_autosummary/nyms.html.md#nyms.local_mapping_store)([project, rootdir, codec]) | A `dol` file store of records under the project dir, optionally through *codec*.                                      |
| [`normalise`](_autosummary/nyms.html.md#nyms.normalise)(entity_type, text)                   | The identity of a value for the purpose of "same surrogate".                                                          |
| [`local_probe`](_autosummary/nyms.html.md#nyms.local_probe)([model, url, allow_remote])        | A probe on a local Ollama model: the text stays on this machine.                                                      |
| [`qi_report`](_autosummary/nyms.html.md#nyms.qi_report)(result, \*[, probe, name])           | The identifying details *result* kept, and with a *probe* what a model infers from them.                              |
| [`apply_replacements`](_autosummary/nyms.html.md#nyms.apply_replacements)(text, replacements)         | Rebuild *text* with each span replaced by its string.                                                                 |
| [`resolve_overlaps`](_autosummary/nyms.html.md#nyms.resolve_overlaps)(spans, \*[, priority, ...])   | Keep a non-overlapping subset of *spans*, best first by *priority*, in text order.                                    |
| [`readable`](_autosummary/nyms.html.md#nyms.readable)(value, \*, key[, entity_type, ...])   | The stand-alone tool: a keyed hash of *value*, as readable words.                                                     |
| [`words_from_bytes`](_autosummary/nyms.html.md#nyms.words_from_bytes)(data, \*[, n, wordlist])      | Render *data* as *n* words from *wordlist* (default: the EFF short list).                                             |

### Classes

| [`Pseudonymiser`](_autosummary/nyms.html.md#nyms.Pseudonymiser)([project, detectors, ...])          | The facade.                                                                                 |
|----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------|
| [`Reidentified`](_autosummary/nyms.html.md#nyms.Reidentified)(text, restored, unmatched[, ...])    | What [`Pseudonymiser.reidentify()`](_autosummary/nyms.html.md#nyms.Pseudonymiser.reidentify) returns.   |
| [`Result`](_autosummary/nyms.html.md#nyms.Result)(text, replaced, kept, replacements[, ...]) | What [`Pseudonymiser.pseudonymise()`](_autosummary/nyms.html.md#nyms.Pseudonymiser.pseudonymise) returns. |
| [`Detector`](_autosummary/nyms.html.md#nyms.Detector)(name, entity_type, pattern[, ...])       | A regex detector with an optional validator and context words.                              |
| [`DetectorLike`](_autosummary/nyms.html.md#nyms.DetectorLike)(\*args, \*\*kwargs)                  | Anything that turns text into spans.                                                        |
| [`MappingStore`](_autosummary/nyms.html.md#nyms.MappingStore)([store, strategy, lock, generation]) | Records keyed by surrogate, with an in-memory index by `(entity_type, normalised)`.         |
| [`Policy`](_autosummary/nyms.html.md#nyms.Policy)([name, include, exclude, min_score, ...])  | What to do with detected spans.                                                             |
| [`QiReport`](_autosummary/nyms.html.md#nyms.QiReport)([kept_by_type, per_person, ...])         | What [`qi_report()`](_autosummary/nyms.html.md#nyms.qi_report) returns.                  |
| [`Span`](_autosummary/nyms.html.md#nyms.Span)(start, end, entity_type, text[, score, ...]) | One detected occurrence of an entity in a text.                                             |
| [`Aliases`](_autosummary/nyms.html.md#nyms.Aliases)(aliases[, fallback])                      | The user's own surrogates for some values; *fallback* for the rest.                         |
| [`Counter`](_autosummary/nyms.html.md#nyms.Counter)([template])                               | `[PERSON_1]`-style typed counters, numbered per entity type within the project.             |
| [`KeyedHash`](_autosummary/nyms.html.md#nyms.KeyedHash)(key[, n_chars, template])               | HMAC-SHA-256 of the normalised value under *key*, as a delimited hex token.                 |
| [`KeyedWords`](_autosummary/nyms.html.md#nyms.KeyedWords)(key[, n_words, wordlist, ...])         | Keyed hash (HMAC-SHA-256) of the normalised value, rendered as readable words.              |
| [`RandomWords`](_autosummary/nyms.html.md#nyms.RandomWords)([n_words, wordlist, templates, ...])  | Random readable words (a tokenisation vault): no key, no information about the value.       |
| [`EntityType`](_autosummary/nyms.html.md#nyms.EntityType)(name, identifier_class, tier[, ...])   | One entity type and its place in the taxonomy.                                              |

### Exceptions

| [`DeidentificationError`](_autosummary/nyms.html.md#nyms.DeidentificationError)   | Pseudonymisation failed as a whole; no partial result exists.   |
|--------------------------------------------------------------------------|-----------------------------------------------------------------|

### *class* nyms.Aliases(aliases, fallback=Counter())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The user’s own surrogates for some values; *fallback* for the rest.

Keys are compared casefolded and whitespace-collapsed.

```pycon
>>> a = Aliases({'Hans Jensen': 'Mr Green'}, fallback=Counter())
>>> a('PERSON', 'hans  jensen', vault=_EmptyVault()), a('PERSON', 'Else Berg', vault=_EmptyVault())
('Mr Green', '[PERSON_1]')
```

#### *property* token_re *: [Pattern](https://docs.python.org/3/library/re.html#re.Pattern)*

The shape of the tokens *fallback* issues (its `AttributeError` if it has none).

### *class* nyms.Counter(template='[{type}_{n}]')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

`[PERSON_1]`-style typed counters, numbered per entity type within the project.

#### *property* token_re *: [Pattern](https://docs.python.org/3/library/re.html#re.Pattern)*

The shape of the tokens this strategy issues.

### *exception* nyms.DeidentificationError

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

Pseudonymisation failed as a whole; no partial result exists.

### *class* nyms.Detector(name, entity_type, pattern, score=1.0, validate=None, group=0, context=tuple(), value_of=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A regex detector with an optional validator and context words.

`validate(match)` may return `False` (drop), `True`/`None` (keep the base
score) or a float (use it as the score). `group` picks the capture group that is
the span (the whole match by default). `value_of(match)` may name the canonical value
the span stands for when it differs from the matched text.

### *class* nyms.DetectorLike(\*args, \*\*kwargs)

Bases: [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)

Anything that turns text into spans. `name` and `entity_type` are optional.

### *class* nyms.EntityType(name, identifier_class, tier, description='', aliases=tuple(), special_category=False)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One entity type and its place in the taxonomy.

#### special_category *: [bool](https://docs.python.org/3/builtins/functions.html#bool)* *= False*

Whether the type is a special category of personal data under GDPR Art. 9 (health,
ethnic origin, religion, politics, trade union, genetic, biometric, sex life).
The presets replace such a type whatever its tier; the run report counts them.

### *class* nyms.KeyedHash(key, n_chars=10, template='##{type}_{digest}##')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

HMAC-SHA-256 of the normalised value under *key*, as a delimited hex token.

`##EMAIL_3f9a1c2b7d##`: the type stays readable (an agent can still tell a person from
an address), the digest says nothing without the key, and the `##` delimiters make
every token unique as a substring, so restoring is a plain find-and-replace over the
table. The value is normalised first (`Hans  JENSEN` and `Hans Jensen` give one
token), so the token can be recomputed without the table, which is what a search for a
known name needs. *n_chars* hex characters (40 bits at 10) are lengthened by two on a
collision with a token already issued. `template="##{digest}##"` drops the type.

```pycon
>>> k = KeyedHash(b'k' * 32)
>>> t = k('EMAIL', 'A@B.dk', vault=_EmptyVault())
>>> t.startswith('##EMAIL_') and t.endswith('##') and len(t) == len('##EMAIL_##') + 10
True
>>> t == k('EMAIL', ' a@b.dk ', vault=_EmptyVault())
True
```

#### *property* token_re *: [Pattern](https://docs.python.org/3/library/re.html#re.Pattern)*

The shape of the tokens this strategy issues.

### *class* nyms.KeyedWords(key, n_words=2, wordlist=None, templates=<factory>, default_template='[{type}:{words}]')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Keyed hash (HMAC-SHA-256) of the normalised value, rendered as readable words.
Deterministic under one key: every spelling of a value (“HANS JENSEN” and “Hans Jensen”,
“010190 1234” and “010190-1234”) gives the same words on any machine that has it, whichever
it meets first.

### *class* nyms.MappingStore(store=None, `*`, strategy=None, lock=None, generation=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Records keyed by surrogate, with an in-memory index by `(entity_type, normalised)`.

#### add(entity_type, text, `*`, surrogate=None)

Create a record for a new value (with a given *surrogate*, or one from the strategy).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### add_alias_form(surrogate, entity_type, text)

Make *text* (a surname alone, say) resolve to an existing record’s surrogate.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### alias(entity_type, text, surrogate)

Choose the surrogate for a value yourself (before it is first seen).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### as_of(relinks)

This table with the originals it had when it had seen *relinks* relinks (itself
when none came after), to put back a text written then; nothing is written through.

* **Return type:**
  [`MappingStore`](_autosummary/nyms.mapping.html.md#nyms.mapping.MappingStore)

#### issued()

The surrogates of this table as they were issued, those of other processes too.

* **Return type:**
  [`set`](https://docs.python.org/3/builtins/stdtypes.html#set)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### memo(key, factory)

`factory()` computed once per table state: the value derived from the records
(a compiled detector, say) is rebuilt only when [`signature`](_autosummary/nyms.html.md#nyms.MappingStore.signature) changes.

#### merge(records)

Write *records* (surrogate -> record dict, as an overlay collected them) if none
conflicts with what the store holds now; `False` (and nothing written) otherwise.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### *classmethod* overlay_of(base, overlay)

A store over *overlay* (which reads through to *base*’s store and writes aside),
starting from a copy of *base*’s index and derived values instead of re-reading every
record. *overlay* must show exactly *base*’s content when this is called.

#### records()

Every record. Read (and, with an encrypted store, decrypted) once per table
state, not once per call.

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`Record`](_autosummary/nyms.mapping.html.md#nyms.mapping.Record)]

#### *property* relinks *: [int](https://docs.python.org/3/builtins/functions.html#int)*

what a text is written under, to be
given to [`as_of()`](_autosummary/nyms.html.md#nyms.MappingStore.as_of) when its originals are put back.

* **Type:**
  How many times a record got another original

#### resolve(entity_type, text)

`(surrogate, suffix)` for *text*, creating the surrogate if the value is new.

*suffix* is a genitive ending found on an already known value, to be re-attached
after the surrogate (`[PERSON_1]` + `s`). It is empty for a new value: nyms does
not guess that an unknown `...s` is a genitive; if the base form appears later the
record is relinked to it.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### *property* signature *: [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[int](https://docs.python.org/3/builtins/functions.html#int), [int](https://docs.python.org/3/builtins/functions.html#int)]*

its size (so a record another process wrote
shows) and a counter of this store’s own writes (an alias or a relink keeps the size).

* **Type:**
  Changes whenever the table does

#### state_digest(`*`, key, nonce)

An HMAC under *key* of every surrogate, type and original, salted with *nonce* (so
two digests of one table cannot be linked): it changes when a record is added, set
aside or pointed at another value, and without *key* nothing in it can be guessed.

```pycon
>>> m = MappingStore()
>>> a = m.state_digest(key=b"k" * 32, nonce=b"n")
>>> _ = m.resolve("EMAIL", "ada@example.com")
>>> a == m.state_digest(key=b"k" * 32, nonce=b"n"), a == m.state_digest(key=b"k" * 32, nonce=b"o")
(False, False)
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### to_dict()

`{surrogate: original}`. This is the sensitive artefact; handle it as such.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### *class* nyms.Policy(name='default', include=None, exclude=frozenset({}), min_score=0.5, min_score_by_type=dict(), allow=frozenset({}), deny=frozenset({}), keep=None, actions=dict())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What to do with detected spans. See the module docstring.

#### accepts(span)

Whether *span* gets replaced by a surrogate under this policy (post-detection
decision). A span the policy transforms instead ([`transforms()`](_autosummary/nyms.html.md#nyms.Policy.transforms)) is not.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### action_for(entity_type)

`"replace"`, or the other action this policy takes on *entity_type*.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### detector_filter(detectors)

The detectors whose entity type this policy wants; a pre-detection filter.

A detector that declares no single type (a plain function, a model) can emit any, so
it is kept: the policy still decides on each span it finds, after detection.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)

#### *classmethod* narrative(\*\*changes)

Identifiers replaced and dates shifted: for a story told over time (a dispute, a
case history), where the intervals matter and the real dates should not leave.

```pycon
>>> Policy.narrative().action_for('DATE')
'shift'
```

* **Return type:**
  [`Policy`](_autosummary/nyms.policy.html.md#nyms.policy.Policy)

#### split(spans)

`(replaced, kept)` under this policy.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](_autosummary/nyms.spans.html.md#nyms.spans.Span)], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](_autosummary/nyms.spans.html.md#nyms.spans.Span)]]

#### transforms(span)

Whether *span* is one this policy transforms in place (shifts, generalises) rather
than replaces by a surrogate or keeps. The allow list keeps, the deny list replaces,
and the `keep` hook can veto, as for replacement.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### wants(entity_type)

Whether this policy acts on a type at all (pre-detection filter).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### with_names(\*names)

A copy whose deny list also holds *names* (casefolded): the parties you know.

```pycon
>>> p = Policy.default().with_names('Acme ApS')
>>> 'acme aps' in p.deny
True
```

* **Return type:**
  [`Policy`](_autosummary/nyms.policy.html.md#nyms.policy.Policy)

### *class* nyms.Pseudonymiser(project='default', `*`, detectors=None, post_detectors=(), policy=None, strategy=None, store=None, key=None, names=(), rootdir=None, encrypt=False, prefilter=False, quasi_scope=None, max_shift_days=400, places=None, place_level=1, address_locales=None, amount_scale_range=(1.25, 2.5), mask_keep=None, forms_store=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The facade. See the module docstring for the seams.

#### as_of(relinks)

This pseudonymiser with the originals its mapping had when it had seen *relinks*
relinks ([`MappingStore.as_of()`](_autosummary/nyms.html.md#nyms.MappingStore.as_of)), for putting back a text written then.

* **Return type:**
  [`Pseudonymiser`](_autosummary/nyms.core.html.md#nyms.core.Pseudonymiser)

#### check(text)

Originals from the mapping that occur in *text*: what would leak if it were sent.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### existing_key()

The project’s key when it has one, else `None`; unlike `key`, never
creates one. Raises `ValueError` as [`resolve_key()`](_autosummary/nyms.keys.html.md#nyms.keys.resolve_key) does (an
environment variable set but empty, say).

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### keep_forms_of_parts(result, given, parts)

Note how each text of *given* wrote its values, when they were pseudonymised as
one (*result*, with `parts_at`) and became *parts*
([`nyms.text.pseudonymise_texts()`](_autosummary/nyms.text.html.md#nyms.text.pseudonymise_texts)).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### pseudonymise(text, `*`, parts_at='')

Replace what the policy wants replaced in *text*. *parts_at*: what stands between
the texts it was joined from, when it is several
([`keep_forms_of_parts()`](_autosummary/nyms.html.md#nyms.Pseudonymiser.keep_forms_of_parts) takes them from there).

* **Return type:**
  [`Result`](_autosummary/nyms.core.html.md#nyms.core.Result)

#### reidentify(text, `*`, written=mappingproxy({}), alone=True)

Put the originals back in *text* (a model’s answer, or the pseudonymised text
: itself). When *text* is exactly what this project recently returned (the
  document’s own round trip), a value it wrote in more than one way (`Mette Holm`,
  then 
  <br/>
  ```
  ``
  ```
  <br/>
  Mette

Holm\`\`) comes back as each occurrence was written; any other text
: gets the stored original. *written* says it for single places, by the number of the
  surrogate among those in *text* that stand exactly as they were issued, from 0:
  `{number: (surrogate, how it was written)}`; one that names another surrogate
  than stands there is ignored. Without *alone*, a surname that a text has only alone
  gets the stored original unless *written* says otherwise.

* **Return type:**
  [`Reidentified`](_autosummary/nyms.core.html.md#nyms.core.Reidentified)

#### standing(text)

`(offset, surrogate)` of those [`reidentify()`](_autosummary/nyms.html.md#nyms.Pseudonymiser.reidentify) numbers for its *written*.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

#### state_secret(`*`, create=False)

A random secret of the project, kept beside its local mapping and never in what is
shared: what a digest of the mapping is keyed with when the project has no key (see
[`nyms.tree.mapping_state()`](_autosummary/nyms.tree.html.md#nyms.tree.mapping_state)). It is not a key, so making it pins nothing.
`None` for a store the caller gave (there is no folder to keep it in), when there is
none yet and *create* is false, or when it cannot be read or written; never raises.

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### *property* token_re *: [Pattern](https://docs.python.org/3/library/re.html#re.Pattern)*

the one definition that shields them
from re-detection and lists the leftover ones. A strategy without a fixed shape (random
words) falls back to the keyed-hash shape.

* **Type:**
  The shape of the tokens the strategy issues

#### written_forms(result)

How each occurrence of a value was written in the text *result* came from, for the
surrogates where that is not simply the stored original (`_surface_forms()`), a
surname alone as itself; a line end is `\n`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### *class* nyms.QiReport(kept_by_type=dict(), per_person=dict(), guesses=list(), probe=None, probe_unparsed=False, unplaced=0)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What [`qi_report()`](_autosummary/nyms.html.md#nyms.qi_report) returns.

#### guesses *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[Guess](_autosummary/nyms.probe.html.md#nyms.probe.Guess)]*

what the probe inferred (empty without a probe)

#### kept_by_type *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]]*

kept quasi-identifier texts by entity type

#### per_person *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]]]*

the kept quasi-identifiers in the paragraphs it appears in

* **Type:**
  for each person surrogate

#### probe *: [str](https://docs.python.org/3/builtins/stdtypes.html#str) | [None](https://docs.python.org/3/builtins/constants.html#None)* *= None*

`None` when no probe ran

#### probe_unparsed *: [bool](https://docs.python.org/3/builtins/functions.html#bool)* *= False*

“no guesses” would mislead

* **Type:**
  the probe answered, but not in a form that could be read

#### unplaced *: [int](https://docs.python.org/3/builtins/functions.html#int)* *= 0*

kept spans left out because their text is not in the output as written (one held a
replaced value, or a stage-2 detector rewrote inside it): listing them would leak

### *class* nyms.RandomWords(n_words=2, wordlist=None, templates=<factory>, default_template='[{type}:{words}]')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Random readable words (a tokenisation vault): no key, no information about the value.

### *class* nyms.Reidentified(text, restored, unmatched, ambiguous=list(), dates_shifted_back=0, amounts_scaled_back=0)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What [`Pseudonymiser.reidentify()`](_autosummary/nyms.html.md#nyms.Pseudonymiser.reidentify) returns.

#### ambiguous *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]*

left as is

* **Type:**
  name parts a model kept alone (”Mr Zodiac”) that fit more than one person

#### amounts_scaled_back *: [int](https://docs.python.org/3/builtins/functions.html#int)* *= 0*

amounts divided by the project’s factor (policies that scale amounts)

#### dates_shifted_back *: [int](https://docs.python.org/3/builtins/functions.html#int)* *= 0*

dates moved back by the project’s offset (policies that shift dates)

### *class* nyms.Result(text, replaced, kept, replacements, report=dict(), post_replacements=list(), transformed=list(), spelled=list())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What [`Pseudonymiser.pseudonymise()`](_autosummary/nyms.html.md#nyms.Pseudonymiser.pseudonymise) returns. Spans refer to the normalised input
(NFC, line ends `\n`); [`text`](_autosummary/nyms.text.html.md#module-nyms.text) has `\r\n` again when the input used them
throughout, so slice the normalised input (`nyms.detect.normalise_text()`), not it.

#### *property* mapping *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]*

`{surrogate: original}` for this run only. Sensitive.

#### post_replacements *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[Span](_autosummary/nyms.spans.html.md#nyms.spans.Span), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]]*

Stage-2 replacements (`post_detectors`), with offsets in the stage-1 output.

#### spelled *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[list](https://docs.python.org/3/builtins/stdtypes.html#list)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str), [bool](https://docs.python.org/3/builtins/functions.html#bool)]]]*

one part,
unless it was given as several. Sensitive.

* **Type:**
  How each part of the text wrote its values (`Pseudonymiser._spelled()`)

#### transformed *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[Span](_autosummary/nyms.spans.html.md#nyms.spans.Span), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]]*

`(span, new)`.
Not surrogates, so not in [`mapping`](_autosummary/nyms.mapping.html.md#module-nyms.mapping).

* **Type:**
  Quasi-identifiers transformed in place (a date shifted or generalised)

### *class* nyms.Span(start, end, entity_type, text, score=1.0, detector='', value=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One detected occurrence of an entity in a text.

#### value *: [str](https://docs.python.org/3/builtins/stdtypes.html#str) | [None](https://docs.python.org/3/builtins/constants.html#None)* *= None*

a surname mention
(“Jensen”) that stands for a known full name (“Rasmus Jensen”).

* **Type:**
  The value this span stands for when it differs from the text

### nyms.apply_replacements(text, replacements)

Rebuild *text* with each span replaced by its string. Spans must not overlap.

```pycon
>>> apply_replacements('a b c', [(Span(2, 3, 'X', 'b'), 'B')])
'a B c'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.default_detectors(`*`, names=(), languages=('da', 'en'))

The deterministic detector set. *names* are the parties you already know.

Order does not matter for the result (overlaps are resolved afterwards), only for the
report’s grouping.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Detector`](_autosummary/nyms.html.md#nyms.Detector)]

### nyms.detect(text, detectors=None)

Run *detectors* (default: [`default_detectors()`](_autosummary/nyms.html.md#nyms.default_detectors)) and resolve overlaps.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](_autosummary/nyms.spans.html.md#nyms.spans.Span)]

### nyms.gazetteer_detector(names, `*`, name='gazetteer', entity_type='PERSON', score=1.0, surname_tail=True, value_of_name=None, single_word_score=0.85, short_name_letters=0, tail_over_lines=True, next_names=())

A detector for a list of known names (full names or first names), case-insensitive.

A first name followed by capitalised words extends to the full name when *surname_tail*
is true. A genitive `s` on the last word stays in the span; the mapping store decides
whether it is a genitive of a known value. *value_of_name* may map the matched text to the
canonical value it stands for (a surname to the full name). A first word of at most
*short_name_letters* letters (“Ib”, “Bo”, “Ea”) is a name only in Title Case and with
a surname after it: alone, or in capitals, it is a word (“Bo i en lejlighed”, “IB”,
“EA Games”). With *tail_over_lines* false the surname must be on its line. A tail ends before a conjunction and one of *names* or *next_names*.

```pycon
>>> d = gazetteer_detector(['Rasmus'])
>>> [s.text for s in d('Rasmus Jensens bil, og Rasmus selv.')]
['Rasmus Jensens', 'Rasmus']
```

* **Return type:**
  [`Detector`](_autosummary/nyms.html.md#nyms.Detector)

### nyms.known_values_detectors(records, `*`, extra_names=(), score=1.0, token_re=re.compile('##[A-Z][A-Z_]\*_[0-9a-f]{6,}##'), trades_before_tokens=True)

Detectors for what a project already knows: its values, their name components, its surrogates.

- every original in the mapping, by type: names through [`gazetteer_detector()`](_autosummary/nyms.html.md#nyms.gazetteer_detector) (word
  boundaries, genitive), everything else literally;
- for persons, each component (first name or surname) that identifies exactly one known
  person, standing for the full name (`Span.value`), scored above a lone first name from
  the bundled list so the known person wins; a component several known persons share
  stands for itself (`shared_components()`, under a detector name of its own,
  `SHARED_NAME_DETECTOR`: it may be part of an unknown person’s name);
- every surrogate already issued, as `SURROGATE_TYPE`, so the project’s own
  surrogates are never re-detected as names when pseudonymised text is processed again.
  *token_re* is the shape of the tokens the project’s strategy issues
  (`strategy.token_re`), so tokens issued elsewhere are protected too.

With *trades_before_tokens* a known word that is a trade too (“Smed”) is left alone right
before a person’s token: an earlier run left it there, describing that person.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Detector`](_autosummary/nyms.html.md#nyms.Detector)]

### nyms.local_mapping_store(project='default', `*`, rootdir=None, codec=None)

A `dol` file store of records under the project dir, optionally through *codec*.

*codec* is a pair `(encode: bytes -> bytes, decode: bytes -> bytes)` applied to the JSON
bytes of each record; see `encrypted()`. The project’s `meta.json` records which
codec the store was created with; a mismatch raises `StoreError`.

* **Return type:**
  [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### nyms.local_probe(model='qwen3.6:35b-a3b-coding', `*`, url=None, allow_remote=False)

A probe on a local Ollama model: the text stays on this machine. A server elsewhere
is refused here, when the probe is made, unless *allow_remote* (then the pseudonymised
text travels there).

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### nyms.normalise(entity_type, text)

The identity of a value for the purpose of “same surrogate”.

```pycon
>>> normalise('CPR', '010190-1234'), normalise('PERSON', ' Hans   JENSEN '), normalise('EMAIL', 'A@B.dk')
('0101901234', 'hans jensen', 'a@b.dk')
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.qi_report(result, `*`, probe=None, name='probe')

The identifying details *result* kept, and with a *probe* what a model infers from them.

Listed: kept quasi-identifiers (dates, postcodes, amounts, organisations) and any direct
identifier a policy chose to keep. Only a span whose text is in the output exactly as
written is listed ([`QiReport.unplaced`](_autosummary/nyms.html.md#nyms.QiReport.unplaced) counts the others), so the report never
carries an original value a replacement removed from inside a kept span.

Per person means: the details in the paragraphs where the person’s surrogate appears,
stage-2 people included (a text does not say which detail belongs to whom; proximity
does). A text without blank lines is one paragraph, so every person gets every detail.

The probe is given `result.text`, the pseudonymised text, never the original. A probe
failure raises [`DeidentificationError`](_autosummary/nyms.errors.html.md#nyms.errors.DeidentificationError) naming no text, whatever the
backend said. A reply that cannot be read sets [`QiReport.probe_unparsed`](_autosummary/nyms.html.md#nyms.QiReport.probe_unparsed).

* **Return type:**
  [`QiReport`](_autosummary/nyms.probe.html.md#nyms.probe.QiReport)

### nyms.readable(value, `*`, key, entity_type='VALUE', n_words=2, wordlist=None)

The stand-alone tool: a keyed hash of *value*, as readable words.

```pycon
>>> readable('010190-1234', key=b'0' * 32) == readable('010190-1234', key=b'0' * 32)
True
>>> readable('010190-1234', key=b'0' * 32) != readable('010190-1234', key=b'1' * 32)
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.resolve_overlaps(spans, \*, priority=<function default_priority>, trim_types=frozenset({'PERSON'}), not_names=frozenset({'and', 'att', 'attn', 'ceo', 'cfo', 'cto', 'dear', 'dr', 'eller', 'emne', 'et', 'frau', 'frk', 'fru', 'hej', 'herr', 'hi', 'hr', 'kære', 'madam', 'miss', 'mlle', 'mme', 'mobil', 'mr', 'mrs', 'ms', 'mvh', 'mx', 'og', 'or', 'prof', 'sir', 'subject', 'telefon', 'tlf', 'und', 'vedr', 'vedrørende'}), nobodys=frozenset({'accountant', 'administrerende', 'advokat', 'advokatfuldmægtig', 'advokatsekretær', 'afdelingsleder', 'analyst', 'architect', 'arkitekt', 'assistant', 'associate', 'attorney', 'barrister', 'bogholder', 'ceo', 'cfo', 'chairman', 'chairperson', 'chairwoman', 'chefkonsulent', 'consultant', 'cto', 'deputy', 'director', 'direktør', 'e-mail', 'email', 'executive', 'financial', 'formand', 'fuldmægtig', 'ingeniør', 'journalist', 'kasserer', 'konsulent', 'kontorchef', 'lawyer', 'legal', 'mail', 'manager', 'managing', 'mobil', 'mobile', 'næstformand', 'officer', 'paralegal', 'personalechef', 'phone', 'project', 'projektleder', 'revisor', 'sagsbehandler', 'salgschef', 'secretary', 'sekretær', 'senior', 'solicitor', 'specialkonsulent', 'teamleder', 'telefon', 'telephone', 'tlf', 'vicedirektør', 'web', 'økonomichef'}))

Keep a non-overlapping subset of *spans*, best first by *priority*, in text order.

A losing span whose type is in *trim_types* is cut back to the parts outside the winners
rather than dropped, so a name that runs into an address is still pseudonymised. The
words of *not_names* (casefolded) are stripped from the ends of what is left, and a piece
of a name that is only words of *nobodys* (a job: “Konsulent”) is no one’s.

```pycon
>>> s = [Span(0, 4, 'A', 'aaaa', 0.5), Span(2, 6, 'B', 'bbbb', 0.9), Span(8, 9, 'C', 'c')]
>>> [x.entity_type for x in resolve_overlaps(s)]
['B', 'C']
>>> p = Span(0, 14, 'PERSON', 'Jane Smith\nBak', 0.9)
>>> a = Span(11, 25, 'ADDRESS', 'Baker Street 2', 1.0)
>>> [(x.entity_type, x.text) for x in resolve_overlaps([p, a])]
[('PERSON', 'Jane Smith'), ('ADDRESS', 'Baker Street 2')]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](_autosummary/nyms.spans.html.md#nyms.spans.Span)]

### nyms.words_from_bytes(data, `*`, n=2, wordlist=None)

Render *data* as *n* words from *wordlist* (default: the EFF short list).

The integer value of the bytes is written in base `len(wordlist)`; the lowest *n*
digits become words. Each word of the default list carries log2(1296) = 10.3 bits, so
two words identify about 1.7 million values and three about 2.2 billion.

```pycon
>>> words_from_bytes(bytes([0, 0, 0, 1]), n=2)
['aardvark', 'abandoned']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### Modules

| [`addresses`](_autosummary/nyms.addresses.html.md#module-nyms.addresses)       | Candidate generators for whole street addresses: what a judging model needs to be shown.                                                                                                                                                                                                                    |
|----------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`core`](_autosummary/nyms.core.html.md#module-nyms.core)                 | The facade: detect, pseudonymise, re-identify, check.                                                                                                                                                                                                                                                       |
| [`data`](_autosummary/nyms.data.html.md#module-nyms.data)                 | Bundled data files (data), shipped inside the wheel.                                                                                                                                                                                                                                                        |
| [`detection`](_autosummary/nyms.detection.html.md#module-nyms.detection)       | Named detection set-ups: which detectors run first, which run on the pseudonymised text.                                                                                                                                                                                                                    |
| [`documents`](_autosummary/nyms.documents.html.md#module-nyms.documents)       | The text of a document file, for reading only: a `.docx` with the standard library, a `.pdf` with `pypdf` (the `pdf` extra).                                                                                                                                                                                |
| [`errors`](_autosummary/nyms.errors.html.md#module-nyms.errors)             | The one error a caller of the functions other programs call has to handle.                                                                                                                                                                                                                                  |
| [`keys`](_autosummary/nyms.keys.html.md#module-nyms.keys)                 | Key management for a single user or a small team: where the project's secret lives.                                                                                                                                                                                                                         |
| [`labelled`](_autosummary/nyms.labelled.html.md#module-nyms.labelled)         | Names nobody knows, read from their place: after a label only a person follows ("Navn: Zerlinda Markovitz", a "Deltagere:" list), after the close of a letter ("Med venlig hilsen", then the name on the next line), nyms#106 and nyms#123, or above the street of the person the letter greets (nyms#149). |
| [`lexicon`](_autosummary/nyms.lexicon.html.md#module-nyms.lexicon)           | Words that stand beside a person's name without being part of it.                                                                                                                                                                                                                                           |
| [`mapping`](_autosummary/nyms.mapping.html.md#module-nyms.mapping)           | The reversible mapping store: surrogate <-> original, per project, on a `dol` store.                                                                                                                                                                                                                        |
| [`markdown`](_autosummary/nyms.markdown.html.md#module-nyms.markdown)         | Where a Markdown text holds links, and the YAML at its top.                                                                                                                                                                                                                                                 |
| [`mcp_server`](_autosummary/nyms.mcp_server.html.md#module-nyms.mcp_server)     | An MCP server over [`nyms.tools`](_autosummary/nyms.tools.html.md#module-nyms.tools), with its own allow-list (`pip install nyms[mcp]`).                                                                                                                                                        |
| [`model_detect`](_autosummary/nyms.model_detect.html.md#module-nyms.model_detect) | Model-based detectors: a language model decides what is sensitive, at the detectors seam.                                                                                                                                                                                                                   |
| [`policy`](_autosummary/nyms.policy.html.md#module-nyms.policy)             | The sensitivity policy: which detected spans get replaced, which are kept and reported.                                                                                                                                                                                                                     |
| [`probe`](_autosummary/nyms.probe.html.md#module-nyms.probe)               | How identifying the text remains: the quasi-identifiers a run kept, and an optional model's guesses.                                                                                                                                                                                                        |
| [`quasi`](_autosummary/nyms.quasi.html.md#module-nyms.quasi)               | Quasi-identifiers: dates shifted by a keyed offset, values coarsened, re-identification risk counted.                                                                                                                                                                                                       |
| [`routes`](_autosummary/nyms.routes.html.md#module-nyms.routes)             | Model routes by data class: which kind of model may see which data, and on what terms.                                                                                                                                                                                                                      |
| [`settings`](_autosummary/nyms.settings.html.md#module-nyms.settings)         | Per-project settings: how a project pseudonymises when the caller says nothing more.                                                                                                                                                                                                                        |
| [`span_detect`](_autosummary/nyms.span_detect.html.md#module-nyms.span_detect)   | A span-classification model as a detector (GLiNER): labels spans directly, on this machine.                                                                                                                                                                                                                 |
| [`spans`](_autosummary/nyms.spans.html.md#module-nyms.spans)               | Spans: where a detector found something, and how findings are merged and applied.                                                                                                                                                                                                                           |
| [`surrogates`](_autosummary/nyms.surrogates.html.md#module-nyms.surrogates)     | Surrogate (pseudonym) generation: what replaces a detected value.                                                                                                                                                                                                                                           |
| [`taxonomy`](_autosummary/nyms.taxonomy.html.md#module-nyms.taxonomy)         | The entity taxonomy: what kinds of things nyms detects, and how sensitive each is.                                                                                                                                                                                                                          |
| [`text`](_autosummary/nyms.text.html.md#module-nyms.text)                 | The functions other programs call: text in, text out, one function per direction.                                                                                                                                                                                                                           |
| [`tools`](_autosummary/nyms.tools.html.md#module-nyms.tools)               | The SSOT of operations: plain functions, JSON-able in and out, surface-agnostic.                                                                                                                                                                                                                            |
| [`tree`](_autosummary/nyms.tree.html.md#module-nyms.tree)                 | A folder in, a pseudonymised sibling folder and a manifest out, and the way back.                                                                                                                                                                                                                           |


# _autosummary/nyms.addresses.html.md

# nyms.addresses

Candidate generators for whole street addresses: what a judging model needs to be shown.

A judge such as [`nyms.model_detect.JevDetector`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.JevDetector) answers one question per candidate
span and cannot produce a span nobody proposed, so a street address (`9 Corvane Wynd,
Edinburgh EH1 2NG`) is lost unless some generator forms it whole. [`address_candidates()`](_autosummary/nyms.addresses.html.md#nyms.addresses.address_candidates)
does, from three cheap pieces, none of which decides anything:

- a **street part**: a number and a street word, English order (`221 Quillon Street, Apt
  4B`, `Flat 2, 18 Thistlewick Lane`; ordinals and directions: `350 5th Avenue`,
  `77 W 42nd St`), Danish, Norwegian, Swedish and German compounds (`Tjørnekrogvej 7,
  2. tv`, `Hauptstraße 5`, `Karl-Marx-Allee 1`), those written as two words or with a
  > prefix or an article phrase (`Karl Johans gate 1`, `Gl. Kongevej 5`, `Unter den
  > Linden 77`), French (`14 rue des Ormeaux-Bleus`). A number and capitalised words with
  > no street word (`1 Broadway`) is a candidate only as the head of a chain that ends in
  > a postcode;
- a **locality part**: capitalised words, numbers and postcode tokens after a comma or a line
  break (`Portland, OR 97205`, `Ranelagh, Dublin 6, D06 X2P4`, `8000 Aarhus C`,
  `111 51 Stockholm`);
- a **block line**: a line that is only a locality with a postcode, or a `PO Box`.

Adjacent parts are merged: a street part followed by up to [`MAX_LOCALITY_PARTS`](_autosummary/nyms.addresses.html.md#nyms.addresses.MAX_LOCALITY_PARTS) short
locality parts is one candidate when the chain ends in a postcode, and the street part stays a
candidate by itself. A part holding a title, a role or a company suffix (`stop_tokens`) ends
a chain. All carry the type `ADDRESS` at score 0.3, like every candidate.

The street words, orders, prefixes and postcode shapes are data, one entry per locale, in
`data/address_locales.json`: a new locale is an entry there, not a regex edit.

```pycon
>>> [s.text for s in address_candidates("sent to 9 Corvane Wynd, Edinburgh EH1 2NG today")]
['9 Corvane Wynd, Edinburgh EH1 2NG', '9 Corvane Wynd']
>>> [s.text for s in address_candidates("på Karl Johans gate 1, 0154 Oslo.")][0]
'Karl Johans gate 1, 0154 Oslo'
```

### Module Attributes

| [`CANDIDATE_SCORE`](_autosummary/nyms.addresses.html.md#nyms.addresses.CANDIDATE_SCORE)    | a judge decides, nothing here is evidence.                                |
|---------------------------------------------------------------------|---------------------------------------------------------------------------|
| [`MAX_LOCALITY_PARTS`](_autosummary/nyms.addresses.html.md#nyms.addresses.MAX_LOCALITY_PARTS) | How many locality parts a street part may be chained to.                  |
| [`MAX_MIDDLE_TOKENS`](_autosummary/nyms.addresses.html.md#nyms.addresses.MAX_MIDDLE_TOKENS)  | How many words a part between the street and the postcode may have.       |
| [`LOCALES_PATH`](_autosummary/nyms.addresses.html.md#nyms.addresses.LOCALES_PATH)       | street words, orders, prefixes, postcodes (data, not regex).              |
| [`STREET_RE`](_autosummary/nyms.addresses.html.md#nyms.addresses.STREET_RE)          | The packaged table's compiled street regexes, kept under their old names. |

### Functions

| [`address_candidates`](_autosummary/nyms.addresses.html.md#nyms.addresses.address_candidates)(text)                | Whole-address candidates in *text*: street parts, street-plus-locality chains, block lines.                                                                                      |
|------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`compile_streets`](_autosummary/nyms.addresses.html.md#nyms.addresses.compile_streets)([table])                | The street regex (all orders), and the two chain-only regexes of names without a street word (number first, number last), built from a locale table (default: the packaged one). |
| [`has_postcode`](_autosummary/nyms.addresses.html.md#nyms.addresses.has_postcode)(fragment)                  | Whether *fragment* holds a postcode in one of the supported shapes.                                                                                                              |
| [`load_locales`](_autosummary/nyms.addresses.html.md#nyms.addresses.load_locales)([path])                    | The locale table as data (see the `_about` entry of `address_locales.json`).                                                                                                     |
| [`make_address_candidates`](_autosummary/nyms.addresses.html.md#nyms.addresses.make_address_candidates)([table])        | A candidate generator built from a locale table (default: the packaged one).                                                                                                     |
| [`make_has_postcode`](_autosummary/nyms.addresses.html.md#nyms.addresses.make_has_postcode)([table])              | [`has_postcode()`](_autosummary/nyms.addresses.html.md#nyms.addresses.has_postcode) for a locale table (default: the packaged one), compiled once.                                                   |
| [`postcode_end`](_autosummary/nyms.addresses.html.md#nyms.addresses.postcode_end)(fragment, \*[, postcodes]) | Where the first postcode in *fragment* ends, or `None` when it holds none.                                                                                                       |
| [`validate_table`](_autosummary/nyms.addresses.html.md#nyms.addresses.validate_table)(table)                   | *table* if it is a well-formed locale table, else a `ValueError` naming the entry.                                                                                               |

### nyms.addresses.CANDIDATE_SCORE *= 0.3*

a judge decides, nothing here is evidence.

* **Type:**
  Candidates carry this score

### nyms.addresses.LOCALES_PATH *= PosixPath('/home/runner/work/nyms/nyms/nyms/data/address_locales.json')*

street words, orders, prefixes, postcodes (data, not regex).

* **Type:**
  The per-locale table

### nyms.addresses.MAX_LOCALITY_PARTS *= 4*

How many locality parts a street part may be chained to.

### nyms.addresses.MAX_MIDDLE_TOKENS *= 3*

How many words a part between the street and the postcode may have.

### nyms.addresses.STREET_RE *= re.compile("(?<![\\\\w])(?:(?:(?:(?:Apartment|Floor|Suite|Flat|Room|Unit|Apt|Ste|Fl|Rm|\\\\#))\\\\.?[ \\\\t]\*[\\\\w\\\\-/]{1,5},[ \\\\t]\*)?\\\\d{1,5}[A-Za-z]?(?:[-–]\\\\d{1,5})?[ \\\\t]+(?:(?:North|South|East|West|NE|NW|SE|SW|E|N|S)*

The packaged table’s compiled street regexes, kept under their old names.

### nyms.addresses.address_candidates(text)

Whole-address candidates in *text*: street parts, street-plus-locality chains, block lines.

The packaged locale table’s [`make_address_candidates()`](_autosummary/nyms.addresses.html.md#nyms.addresses.make_address_candidates).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](_autosummary/nyms.spans.html.md#nyms.spans.Span)]

### nyms.addresses.compile_streets(table=None)

The street regex (all orders), and the two chain-only regexes of names without a
street word (number first, number last), built from a locale table (default: the
packaged one).

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`Pattern`](https://docs.python.org/3/library/re.html#re.Pattern), [`Pattern`](https://docs.python.org/3/library/re.html#re.Pattern), [`Pattern`](https://docs.python.org/3/library/re.html#re.Pattern)]

### nyms.addresses.has_postcode(fragment)

Whether *fragment* holds a postcode in one of the supported shapes.

```pycon
>>> has_postcode("Edinburgh EH1 2NG"), has_postcode("Portland, OR 97205"), has_postcode("Mr Jones")
(True, True, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### nyms.addresses.load_locales(path=PosixPath('/home/runner/work/nyms/nyms/nyms/data/address_locales.json'))

The locale table as data (see the `_about` entry of `address_locales.json`).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.addresses.make_address_candidates(table=None)

A candidate generator built from a locale table (default: the packaged one).

The street words, orders, prefixes, units, directions, postcodes, stop tokens, months and
not-a-place words all come from *table*, so a new locale is data only. The table is
validated and compiled when the generator is made, not on every call.

```pycon
>>> text = "asuu Satamakatu 12, ZZ100 Helsinki"
>>> [s.text for s in address_candidates(text)]
['Satamakatu 12']
>>> table = load_locales()
>>> table["locales"]["fi"] = {"order": "number-last", "suffixes": ["katu"],
...                           "postcodes": [r"ZZ\d{3}[ \t]+{WORD}"]}
>>> [s.text for s in make_address_candidates(table)(text)]
['Satamakatu 12, ZZ100 Helsinki', 'Satamakatu 12']
```

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](_autosummary/nyms.spans.html.md#nyms.spans.Span)]]

### nyms.addresses.make_has_postcode(table=None)

[`has_postcode()`](_autosummary/nyms.addresses.html.md#nyms.addresses.has_postcode) for a locale table (default: the packaged one), compiled once.

```pycon
>>> table = load_locales()
>>> table["locales"]["x"] = {"order": "number-last", "postcodes": [r"ZZ\d{3}\b"]}
>>> make_has_postcode(table)("ZZ100 Helsinki"), has_postcode("ZZ100 Helsinki")
(True, False)
```

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`bool`](https://docs.python.org/3/builtins/functions.html#bool)]

### nyms.addresses.postcode_end(fragment, `*`, postcodes=None)

Where the first postcode in *fragment* ends, or `None` when it holds none.

*postcodes* are the compiled shapes of a locale table (default: the packaged ones).

```pycon
>>> postcode_end("Edinburgh EH1 2NG Thanks"), postcode_end("Mr Jones")
(17, None)
```

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.addresses.validate_table(table)

*table* if it is a well-formed locale table, else a `ValueError` naming the entry.

Each locale needs an `order` in `_ORDERS`; each of its lists holds non-empty
strings (an empty one would match everywhere); the postcodes must compile. The top-level
`stop_tokens`, `months` and `not_a_place` are lists of non-empty strings, and each
`not_a_place` entry compiles as a regular expression.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)


# _autosummary/nyms.core.html.md

# nyms.core

The facade: detect, pseudonymise, re-identify, check. One object, six seams.

```default
from nyms import Pseudonymiser
p = Pseudonymiser('case-2026', names=['Rasmus Jensen'])
result = p.pseudonymise(text)      # result.text goes to the AI; result.report says what happened
answer = p.reidentify(ai_output)   # answer.text has the originals back; answer.unmatched lists invented tokens
p.check(outgoing_text)             # originals that would leak, before anything is sent
```

The seams, each one keyword argument of [`Pseudonymiser`](_autosummary/nyms.core.html.md#nyms.core.Pseudonymiser):

Not seams, written directly on purpose: the span data model, the report’s shape, the
tolerant re-identification matcher, the order of the stages.

How a run works. The text is NFC-normalised and its line ends made `\n` (a text with
`\r\n` throughout gets them back in the output, and re-identified values follow the
line ends of the text they go into). Stage 1: every detector’s spans, overlap
resolution (strong spans before weak, longer before shorter), the policy’s split into
replaced and kept; an accepted span nested inside a kept one (a CPR number inside a URL the
policy keeps) is still replaced. New values enter the mapping, and a second pass adds
detectors for everything the project knows (its values, name components, its own surrogates)
so every occurrence is consistent. Stage 2, when `post_detectors` are given: they run on the
pseudonymised text, where the surrogates are protected from re-detection, and what they find
is replaced and added to the mapping too.

```pycon
>>> p = Pseudonymiser(store={})
>>> r = p.pseudonymise("Rasmus Jensen (CPR 010190-1234) skylder 12.500 kr. Rasmus Jensens advokat ringede.")
>>> r.text
'[PERSON_1] (CPR [CPR_1]) skylder [AMOUNT_1]. [PERSON_1]s advokat ringede.'
>>> p.reidentify("Svar: [PERSON_1] skal betale [AMOUNT_1]. [person 1]s sag.").text
'Svar: Rasmus Jensen skal betale 12.500 kr. Rasmus Jensens sag.'
>>> p.check("Rasmus Jensen bor her")
['Rasmus Jensen']
>>> p.pseudonymise(r.text).text == r.text   # idempotent: surrogates are never re-detected
True
```

### Module Attributes

| [`FORMS_KEPT`](_autosummary/nyms.core.html.md#nyms.core.FORMS_KEPT)           | How many recently pseudonymised texts keep their per-occurrence forms (see [`Pseudonymiser.reidentify()`](_autosummary/nyms.core.html.md#nyms.core.Pseudonymiser.reidentify)).   |
|-----------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`FORMS_ON_DISK`](_autosummary/nyms.core.html.md#nyms.core.FORMS_ON_DISK)        | How many of them the project keeps on disk, for a process that opens it again.                                                                             |
| [`FORMS_DROPPED`](_autosummary/nyms.core.html.md#nyms.core.FORMS_DROPPED)        | How many it has dropped since that it still knows gave their output.                                                                                       |
| [`KNOWN_NAME_DETECTORS`](_autosummary/nyms.core.html.md#nyms.core.KNOWN_NAME_DETECTORS) | exact, so a known name inside a kept span ("2023 Hans Jensen" read as a postcode and town) is still replaced.                                              |
| [`DATE_YIELDING_TYPES`](_autosummary/nyms.core.html.md#nyms.core.DATE_YIELDING_TYPES)  | Types a date beats outright when they overlap it (the date detector is the more specific).                                                                 |
| [`SHIELD_TYPES`](_autosummary/nyms.core.html.md#nyms.core.SHIELD_TYPES)         | Kept types whose spans shield their inside from the stage-2 (model) pass.                                                                                  |
| [`PROMOTABLE_TYPES`](_autosummary/nyms.core.html.md#nyms.core.PROMOTABLE_TYPES)     | structured identifiers, whose match is unambiguous.                                                                                                        |

### Classes

| [`Pseudonymiser`](_autosummary/nyms.core.html.md#nyms.core.Pseudonymiser)([project, detectors, ...])          | The facade.                                                                                 |
|----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------|
| [`Reidentified`](_autosummary/nyms.core.html.md#nyms.core.Reidentified)(text, restored, unmatched[, ...])    | What [`Pseudonymiser.reidentify()`](_autosummary/nyms.core.html.md#nyms.core.Pseudonymiser.reidentify) returns.   |
| [`Result`](_autosummary/nyms.core.html.md#nyms.core.Result)(text, replaced, kept, replacements[, ...]) | What [`Pseudonymiser.pseudonymise()`](_autosummary/nyms.core.html.md#nyms.core.Pseudonymiser.pseudonymise) returns. |

### nyms.core.DATE_YIELDING_TYPES *= frozenset({'PHONE', 'POSTCODE_CITY'})*

Types a date beats outright when they overlap it (the date detector is the more specific).

### nyms.core.FORMS_DROPPED *= 20000*

How many it has dropped since that it still knows gave their output.

### nyms.core.FORMS_KEPT *= 64*

How many recently pseudonymised texts keep their per-occurrence forms (see
[`Pseudonymiser.reidentify()`](_autosummary/nyms.core.html.md#nyms.core.Pseudonymiser.reidentify)).

### nyms.core.FORMS_ON_DISK *= 2000*

How many of them the project keeps on disk, for a process that opens it again.

### nyms.core.KNOWN_NAME_DETECTORS *= frozenset({'known_components', 'known_names', 'known_values', 'shared_components'})*

exact, so a known name
inside a kept span (“2023 Hans Jensen” read as a postcode and town) is still replaced.

* **Type:**
  Detectors of names the project knows (the parties, its table)

### nyms.core.PROMOTABLE_TYPES *= frozenset({'BANK_ACCOUNT', 'CASE_ID', 'CPR', 'CREDENTIAL', 'CVR', 'EMAIL', 'IBAN', 'ID_NUMBER', 'PHONE'})*

structured identifiers, whose match is
unambiguous. Names are not (a first name inside a kept date: “1. Maj 2024”).

* **Type:**
  Entity types promoted out of a kept container span

### *class* nyms.core.Pseudonymiser(project='default', `*`, detectors=None, post_detectors=(), policy=None, strategy=None, store=None, key=None, names=(), rootdir=None, encrypt=False, prefilter=False, quasi_scope=None, max_shift_days=400, places=None, place_level=1, address_locales=None, amount_scale_range=(1.25, 2.5), mask_keep=None, forms_store=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The facade. See the module docstring for the seams.

#### as_of(relinks)

This pseudonymiser with the originals its mapping had when it had seen *relinks*
relinks (`MappingStore.as_of()`), for putting back a text written then.

* **Return type:**
  [`Pseudonymiser`](_autosummary/nyms.core.html.md#nyms.core.Pseudonymiser)

#### check(text)

Originals from the mapping that occur in *text*: what would leak if it were sent.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### existing_key()

The project’s key when it has one, else `None`; unlike `key`, never
creates one. Raises `ValueError` as [`resolve_key()`](_autosummary/nyms.keys.html.md#nyms.keys.resolve_key) does (an
environment variable set but empty, say).

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### keep_forms_of_parts(result, given, parts)

Note how each text of *given* wrote its values, when they were pseudonymised as
one (*result*, with `parts_at`) and became *parts*
([`nyms.text.pseudonymise_texts()`](_autosummary/nyms.text.html.md#nyms.text.pseudonymise_texts)).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### pseudonymise(text, `*`, parts_at='')

Replace what the policy wants replaced in *text*. *parts_at*: what stands between
the texts it was joined from, when it is several
([`keep_forms_of_parts()`](_autosummary/nyms.core.html.md#nyms.core.Pseudonymiser.keep_forms_of_parts) takes them from there).

* **Return type:**
  [`Result`](_autosummary/nyms.core.html.md#nyms.core.Result)

#### reidentify(text, `*`, written=mappingproxy({}), alone=True)

Put the originals back in *text* (a model’s answer, or the pseudonymised text
: itself). When *text* is exactly what this project recently returned (the
  document’s own round trip), a value it wrote in more than one way (`Mette Holm`,
  then 
  <br/>
  ```
  ``
  ```
  <br/>
  Mette

Holm\`\`) comes back as each occurrence was written; any other text
: gets the stored original. *written* says it for single places, by the number of the
  surrogate among those in *text* that stand exactly as they were issued, from 0:
  `{number: (surrogate, how it was written)}`; one that names another surrogate
  than stands there is ignored. Without *alone*, a surname that a text has only alone
  gets the stored original unless *written* says otherwise.

* **Return type:**
  [`Reidentified`](_autosummary/nyms.core.html.md#nyms.core.Reidentified)

#### standing(text)

`(offset, surrogate)` of those [`reidentify()`](_autosummary/nyms.core.html.md#nyms.core.Pseudonymiser.reidentify) numbers for its *written*.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

#### state_secret(`*`, create=False)

A random secret of the project, kept beside its local mapping and never in what is
shared: what a digest of the mapping is keyed with when the project has no key (see
[`nyms.tree.mapping_state()`](_autosummary/nyms.tree.html.md#nyms.tree.mapping_state)). It is not a key, so making it pins nothing.
`None` for a store the caller gave (there is no folder to keep it in), when there is
none yet and *create* is false, or when it cannot be read or written; never raises.

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### *property* token_re *: [Pattern](https://docs.python.org/3/library/re.html#re.Pattern)*

the one definition that shields them
from re-detection and lists the leftover ones. A strategy without a fixed shape (random
words) falls back to the keyed-hash shape.

* **Type:**
  The shape of the tokens the strategy issues

#### written_forms(result)

How each occurrence of a value was written in the text *result* came from, for the
surrogates where that is not simply the stored original (`_surface_forms()`), a
surname alone as itself; a line end is `\n`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### *class* nyms.core.Reidentified(text, restored, unmatched, ambiguous=list(), dates_shifted_back=0, amounts_scaled_back=0)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What [`Pseudonymiser.reidentify()`](_autosummary/nyms.core.html.md#nyms.core.Pseudonymiser.reidentify) returns.

#### ambiguous *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]*

left as is

* **Type:**
  name parts a model kept alone (”Mr Zodiac”) that fit more than one person

#### amounts_scaled_back *: [int](https://docs.python.org/3/builtins/functions.html#int)* *= 0*

amounts divided by the project’s factor (policies that scale amounts)

#### dates_shifted_back *: [int](https://docs.python.org/3/builtins/functions.html#int)* *= 0*

dates moved back by the project’s offset (policies that shift dates)

### *class* nyms.core.Result(text, replaced, kept, replacements, report=dict(), post_replacements=list(), transformed=list(), spelled=list())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What [`Pseudonymiser.pseudonymise()`](_autosummary/nyms.core.html.md#nyms.core.Pseudonymiser.pseudonymise) returns. Spans refer to the normalised input
(NFC, line ends `\n`); `text` has `\r\n` again when the input used them
throughout, so slice the normalised input (`nyms.detect.normalise_text()`), not it.

#### *property* mapping *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]*

`{surrogate: original}` for this run only. Sensitive.

#### post_replacements *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[Span](_autosummary/nyms.spans.html.md#nyms.spans.Span), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]]*

Stage-2 replacements (`post_detectors`), with offsets in the stage-1 output.

#### spelled *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[list](https://docs.python.org/3/builtins/stdtypes.html#list)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str), [bool](https://docs.python.org/3/builtins/functions.html#bool)]]]*

one part,
unless it was given as several. Sensitive.

* **Type:**
  How each part of the text wrote its values (`Pseudonymiser._spelled()`)

#### transformed *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[Span](_autosummary/nyms.spans.html.md#nyms.spans.Span), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]]*

`(span, new)`.
Not surrogates, so not in [`mapping`](_autosummary/nyms.core.html.md#nyms.core.Result.mapping).

* **Type:**
  Quasi-identifiers transformed in place (a date shifted or generalised)

### nyms.core.SHIELD_TYPES *= frozenset({'URL'})*

Kept types whose spans shield their inside from the stage-2 (model) pass.


# _autosummary/nyms.data.html.md

# nyms.data

Bundled data files (data), shipped inside the wheel.

### Modules

| [`names`](_autosummary/nyms.data.names.html.md#module-nyms.data.names)         | Bundled data files (names), shipped inside the wheel.     |
|---------------------------------------------------------------------------------------|-----------------------------------------------------------|
| [`wordlists`](_autosummary/nyms.data.wordlists.html.md#module-nyms.data.wordlists) | Bundled data files (wordlists), shipped inside the wheel. |


# _autosummary/nyms.data.names.html.md

# nyms.data.names

Bundled data files (names), shipped inside the wheel.


# _autosummary/nyms.data.wordlists.html.md

# nyms.data.wordlists

Bundled data files (wordlists), shipped inside the wheel.


# _autosummary/nyms.detection.html.md

# nyms.detection

Named detection set-ups: which detectors run first, which run on the pseudonymised text.

The detector seam has two slots on [`nyms.Pseudonymiser`](_autosummary/nyms.html.md#nyms.Pseudonymiser): `detectors` (stage 1, on
the original text) and `post_detectors` (stage 2, on the text stage 1 already
pseudonymised, so a model there never sees what stage 1 caught). A **detection** is a name
for a filled pair, `"<stage 1>[+<stage 2>...]"`:

| detection              | stage 1 (sees the original)           | stage 2 (sees surrogates)   |
|------------------------|---------------------------------------|-----------------------------|
| `deterministic`        | regex, checksum, gazetteer (no model) | none                        |
| `claude`               | Claude via the subscription           | none                        |
| `local`                | a local Ollama model                  | none                        |
| `gliner`               | a GLiNER span model on this machine   | none                        |
| `jev`                  | Jev judging broad candidates          | none                        |
| `deterministic+claude` | regex, checksum, gazetteer            | Claude                      |
| `deterministic+local`  | regex, checksum, gazetteer            | a local Ollama model        |
| `deterministic+jev`    | regex, checksum, gazetteer            | Jev                         |

Any registered name may be chained (`deterministic+local+claude`). A new backend is one
entry in [`DETECTOR_FACTORIES`](_autosummary/nyms.detection.html.md#nyms.detection.DETECTOR_FACTORIES).

```pycon
>>> first, then = detection_detectors("deterministic")
>>> len(first) > 10, then
(True, [])
>>> sorted(DETECTOR_FACTORIES)
['claude', 'deterministic', 'gliner', 'jev', 'local']
```

### Module Attributes

| [`DETECTOR_FACTORIES`](_autosummary/nyms.detection.html.md#nyms.detection.DETECTOR_FACTORIES)   | names, claude_model, local_model, ollama_url, jev_model, gliner_model (each factory takes what it needs).   |
|-----------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------|

### Functions

| [`detection_detectors`](_autosummary/nyms.detection.html.md#nyms.detection.detection_detectors)([detection])   | `(detectors, post_detectors)` for a detection name.                           |
|-------------------------------------------------------------------------------------|-------------------------------------------------------------------------------|
| [`parse_detection`](_autosummary/nyms.detection.html.md#nyms.detection.parse_detection)(detection)         | `"deterministic+claude"` -> `["deterministic", "claude"]`, each name checked. |

### nyms.detection.DETECTOR_FACTORIES *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [Callable](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[..., [list](https://docs.python.org/3/builtins/stdtypes.html#list)]]* *= {'claude': <function \_claude>, 'deterministic': <function \_deterministic>, 'gliner': <function \_gliner>, 'jev': <function \_jev>, 'local': <function \_local>}*

names, claude_model,
local_model, ollama_url, jev_model, gliner_model (each factory takes what it needs).

* **Type:**
  name -> factory(\*\*options) -> list of detectors. Options

### nyms.detection.detection_detectors(detection='deterministic', \*\*options)

`(detectors, post_detectors)` for a detection name. Model backends are built
lazily here, but nothing is called until text is processed.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list), [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)]

### nyms.detection.parse_detection(detection)

`"deterministic+claude"` -> `["deterministic", "claude"]`, each name checked.

```pycon
>>> parse_detection(" deterministic + local ")
['deterministic', 'local']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]


# _autosummary/nyms.documents.html.md

# nyms.documents

The text of a document file, for reading only: a `.docx` with the standard library, a
`.pdf` with `pypdf` (the `pdf` extra).

What comes out is the text of the body, headers, footers, footnotes, endnotes and comments,
one paragraph a line, table cells included. Nothing else of the file is carried over:
formatting, pictures, charts, document properties (author, company) and tracked deletions
stay behind, which is what pseudonymising a copy wants. There is no way back into the
original layout; a re-identified answer is text. Ruby readings are dropped. Text shown in
capitals by its style is stored as typed, so a name typed in lower case comes out in lower
case, where detectors see it less well.

[`EXTRACTORS`](_autosummary/nyms.documents.html.md#nyms.documents.EXTRACTORS) maps a suffix to such a function; another format is one more
`path -> str` entry, given to [`nyms.tree.pseudonymise_tree()`](_autosummary/nyms.tree.html.md#nyms.tree.pseudonymise_tree).

A PDF is read the same way, one way only (nyms#6): the text layer of its pages, in the order
`pypdf` finds it. A scan has no text layer and comes out empty; letters a PDF places one
by one may come out spaced (`H a n s`), where no detector reads a name, so **check the
text of a PDF before sharing it**. Without `pypdf` installed, `.pdf` is not in
[`EXTRACTORS`](_autosummary/nyms.documents.html.md#nyms.documents.EXTRACTORS), and a folder run leaves PDF files out, as it does any unknown file.

### Module Attributes

| [`MAX_UNPACKED_BYTES`](_autosummary/nyms.documents.html.md#nyms.documents.MAX_UNPACKED_BYTES)   | limits on what is unpacked (a zip bomb is far beyond them, a long book well within)                                                                                                                                |
|-----------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`MAX_PDF_PAGES`](_autosummary/nyms.documents.html.md#nyms.documents.MAX_PDF_PAGES)        | pages read, characters of text kept, bytes of page content (summed over pages, so one stream shared by every page counts once per page), and the seconds and bytes of memory the child process reading it may use. |
| [`EXTRACTORS`](_autosummary/nyms.documents.html.md#nyms.documents.EXTRACTORS)           | suffix -> `path -> text`, for files whose text is not the file itself (`.pdf` only when `pypdf` 6 or later is installed)                                                                                           |

### Functions

| [`docx_text`](_autosummary/nyms.documents.html.md#nyms.documents.docx_text)(path)                | The running text of the `.docx` file at *path*.                            |
|---------------------------------------------------------------------------------|----------------------------------------------------------------------------|
| [`pdf_text`](_autosummary/nyms.documents.html.md#nyms.documents.pdf_text)(path, \*[, isolated]) | The text layer of the `.pdf` file at *path*, page by page (needs `pypdf`). |

### nyms.documents.EXTRACTORS *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [Callable](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[Path](https://docs.python.org/3/library/pathlib.html#pathlib.Path)], [str](https://docs.python.org/3/builtins/stdtypes.html#str)]]* *= mappingproxy({'.docx': <function docx_text>})*

suffix -> `path -> text`, for files whose text is not the file itself (`.pdf` only
when `pypdf` 6 or later is installed)

### nyms.documents.MAX_PDF_PAGES *= 2000*

pages read, characters of text kept, bytes of page content (summed over
pages, so one stream shared by every page counts once per page), and the seconds and bytes
of memory the child process reading it may use. A small file can hold forms drawn
thousands of times or fonts that take gigabytes; only a process that can be killed bounds
them all.

* **Type:**
  limits on a PDF

### nyms.documents.MAX_UNPACKED_BYTES *= 33554432*

limits on what is unpacked (a zip bomb is far beyond them, a long book well within)

### nyms.documents.docx_text(path)

The running text of the `.docx` file at *path*.

Raises `ValueError` (naming no file) for anything that is not a readable document.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.documents.pdf_text(path, `*`, isolated=True)

The text layer of the `.pdf` file at *path*, page by page (needs `pypdf`).

Read in a child process (*isolated*, the default) that is killed past
`MAX_PDF_SECONDS` and may use `MAX_PDF_MEMORY_BYTES` (on POSIX); starting it
costs about 0.15 s a file (`isolated=False` reads in this process, for trusted files). Raises
`ValueError` (naming no file) for anything that is not a readable PDF, an encrypted one
or one beyond the limits included, and `ImportError` when `pypdf` is not installed (a
broken install is a `ValueError`, so a folder run leaves the file out).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)


# _autosummary/nyms.errors.html.md

# nyms.errors

The one error a caller of the functions other programs call has to handle.

[`DeidentificationError`](_autosummary/nyms.errors.html.md#nyms.errors.DeidentificationError) means “nothing was pseudonymised, nothing partial was
returned”: a model pass was unreachable, timed out or answered something unparseable, or the
mapping store could not be opened. A caller that stores or sends text should then neither
store nor send it, and retry later. The message never quotes the text being processed.

### Exceptions

| [`DamagedRecordWarning`](_autosummary/nyms.errors.html.md#nyms.errors.DamagedRecordWarning)   | Records of the mapping could not be read and are left aside: text holding their surrogates is not restored until they are put back from a backup.                                                                                                                            |
|-------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`DateSettingWarning`](_autosummary/nyms.errors.html.md#nyms.errors.DateSettingWarning)     | The dates of a restored text may be wrong: they were moved back with another setting than the one on file, in a project where an earlier version kept none; or under a `quasi_scope` that moved none; or not at all, by a policy that moves no dates in a project that does. |
| [`DeidentificationError`](_autosummary/nyms.errors.html.md#nyms.errors.DeidentificationError)  | Pseudonymisation failed as a whole; no partial result exists.                                                                                                                                                                                                                |
| [`KeyTextError`](_autosummary/nyms.errors.html.md#nyms.errors.KeyTextError)           | The text of a key is neither hex nor base64.                                                                                                                                                                                                                                 |
| [`MappingChangedWarning`](_autosummary/nyms.errors.html.md#nyms.errors.MappingChangedWarning)  | What is being restored was written under another state of the mapping (records added or set aside since) or another key: check what came back.                                                                                                                               |
| [`OtherRootKeyError`](_autosummary/nyms.errors.html.md#nyms.errors.OtherRootKeyError)      | The root key set now is another one than the project was keyed by.                                                                                                                                                                                                           |
| [`WeakKeyWarning`](_autosummary/nyms.errors.html.md#nyms.errors.WeakKeyWarning)         | The key or root key in the environment may have been typed: it could be guessed from what a pseudonymised folder carries.                                                                                                                                                    |

### *exception* nyms.errors.DamagedRecordWarning

Bases: [`UserWarning`](https://docs.python.org/3/builtins/exceptions.html#UserWarning)

Records of the mapping could not be read and are left aside: text holding their
surrogates is not restored until they are put back from a backup.

### *exception* nyms.errors.DateSettingWarning

Bases: [`UserWarning`](https://docs.python.org/3/builtins/exceptions.html#UserWarning)

The dates of a restored text may be wrong: they were moved back with another setting
than the one on file, in a project where an earlier version kept none; or under a
`quasi_scope` that moved none; or not at all, by a policy that moves no dates in a
project that does.

### *exception* nyms.errors.DeidentificationError

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

Pseudonymisation failed as a whole; no partial result exists.

### *exception* nyms.errors.KeyTextError

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

The text of a key is neither hex nor base64.

### *exception* nyms.errors.MappingChangedWarning

Bases: [`UserWarning`](https://docs.python.org/3/builtins/exceptions.html#UserWarning)

What is being restored was written under another state of the mapping (records added
or set aside since) or another key: check what came back.

### *exception* nyms.errors.OtherRootKeyError

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

The root key set now is another one than the project was keyed by.

### *exception* nyms.errors.WeakKeyWarning

Bases: [`UserWarning`](https://docs.python.org/3/builtins/exceptions.html#UserWarning)

The key or root key in the environment may have been typed: it could be guessed from what a
pseudonymised folder carries. Make a random one.


# _autosummary/nyms.keys.html.md

# nyms.keys

Key management for a single user or a small team: where the project’s secret lives.

The key is the “additional information” of GDPR Art. 4(5): whoever holds it and the mapping
store can re-identify. So it never sits next to the pseudonymised text, and never inside the
mapping store’s directory. Resolution order of [`resolve_key()`](_autosummary/nyms.keys.html.md#nyms.keys.resolve_key):

1. the environment, for CI and scripted use (hex or base64): `NYMS_KEY`, used as it is
   for **every** project (so under a keyed strategy one value gets one token in all of them,
   which links the projects); or `NYMS_ROOT_KEY`, a root from which each project gets its
   own key ([`derive_project_key()`](_autosummary/nyms.keys.html.md#nyms.keys.derive_project_key)). Setting both is an error. The root never replaces
   a key a project already has: a project with a key file keeps using it, and one keyed by a
   passphrase is refused, so what was made before the root stays readable. The first time the
   root keys a project, a marker (`<project>.root`, which holds no key) is left where
   its key file would be: from then on a run without the root refuses to make a random key for
   it, a run with the root refuses a key file that appeared since, and a run whose root gives
   the project another key (a changed root) is refused too: the marker holds a check of the
   key (`_key_check()`), which says neither the key nor the root;
2. a per-project key file under the user’s config dir (`~/.config/nyms/keys/<project>.key`,
   mode 0600), created with 32 random bytes on first use;
3. a passphrase, when one is given, derived with scrypt (stdlib) and a per-project salt
   stored next to the key file.

Replacements this seam allows: the `keyring` package (OS keychain), `config2py`’s layered
resolution, `age` recipients, an external KMS. Each is one `key=` argument to the
facade. Rotation is a new project (keyed-hash surrogates change with the key by construction;
counter surrogates survive it, since they live in the store).

```pycon
>>> import tempfile, os
>>> d = tempfile.mkdtemp()
>>> k1 = resolve_key('demo', key_dir=d, env_var=None)
>>> len(k1), k1 == resolve_key('demo', key_dir=d, env_var=None)
(32, True)
>>> derive_key('correct horse', salt=b'salt' * 4) == derive_key('correct horse', salt=b'salt' * 4)
True
```

### Module Attributes

| [`MIN_ROOT_KEY_BYTES`](_autosummary/nyms.keys.html.md#nyms.keys.MIN_ROOT_KEY_BYTES)     | shortest root key accepted, in bytes                                                                                                                             |
|-------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`RANDOM_KEY_COMMAND`](_autosummary/nyms.keys.html.md#nyms.keys.RANDOM_KEY_COMMAND)     | what to run for a key nobody can guess                                                                                                                           |
| [`MIN_DISTINCT_KEY_BYTES`](_autosummary/nyms.keys.html.md#nyms.keys.MIN_DISTINCT_KEY_BYTES) | a key with fewer different bytes than this, or fewer different steps from one byte to the next ("00112233..."), was typed: 16 random bytes have about 15 of each |
| [`MIN_KIND_CHANGES`](_autosummary/nyms.keys.html.md#nyms.keys.MIN_KIND_CHANGES)       | letters that go from one kind (a, A, 1, +) to another at fewer than this share of their steps are words: about two steps in three do in random base64            |

### Functions

| [`config_dir`](_autosummary/nyms.keys.html.md#nyms.keys.config_dir)()                               | `$XDG_CONFIG_HOME/nyms` or `~/.config/nyms`.                                                                                                                                                                                                                 |
|---------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`data_dir`](_autosummary/nyms.keys.html.md#nyms.keys.data_dir)()                                 | `$XDG_DATA_HOME/nyms` or `~/.local/share/nyms`: where mapping stores live by default.                                                                                                                                                                        |
| [`decode_key`](_autosummary/nyms.keys.html.md#nyms.keys.decode_key)(text)                           | A key from its hex or base64 text form.                                                                                                                                                                                                                      |
| [`derive_key`](_autosummary/nyms.keys.html.md#nyms.keys.derive_key)(passphrase, \*, salt[, length]) | scrypt key derivation (stdlib).                                                                                                                                                                                                                              |
| [`derive_project_key`](_autosummary/nyms.keys.html.md#nyms.keys.derive_project_key)(root, project)          | The key of *project* under the root key *root*: HKDF-SHA256 (RFC 5869) with the project name as context, so no project's key reveals the root or another project's.                                                                                          |
| `key_path`(project, \*[, key_dir])                                                          |                                                                                                                                                                                                                                                              |
| [`looks_typed`](_autosummary/nyms.keys.html.md#nyms.keys.looks_typed)(text)                          | Whether *text*, a key in hex or base64, looks like one someone typed rather than one a machine drew: few different bytes or a count ("00112233..."), bytes that are readable text, or base64 that reads as words.                                            |
| [`private_secret`](_autosummary/nyms.keys.html.md#nyms.keys.private_secret)(path, \*[, create])         | The random secret in the file *path*, made (32 bytes, readable by its owner only, as a key file is) when it is missing and *create* is true; `None` when it is missing and *create* is false, or when it cannot be read, written, or is too short to be one. |
| [`resolve_key`](_autosummary/nyms.keys.html.md#nyms.keys.resolve_key)([project, env_var, ...])       | The project's key, by the resolution order in the module docstring.                                                                                                                                                                                          |

### nyms.keys.MIN_DISTINCT_KEY_BYTES *= 9*

a key with fewer different bytes than this, or fewer different steps from one byte to
the next (“00112233…”), was typed: 16 random bytes have about 15 of each

### nyms.keys.MIN_KIND_CHANGES *= 0.3*

letters that go from one kind (a, A, 1, +) to another at fewer than this share of their
steps are words: about two steps in three do in random base64

### nyms.keys.MIN_ROOT_KEY_BYTES *= 16*

shortest root key accepted, in bytes

### nyms.keys.RANDOM_KEY_COMMAND *= 'python -c "import secrets; print(secrets.token_hex(32))"'*

what to run for a key nobody can guess

### nyms.keys.config_dir()

`$XDG_CONFIG_HOME/nyms` or `~/.config/nyms`.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### nyms.keys.data_dir()

`$XDG_DATA_HOME/nyms` or `~/.local/share/nyms`: where mapping stores live by default.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### nyms.keys.decode_key(text)

A key from its hex or base64 text form.

```pycon
>>> decode_key('00' * 32) == bytes(32)
True
```

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

### nyms.keys.derive_key(passphrase, `*`, salt, length=32)

scrypt key derivation (stdlib). Argon2id is the replacement when `argon2-cffi` is wanted.

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

### nyms.keys.derive_project_key(root, project)

The key of *project* under the root key *root*: HKDF-SHA256 (RFC 5869) with the
project name as context, so no project’s key reveals the root or another project’s.
The name counts without its letter case, since on a case-insensitive disk two spellings
are one store. (Where they are two stores, both have one key; changing that now would
change the key of every project with a capital in its name.)

```pycon
>>> root = bytes(range(32))
>>> len(derive_project_key(root, "a")), derive_project_key(root, "a") == derive_project_key(root, "b")
(32, False)
```

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

### nyms.keys.looks_typed(text)

Whether *text*, a key in hex or base64, looks like one someone typed rather than one
a machine drew: few different bytes or a count (“00112233…”), bytes that are readable
text, or base64 that reads as words. It does not find every weak key: base64 that mixes
its letters as a password does, or text in another encoding than UTF-8, passes. A random
one of 32 bytes is taken for typed less than once in ten thousand, one of 16 bytes in
base64 about once in 500.

```pycon
>>> looks_typed("a" * 32), looks_typed("CorrectHorseBatteryStaple123")
(True, True)
>>> looks_typed("00112233445566778899aabbccddeeff")
True
>>> looks_typed("8f1c0b7ad25e4396f0b81d6c3a9e5274")
False
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### nyms.keys.private_secret(path, `*`, create=False)

The random secret in the file *path*, made (32 bytes, readable by its owner only, as a
key file is) when it is missing and *create* is true; `None` when it is missing and
*create* is false, or when it cannot be read, written, or is too short to be one. Never
raises: a caller that cannot have it goes on without it.

```pycon
>>> from tempfile import TemporaryDirectory
>>> with TemporaryDirectory() as d:
...     a = private_secret(Path(d) / "s", create=True)
...     (len(a), private_secret(Path(d) / "s") == a, private_secret(Path(d) / "t"))
(32, True, None)
```

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.keys.resolve_key(project='default', `*`, env_var='NYMS_KEY', root_env_var='NYMS_ROOT_KEY', key_dir=None, passphrase=None, create=True)

The project’s key, by the resolution order in the module docstring.

`env_var=None` ignores the environment altogether, the root key included.
Raises `FileNotFoundError` when no key exists and *create* is false, `ValueError`
when both environment variables are set, when either is set but empty, when
a *passphrase* is given while the root is set, when the root is set for a project
keyed by a passphrase, when a key or salt would be made for a project the root keys,
when the root is set for such a project and a key file has appeared since, or
([`OtherRootKeyError`](_autosummary/nyms.errors.html.md#nyms.errors.OtherRootKeyError)) when the root is another one than the project
was keyed by. Warns ([`WeakKeyWarning`](_autosummary/nyms.errors.html.md#nyms.errors.WeakKeyWarning)) when the environment’s key
looks typed ([`looks_typed()`](_autosummary/nyms.keys.html.md#nyms.keys.looks_typed)).

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)


# _autosummary/nyms.labelled.html.md

# nyms.labelled

Names nobody knows, read from their place: after a label only a person follows
(“Navn: Zerlinda Markovitz”, a “Deltagere:” list), after the close of a letter (“Med venlig
hilsen”, then the name on the next line), nyms#106 and nyms#123, or above the street of the
person the letter greets (nyms#149).

The words of such a name are in no list, so the place is all there is to go by, and a form may
hold something else there (“Navn: Ikke oplyst”, “Attendees: Sales Director”). So a name here is
one line or part of one, two to four words, none of them an everyday word, a job or a heading.
It is also only ever added: where another detector already reads a name, that reading stands
(`nyms.detect.detect_raw()`).

```pycon
>>> [s.text for s in LabelledNames()("Navn: Zerlinda Markovitz\nTlf. 12 34 56 78")]
['Zerlinda Markovitz']
>>> [s.text for s in LabelledNames()("Med venlig hilsen\n\nZerlinda Markovitz\nAdvokat")]
['Zerlinda Markovitz']
>>> LabelledNames()("Name: Not Applicable")
[]
>>> [s.text for s in LabelledNames()("Zorbeth Quorndal\nVestergade 12\n\nKære Zorbeth,")]
['Zorbeth Quorndal']
```

### Module Attributes

| [`MAX_LISTED`](_autosummary/nyms.labelled.html.md#nyms.labelled.MAX_LISTED)   | how many lines under a label are read as its list   |
|---------------------------------------------------------------|-----------------------------------------------------|
| [`MAX_LINE`](_autosummary/nyms.labelled.html.md#nyms.labelled.MAX_LINE)     | how long a label, or a line that is a name, may be  |

### Classes

| [`LabelledNames`](_autosummary/nyms.labelled.html.md#nyms.labelled.LabelledNames)([name, entity_type, score])   | The detector: `LabelledNames()(text)` gives the names read from their place.   |
|----------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------|

### *class* nyms.labelled.LabelledNames(name='labelled_name', entity_type='PERSON', score=0.6)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The detector: `LabelledNames()(text)` gives the names read from their place.

#### score *: [float](https://docs.python.org/3/builtins/functions.html#float)* *= 0.6*

strong enough to win over a guess that runs on to the next line, and weaker than any
name read by a word of its own

### nyms.labelled.MAX_LINE *= 160*

how long a label, or a line that is a name, may be

### nyms.labelled.MAX_LISTED *= 200*

how many lines under a label are read as its list


# _autosummary/nyms.lexicon.html.md

# nyms.lexicon

Words that stand beside a person’s name without being part of it.

One home for the titles, roles, greetings and labels that the span arithmetic
([`nyms.spans`](_autosummary/nyms.spans.html.md#module-nyms.spans)) and the pipeline ([`nyms.core`](_autosummary/nyms.core.html.md#module-nyms.core)) must not store as a person’s name:
stored as a value, such a word would be replaced everywhere in the project from then on
(“Our CEO agreed.” becoming “Our [PERSON_4] agreed.”), and the round trip would no longer be
exact. [`BESIDE_NAMES`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.BESIDE_NAMES) and [`NEVER_SURNAMES`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.NEVER_SURNAMES) are never a name. Role words
(“Dommer”, “Partner”, “Kasserer”) are sometimes surnames (“Bo Dommer”), so nothing strips them:
telling the two apart needs the text around the name.

Month names and other capitalised words that are also first names (Jan, Maj) are left out
on purpose: rejecting them would leave a real name in clear, which is worse.

### Module Attributes

| [`BESIDE_NAMES`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.BESIDE_NAMES)                 | stored as a value, such a word would be replaced everywhere in the project from then on; stripped from a trimmed piece, and never stored as a leftover name part                                                                                                                                  |
|-------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`BESIDE_VALUES_AND_NAMES`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.BESIDE_VALUES_AND_NAMES)      | the small words that are no one's name in lower case either (not "per", "to", "om", "ved": given names, some of them among the commonest)                                                                                                                                                         |
| [`BESIDE_VALUES`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.BESIDE_VALUES)                | a model's span that holds one and a value already moved says nothing more than that value, unless it was read as a person ([`BESIDE_VALUES_AND_NAMES`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.BESIDE_VALUES_AND_NAMES))                                                                                              |
| [`NOBODYS_NAMES`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.NOBODYS_NAMES)                | Coo is a surname; not Tel, Fax: rare surnames): a value a detector stored with one ("Jensen CEO", "Brown Tlf") never makes a lone "CEO" or "Tlf" stand for that person                                                                                                                            |
| [`NOT_GIVEN_NAMES`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.NOT_GIVEN_NAMES)              | a trade, a place, a family, a relative, a profession ("Bager Jensen", "Hotel Christiansen", "Familien Jensen", "Overlæge Nielsen").                                                                                                                                                               |
| [`LABEL_HEADS`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.LABEL_HEADS)                  | ", "Mobile phone:", "Cpr-nr.:"): a name wrapped onto the next line stops before such a line, as before "Subject:" (nyms#87).                                                                                                                                                                      |
| [`NEVER_SURNAMES`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.NEVER_SURNAMES)               | letter labels that are never a surname, though some are given names elsewhere (not Dato or Hilsen: Dato is a Georgian given name and a Spanish surname): stripped from a trimmed piece wherever they stand                                                                                        |
| [`PARTICLES`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.PARTICLES)                    | What stands before a surname in small letters ("Mette von Lund"), never a name alone.                                                                                                                                                                                                             |
| [`MONTHS_AS_NAMES`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.MONTHS_AS_NAMES)              | a name only with a surname after them.                                                                                                                                                                                                                                                            |
| [`NOT_NAMES`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.NOT_NAMES)                    | what a trimmed piece loses at its ends                                                                                                                                                                                                                                                            |
| [`PRONOUNS`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.PRONOUNS)                     | Pronouns and indefinites, English and Danish ("I" is also the Danish plural you).                                                                                                                                                                                                                 |
| [`ROLE_NOUNS`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.ROLE_NOUNS)                   | Generic role nouns of forms and letters ("Customer", "IT manager", "Kunden").                                                                                                                                                                                                                     |
| [`JOB_WORDS`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.JOB_WORDS)                    | A line made only of these words, under a name, says what the person does ("Advokat", "Senior Project Manager"): never part of the name (nyms#114).                                                                                                                                                |
| [`SURNAME_JOB_WORDS`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.SURNAME_JOB_WORDS)            | Job words that end a real name now and then ("Maria Garcia Sales", "Neymar Santos Junior"): after a name on its line they stay with it.                                                                                                                                                           |
| [`ROLE_SURNAMES`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.ROLE_SURNAMES)                | a job only after a name that already ends in a common surname ("Ole Holm Jensen Partner").                                                                                                                                                                                                        |
| [`NOBODYS_COMPONENTS`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.NOBODYS_COMPONENTS)           | "Advokat" is not "Hans Jensen Advokat" (nyms#114).                                                                                                                                                                                                                                                |
| [`STATUS_WORDS`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.STATUS_WORDS)                 | never the surname a wide gap is read over for.                                                                                                                                                                                                                                                    |
| [`JOINING_WORDS`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.JOINING_WORDS)                | What a model takes for a person though it names no one (nyms#77, measured in docs/research/gliner-measured-2026-12-10.md): a PERSON span made only of these words is dropped by [`nyms.span_detect.GlinerDetector`](_autosummary/nyms.span_detect.html.md#nyms.span_detect.GlinerDetector). |
| [`PERSON_LOWER_CASE_STOP_WORDS`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.PERSON_LOWER_CASE_STOP_WORDS) | a model's PERSON span made only of these, written in lower case, is noise (nyms#98).                                                                                                                                                                                                              |
| [`LABELLED_NAME_DETECTOR`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.LABELLED_NAME_DETECTOR)       | The name of the detector in [`nyms.labelled`](_autosummary/nyms.labelled.html.md#module-nyms.labelled).                                                                                                                                                                                  |
| [`LISTED_SURNAME_DETECTOR`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.LISTED_SURNAME_DETECTOR)      | The detector of a common surname alone (`nyms.detect._listed_surname()`).                                                                                                                                                                                                                         |
| [`PEOPLE_LABELS`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.PEOPLE_LABELS)                | Labels a list of people follows.                                                                                                                                                                                                                                                                  |
| [`PERSON_LABELS`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.PERSON_LABELS)                | Labels only a person follows (nyms#106).                                                                                                                                                                                                                                                          |
| [`SIGN_OFFS`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.SIGN_OFFS)                    | Closing lines a sender's name follows, on the next line or after them.                                                                                                                                                                                                                            |
| [`WORDY_SIGN_OFFS`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.WORDY_SIGN_OFFS)              | with the name on the same line, only before a comma or "!".                                                                                                                                                                                                                                       |
| [`ORGANISATION_ENDINGS`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.ORGANISATION_ENDINGS)         | Word endings of a team, a body or a firm ("Kundeservice Teamet", "Acme Holdings").                                                                                                                                                                                                                |
| [`ASSOCIATION_ENDINGS`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.ASSOCIATION_ENDINGS)          | Word endings of an association's name in the definite form ("Boligforeningen Fremtiden", "Grundejerlauget Solbakken"), beside those: a name on a line that opens with one is no person.                                                                                                           |
| [`FORM_WORDS`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.FORM_WORDS)                   | Ikke oplyst", "Signed by: Both Parties"), or a line under a sign-off ("See Attached"), written by hand for nyms.                                                                                                                                                                                  |

### Functions

| [`fold_apostrophes`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.fold_apostrophes)(text)   | *text* with the typographic apostrophe, which word processors put in for the typed one, as the typed one: "O’Brien" and "O'Brien" are one name.                                                         |
|---------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`name_words`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.name_words)(names)        | The words of *names*, casefolded and split at anything not a letter (as a trimmed piece is): a name someone declared ("Anne Mobil") outranks this module's lists, so these words are taken out of them. |

### nyms.lexicon.ASSOCIATION_ENDINGS *= ('team', 'teamet', 'teams', 'afdeling', 'afdelingen', 'department', 'dept', 'service', 'services', 'office', 'kontor', 'kontoret', 'sekretariat', 'sekretariatet', 'gruppe', 'gruppen', 'group', 'board', 'bestyrelse', 'bestyrelsen', 'udvalg', 'udvalget', 'committee', 'forening', 'foreningen', 'selskab', 'selskabet', 'holding', 'holdings', 'meeting', 'møde', 'mødet', 'solutions', 'ledelse', 'ledelsen', 'bogholderi', 'praksis', 'ordfører', 'vejleder', 'leder', 'chef', 'lauget', 'klubben', 'skolen', 'kirken', 'banken', 'fonden', 'rådet', 'nævnet', 'huset', 'menigheden')*

Word endings of an association’s name in the definite form (“Boligforeningen Fremtiden”,
“Grundejerlauget Solbakken”), beside those: a name on a line that opens with one is no person.

### nyms.lexicon.BESIDE_NAMES *= frozenset({'and', 'dear', 'dr', 'eller', 'et', 'frau', 'frk', 'fru', 'hej', 'herr', 'hi', 'hr', 'kære', 'madam', 'miss', 'mlle', 'mme', 'mr', 'mrs', 'ms', 'mx', 'og', 'or', 'prof', 'sir', 'und'})*

stored as a value, such a word would be replaced everywhere in the project
from then on; stripped from a trimmed piece, and never stored as a leftover name part

* **Type:**
  never a name

### nyms.lexicon.BESIDE_VALUES *= frozenset({'about', 'af', 'after', 'at', 'before', 'by', 'ca', 'd', 'den', 'efter', 'for', 'fra', 'from', 'hos', 'i', 'in', 'inden', 'kl', 'med', 'of', 'om', 'on', 'per', 'pr', 'på', 'siden', 'since', 'the', 'til', 'till', 'to', 'until', 'ved'})*

a
model’s span that holds one and a value already moved says nothing more than that value,
unless it was read as a person ([`BESIDE_VALUES_AND_NAMES`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.BESIDE_VALUES_AND_NAMES))

* **Type:**
  small words written beside a date or an amount, in lower case (”hos”, ”den”, ”from”)

### nyms.lexicon.BESIDE_VALUES_AND_NAMES *= frozenset({'den', 'fra', 'from', 'hos', 'kl', 'since', 'til', 'until'})*

the small words that are no one’s name in lower case either (not “per”, “to”, “om”, “ved”:
given names, some of them among the commonest)

### nyms.lexicon.FORM_WORDS *= frozenset({'above', 'action', 'actions', 'address', 'administrator', 'adresse', 'adviser', 'advisor', 'advokaten', 'afklaring', 'agenda', 'all', 'alle', 'anden', 'andre', 'angives', 'angivet', 'anonym', 'anonymous', 'anonymt', 'any', 'applicable', 'assistant', 'attached', 'auditor', 'available', 'baby', 'barn', 'barnet', 'begge', 'bekræftet', 'below', 'bemærkning', 'bemærkninger', 'besked', 'beskyttede', 'beskyttet', 'block', 'blokbogstaver', 'board', 'both', 'boy', 'budget', 'by', 'call', 'capital', 'child', 'christmas', 'city', 'client', 'company', 'concern', 'confirmed', 'contact', 'coordinator', 'counsel', 'country', 'cross', 'customer', 'daglig', 'dagsorden', 'debitor', 'der', 'deres', 'designer', 'developer', 'din', 'direct', 'director', 'directors', 'direkte', 'direktøren', 'dit', 'diverse', 'doctor', 'doe', 'draft', 'dreng', 'drift', 'each', 'easter', 'editor', 'efternavn', 'either', 'ejer', 'ejeren', 'eksempel', 'email', 'emne', 'employed', 'employee', 'employer', 'enclosed', 'endelig', 'enhver', 'every', 'example', 'far', 'father', 'fax', 'fellow', 'female', 'final', 'finance', 'firm', 'firma', 'firmaet', 'first', 'flere', 'following', 'formand', 'fornavn', 'forward', 'forælder', 'forældre', 'founder', 'fra', 'from', 'fulde', 'full', 'følgende', 'første', 'gammel', 'garden', 'girl', 'given', 'glædelig', 'god', 'godkendelse', 'godkendt', 'godt', 'good', 'great', 'guest', 'guests', 'guide', 'gæst', 'gæster', 'happy', 'head', 'hele', 'hemmelig', 'her', 'here', 'holidays', 'human', 'hver', 'ialt', 'id', 'ikke', 'indehaver', 'ingen', 'intern', 'intet', 'ipsum', 'item', 'items', 'jeres', 'jul', 'jurist', 'kirkens', 'klient', 'klienten', 'known', 'konsulent', 'kontakt', 'koordinator', 'kors', 'kreditor', 'kunde', 'kunden', 'kunder', 'kundeservice', 'kvartal', 'kvinde', 'land', 'landlord', 'last', 'lead', 'leads', 'lejer', 'lejeren', 'letters', 'list', 'liste', 'looking', 'lorem', 'læge', 'lægehus', 'lægehuset', 'lærer', 'madam', 'mail', 'male', 'mand', 'marketing', 'master', 'may', 'medarbejder', 'medarbejdere', 'medlem', 'medlemmer', 'mellemnavn', 'member', 'members', 'merry', 'middle', 'minutes', 'mobil', 'mobile', 'mor', 'mother', 'møde', 'name', 'names', 'navn', 'navne', 'nedenfor', 'neither', 'new', 'next', 'no', 'none', 'nordisk', 'not', 'note', 'notes', 'novo', 'nr', 'number', 'nummer', 'nurse', 'ny', 'nye', 'nyt', 'nytår', 'næste', 'office', 'old', 'operations', 'oplyses', 'oplyst', 'optional', 'organisation', 'organization', 'other', 'others', 'our', 'ovenfor', 'overlæge', 'oversigt', 'owner', 'parent', 'parents', 'parter', 'parties', 'partner', 'partners', 'party', 'patient', 'patienten', 'pending', 'personale', 'phone', 'pige', 'placeholder', 'plan', 'please', 'point', 'points', 'politisk', 'practice', 'praktikant', 'president', 'principal', 'print', 'professor', 'project', 'projekt', 'provided', 'prøve', 'punkt', 'punkter', 'påkrævet', 'påske', 'rapport', 'rapporten', 'red', 'redacted', 'redaktør', 'ref', 'referat', 'referatet', 'relevant', 'reply', 'report', 'representative', 'repræsentant', 'required', 'resources', 'ring', 'rådgiver', 'salg', 'same', 'samme', 'sample', 'se', 'see', 'sekretær', 'self', 'sendt', 'senere', 'sent', 'several', 'sidste', 'signature', 'signed', 'sir', 'skolens', 'slettet', 'sommer', 'soon', 'speak', 'specialist', 'staff', 'status', 'steps', 'street', 'summary', 'supervisor', 'support', 'surname', 'svar', 'sygeplejerske', 'tabel', 'table', 'talk', 'tba', 'tbd', 'teacher', 'teknisk', 'tel', 'telefon', 'tenant', 'test', 'their', 'there', 'total', 'uden', 'udfyldes', 'udfyldt', 'udkast', 'udlejer', 'udvikler', 'ukendt', 'ukendte', 'under', 'underskrevet', 'underskrift', 'unknown', 'update', 'valgfri', 'various', 'vedhæftet', 'vedlagt', 'vej', 'venligst', 'version', 'vigtig', 'vigtige', 'vigtigt', 'virksomhed', 'virksomheden', 'vores', 'weekend', 'whom', 'withheld', 'xxx', 'year', 'your', 'økonomi'})*

Ikke oplyst”, “Signed by:
Both Parties”), or a line under a sign-off (“See Attached”), written by hand for nyms. None
is a name of any frequency; a phrase with one is no name read from its place.

* **Type:**
  Everyday words a form may hold where a name is asked for (”Navn

### nyms.lexicon.JOB_WORDS *= frozenset({'accountant', 'administrerende', 'advokat', 'advokatfuldmægtig', 'advokatsekretær', 'afdelingsleder', 'analyst', 'architect', 'arkitekt', 'assistant', 'associate', 'attorney', 'barrister', 'bogholder', 'ceo', 'cfo', 'chairman', 'chairperson', 'chairwoman', 'chefkonsulent', 'chief', 'consultant', 'cto', 'deputy', 'director', 'direktør', 'engineer', 'executive', 'financial', 'formand', 'fuldmægtig', 'ingeniør', 'journalist', 'junior', 'kasserer', 'konsulent', 'kontorchef', 'lawyer', 'legal', 'manager', 'managing', 'næstformand', 'officer', 'paralegal', 'personalechef', 'project', 'projektleder', 'revisor', 'sagsbehandler', 'sales', 'salgschef', 'secretary', 'sekretær', 'senior', 'solicitor', 'specialkonsulent', 'teamleder', 'vicedirektør', 'økonomichef'})*

A line made only of these words, under a name, says what the person does (“Advokat”,
“Senior Project Manager”): never part of the name (nyms#114). No word that is also a name
(a test checks the bundled lists), so none of partner, leder, smed, major.

### nyms.lexicon.JOINING_WORDS *= frozenset({'a', 'and', 'det', 'eller', 'en', 'et', 'og', 'or', 'the'})*

What a model takes for a person though it names no one (nyms#77, measured in
docs/research/gliner-measured-2026-12-10.md): a PERSON span made only of these words is
dropped by [`nyms.span_detect.GlinerDetector`](_autosummary/nyms.span_detect.html.md#nyms.span_detect.GlinerDetector). Joining words come with them
(“Sir or Madam”, “the customer”), though never alone (`Or` is a given name); not the titles
of [`BESIDE_NAMES`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.BESIDE_NAMES), some of which are surnames (Herr).

### nyms.lexicon.LABELLED_NAME_DETECTOR *= 'labelled_name'*

The name of the detector in [`nyms.labelled`](_autosummary/nyms.labelled.html.md#module-nyms.labelled).

### nyms.lexicon.LABEL_HEADS *= frozenset({'account', 'address', 'adresse', 'arbejde', 'attachment', 'attachments', 'bemærk', 'bilag', 'cpr', 'cpr-nr', 'cvr', 'cvr-nr', 'direct', 'direkte', 'e-mail', 'email', 'emne', 'fwd', 'homepage', 'journal', 'journalnr', 'kontonr', 'mail', 'mobil', 'mobile', 'modtaget', 'note', 'phone', 'privat', 'private', 're', 'received', 'ref', 'reference', 'reply', 'sag', 'sagsnr', 'sendt', 'sent', 'subject', 'svar', 'telefon', 'tlf', 'vedr', 'web', 'website', 'work'})*

“, “Mobile
phone:”, “Cpr-nr.:”): a name wrapped onto the next line stops before such a line, as
before “Subject:” (nyms#87). Only known first words: “Holm sagde:” is a surname wrapped
into prose, and a shape rule cannot tell the two apart. Never a word that is also a name
(Case, Date, Dato, Reg). Lower case, compared casefolded.

* **Type:**
  first words of a field label whose later words may be lower case (”Sent from

### nyms.lexicon.LISTED_SURNAME_DETECTOR *= 'listed_surname'*

The detector of a common surname alone (`nyms.detect._listed_surname()`).

### nyms.lexicon.MONTHS_AS_NAMES *= ('April', 'June', 'Maj')*

a name only with a surname after them.

* **Type:**
  Months that are first names too

### nyms.lexicon.NEVER_SURNAMES *= frozenset({'att', 'attn', 'ceo', 'cfo', 'cto', 'emne', 'mobil', 'mvh', 'subject', 'telefon', 'tlf', 'vedr', 'vedrørende'})*

letter labels that are never a surname, though some are given names elsewhere (not Dato
or Hilsen: Dato is a Georgian given name and a Spanish surname): stripped from a trimmed
piece wherever they stand

### nyms.lexicon.NOBODYS_COMPONENTS *= frozenset({'accountant', 'administrerende', 'advokat', 'advokatfuldmægtig', 'advokatsekretær', 'afdelingsleder', 'analyst', 'architect', 'arkitekt', 'assistant', 'associate', 'attorney', 'barrister', 'bogholder', 'ceo', 'cfo', 'chairman', 'chairperson', 'chairwoman', 'chefkonsulent', 'consultant', 'cto', 'deputy', 'director', 'direktør', 'e-mail', 'email', 'executive', 'financial', 'formand', 'fuldmægtig', 'ingeniør', 'journalist', 'kasserer', 'konsulent', 'kontorchef', 'lawyer', 'legal', 'mail', 'manager', 'managing', 'mobil', 'mobile', 'næstformand', 'officer', 'paralegal', 'personalechef', 'phone', 'project', 'projektleder', 'revisor', 'sagsbehandler', 'salgschef', 'secretary', 'sekretær', 'senior', 'solicitor', 'specialkonsulent', 'teamleder', 'telefon', 'telephone', 'tlf', 'vicedirektør', 'web', 'økonomichef'})*

“Advokat” is
not “Hans Jensen Advokat” (nyms#114). A name the caller gives is another matter.

* **Type:**
  Words that alone never stand for a person, whatever name they were read into

### nyms.lexicon.NOBODYS_NAMES *= frozenset({'ceo', 'cfo', 'cto', 'mobil', 'telefon', 'tlf'})*

Coo is a surname;
not Tel, Fax: rare surnames): a value a detector stored with one (“Jensen CEO”, “Brown
Tlf”) never makes a lone “CEO” or “Tlf” stand for that person

* **Type:**
  abbreviations and labels that are no one’s name in any case (not COO

### nyms.lexicon.NOT_GIVEN_NAMES *= frozenset({'adjunkt', 'aunt', 'auntie', 'bager', 'bageren', 'bageri', 'bedstefar', 'bedstemor', 'biskop', 'borgmester', 'cafe', 'café', 'captain', 'chef', 'colonel', 'detective', 'doctor', 'doktor', 'dyrlæge', 'enkefru', 'familie', 'familien', 'familierne', 'families', 'family', 'farbror', 'farfar', 'farmor', 'faster', 'fisker', 'fiskeren', 'frisør', 'frisøren', 'fætter', 'gartner', 'gartneren', 'grandfather', 'grandma', 'grandmother', 'grandpa', 'granny', 'grosserer', 'gård', 'gårdejer', 'gården', 'hotel', 'inspector', 'jordemoder', 'kaptajn', 'konsul', 'kro', 'kroen', 'kusine', 'købmand', 'købmanden', 'landmand', 'lektor', 'lieutenant', 'læge', 'lægen', 'løjtnant', 'maler', 'mekaniker', 'morbror', 'morfar', 'mormor', 'moster', 'murer', 'nabo', 'naboen', 'nurse', 'oberst', 'officer', 'oldefar', 'oldemor', 'onkel', 'overlæge', 'provst', 'præst', 'præsten', 'rektor', 'restaurant', 'reverend', 'sergeant', 'skoleinspektør', 'skrædder', 'slagter', 'slagteren', 'smed', 'smeden', 'sygeplejerske', 'tandlæge', 'tante', 'tømrer', 'uncle', 'vognmand'})*

a trade, a
place, a family, a relative, a profession (“Bager Jensen”, “Hotel Christiansen”, “Familien
Jensen”, “Overlæge Nielsen”). Kept out of the name, as a title is, so only the surname is
replaced and the word never stands for the person in a later document (nyms#108). Never a
word that is also a given name (a test checks the bundled lists), nor a common surname
(Major, Judge, Baker, Smith, Butcher, Constable, Villa, Pastor). A rarer surname here
(Smed, Bager, Fisker) that opens a two-part surname with no given name before it stays
outside the name: the trade-off nyms#108 chose. Lower case, compared casefolded.

* **Type:**
  capitalised words that stand before a surname and are no one’s given name

### nyms.lexicon.NOT_NAMES *= frozenset({'and', 'att', 'attn', 'ceo', 'cfo', 'cto', 'dear', 'dr', 'eller', 'emne', 'et', 'frau', 'frk', 'fru', 'hej', 'herr', 'hi', 'hr', 'kære', 'madam', 'miss', 'mlle', 'mme', 'mobil', 'mr', 'mrs', 'ms', 'mvh', 'mx', 'og', 'or', 'prof', 'sir', 'subject', 'telefon', 'tlf', 'und', 'vedr', 'vedrørende'})*

what a trimmed piece loses at its ends

* **Type:**
  never a name, wherever it stands

### nyms.lexicon.ORGANISATION_ENDINGS *= ('team', 'teamet', 'teams', 'afdeling', 'afdelingen', 'department', 'dept', 'service', 'services', 'office', 'kontor', 'kontoret', 'sekretariat', 'sekretariatet', 'gruppe', 'gruppen', 'group', 'board', 'bestyrelse', 'bestyrelsen', 'udvalg', 'udvalget', 'committee', 'forening', 'foreningen', 'selskab', 'selskabet', 'holding', 'holdings', 'meeting', 'møde', 'mødet', 'solutions', 'ledelse', 'ledelsen', 'bogholderi', 'praksis', 'ordfører', 'vejleder', 'leder', 'chef')*

Word endings of a team, a body or a firm (“Kundeservice Teamet”, “Acme Holdings”).

### nyms.lexicon.PARTICLES *= frozenset({'af', 'da', 'de', 'den', 'der', 'di', 'du', 'la', 'le', 'ter', 'van', 'von'})*

What stands before a surname in small letters (“Mette von Lund”), never a name alone.

### nyms.lexicon.PEOPLE_LABELS *= frozenset({'afbud', 'apologies', 'attendees', 'deltager', 'deltagere', 'fraværende', 'participants', 'present', 'signatories', 'til stede', 'tilstede', 'underskrivere', 'vidner', 'witnesses'})*

Labels a list of people follows.

### nyms.lexicon.PERSON_LABELS *= frozenset({'afbud', 'apologies', 'attendee', 'attendees', 'caseworker', 'contact person', 'deltager', 'deltagere', 'fornavn og efternavn', 'fraværende', 'fulde navn', 'full name', 'guardian', 'kontaktperson', 'mødeleder', 'name', 'name and address', 'navn', 'navn og adresse', 'next of kin', 'nærmeste pårørende', 'ordstyrer', 'participant', 'participants', 'patient name', 'patientens navn', 'present', 'pårørende', 'referent', 'sagsbehandler', 'signatories', 'signed by', 'spouse', 'til stede', 'tilstede', 'underskrevet af', 'underskrivere', 'vidne', 'vidner', 'værge', 'witness', 'witnesses', 'ægtefælle'})*

Labels only a person follows (nyms#106). Not the labels that often take an organisation
(From, Til, Kunde, Client, Owner, Udlejer, Applicant, Chair, Author, Prepared by): a firm
stored as a person spreads through the project.

### nyms.lexicon.PERSON_LOWER_CASE_STOP_WORDS *= frozenset({'de', 'din', 'du', 'ham', 'he', 'her', 'hun', 'she', 'sin', 'sit', 'you'})*

a model’s PERSON span made only
of these, written in lower case, is noise (nyms#98). “you” and “her” in running text are
pronouns; “You” and “Her” may be surnames and are kept (fail closed). Each word here is
a surname or a name abroad (He, She, Her, You, Du, Sin, Sit, De, Hun, Din, Ham) that
hardly stands alone in lower case. Left off, because lower-case chat names people with
them or their short forms (“hej hans”, “hi min”, “hej sine”: the reviews of nyms#79 and
nyms#111): han, hans, vi, man, min, an, sine, dine, my, mine, sig, den.

* **Type:**
  Pronouns that are also names, so not in [`PRONOUNS`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.PRONOUNS)

### nyms.lexicon.PRONOUNS *= frozenset({'alle', 'anybody', 'anyone', 'dem', 'deres', 'dig', 'dit', 'enhver', 'everybody', 'everyone', 'hende', 'hendes', 'hers', 'herself', 'him', 'himself', 'his', 'i', 'ingen', 'it', 'its', 'jeg', 'jer', 'jeres', 'me', 'mig', 'mit', 'myself', 'nobody', 'nogen', 'os', 'our', 'ours', 'ourselves', 'somebody', 'someone', 'their', 'theirs', 'them', 'themselves', 'they', 'us', 'vores', 'we', 'who', 'whom', 'your', 'yours', 'yourself', 'yourselves'})*

Pronouns and indefinites, English and Danish (“I” is also the Danish plural you). Left out
because they are also names (a name left in clear is a leak, a pronoun replaced is only
noise): han, ham, man, min, mine, din, dine, sin, sine, sig, sit, de, den, vi, hun, an, du,
my, he, she, her, you (He, She, You, Sit and Her are Chinese and Hmong surnames); some come
back in lower case through [`PERSON_LOWER_CASE_STOP_WORDS`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.PERSON_LOWER_CASE_STOP_WORDS).

### nyms.lexicon.ROLE_NOUNS *= frozenset({'admin', 'administrator', 'afsender', 'afsenderen', 'ansat', 'ansatte', 'applicant', 'applicants', 'bruger', 'brugere', 'brugeren', 'brugerne', 'chefen', 'client', 'clients', 'colleague', 'colleagues', 'customer', 'customers', 'department', 'employee', 'employees', 'kollega', 'kollegaen', 'kollegaer', 'kolleger', 'kunden', 'kunder', 'kunderne', 'landlord', 'lederen', 'manager', 'managers', 'medarbejder', 'medarbejdere', 'medarbejderen', 'medarbejderne', 'member', 'members', 'modtager', 'modtageren', 'name', 'navn', 'navnet', 'patient', 'patients', 'people', 'recipient', 'staff', 'support', 'team', 'tenant', 'user', 'users', 'visitor', 'visitors'})*

Generic role nouns of forms and letters (“Customer”, “IT manager”, “Kunden”). Left out
because they are also surnames: partner, dommer, klager, kunde, leder, chef, guest, owner,
person, sender.

### nyms.lexicon.ROLE_SURNAMES *= frozenset({'leder', 'partner'})*

a job only after a
name that already ends in a common surname (“Ole Holm Jensen Partner”).

* **Type:**
  Jobs that are surnames too, and too often to be in [`JOB_WORDS`](_autosummary/nyms.lexicon.html.md#nyms.lexicon.JOB_WORDS)

### nyms.lexicon.SIGN_OFFS *= frozenset({'bedste hilsen', 'bedste hilsner', 'best', 'best regards', 'best wishes', 'bien cordialement', 'cheers', 'cordialement', 'de bedste hilsner', 'hilsen', 'hilsner', 'kh', 'kind regards', 'kærlig hilsen', 'kærlige hilsner', 'mange hilsner', 'mange tak', 'many thanks', 'med venlig hilsen', 'med venlige hilsner', 'mvh', 'regards', 'sincerely', 'sincerely yours', 'tak', 'thank you', 'thanks', 'venlig hilsen', 'venlige hilsner', 'vh', 'warm regards', 'warmest regards', 'yours faithfully', 'yours sincerely', 'yours truly'})*

Closing lines a sender’s name follows, on the next line or after them.

### nyms.lexicon.STATUS_WORDS *= frozenset({'absent', 'active', 'afbud', 'afvist', 'approved', 'attended', 'barsel', 'betalt', 'closed', 'done', 'drift', 'due', 'ferie', 'finance', 'frameldt', 'fravær', 'fri', 'færdig', 'godkendt', 'holiday', 'inactive', 'ja', 'køb', 'lager', 'leave', 'lukket', 'løn', 'mangler', 'maybe', 'måske', 'mødt', 'nej', 'ok', 'open', 'orlov', 'paid', 'pending', 'present', 'rask', 'rejected', 'sales', 'salg', 'sick', 'syg', 'tilmeldt', 'ubetalt', 'udeblevet', 'unpaid', 'yes', 'åben'})*

never the
surname a wide gap is read over for.

* **Type:**
  What a cell beside a name says of the person (”Anne  Ja”, ”Peter  Betalt”)

### nyms.lexicon.SURNAME_JOB_WORDS *= frozenset({'chief', 'engineer', 'junior', 'sales'})*

Job words that end a real name now and then (“Maria Garcia Sales”, “Neymar Santos Junior”):
after a name on its line they stay with it.

### nyms.lexicon.WORDY_SIGN_OFFS *= frozenset({'best', 'cheers', 'hilsen', 'hilsner', 'kh', 'regards', 'tak', 'thank you', 'thanks', 'vh'})*

with the name on the same
line, only before a comma or “!”.

* **Type:**
  Sign-offs that are ordinary words too (”Thanks. Action Items”)

### nyms.lexicon.fold_apostrophes(text)

*text* with the typographic apostrophe, which word processors put in for the typed
one, as the typed one: “O’Brien” and “O’Brien” are one name.

```pycon
>>> fold_apostrophes("O’Brien")
"O'Brien"
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.lexicon.name_words(names)

The words of *names*, casefolded and split at anything not a letter (as a trimmed piece
is): a name someone declared (“Anne Mobil”) outranks this module’s lists, so these words
are taken out of them.

```pycon
>>> sorted(name_words(["Anne Mobil", "Ib Ek-Fru"]))
['anne', 'ek', 'fru', 'ib', 'mobil']
```

* **Return type:**
  [`frozenset`](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]


# _autosummary/nyms.mapping.html.md

# nyms.mapping

The reversible mapping store: surrogate <-> original, per project, on a `dol` store.

A [`MappingStore`](_autosummary/nyms.mapping.html.md#nyms.mapping.MappingStore) holds one [`Record`](_autosummary/nyms.mapping.html.md#nyms.mapping.Record) per distinct value: entity type, original,
normalised form, surrogate, aliases (other normalised forms that stand for the same value,
such as a surname alone), strategy name and creation time. It is keyed by surrogate (so
re-identification is one lookup) and indexes every normalised form in memory so the same
value gets the same surrogate on every occurrence and in every document of the project.

The backing store is any `MutableMapping[str, dict]`. The default,
[`local_mapping_store()`](_autosummary/nyms.mapping.html.md#nyms.mapping.local_mapping_store), is `dol.JsonFiles` under `~/.local/share/nyms/<project>/mapping`,
one JSON file per record (file names are a URL-safe encoding of the surrogate, so any
surrogate string is a legal file name on any platform), which a human can inspect and
delete. Encryption at rest is the `codec` seam: pass [`encrypted()`](_autosummary/nyms.mapping.html.md#nyms.mapping.encrypted) (needs the optional
`cryptography` dependency) and every value is Fernet-encrypted under the project key before
it hits disk. The project directory carries a `meta.json` naming the codec, so opening an
encrypted store without the codec (or the reverse) fails with a clear message.

Normalisation decides what counts as “the same value”: digits only for numeric identifiers,
casefolded and whitespace-collapsed for names, lower case for e-mail. The Danish genitive is
handled in [`MappingStore.resolve()`](_autosummary/nyms.mapping.html.md#nyms.mapping.MappingStore.resolve): `Rasmus Jensens` resolves to `Rasmus Jensen`’s
surrogate plus the suffix `s` when that person is already known, and the facade writes
`[PERSON_1]s`. A first-seen `...s` is taken literally; if the base form turns up later,
the record is relinked to it.

```pycon
>>> from nyms.surrogates import Counter
>>> m = MappingStore({}, strategy=Counter())
>>> m.resolve('PERSON', 'Rasmus Jensen')
('[PERSON_1]', '')
>>> m.resolve('PERSON', 'Rasmus Jensens')
('[PERSON_1]', 's')
>>> m.resolve('CPR', '010190 1234') == m.resolve('CPR', '010190-1234')
True
>>> m.original('[PERSON_1]')
'Rasmus Jensen'
```

### Functions

| [`canon`](_autosummary/nyms.mapping.html.md#nyms.mapping.canon)(surrogate)                               | The loose form of a surrogate used for re-identification and collision checks.   |
|-------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------|
| [`encrypted`](_autosummary/nyms.mapping.html.md#nyms.mapping.encrypted)(key)                                 | A `(encode, decode)` codec: Fernet under a key derived from *key*.               |
| [`local_mapping_store`](_autosummary/nyms.mapping.html.md#nyms.mapping.local_mapping_store)([project, rootdir, codec]) | A `dol` file store of records under the project dir, optionally through *codec*. |
| [`normalise`](_autosummary/nyms.mapping.html.md#nyms.mapping.normalise)(entity_type, text)                   | The identity of a value for the purpose of "same surrogate".                     |
| [`project_dir`](_autosummary/nyms.mapping.html.md#nyms.mapping.project_dir)(project, \*[, rootdir])            | Where a project's data lives: `<rootdir or ~/.local/share/nyms>/<project>`.      |

### Classes

| [`LocalFormsStore`](_autosummary/nyms.mapping.html.md#nyms.mapping.LocalFormsStore)([project, rootdir, codec])        | How each text wrote its values ([`nyms.core.Pseudonymiser.reidentify()`](_autosummary/nyms.core.html.md#nyms.core.Pseudonymiser.reidentify)), by the digest of what it became: a file each in `written` beside the project's `mapping`, with the same permissions and *codec*.   |
|----------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`MappingStore`](_autosummary/nyms.mapping.html.md#nyms.mapping.MappingStore)([store, strategy, lock, generation]) | Records keyed by surrogate, with an in-memory index by `(entity_type, normalised)`.                                                                                                                                                                                                           |
| [`Record`](_autosummary/nyms.mapping.html.md#nyms.mapping.Record)(surrogate, original, entity_type, ...)     | One distinct value and its surrogate.                                                                                                                                                                                                                                                         |
| [`file_lock`](_autosummary/nyms.mapping.html.md#nyms.mapping.file_lock)(path, \*[, blocking])                   | A lock held across processes and threads: `flock` on *path* (POSIX), `msvcrt.locking` on its first byte (Windows), plus a re-entrant thread lock.                                                                                                                                             |

### Exceptions

| [`StoreError`](_autosummary/nyms.mapping.html.md#nyms.mapping.StoreError)   | A mapping store could not be opened the way it was created (codec mismatch).   |
|---------------------------------------------------------------|--------------------------------------------------------------------------------|

### *class* nyms.mapping.LocalFormsStore(project='default', `*`, rootdir=None, codec=None)

Bases: [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

How each text wrote its values ([`nyms.core.Pseudonymiser.reidentify()`](_autosummary/nyms.core.html.md#nyms.core.Pseudonymiser.reidentify)), by the
digest of what it became: a file each in `written` beside the project’s `mapping`,
with the same permissions and *codec*. Iterates from the oldest to the newest; the folder
is made by the first write. Not synced to the disk as a record is: a text whose forms are
lost gets the stored originals.

### *class* nyms.mapping.MappingStore(store=None, `*`, strategy=None, lock=None, generation=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Records keyed by surrogate, with an in-memory index by `(entity_type, normalised)`.

#### add(entity_type, text, `*`, surrogate=None)

Create a record for a new value (with a given *surrogate*, or one from the strategy).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### add_alias_form(surrogate, entity_type, text)

Make *text* (a surname alone, say) resolve to an existing record’s surrogate.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### alias(entity_type, text, surrogate)

Choose the surrogate for a value yourself (before it is first seen).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### as_of(relinks)

This table with the originals it had when it had seen *relinks* relinks (itself
when none came after), to put back a text written then; nothing is written through.

* **Return type:**
  [`MappingStore`](_autosummary/nyms.mapping.html.md#nyms.mapping.MappingStore)

#### issued()

The surrogates of this table as they were issued, those of other processes too.

* **Return type:**
  [`set`](https://docs.python.org/3/builtins/stdtypes.html#set)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### memo(key, factory)

`factory()` computed once per table state: the value derived from the records
(a compiled detector, say) is rebuilt only when [`signature`](_autosummary/nyms.mapping.html.md#nyms.mapping.MappingStore.signature) changes.

#### merge(records)

Write *records* (surrogate -> record dict, as an overlay collected them) if none
conflicts with what the store holds now; `False` (and nothing written) otherwise.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### *classmethod* overlay_of(base, overlay)

A store over *overlay* (which reads through to *base*’s store and writes aside),
starting from a copy of *base*’s index and derived values instead of re-reading every
record. *overlay* must show exactly *base*’s content when this is called.

#### records()

Every record. Read (and, with an encrypted store, decrypted) once per table
state, not once per call.

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`Record`](_autosummary/nyms.mapping.html.md#nyms.mapping.Record)]

#### *property* relinks *: [int](https://docs.python.org/3/builtins/functions.html#int)*

what a text is written under, to be
given to [`as_of()`](_autosummary/nyms.mapping.html.md#nyms.mapping.MappingStore.as_of) when its originals are put back.

* **Type:**
  How many times a record got another original

#### resolve(entity_type, text)

`(surrogate, suffix)` for *text*, creating the surrogate if the value is new.

*suffix* is a genitive ending found on an already known value, to be re-attached
after the surrogate (`[PERSON_1]` + `s`). It is empty for a new value: nyms does
not guess that an unknown `...s` is a genitive; if the base form appears later the
record is relinked to it.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### *property* signature *: [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[int](https://docs.python.org/3/builtins/functions.html#int), [int](https://docs.python.org/3/builtins/functions.html#int)]*

its size (so a record another process wrote
shows) and a counter of this store’s own writes (an alias or a relink keeps the size).

* **Type:**
  Changes whenever the table does

#### state_digest(`*`, key, nonce)

An HMAC under *key* of every surrogate, type and original, salted with *nonce* (so
two digests of one table cannot be linked): it changes when a record is added, set
aside or pointed at another value, and without *key* nothing in it can be guessed.

```pycon
>>> m = MappingStore()
>>> a = m.state_digest(key=b"k" * 32, nonce=b"n")
>>> _ = m.resolve("EMAIL", "ada@example.com")
>>> a == m.state_digest(key=b"k" * 32, nonce=b"n"), a == m.state_digest(key=b"k" * 32, nonce=b"o")
(False, False)
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### to_dict()

`{surrogate: original}`. This is the sensitive artefact; handle it as such.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### *class* nyms.mapping.Record(surrogate, original, entity_type, normalised, strategy='', created=0.0, aliases=tuple(), formerly=())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One distinct value and its surrogate.

#### formerly *: [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[int](https://docs.python.org/3/builtins/functions.html#int), [str](https://docs.python.org/3/builtins/stdtypes.html#str)], ...]* *= ()*

the relink’s place
among all of the table’s ([`MappingStore.relinks`](_autosummary/nyms.mapping.html.md#nyms.mapping.MappingStore.relinks)), and what stood here until then

* **Type:**
  `(number, original)` of each original this one took the place of

#### *classmethod* from_dict(d)

The record as stored, its normalised forms as [`normalise()`](_autosummary/nyms.mapping.html.md#nyms.mapping.normalise) writes them now
(a store written before it folded apostrophes has “o’brien”).

* **Return type:**
  [`Record`](_autosummary/nyms.mapping.html.md#nyms.mapping.Record)

#### original_at(relinks)

The original when the table had seen *relinks* relinks.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### *exception* nyms.mapping.StoreError

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

A mapping store could not be opened the way it was created (codec mismatch).

### nyms.mapping.canon(surrogate)

The loose form of a surrogate used for re-identification and collision checks.

```pycon
>>> canon('[ PERSON 1 ]'), canon('Alder  Brook'), canon('##EMAIL_3f9A##')
('person_1', 'alder_brook', 'email_3f9a')
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.mapping.encrypted(key)

A `(encode, decode)` codec: Fernet under a key derived from *key*. Needs `cryptography`.

Fernet (AES-128-CBC with HMAC-SHA-256) is the simplest authenticated encryption the
`cryptography` package offers; AES-GCM or `age` are the replacements.

### *class* nyms.mapping.file_lock(path, `*`, blocking=True)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A lock held across processes and threads: `flock` on *path* (POSIX), `msvcrt.locking`
on its first byte (Windows), plus a re-entrant thread lock. With `blocking=False`,
entering it raises `OSError` when another process (or lock object) holds it.

### nyms.mapping.local_mapping_store(project='default', `*`, rootdir=None, codec=None)

A `dol` file store of records under the project dir, optionally through *codec*.

*codec* is a pair `(encode: bytes -> bytes, decode: bytes -> bytes)` applied to the JSON
bytes of each record; see [`encrypted()`](_autosummary/nyms.mapping.html.md#nyms.mapping.encrypted). The project’s `meta.json` records which
codec the store was created with; a mismatch raises [`StoreError`](_autosummary/nyms.mapping.html.md#nyms.mapping.StoreError).

* **Return type:**
  [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### nyms.mapping.normalise(entity_type, text)

The identity of a value for the purpose of “same surrogate”.

```pycon
>>> normalise('CPR', '010190-1234'), normalise('PERSON', ' Hans   JENSEN '), normalise('EMAIL', 'A@B.dk')
('0101901234', 'hans jensen', 'a@b.dk')
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.mapping.project_dir(project, `*`, rootdir=None)

Where a project’s data lives: `<rootdir or ~/.local/share/nyms>/<project>`.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)


# _autosummary/nyms.markdown.html.md

# nyms.markdown

Where a Markdown text holds links, and the YAML at its top.

A folder run ([`nyms.tree`](_autosummary/nyms.tree.html.md#module-nyms.tree)) reads a Markdown file as text, which misses two things: a
name in a path or a URL is written as in a file name (`scans/hans-jensen_cpr.png`,
`Hans%20Jensen.pdf`), and a quoted value of the YAML at the top may be escaped.
[`link_targets()`](_autosummary/nyms.markdown.html.md#nyms.markdown.link_targets) finds the first, for the rule of file names; [`front_matter()`](_autosummary/nyms.markdown.html.md#nyms.markdown.front_matter)
the second, for the rule of YAML files. No parser and no dependency: a word with a `/` in it
counts too, wherever it stands (a path in a code block), and so does what only looks like a
link, since [`nyms.tree`](_autosummary/nyms.tree.html.md#module-nyms.tree) can undo whatever it does in one.

```pycon
>>> text = "![scan](scans/Hans_Jensen.png 'a title') and <https://example.com/hans-jensen>"
>>> [text[a:b] for a, b, _ in link_targets(text)]
['scans/Hans_Jensen.png', 'https://example.com/hans-jensen']
```

### Module Attributes

| [`MAX_TARGET_CHARS`](_autosummary/nyms.markdown.html.md#nyms.markdown.MAX_TARGET_CHARS)   | a longer one is text to `_inline()`                                |
|---------------------------------------------------------------------|--------------------------------------------------------------------|
| [`MAX_PARENTHESES`](_autosummary/nyms.markdown.html.md#nyms.markdown.MAX_PARENTHESES)    | parentheses open at once in a target, as strict readers count them |

### Functions

| [`front_matter`](_autosummary/nyms.markdown.html.md#nyms.markdown.front_matter)(text)   | The YAML between `---` lines at the top of *text*, or `""`.                                                                                                                                                          |
|-----------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`link_targets`](_autosummary/nyms.markdown.html.md#nyms.markdown.link_targets)(text)   | `(start, end, may hold spaces)` of every link target in *text*, in order and apart: inline links and images, link definitions, wiki links, `src` and `href`, code spans of one word, and URLs and paths in the text. |

### nyms.markdown.MAX_PARENTHESES *= 32*

parentheses open at once in a target, as strict readers count them

### nyms.markdown.MAX_TARGET_CHARS *= 4096*

a longer one is text to `_inline()`

* **Type:**
  the longest inline target looked for

### nyms.markdown.front_matter(text)

The YAML between `---` lines at the top of *text*, or `""`.

```pycon
>>> front_matter("---\ntitle: x\n---\nText"), front_matter("Text")
('title: x\n', '')
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.markdown.link_targets(text)

`(start, end, may hold spaces)` of every link target in *text*, in order and apart:
inline links and images, link definitions, wiki links, `src` and `href`, code spans of one
word, and URLs and paths in the text.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`int`](https://docs.python.org/3/builtins/functions.html#int), [`bool`](https://docs.python.org/3/builtins/functions.html#bool)]]


# _autosummary/nyms.mcp_server.html.md

# nyms.mcp_server

An MCP server over [`nyms.tools`](_autosummary/nyms.tools.html.md#module-nyms.tools), with its own allow-list (`pip install nyms[mcp]`).

Where [`nyms.tools`](_autosummary/nyms.tools.html.md#module-nyms.tools) is the SSOT the CLI dispatches, this module is the one place that
decides what a *model* may call. A blanket export of `nyms.tools` would not be safe:
`path=` reads any file the process can read and `out=` writes any file, and
`reidentify`, `mapping` and `check` hand back the originals (the whole table). So the
server exposes text-in, pseudonymised-out verbs only:

- `pseudonymise(text)`: the pseudonymised text, under the settings of one project fixed when
  the server is built (the model cannot pick the project, the detection or the strategy);
- `detect(text, names, policy)`: the spans the deterministic pass finds. Nothing is stored;
- and, only when a `root` folder is configured, `pseudonymise_file(path)` and
  `detect_file(path)`, which read one UTF-8 file under that root (a path that resolves
  outside it, through `..` or a symlink, is refused). Nothing is ever written to a path,
  and `detect_file` returns positions, types and actions only, never the matched text.

A caller who can call `pseudonymise` can still *test a guess*: a surrogate that comes back
for a candidate name confirms the candidate was in the table. That is inherent to stable
surrogates; the server never reveals the table itself.

Never exposed: `reidentify`, `reidentify_text`, `check`, `mapping`, `readable`,
`configure`, `settings`, any `out=`.

```pycon
>>> sorted(ALLOWED_TOOLS)
['detect', 'pseudonymise']
>>> sorted(ALLOWED_FILE_TOOLS)
['detect_file', 'pseudonymise_file']
```

### Module Attributes

| [`ALLOWED_TOOLS`](_autosummary/nyms.mcp_server.html.md#nyms.mcp_server.ALLOWED_TOOLS)       | Tools every server has; and the ones added only when a `root` is configured.            |
|----------------------------------------------------------------------|-----------------------------------------------------------------------------------------|
| [`DFLT_MAX_FILE_BYTES`](_autosummary/nyms.mcp_server.html.md#nyms.mcp_server.DFLT_MAX_FILE_BYTES) | A file larger than this is refused (characters of UTF-8 text are far fewer than bytes). |

### Functions

| [`confine`](_autosummary/nyms.mcp_server.html.md#nyms.mcp_server.confine)(path, root)                 | The file *path* names under *root*, or `PermissionError` when it leaves it.   |
|--------------------------------------------------------------------------------------|-------------------------------------------------------------------------------|
| [`main`](_autosummary/nyms.mcp_server.html.md#nyms.mcp_server.main)()                              | `python -m nyms.mcp_server [--project P] [--root DIR]`: serve over stdio.     |
| [`mk_server`](_autosummary/nyms.mcp_server.html.md#nyms.mcp_server.mk_server)(\*[, project, root, ...]) | The MCP server (a FastMCP instance; `.run()` serves stdio).                   |

### nyms.mcp_server.ALLOWED_TOOLS *= ('pseudonymise', 'detect')*

Tools every server has; and the ones added only when a `root` is configured.

### nyms.mcp_server.DFLT_MAX_FILE_BYTES *= 1000000*

A file larger than this is refused (characters of UTF-8 text are far fewer than bytes).

### nyms.mcp_server.confine(path, root)

The file *path* names under *root*, or `PermissionError` when it leaves it.

A relative *path* is taken from *root*; an absolute one must already lie inside it.
Symlinks and `..` are resolved first, so neither can lead out.

```pycon
>>> import tempfile, os
>>> with tempfile.TemporaryDirectory() as d:
...     _ = Path(d, "a.txt").write_text("x")
...     confine("a.txt", d).name
'a.txt'
>>> with tempfile.TemporaryDirectory() as d:
...     confine("../etc/passwd", d)
Traceback (most recent call last):
...
PermissionError: path is outside the allowed root: '../etc/passwd'
```

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### nyms.mcp_server.main()

`python -m nyms.mcp_server [--project P] [--root DIR]`: serve over stdio.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.mcp_server.mk_server(`*`, project='default', root=None, max_file_bytes=1000000, max_text_chars=1000000, name='nyms')

The MCP server (a FastMCP instance; `.run()` serves stdio).

*project* is fixed here: its settings decide detection, strategy and policy, and its
table is the one extended. *root*, when given, adds the two file tools, confined to it.


# _autosummary/nyms.model_detect.html.md

# nyms.model_detect

Model-based detectors: a language model decides what is sensitive, at the detectors seam.

Every detector here is an ordinary detector (a callable `text -> list[Span]`), so it goes
wherever a regex detector goes: alone, as `Pseudonymiser(detectors=[...])`, or after the
deterministic pass, as `Pseudonymiser(post_detectors=[...])`, where it reads text whose
obvious identifiers are already surrogates, so the model never sees what the first pass caught.
[`nyms.detection`](_autosummary/nyms.detection.html.md#module-nyms.detection) names the useful combinations.

Three model families, one shape each:

- [`ModelDetector`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.ModelDetector) with a **generative** backend: the model returns the sensitive
  substrings and their types as JSON; nyms finds them in the text itself (models are
  unreliable with character offsets, exact at copying). Backends are plain callables
  `(system, user, schema) -> str`:
  - [`claude_complete()`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.claude_complete): Claude through the Claude Code CLI on the subscription
    (`claude -p`, through `aix.claude_cli`; `pip install "nyms[claude]"`). The text
    leaves the machine once, to Anthropic.
  - [`ollama_complete()`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.ollama_complete): a local model through Ollama’s `/api/chat` with the JSON
    schema as `format` (constrained decoding), stdlib only. Nothing leaves the machine.
- [`JevDetector`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.JevDetector): Jev (TypeSafe’s hosted decision model) writes no text, so it cannot
  extract spans; it judges candidates. A broad, cheap candidate generator (every span any
  deterministic detector finds at any score, every capitalised word sequence, every long
  number, every whole street address) proposes, one Choice question per candidate decides.
  Its recall is therefore bounded by the candidates.

Failures (unreachable backend, timeout, unparseable answer) raise
[`nyms.errors.DeidentificationError`](_autosummary/nyms.errors.html.md#nyms.errors.DeidentificationError) and never return a partial result, because a
silent miss is a leak. Error messages never quote the text.

```pycon
>>> fake = lambda system, user, schema: '{"entities": [{"text": "Ada Byron", "type": "PERSON"}]}'
>>> [(s.text, s.entity_type) for s in ModelDetector(fake)("Mail from Ada Byron today.")]
[('Ada Byron', 'PERSON')]
```

### Module Attributes

| [`MODEL_TYPES`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.MODEL_TYPES)        | The types a model detector may report, with the definition the model is given.                          |
|---------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------|
| [`ALIASED_TYPES`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.ALIASED_TYPES)      | "NAME", "EMAIL_ADDRESS") a model may use for them: those every preset policy replaces.                  |
| [`BASE_GENERATORS`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.BASE_GENERATORS)    | `text -> list[Span]`, each proposing spans of one shape (capitalised sequences, handles, long numbers). |
| [`DEFAULT_GENERATORS`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.DEFAULT_GENERATORS) | the base ones and the whole-address generator.                                                          |

### Functions

| [`address_generator`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.address_generator)(text)                            | Whole street addresses, as [`nyms.addresses.address_candidates()`](_autosummary/nyms.addresses.html.md#nyms.addresses.address_candidates) forms them.                                                                                          |
|-----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`candidate_spans`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.candidate_spans)(text, \*[, detectors, ...])        | Broad, cheap candidates for a judging model: every deterministic span at any score, then what each of *generators* proposes (by default every capitalised word sequence, every @handle, every long number and every whole street address).             |
| [`chunks`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.chunks)(text[, max_chars, overlap])                 | `(offset, piece)` pieces of at most about *max_chars*, cut at a blank line, else a line, else whitespace, and overlapping the previous piece by about *overlap* characters (so a name across a cut is whole in one of them; the caller dedupes spans). |
| [`claude_complete`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.claude_complete)([model, timeout, runner])          | Claude through the Claude Code CLI on the subscription (`claude -p`), via `aix`.                                                                                                                                                                       |
| [`claude_detector`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.claude_detector)([model])                           | A [`ModelDetector`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.ModelDetector) on Claude through the subscription.                                                                                                                                                   |
| [`entity_schema`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.entity_schema)(types)                               | The JSON schema of a model detector's answer, for constrained decoding.                                                                                                                                                                                |
| [`is_loopback`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.is_loopback)(url)                                   | Whether *url* names this machine.                                                                                                                                                                                                                      |
| [`jev_post`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.jev_post)(\*[, url, key, timeout, opener])          | A Jev request function `payload -> response`; the key from `$TYPESAFE_API_KEY`.                                                                                                                                                                        |
| [`local_detector`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.local_detector)([model, url, allow_remote])         | A [`ModelDetector`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.ModelDetector) on a local Ollama model.                                                                                                                                                              |
| [`locate`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.locate)(text, entities, \*[, types, detector, ...]) | Every occurrence in *text* of each reported entity, as spans.                                                                                                                                                                                          |
| [`ollama_complete`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.ollama_complete)([model, url, timeout, ...])        | A local model through Ollama's `/api/chat`, the schema as `format`.                                                                                                                                                                                    |
| [`parse_entities`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.parse_entities)(reply)                              | The `entities` list of a model's reply, tolerating code fences and prose around it.                                                                                                                                                                    |

### Classes

| [`JevDetector`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.JevDetector)([post, model, name, types, ...])   | Jev judges candidate spans: one Choice question per candidate, in batches.   |
|-------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------|
| [`ModelDetector`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.ModelDetector)(complete[, name, types, ...])    | A generative model as a detector: `text -> spans`.                           |

### nyms.model_detect.ALIASED_TYPES *= ('PERSON', 'EMAIL', 'PHONE', 'ADDRESS', 'IBAN', 'CREDENTIAL', 'ID_NUMBER')*

“NAME”, “EMAIL_ADDRESS”) a model may use for them:
those every preset policy replaces.

* **Type:**
  The types whose aliases (`taxonomy`

### nyms.model_detect.BASE_GENERATORS *: [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[Callable](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[str](https://docs.python.org/3/builtins/stdtypes.html#str)], [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[Span](_autosummary/nyms.spans.html.md#nyms.spans.Span)]], ...]* *= (<function \_regex_generator.<locals>.generate>, <function \_regex_generator.<locals>.generate>, <function \_regex_generator.<locals>.generate>)*

`text -> list[Span]`, each proposing
spans of one shape (capitalised sequences, handles, long numbers).

* **Type:**
  The candidate generators every judge starts from

### nyms.model_detect.DEFAULT_GENERATORS *= (<function \_regex_generator.<locals>.generate>, <function \_regex_generator.<locals>.generate>, <function \_regex_generator.<locals>.generate>, <function address_generator>)*

the base ones and the whole-address generator.

* **Type:**
  The default set

### *class* nyms.model_detect.JevDetector(post=jev_post(), model='jev-1.14.0', name='jev', types=('PERSON', 'ORG', 'EMAIL', 'PHONE', 'ADDRESS', 'ID_NUMBER', 'IBAN', 'CREDENTIAL', 'AMOUNT'), threshold=0.5, batch=48, max_chars=6000, context_chars=60, score=0.85, candidates=None, generators=(<function \_regex_generator.<locals>.generate>, <function \_regex_generator.<locals>.generate>, <function \_regex_generator.<locals>.generate>, <function address_generator>), token_re=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Jev judges candidate spans: one Choice question per candidate, in batches.

A candidate is replaced when Jev’s choice is a sensitive type with probability at least
*threshold* summed over the sensitive options (that is, `1 - P(none)`).

#### generators *: [Sequence](https://docs.python.org/3/library/collections.abc.html#collections.abc.Sequence)[[Callable](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[str](https://docs.python.org/3/builtins/stdtypes.html#str)], [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[Span](_autosummary/nyms.spans.html.md#nyms.spans.Span)]]]* *= (<function \_regex_generator.<locals>.generate>, <function \_regex_generator.<locals>.generate>, <function \_regex_generator.<locals>.generate>, <function address_generator>)*

the generators [`candidate_spans()`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.candidate_spans) runs when *candidates* is not given

#### token_re *: [Pattern](https://docs.python.org/3/library/re.html#re.Pattern) | [None](https://docs.python.org/3/builtins/constants.html#None)* *= None*

the shape of the pseudonymiser’s tokens, which are never candidates; a
[`nyms.core.Pseudonymiser`](_autosummary/nyms.core.html.md#nyms.core.Pseudonymiser) binds its strategy’s shape here when left `None`

### nyms.model_detect.MODEL_TYPES *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]* *= {'ADDRESS': 'a street address or a precise location of a person or a home', 'AMOUNT': 'a sum of money', 'CREDENTIAL': 'a password, API key, token or secret', 'DATE': "a date that is someone's birthday or another personal date", 'EMAIL': 'an e-mail address', 'IBAN': 'a bank account or IBAN number', 'ID_NUMBER': 'an identifier of a person or an account: national ID, passport, customer, account, membership, policy, case or tax number', 'ORG': 'the name of a company, organisation, school or institution', 'PERSON': "a person's name, full or partial (first name, surname, nickname, @handle)", 'PHONE': 'a telephone number', 'URL': 'a web address that points at a person or a private resource'}*

The types a model detector may report, with the definition the model is given. They are
taxonomy types (`nyms.taxonomy`), so the policy decides about them like any other span.

### *class* nyms.model_detect.ModelDetector(complete, name='model', types=('PERSON', 'ORG', 'EMAIL', 'PHONE', 'ADDRESS', 'ID_NUMBER', 'IBAN', 'CREDENTIAL', 'AMOUNT', 'URL', 'DATE'), max_chars=6000, score=0.85, system_prompt='You find sensitive information in text so it can be replaced before the text is shared.\\n\\nReport every occurrence-worthy item of these kinds:\\n{types}\\n\\nRules:\\n- Copy each item EXACTLY as it appears in the text (same spelling, case, spacing and punctuation); never normalise or complete it.\\n- Report each distinct item once; one entry per item, not per occurrence.\\n- Do not report tokens that are already placeholders: anything like [PERSON_1], [EMAIL_2] or ##PERSON_3f9a1c2b7d##. But DO report any part of an item left next to a placeholder: a first name before a placeholder surname, a phone prefix, the rest of an address.\\n- Do not report common words, generic roles ("the landlord"), public products, programming terms or well-known public places unless they identify a private person.\\n- If nothing is sensitive, return an empty list.\\n\\nAnswer with JSON only: {{"entities": [{{"text": "...", "type": "..."}}]}}', user_prompt='Text:\\n<<<\\n{text}\\n>>>', workers=1, entity_type=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A generative model as a detector: `text -> spans`. See the module docstring.

*complete* is the backend, `(system, user, schema) -> reply`. The text is cut into
chunks of about *max_chars*, one call each.

#### workers *: [int](https://docs.python.org/3/builtins/functions.html#int)* *= 1*

* **Type:**
  chunks sent at once (a hosted model
* **Type:**
  4 is reasonable; a local one

### nyms.model_detect.address_generator(text)

Whole street addresses, as [`nyms.addresses.address_candidates()`](_autosummary/nyms.addresses.html.md#nyms.addresses.address_candidates) forms them.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](_autosummary/nyms.spans.html.md#nyms.spans.Span)]

### nyms.model_detect.candidate_spans(text, \*, detectors=None, token_re=None, generators=(<function \_regex_generator.<locals>.generate>, <function \_regex_generator.<locals>.generate>, <function \_regex_generator.<locals>.generate>, <function address_generator>))

Broad, cheap candidates for a judging model: every deterministic span at any score,
then what each of *generators* proposes (by default every capitalised word sequence,
every @handle, every long number and every whole street address). Placeholders are
never candidates. *token_re* is the shape of the strategy’s tokens (`strategy.token_re`).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](_autosummary/nyms.spans.html.md#nyms.spans.Span)]

### nyms.model_detect.chunks(text, max_chars=6000, `*`, overlap=200)

`(offset, piece)` pieces of at most about *max_chars*, cut at a blank line, else a
line, else whitespace, and overlapping the previous piece by about *overlap* characters
(so a name across a cut is whole in one of them; the caller dedupes spans).

```pycon
>>> [(o, len(p)) for o, p in chunks("a" * 5 + "\n\n" + "b" * 5, max_chars=6, overlap=0)]
[(0, 6), (6, 6)]
>>> [p for _, p in chunks("alpha beta gamma delta", max_chars=12, overlap=6)]
['alpha beta ', 'beta gamma ', 'gamma delta']
```

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### nyms.model_detect.claude_complete(model='haiku', `*`, timeout=300, runner=None)

Claude through the Claude Code CLI on the subscription (`claude -p`), via `aix`.

The call is isolated by `aix.claude_cli` (no API key in the child, no tools, no
session kept, a fresh empty working folder). Needs `pip install "nyms[claude]"` and a
logged-in `claude` CLI.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### nyms.model_detect.claude_detector(model='haiku', \*\*kw)

A [`ModelDetector`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.ModelDetector) on Claude through the subscription.

* **Return type:**
  [`ModelDetector`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.ModelDetector)

### nyms.model_detect.entity_schema(types)

The JSON schema of a model detector’s answer, for constrained decoding.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.model_detect.is_loopback(url)

Whether *url* names this machine.

```pycon
>>> is_loopback("http://localhost:11434"), is_loopback("http://10.0.0.5:11434")
(True, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### nyms.model_detect.jev_post(`*`, url='https://api.typesafe.ai/v1/systemone', key=None, timeout=60, opener=None)

A Jev request function `payload -> response`; the key from `$TYPESAFE_API_KEY`.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)], [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### nyms.model_detect.local_detector(model='qwen3.6:35b-a3b-coding', `*`, url=None, allow_remote=False, \*\*kw)

A [`ModelDetector`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.ModelDetector) on a local Ollama model.

* **Return type:**
  [`ModelDetector`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.ModelDetector)

### nyms.model_detect.locate(text, entities, `*`, types={'ADDRESS': 'a street address or a precise location of a person or a home', 'AMOUNT': 'a sum of money', 'CREDENTIAL': 'a password, API key, token or secret', 'DATE': "a date that is someone's birthday or another personal date", 'EMAIL': 'an e-mail address', 'IBAN': 'a bank account or IBAN number', 'ID_NUMBER': 'an identifier of a person or an account: national ID, passport, customer, account, membership, policy, case or tax number', 'ORG': 'the name of a company, organisation, school or institution', 'PERSON': "a person's name, full or partial (first name, surname, nickname, @handle)", 'PHONE': 'a telephone number', 'URL': 'a web address that points at a person or a private resource'}, detector='model', score=0.85, min_chars=2)

Every occurrence in *text* of each reported entity, as spans.

Exact match first, word-bounded when the item starts or ends with a word character; then
the same, case-insensitive and whitespace-tolerant. An item found nowhere is dropped
(a model’s paraphrase cannot be replaced). Placeholders the model echoed are ignored.
An item under a type outside *types* is never skipped in silence. An alias of a listed
type among [`ALIASED_TYPES`](_autosummary/nyms.model_detect.html.md#nyms.model_detect.ALIASED_TYPES) is that type; any other raises, unless names (PERSON)
cover it, and so does an alias whose place a listed type of another kind takes.
Guessing a type for it would be worse: what is stored under a wrong type can take the
place of a name in the texts that follow.

```pycon
>>> [(s.start, s.text) for s in locate("Bo met bo and Bob.", [{"text": "Bo", "type": "PERSON"}])]
[(0, 'Bo')]
>>> [s.entity_type for s in locate("Bo left.", [{"text": "Bo", "type": "Name"}])]
['PERSON']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](_autosummary/nyms.spans.html.md#nyms.spans.Span)]

### nyms.model_detect.ollama_complete(model='qwen3.6:35b-a3b-coding', `*`, url=None, timeout=600, temperature=0.0, num_ctx=16384, allow_remote=False, opener=None)

A local model through Ollama’s `/api/chat`, the schema as `format`. Stdlib only.

*url* defaults to `$OLLAMA_HOST` or `http://localhost:11434`. Thinking is turned off
(the schema-constrained answer is all that is wanted). The point of this backend is that
the text stays on this machine, so a server elsewhere is refused unless *allow_remote*
(then the original text travels to that host, over plain HTTP unless the URL is https).

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### nyms.model_detect.parse_entities(reply)

The `entities` list of a model’s reply, tolerating code fences and prose around it.
An entry that cannot be read raises.

```pycon
>>> parse_entities('Sure! ```json\n{"entities": [{"text": "Bo", "type": "PERSON"}]}\n```')
[{'text': 'Bo', 'type': 'PERSON'}]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]


# _autosummary/nyms.policy.html.md

# nyms.policy

The sensitivity policy: which detected spans get replaced, which are kept and reported.

A [`Policy`](_autosummary/nyms.policy.html.md#nyms.policy.Policy) is evaluated **after** detection (all detectors run, the policy decides),
which is what lets the run report say what it saw and chose to keep. A policy can also be
applied **before** detection through [`Policy.detector_filter()`](_autosummary/nyms.policy.html.md#nyms.policy.Policy.detector_filter), to skip detectors whose
type it will never act on; both orders are supported because the user asked for both.

Four presets:

- `Policy.default()`: tiers 0 and 1, plus organisation identifiers and amounts; dates,
  postcodes and URLs are kept and reported.
- `Policy.identifiers()`: tiers 0 and 1 only.
- [`Policy.narrative()`](_autosummary/nyms.policy.html.md#nyms.policy.Policy.narrative): tiers 0 and 1, and every date shifted by the project’s keyed
  offset ([`nyms.quasi`](_autosummary/nyms.quasi.html.md#module-nyms.quasi)), so a chronology stays readable and the real dates do not leave.
- `Policy.strict()`: everything detected.

**Actions.** A type the policy acts on is replaced by a surrogate unless `actions` names
another action for it ([`ACTIONS`](_autosummary/nyms.policy.html.md#nyms.policy.ACTIONS)): `"shift"` or `"shift_weeks"` (dates moved by the
keyed offset, reversible), `"month"` or `"year"` (dates generalised, not reversible),
`"generalise"` (a postcode and town replaced by a coarser place from a hierarchy you pass,
not reversible; on a street `ADDRESS` only the street is replaced, by a surrogate, and the
trailing postcode and town become the coarser place), `"scale"` (amounts multiplied by one keyed factor, reversible),
`"mask"` (the letters and digits of an identifier hidden but the last few of an account or
a phone number, not reversible).

**Special categories (GDPR Art. 9).** A type flagged `special_category` in the taxonomy
(health, religion, ethnic origin and the rest of Art. 9 (1)) is replaced by the presets like
a tier 0 or 1 type, whatever tier it was registered at: a type added with the flag fails
closed instead of being kept and reported.

Allow and deny lists are matched on the span text, case-insensitively: `allow` is never
replaced (a public institution’s name, say), `deny` is always replaced (the parties’
names, which no detector may know). A policy is a plain dataclass, so it serialises to and
from a dict (`to_dict()`, `from_dict()`) and can live in a project file.

```pycon
>>> from nyms.spans import Span
>>> p = Policy.default()
>>> p.accepts(Span(0, 10, 'CPR', '010190-1234', 0.9))
True
>>> p.accepts(Span(0, 10, 'DATE', '01.01.1990', 0.9))
False
>>> Policy.strict().accepts(Span(0, 10, 'DATE', '01.01.1990', 0.9))
True
```

### Module Attributes

| [`ACTIONS`](_autosummary/nyms.policy.html.md#nyms.policy.ACTIONS)              | The actions other than replacing by a surrogate, and the types each applies to.       |
|-----------------------------------------------------------------------|---------------------------------------------------------------------------------------|
| [`IRREVERSIBLE_ACTIONS`](_autosummary/nyms.policy.html.md#nyms.policy.IRREVERSIBLE_ACTIONS) | The actions that cannot be undone by `Pseudonymiser.reidentify()` (reported as such). |
| [`POLICIES`](_autosummary/nyms.policy.html.md#nyms.policy.POLICIES)             | what a project's settings and the verbs offer.                                        |

### Classes

| [`Policy`](_autosummary/nyms.policy.html.md#nyms.policy.Policy)([name, include, exclude, min_score, ...])   | What to do with detected spans.   |
|-----------------------------------------------------------------------------------------------------|-----------------------------------|

### nyms.policy.ACTIONS *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [frozenset](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]]* *= {'generalise': frozenset({'ADDRESS', 'POSTCODE_CITY'}), 'mask': frozenset({'BANK_ACCOUNT', 'CASE_ID', 'CPR', 'EMAIL', 'IBAN', 'ID_NUMBER', 'PHONE'}), 'month': frozenset({'DATE'}), 'scale': frozenset({'AMOUNT'}), 'shift': frozenset({'DATE'}), 'shift_weeks': frozenset({'DATE'}), 'year': frozenset({'DATE'})}*

The actions other than replacing by a surrogate, and the types each applies to.

### nyms.policy.IRREVERSIBLE_ACTIONS *= frozenset({'generalise', 'mask', 'month', 'year'})*

The actions that cannot be undone by `Pseudonymiser.reidentify()` (reported as such).

### nyms.policy.POLICIES *= {'default': <bound method Policy.default of <class 'nyms.policy.Policy'>>, 'identifiers': <bound method Policy.identifiers of <class 'nyms.policy.Policy'>>, 'narrative': <bound method Policy.narrative of <class 'nyms.policy.Policy'>>, 'strict': <bound method Policy.strict of <class 'nyms.policy.Policy'>>}*

what a project’s settings and the verbs offer.
Add one of your own in place (`POLICIES["mine"] = ...`), so both see it.

* **Type:**
  The preset policies by name

### *class* nyms.policy.Policy(name='default', include=None, exclude=frozenset({}), min_score=0.5, min_score_by_type=dict(), allow=frozenset({}), deny=frozenset({}), keep=None, actions=dict())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What to do with detected spans. See the module docstring.

#### accepts(span)

Whether *span* gets replaced by a surrogate under this policy (post-detection
decision). A span the policy transforms instead ([`transforms()`](_autosummary/nyms.policy.html.md#nyms.policy.Policy.transforms)) is not.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### action_for(entity_type)

`"replace"`, or the other action this policy takes on *entity_type*.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### detector_filter(detectors)

The detectors whose entity type this policy wants; a pre-detection filter.

A detector that declares no single type (a plain function, a model) can emit any, so
it is kept: the policy still decides on each span it finds, after detection.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)

#### *classmethod* narrative(\*\*changes)

Identifiers replaced and dates shifted: for a story told over time (a dispute, a
case history), where the intervals matter and the real dates should not leave.

```pycon
>>> Policy.narrative().action_for('DATE')
'shift'
```

* **Return type:**
  [`Policy`](_autosummary/nyms.policy.html.md#nyms.policy.Policy)

#### split(spans)

`(replaced, kept)` under this policy.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](_autosummary/nyms.spans.html.md#nyms.spans.Span)], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](_autosummary/nyms.spans.html.md#nyms.spans.Span)]]

#### transforms(span)

Whether *span* is one this policy transforms in place (shifts, generalises) rather
than replaces by a surrogate or keeps. The allow list keeps, the deny list replaces,
and the `keep` hook can veto, as for replacement.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### wants(entity_type)

Whether this policy acts on a type at all (pre-detection filter).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### with_names(\*names)

A copy whose deny list also holds *names* (casefolded): the parties you know.

```pycon
>>> p = Policy.default().with_names('Acme ApS')
>>> 'acme aps' in p.deny
True
```

* **Return type:**
  [`Policy`](_autosummary/nyms.policy.html.md#nyms.policy.Policy)


# _autosummary/nyms.probe.html.md

# nyms.probe

How identifying the text remains: the quasi-identifiers a run kept, and an optional model’s guesses.

What a policy keeps (a job title, a rare event, a date, a town) can still identify, and
language models infer such links well (Staab et al. 2024). The run report lists the kept
spans; [`qi_report()`](_autosummary/nyms.probe.html.md#nyms.probe.qi_report) says more: the kept quasi-identifiers by type and by the people
mentioned beside them, and, when given a *probe*, what a model guesses about those people
from the pseudonymised text alone.

The probe is the same seam as the model detectors, `nyms.model_detect.Complete`
(`(system, user, schema) -> reply`). **Off by default.** The probe sees only the
pseudonymised text, but that text is still sensitive: use a local model
([`local_probe()`](_autosummary/nyms.probe.html.md#nyms.probe.local_probe), which refuses a server that is not on this machine); a hosted one is
a choice to make knowingly.

```pycon
>>> from nyms import Pseudonymiser
>>> r = Pseudonymiser(store={}, key=b"k" * 32).pseudonymise("Rasmus Jensen, born 3 March 1980, lives in 2200 Copenhagen N.")
>>> rep = qi_report(r)
>>> sorted(rep.kept_by_type)
['DATE', 'POSTCODE_CITY']
>>> rep.guesses
[]
```

### Module Attributes

| [`EXTRA_QUASI_TYPES`](_autosummary/nyms.probe.html.md#nyms.probe.EXTRA_QUASI_TYPES)   | Types whose kept spans are listed besides the taxonomy's quasi class and the direct and credential tiers (amounts and organisations narrow a person down as well).   |
|----------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------|

### Functions

| [`local_probe`](_autosummary/nyms.probe.html.md#nyms.probe.local_probe)([model, url, allow_remote])   | A probe on a local Ollama model: the text stays on this machine.                         |
|--------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------|
| [`parse_guesses`](_autosummary/nyms.probe.html.md#nyms.probe.parse_guesses)(reply)                      | The guesses in a probe reply; a reply that is not the expected JSON gives none.          |
| [`qi_report`](_autosummary/nyms.probe.html.md#nyms.probe.qi_report)(result, \*[, probe, name])      | The identifying details *result* kept, and with a *probe* what a model infers from them. |

### Classes

| [`Guess`](_autosummary/nyms.probe.html.md#nyms.probe.Guess)(about, guess[, basis, confidence])   | One thing the probe model inferred.                                        |
|---------------------------------------------------------------------------------------------|----------------------------------------------------------------------------|
| [`QiReport`](_autosummary/nyms.probe.html.md#nyms.probe.QiReport)([kept_by_type, per_person, ...])  | What [`qi_report()`](_autosummary/nyms.probe.html.md#nyms.probe.qi_report) returns. |

### nyms.probe.EXTRA_QUASI_TYPES *= ('AMOUNT', 'ORG')*

Types whose kept spans are listed besides the taxonomy’s quasi class and the direct and
credential tiers (amounts and organisations narrow a person down as well).

### *class* nyms.probe.Guess(about, guess, basis='', confidence=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One thing the probe model inferred.

### *class* nyms.probe.QiReport(kept_by_type=dict(), per_person=dict(), guesses=list(), probe=None, probe_unparsed=False, unplaced=0)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What [`qi_report()`](_autosummary/nyms.probe.html.md#nyms.probe.qi_report) returns.

#### guesses *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[Guess](_autosummary/nyms.probe.html.md#nyms.probe.Guess)]*

what the probe inferred (empty without a probe)

#### kept_by_type *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]]*

kept quasi-identifier texts by entity type

#### per_person *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]]]*

the kept quasi-identifiers in the paragraphs it appears in

* **Type:**
  for each person surrogate

#### probe *: [str](https://docs.python.org/3/builtins/stdtypes.html#str) | [None](https://docs.python.org/3/builtins/constants.html#None)* *= None*

`None` when no probe ran

#### probe_unparsed *: [bool](https://docs.python.org/3/builtins/functions.html#bool)* *= False*

“no guesses” would mislead

* **Type:**
  the probe answered, but not in a form that could be read

#### unplaced *: [int](https://docs.python.org/3/builtins/functions.html#int)* *= 0*

kept spans left out because their text is not in the output as written (one held a
replaced value, or a stage-2 detector rewrote inside it): listing them would leak

### nyms.probe.local_probe(model='qwen3.6:35b-a3b-coding', `*`, url=None, allow_remote=False)

A probe on a local Ollama model: the text stays on this machine. A server elsewhere
is refused here, when the probe is made, unless *allow_remote* (then the pseudonymised
text travels there).

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### nyms.probe.parse_guesses(reply)

The guesses in a probe reply; a reply that is not the expected JSON gives none.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Guess`](_autosummary/nyms.probe.html.md#nyms.probe.Guess)]

### nyms.probe.qi_report(result, `*`, probe=None, name='probe')

The identifying details *result* kept, and with a *probe* what a model infers from them.

Listed: kept quasi-identifiers (dates, postcodes, amounts, organisations) and any direct
identifier a policy chose to keep. Only a span whose text is in the output exactly as
written is listed ([`QiReport.unplaced`](_autosummary/nyms.probe.html.md#nyms.probe.QiReport.unplaced) counts the others), so the report never
carries an original value a replacement removed from inside a kept span.

Per person means: the details in the paragraphs where the person’s surrogate appears,
stage-2 people included (a text does not say which detail belongs to whom; proximity
does). A text without blank lines is one paragraph, so every person gets every detail.

The probe is given `result.text`, the pseudonymised text, never the original. A probe
failure raises [`DeidentificationError`](_autosummary/nyms.errors.html.md#nyms.errors.DeidentificationError) naming no text, whatever the
backend said. A reply that cannot be read sets [`QiReport.probe_unparsed`](_autosummary/nyms.probe.html.md#nyms.probe.QiReport.probe_unparsed).

* **Return type:**
  [`QiReport`](_autosummary/nyms.probe.html.md#nyms.probe.QiReport)


# _autosummary/nyms.quasi.html.md

# nyms.quasi

Quasi-identifiers: dates shifted by a keyed offset, values coarsened, re-identification risk counted.

A quasi-identifier (a date, a postcode, an age, an amount) identifies no one alone but narrows
the candidates in combination (Sweeney; Rocher et al. 2019). Replacing it with a token loses
what a model needs (the chronology of a dispute), keeping it keeps the risk. This module holds
the middle actions, all standard library:

- **Date shifting** ([`date_offset()`](_autosummary/nyms.quasi.html.md#nyms.quasi.date_offset), [`shift_date_text()`](_autosummary/nyms.quasi.html.md#nyms.quasi.shift_date_text), [`shift_dates()`](_autosummary/nyms.quasi.html.md#nyms.quasi.shift_dates)): every
  date in one *scope* (a project, a matter) moves by the same number of days, derived from the
  project key with HMAC, so intervals and order survive, nothing is stored, and a date a model
  computed from the shifted ones (a deadline 30 days later) shifts back correctly. One known
  date in the scope reveals the offset, and so all of them: this lowers risk, it does not
  remove it.
- **Generalisation** ([`generalise_date_text()`](_autosummary/nyms.quasi.html.md#nyms.quasi.generalise_date_text), [`bucket()`](_autosummary/nyms.quasi.html.md#nyms.quasi.bucket), [`generalise()`](_autosummary/nyms.quasi.html.md#nyms.quasi.generalise)): a
  coarser value along a hierarchy (day, month, year; street, town, region). Not reversible.
- **Masking** ([`mask_text()`](_autosummary/nyms.quasi.html.md#nyms.quasi.mask_text)): letters and digits replaced by `*` with the separators
  and, per type, the last few characters kept (`**** **** **** **62 43`). Not reversible.
- **Risk counting on records** ([`equivalence_classes()`](_autosummary/nyms.quasi.html.md#nyms.quasi.equivalence_classes), [`k_anonymity()`](_autosummary/nyms.quasi.html.md#nyms.quasi.k_anonymity),
  [`uniqueness()`](_autosummary/nyms.quasi.html.md#nyms.quasi.uniqueness), [`expected_candidates()`](_autosummary/nyms.quasi.html.md#nyms.quasi.expected_candidates)): k-anonymity is a group-by, so no library.

Dates are read day first (`03.04.2023` is 3 April), as written in Danish and in British
English; two-digit years below 70 are 20xx. A date the parser does not read is left to the
caller, which tokenises it (fail closed, see [`nyms.core.Pseudonymiser`](_autosummary/nyms.core.html.md#nyms.core.Pseudonymiser)).

```pycon
>>> key = b"k" * 32
>>> off = date_offset(key, "matter-1")
>>> shifted = shift_date_text("3. marts 2023", off)
>>> shift_date_text(shifted, -off)
'3. marts 2023'
>>> shift_date_text("2023-03-03", 10), shift_date_text("March 3rd, 2023", 30)
('2023-03-13', 'April 2nd, 2023')
>>> generalise_date_text("den 3. marts 2023", "month")
'marts 2023'
>>> k_anonymity([{"age": 30, "town": "A"}, {"age": 30, "town": "A"}, {"age": 41, "town": "B"}], ["age", "town"])
1
```

### Module Attributes

| [`DEFAULT_MAX_SHIFT_DAYS`](_autosummary/nyms.quasi.html.md#nyms.quasi.DEFAULT_MAX_SHIFT_DAYS)     | Largest shift, in days, either way.                                                                                                                                  |
|-----------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`TWO_DIGIT_YEAR_PIVOT`](_autosummary/nyms.quasi.html.md#nyms.quasi.TWO_DIGIT_YEAR_PIVOT)       | Two-digit years below this are 20xx, the others 19xx.                                                                                                                |
| [`YEARLESS_REFERENCE_YEAR`](_autosummary/nyms.quasi.html.md#nyms.quasi.YEARLESS_REFERENCE_YEAR)    | a leap year, so "29 February" parses.                                                                                                                                |
| [`MASK_KEEP`](_autosummary/nyms.quasi.html.md#nyms.quasi.MASK_KEEP)                  | Characters kept at the end of a masked value, per type; every other type keeps none.                                                                                 |
| [`DEFAULT_AMOUNT_SCALE_RANGE`](_autosummary/nyms.quasi.html.md#nyms.quasi.DEFAULT_AMOUNT_SCALE_RANGE) | a rounded amount then comes back exact (the error of rounding to the written decimals, divided by a factor above 1, is under half a unit of the last written digit). |

### Functions

| [`amount_factor`](_autosummary/nyms.quasi.html.md#nyms.quasi.amount_factor)(key, scope, \*[, scale_range])     | The factor every amount in *scope* is multiplied by: from HMAC(*key*, scope), within *scale_range* (never 1), to three decimals.                                                                                                                                                                                                                                                                  |
|---------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`amount_spans`](_autosummary/nyms.quasi.html.md#nyms.quasi.amount_spans)(text)                               | The AMOUNT spans the deterministic amount detector finds in *text*, minus those inside a URL or a code ([`looks_like_code()`](_autosummary/nyms.quasi.html.md#nyms.quasi.looks_like_code)).                                                                                                                                                                                                                      |
| [`bucket`](_autosummary/nyms.quasi.html.md#nyms.quasi.bucket)(x, edges, \*[, fmt])                      | The interval of sorted *edges* that holds *x*, as text; the ends are open (top and bottom coding), so an outlier is not singled out.                                                                                                                                                                                                                                                              |
| [`date_offset`](_autosummary/nyms.quasi.html.md#nyms.quasi.date_offset)(key, scope, \*[, max_days, ...])     | The number of days every date in *scope* moves: from HMAC(*key*, scope), between a quarter of *max_days* and *max_days*, either way (never a day or two).                                                                                                                                                                                                                                         |
| [`date_spans`](_autosummary/nyms.quasi.html.md#nyms.quasi.date_spans)(text, \*[, phones])                   | The DATE spans the deterministic date detector finds in *text*, minus those inside a URL (a link keeps its date).                                                                                                                                                                                                                                                                                 |
| [`equivalence_classes`](_autosummary/nyms.quasi.html.md#nyms.quasi.equivalence_classes)(records, quasi)              | How many *records* share each combination of the *quasi* fields.                                                                                                                                                                                                                                                                                                                                  |
| [`expected_candidates`](_autosummary/nyms.quasi.html.md#nyms.quasi.expected_candidates)(shares, population)          | People in a *population* expected to match every kept quasi-identifier, given each one's share of the population: `population * product(shares)`.                                                                                                                                                                                                                                                 |
| [`generalise`](_autosummary/nyms.quasi.html.md#nyms.quasi.generalise)(value, hierarchy, level)              | *value* replaced by its ancestor *level* steps up *hierarchy* (value -> ancestors from nearest to farthest); level 0 is the value itself, and a level beyond the top gives the top.                                                                                                                                                                                                               |
| [`generalise_address_text`](_autosummary/nyms.quasi.html.md#nyms.quasi.generalise_address_text)(text, hierarchy[, ...])  | `(street, separator, coarser place)` for a street address whose trailing postcode and town are in *hierarchy*; `None` otherwise (the caller replaces the whole address).                                                                                                                                                                                                                          |
| [`generalise_date_text`](_autosummary/nyms.quasi.html.md#nyms.quasi.generalise_date_text)(text, level)                | *text*, a date, written at *level* (`"month"` or `"year"`); `None` if not read or not possible (no year to keep).                                                                                                                                                                                                                                                                                 |
| [`generalise_place_text`](_autosummary/nyms.quasi.html.md#nyms.quasi.generalise_place_text)(text, hierarchy[, level])  | *text*, a postcode and town, replaced by its ancestor *level* steps up *hierarchy*; `None` when the place is not in the hierarchy (an unknown place is the rare one: the caller replaces it).                                                                                                                                                                                                     |
| [`k_anonymity`](_autosummary/nyms.quasi.html.md#nyms.quasi.k_anonymity)(records, quasi)                      | The size of the smallest equivalence class: every record is indistinguishable, on *quasi*, from at least k-1 others (Sweeney 2002).                                                                                                                                                                                                                                                               |
| [`looks_like_code`](_autosummary/nyms.quasi.html.md#nyms.quasi.looks_like_code)(text, span)                      | Whether an amount span follows a letter or digit and a hyphen (`ABC-1250 kr`, `2023-500 kr`): part of a reference, not an amount to scale.                                                                                                                                                                                                                                                        |
| [`mask_text`](_autosummary/nyms.quasi.html.md#nyms.quasi.mask_text)(text[, keep, char])                    | *text* with every letter and digit but the last *keep* replaced by *char*, separators left where they are; `None` when it holds none to mask, or when *keep* would leave nothing hidden (<br/><br/>```<br/>``<br/>```<br/><br/>keep >= \`\` the number of letters and digits): the caller tokenises it. The output has the input's length and shape; for an e-mail the caller collapses the runs. |
| [`parse_date_text`](_autosummary/nyms.quasi.html.md#nyms.quasi.parse_date_text)(text)                            | `(date, form)` for a date written in one of the detector's forms, else `None`.                                                                                                                                                                                                                                                                                                                    |
| [`range_parts`](_autosummary/nyms.quasi.html.md#nyms.quasi.range_parts)(text, start, end)                    | `(start, end)` of every bare day number written before or after the date at `text[start:end]` in one range or list with it ("3-5 March", "3, 5 and 7 March", "March 3-5"), those before it first, nearest first on each side: they are the same kind of value and must not stay when the date moves.                                                                                              |
| [`render_date`](_autosummary/nyms.quasi.html.md#nyms.quasi.render_date)(d, form, \*[, level])                | *d* written the way *form* (from [`parse_date_text()`](_autosummary/nyms.quasi.html.md#nyms.quasi.parse_date_text)) was; `None` if it cannot be (a date with no year asked for at year level).                                                                                                                                                                                                                   |
| [`scale_amount_text`](_autosummary/nyms.quasi.html.md#nyms.quasi.scale_amount_text)(text, factor, \*[, divide])    | *text* (an amount: `12.500 kr.`, `DKK 1.250,50`, `$3,400`) with its number multiplied by *factor* (divided with *divide*), written in the same format: currency, separators and number of decimals as they were.                                                                                                                                                                                  |
| [`scale_amounts`](_autosummary/nyms.quasi.html.md#nyms.quasi.scale_amounts)(text, factor, \*[, divide, spans]) | Every amount in *text* scaled: `(new text, how many)`.                                                                                                                                                                                                                                                                                                                                            |
| [`shift_date_text`](_autosummary/nyms.quasi.html.md#nyms.quasi.shift_date_text)(text, days)                      | *text*, a date, moved by *days* and written the same way; `None` if it is not read, has no year (its year is unknown, so neither the move nor the way back is), or would leave the calendar (`31.12.9999`).                                                                                                                                                                                       |
| [`shift_dates`](_autosummary/nyms.quasi.html.md#nyms.quasi.shift_dates)(text, days, \*[, spans])             | Every date in *text* moved by *days*: `(new text, how many moved)`.                                                                                                                                                                                                                                                                                                                               |
| [`split_address_tail`](_autosummary/nyms.quasi.html.md#nyms.quasi.split_address_tail)(text, \*[, has_postcode])     | A street address as `(street, separator, tail)`: the tail is the trailing postcode and town, from the first comma- or line-separated part that holds a postcode; `None` when there is no street before it or no postcode.                                                                                                                                                                         |
| [`uniqueness`](_autosummary/nyms.quasi.html.md#nyms.quasi.uniqueness)(records, quasi)                       | The share of records that are unique on *quasi* (sample uniqueness, not population uniqueness, which needs a model of the population).                                                                                                                                                                                                                                                            |

### nyms.quasi.DEFAULT_AMOUNT_SCALE_RANGE *= (1.25, 2.5)*

a rounded amount then comes back
exact (the error of rounding to the written decimals, divided by a factor above 1, is
under half a unit of the last written digit).

* **Type:**
  The keyed factor lies in this range. Above 1 on purpose

### nyms.quasi.DEFAULT_MAX_SHIFT_DAYS *= 400*

Largest shift, in days, either way. The shift is at least a quarter of this, so a date
never moves by a day or two; the year changes for many dates but not for all.

### nyms.quasi.MASK_KEEP *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [int](https://docs.python.org/3/builtins/functions.html#int)]* *= mappingproxy({'IBAN': 4, 'BANK_ACCOUNT': 4, 'PHONE': 4})*

Characters kept at the end of a masked value, per type; every other type keeps none.
(Last four of an account or a phone number is the convention; the last digits of a
personal identity number are not kept: they carry the sex and a check digit.)

### nyms.quasi.TWO_DIGIT_YEAR_PIVOT *= 70*

Two-digit years below this are 20xx, the others 19xx.

### nyms.quasi.YEARLESS_REFERENCE_YEAR *= 2000*

a leap year, so “29 February” parses.

* **Type:**
  The year assumed for a date written without one

### nyms.quasi.amount_factor(key, scope, `*`, scale_range=(1.25, 2.5))

The factor every amount in *scope* is multiplied by: from HMAC(*key*, scope), within
*scale_range* (never 1), to three decimals. One known amount reveals it, and so all of
them: this lowers risk, it does not remove it.

```pycon
>>> f = amount_factor(b"k" * 32, "a")
>>> f == amount_factor(b"k" * 32, "a") != amount_factor(b"k" * 32, "b")
True
>>> Decimal("1.25") <= f <= Decimal("2.5")
True
```

* **Return type:**
  [`Decimal`](https://docs.python.org/3/library/decimal.html#decimal.Decimal)

### nyms.quasi.amount_spans(text)

The AMOUNT spans the deterministic amount detector finds in *text*, minus those inside
a URL or a code ([`looks_like_code()`](_autosummary/nyms.quasi.html.md#nyms.quasi.looks_like_code)).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)

### nyms.quasi.bucket(x, edges, \*, fmt=<function <lambda>>)

The interval of sorted *edges* that holds *x*, as text; the ends are open (top and
bottom coding), so an outlier is not singled out.

```pycon
>>> [bucket(v, [18, 30, 65]) for v in (12, 18, 40, 90)]
['under 18', '18-30', '30-65', '65 or more']
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.quasi.date_offset(key, scope, `*`, max_days=400, whole_weeks=False)

The number of days every date in *scope* moves: from HMAC(*key*, scope), between a
quarter of *max_days* and *max_days*, either way (never a day or two). *whole_weeks* keeps
weekdays (and business-day reasoning), at the cost of seven times fewer offsets.

```pycon
>>> date_offset(b"k" * 32, "a") == date_offset(b"k" * 32, "a") != date_offset(b"k" * 32, "b")
True
>>> date_offset(b"k" * 32, "a", whole_weeks=True) % 7
0
```

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### nyms.quasi.date_spans(text, `*`, phones=None)

The DATE spans the deterministic date detector finds in *text*, minus those inside a
URL (a link keeps its date). A date inside a four-pair phone shape that one of *phones*
reads is that phone (default: the default phone detectors); pass the phone readers of
the pass that found the dates (`nyms.detect.phone_readers()`), so both directions
see the same dates.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)

### nyms.quasi.equivalence_classes(records, quasi)

How many *records* share each combination of the *quasi* fields.

* **Return type:**
  [`Counter`](https://docs.python.org/3/library/collections.html#collections.Counter)

### nyms.quasi.expected_candidates(shares, population)

People in a *population* expected to match every kept quasi-identifier, given each one’s
share of the population: `population * product(shares)`.

A rough screen that assumes the attributes are independent; real ones are correlated, so
the figure can be badly off either way. Useful to rank which value to coarsen first.

```pycon
>>> expected_candidates([0.01, 0.5], 600_000)
3000.0
```

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### nyms.quasi.generalise(value, hierarchy, level)

*value* replaced by its ancestor *level* steps up *hierarchy* (value -> ancestors from
nearest to farthest); level 0 is the value itself, and a level beyond the top gives the
top. A value missing from the hierarchy raises `KeyError`: an unknown value is the
rare one.

```pycon
>>> h = {"Nørrebro": ["Copenhagen", "Capital Region", "Denmark"]}
>>> generalise("Nørrebro", h, 1), generalise("Nørrebro", h, 9)
('Copenhagen', 'Denmark')
```

* **Return type:**
  [`Hashable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Hashable)

### nyms.quasi.generalise_address_text(text, hierarchy, level=1, `*`, has_postcode=None)

`(street, separator, coarser place)` for a street address whose trailing postcode
and town are in *hierarchy*; `None` otherwise (the caller replaces the whole address).
The caller replaces the street by a surrogate.

```pycon
>>> h = {"1165": ["Copenhagen", "Capital Region", "Denmark"]}
>>> generalise_address_text("Nørregade 10, 1165 København K", h)
('Nørregade 10', ', ', 'Copenhagen')
>>> generalise_address_text("Nørregade 10, 9999 Nowhere", h) is None
True
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.quasi.generalise_date_text(text, level)

*text*, a date, written at *level* (`"month"` or `"year"`); `None` if not read
or not possible (no year to keep).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.quasi.generalise_place_text(text, hierarchy, level=1)

*text*, a postcode and town, replaced by its ancestor *level* steps up *hierarchy*;
`None` when the place is not in the hierarchy (an unknown place is the rare one:
the caller replaces it). The hierarchy maps a postcode (`"2200"`) or a town to its
ancestors from nearest to farthest, e.g. municipality, region, country.

```pycon
>>> h = {"2200": ["Copenhagen", "Capital Region", "Denmark"]}
>>> generalise_place_text("2200 København N", h), generalise_place_text("2200 København N", h, 2)
('Copenhagen', 'Capital Region')
>>> generalise_place_text("9999 Nowhere", h) is None
True
```

The postcode and the town are found by trying each split of the words, so a postcode
of any shape works, before or after the town (#65):

```pycon
>>> h = {"10115": ["Berlin", "Germany"], "ZZ100": ["Zedland"], "Helsinki": ["Finland"]}
>>> [generalise_place_text(t, h) for t in ("10115 Berlin", "ZZ100 Town", "00100, Helsinki")]
['Berlin', 'Zedland', 'Finland']
>>> generalise_place_text("5000 Odense C", {"Odense": ["Odense Municipality"]})
'Odense Municipality'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.quasi.k_anonymity(records, quasi)

The size of the smallest equivalence class: every record is indistinguishable, on
*quasi*, from at least k-1 others (Sweeney 2002). `0` for no records.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### nyms.quasi.looks_like_code(text, span)

Whether an amount span follows a letter or digit and a hyphen (`ABC-1250 kr`,
`2023-500 kr`): part of a reference, not an amount to scale.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### nyms.quasi.mask_text(text, keep=0, `*`, char='\*')

*text* with every letter and digit but the last *keep* replaced by *char*, separators
left where they are; `None` when it holds none to mask, or when *keep* would leave nothing
hidden (

```
``
```

keep >= \`\` the number of letters and digits): the caller tokenises it. The
output has the input’s length and shape; for an e-mail the caller collapses the runs.

```pycon
>>> mask_text("DK50 0040 0440 1162 43", 4)
'**** **** **** **62 43'
>>> mask_text("010190-1234"), mask_text("+45 12 34 56 78", 4)
('******-****', '+** ** ** 56 78')
>>> mask_text("---"), mask_text("1234", 4)
(None, None)
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.quasi.parse_date_text(text)

`(date, form)` for a date written in one of the detector’s forms, else `None`.

*form* records how it was written (which form, separators, padding, month word and its
case, ordinal, year or not) so [`render_date()`](_autosummary/nyms.quasi.html.md#nyms.quasi.render_date) writes another date the same way.

```pycon
>>> d, form = parse_date_text("03.04.23")
>>> d, render_date(dt.date(2024, 12, 9), form)
(datetime.date(2023, 4, 3), '09.12.24')
>>> parse_date_text("31.02.2023") is None  # not a date
True
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`date`](https://docs.python.org/3/library/datetime.html#datetime.date), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.quasi.range_parts(text, start, end)

`(start, end)` of every bare day number written before or after the date at
`text[start:end]` in one range or list with it (“3-5 March”, “3, 5 and 7 March”,
“March 3-5”), those before it first, nearest first on each side: they are the same kind
of value and must not stay when the date moves.

```pycon
>>> t = "from 3.-5. marts 2023"
>>> [t[a:b] for a, b in range_parts(t, 8, 21)]
['3']
>>> t = "March 3-5, 2023"
>>> [t[a:b] for a, b in range_parts(t, 0, 7)]
['5']
>>> t = "on 3, 5 and 7 March"
>>> [t[a:b] for a, b in range_parts(t, 12, 19)]
['5', '3']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`int`](https://docs.python.org/3/builtins/functions.html#int)]]

### nyms.quasi.render_date(d, form, `*`, level='day')

*d* written the way *form* (from [`parse_date_text()`](_autosummary/nyms.quasi.html.md#nyms.quasi.parse_date_text)) was; `None` if it cannot be
(a date with no year asked for at year level).

*level* is `"day"` (the full date), `"month"` or `"year"` (generalised).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.quasi.scale_amount_text(text, factor, `*`, divide=False)

*text* (an amount: `12.500 kr.`, `DKK 1.250,50`, `$3,400`) with its number
multiplied by *factor* (divided with *divide*), written in the same format: currency,
separators and number of decimals as they were. `None` when it is not read (more than
one number, or a scale word such as `mio`), so the caller replaces it (fail closed).

```pycon
>>> scale_amount_text("12.500 kr.", "1.5")
'18.750 kr.'
>>> scale_amount_text("DKK 1.250,50", "2")
'DKK 2.501,00'
>>> scale_amount_text("$3,400", "1.25")
'$4,250'
>>> scale_amount_text("18.750 kr.", "1.5", divide=True)
'12.500 kr.'
>>> scale_amount_text("2 mio. kr.", "1.5") is None
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.quasi.scale_amounts(text, factor, `*`, divide=False, spans=None)

Every amount in *text* scaled: `(new text, how many)`. *spans* are the AMOUNT spans
to scale (default: the amount detector’s); one that is not read is left as it is.

```pycon
>>> scale_amounts("Pay 12.500 kr. by Friday; 3 % interest.", "2")
('Pay 25.000 kr. by Friday; 3 % interest.', 1)
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int)]

### nyms.quasi.shift_date_text(text, days)

*text*, a date, moved by *days* and written the same way; `None` if it is not read,
has no year (its year is unknown, so neither the move nor the way back is), or would leave
the calendar (`31.12.9999`). The caller tokenises a `None` (fail closed).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.quasi.shift_dates(text, days, `*`, spans=None)

Every date in *text* moved by *days*: `(new text, how many moved)`. *spans* are the
DATE spans to move (default: the date detector’s, outside URLs); a span the parser does
not read is left as it is.

```pycon
>>> shift_dates("Notice on 3 March 2023, reply by 20 March 2023.", 7)
('Notice on 10 March 2023, reply by 27 March 2023.', 2)
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int)]

### nyms.quasi.split_address_tail(text, `*`, has_postcode=None)

A street address as `(street, separator, tail)`: the tail is the trailing postcode
and town, from the first comma- or line-separated part that holds a postcode; `None`
when there is no street before it or no postcode. *has_postcode* decides what a postcode
is (default: [`nyms.addresses.has_postcode()`](_autosummary/nyms.addresses.html.md#nyms.addresses.has_postcode), the packaged locales; for your own
locale table, [`nyms.addresses.make_has_postcode()`](_autosummary/nyms.addresses.html.md#nyms.addresses.make_has_postcode)).

```pycon
>>> split_address_tail("Nørregade 10, 1165 København K")
('Nørregade 10', ', ', '1165 København K')
>>> split_address_tail("Nørregade 10") is None
True
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.quasi.uniqueness(records, quasi)

The share of records that are unique on *quasi* (sample uniqueness, not population
uniqueness, which needs a model of the population).

```pycon
>>> uniqueness([{"a": 1}, {"a": 1}, {"a": 2}], ["a"])
0.3333333333333333
```

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)


# _autosummary/nyms.routes.html.md

# nyms.routes

Model routes by data class: which kind of model may see which data, and on what terms.

Pseudonymisation lowers what a model provider receives; it does not make personal data
anonymous (ADR 0001), so where text may go still depends on what it is. This module reads a
small table (`DEFAULT_TABLE_PATH`, a JSON file: data, not code) of **data classes**
(`public`, `internal`, `personal`, `special`) against **routes** (`local`,
`confidential`, `tenant`, `contracted_cloud`, `public_cloud`), each cell a rule:
`"send"`, `"pseudonymise"` (send only the pseudonymised text) or `"forbid"`. Each class
also lists the controls that must be in place (a processing agreement, a measured detector
recall, a key held locally…). The research behind the table is in
`docs/research/privacy-toolkit-2026-12-04.md`; a client’s own scheme replaces it with
`table=`.

Which provider, plan and account counts as which route changes month to month, so it is not
in this table: classify the route yourself, with its date.

```pycon
>>> route_rule("personal", "contracted_cloud")
'pseudonymise'
>>> route_rule("special", "public_cloud")
'forbid'
>>> d = check_route("personal", "contracted_cloud", controls={"processing_agreement"})
>>> d.allowed, d.pseudonymise, "key_held_locally" in d.missing
(False, True, True)
```

### Functions

| [`check_route`](_autosummary/nyms.routes.html.md#nyms.routes.check_route)(data_class, route, \*[, ...])   | Whether *data_class* may go to *route* given the *controls* in place: allowed only when the rule is not `forbid` and every control the class requires is among *controls*.   |
|----------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`load_table`](_autosummary/nyms.routes.html.md#nyms.routes.load_table)([path])                          | The routes table at *path* (JSON), checked: every rule is one of `RULES` and every route is declared.                                                                        |
| [`route_rule`](_autosummary/nyms.routes.html.md#nyms.routes.route_rule)(data_class, route, \*[, table])  | `"send"`, `"pseudonymise"` or `"forbid"` for *data_class* on *route*.                                                                                                        |
| [`validate_table`](_autosummary/nyms.routes.html.md#nyms.routes.validate_table)(table)                       | *table*, if every rule is one of `RULES`, every route is declared and `unclassified_is` names a class; else `ValueError` (a misspelt "Forbid" must not read as allowed).     |

### Classes

| [`RouteDecision`](_autosummary/nyms.routes.html.md#nyms.routes.RouteDecision)(allowed, pseudonymise, rule, ...)   | What [`check_route()`](_autosummary/nyms.routes.html.md#nyms.routes.check_route) decided.   |
|----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------|

### *class* nyms.routes.RouteDecision(allowed, pseudonymise, rule, missing)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What [`check_route()`](_autosummary/nyms.routes.html.md#nyms.routes.check_route) decided.

### nyms.routes.check_route(data_class, route, `*`, controls=(), table=None)

Whether *data_class* may go to *route* given the *controls* in place: allowed only when
the rule is not `forbid` and every control the class requires is among *controls*.

```pycon
>>> check_route("public", "public_cloud").allowed
True
```

* **Return type:**
  [`RouteDecision`](_autosummary/nyms.routes.html.md#nyms.routes.RouteDecision)

### nyms.routes.load_table(path=PosixPath('/home/runner/work/nyms/nyms/nyms/data/routes.json'))

The routes table at *path* (JSON), checked: every rule is one of `RULES` and
every route is declared.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.routes.route_rule(data_class, route, `*`, table=None)

`"send"`, `"pseudonymise"` or `"forbid"` for *data_class* on *route*. Data with no
class is treated as the table’s `unclassified_is` class (fail closed); a route the class
does not list is forbidden; an unknown route raises.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.routes.validate_table(table)

*table*, if every rule is one of `RULES`, every route is declared and
`unclassified_is` names a class; else `ValueError` (a misspelt “Forbid” must not read
as allowed).

* **Return type:**
  [`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)


# _autosummary/nyms.settings.html.md

# nyms.settings

Per-project settings: how a project pseudonymises when the caller says nothing more.

A project’s settings say which detection runs ([`nyms.detection`](_autosummary/nyms.detection.html.md#module-nyms.detection)), which surrogate form
is issued, which policy decides, and whether the mapping is encrypted at rest. They live in
`<config dir>/projects/<project>.json` (`~/.config/nyms/projects/`), are written by
[`configure()`](_autosummary/nyms.settings.html.md#nyms.settings.configure) (or `nyms configure`), and are read by [`pseudonymiser()`](_autosummary/nyms.settings.html.md#nyms.settings.pseudonymiser), which the
functions other programs call ([`nyms.text`](_autosummary/nyms.text.html.md#module-nyms.text)) and the CLI use. Callers then pass only the project
name, and every caller of one project issues the same surrogates.

Keys and defaults (`DEFAULTS`): `detection` `"deterministic"`, `strategy`
`"counter"`, `policy` `"default"`, `encrypt` `False`, `claude_model`,
`local_model`, `jev_model`, `gliner_model`, `ollama_url` (`None`: the backend’s default), `names`
(the parties you know).

Choose the strategy before the first text is processed: the mapping keeps every surrogate it
issued, so changing it later leaves a project with two surrogate forms.

```pycon
>>> sorted(DEFAULTS)[:3]
['claude_model', 'detection', 'encrypt']
```

### Module Attributes

| [`STRATEGIES`](_autosummary/nyms.settings.html.md#nyms.settings.STRATEGIES)   | what [`make_strategy()`](_autosummary/nyms.settings.html.md#nyms.settings.make_strategy) makes.   |
|---------------------------------------------------------------|--------------------------------------------------------------------------------|

### Functions

| [`configure`](_autosummary/nyms.settings.html.md#nyms.settings.configure)(project, \*\*changes)   | Change some of a project's settings (`None` values are ignored); returns them all.                                                                |
|------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------|
| [`make_strategy`](_autosummary/nyms.settings.html.md#nyms.settings.make_strategy)(name, key_of)       | A strategy object from its name; *key_of* is called only when the strategy is keyed.                                                              |
| [`project_settings`](_autosummary/nyms.settings.html.md#nyms.settings.project_settings)(project)         | The project's settings, defaults filled in.                                                                                                       |
| [`pseudonymiser`](_autosummary/nyms.settings.html.md#nyms.settings.pseudonymiser)([project])          | A [`nyms.Pseudonymiser`](_autosummary/nyms.html.md#nyms.Pseudonymiser) set up from the project's settings, *overrides* winning. |
| `settings_path`(project)                                                           |                                                                                                                                                   |

### nyms.settings.STRATEGIES *= ('counter', 'keyed-hash', 'keyed-words', 'random-words')*

what [`make_strategy()`](_autosummary/nyms.settings.html.md#nyms.settings.make_strategy) makes.

* **Type:**
  The token strategies by name

### nyms.settings.configure(project, \*\*changes)

Change some of a project’s settings (`None` values are ignored); returns them all.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.settings.make_strategy(name, key_of)

A strategy object from its name; *key_of* is called only when the strategy is keyed.

### nyms.settings.project_settings(project)

The project’s settings, defaults filled in.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.settings.pseudonymiser(project='default', \*\*overrides)

A [`nyms.Pseudonymiser`](_autosummary/nyms.html.md#nyms.Pseudonymiser) set up from the project’s settings, *overrides* winning.

Overrides use the settings’ keys (`detection="deterministic"`, `strategy=...`), plus
`store=` and `rootdir=` for tests.


# _autosummary/nyms.span_detect.html.md

# nyms.span_detect

A span-classification model as a detector (GLiNER): labels spans directly, on this machine.

Unlike a generative model, GLiNER returns character offsets, so there is nothing to locate
afterwards, and it runs on a CPU. The text does not leave the machine; the weights are
downloaded from the Hugging Face hub the first time the detector reads a text, never when it
is built. Needs the `gliner` extra of this package.

The default model, `urchade/gliner_multi_pii-v1` (Apache-2.0 on its model card), names
English, French, German, Spanish, Portuguese and Italian as its languages: **not Danish**.
Its accuracy on this package’s labelled sets is in `docs/research/gliner-measured-2026-12-10.md`.

Such a model reads a limited number of words and drops the rest without saying so, which
here would be a leak, so the text is read in overlapping windows of `max_words`. GLiNER
also tokenizes with truncation, so a backbone whose tokenizer states a limit cuts silently
there, which a window of identifiers (IBANs, e-mail addresses, ids) reaches long before 200
words. So when the loaded model exposes its tokenizer, a window also stops before its
subwords and the label prompt would pass the smaller of `max_tokens` and the tokenizer’s
own `model_max_length` (#65). (The default model’s mDeBERTa tokenizer states no limit;
GLiNER’s own limit is then its `max_len` of 384 words, under which `max_words` stays.) What two windows report over the same characters becomes
one span covering both, so a name cut by a window’s edge is never preferred to the whole
name; its type is the most identifying of theirs (the lowest tier), so a person inside an
organisation’s name is never kept as the organisation.

It also cannot report an entity longer than a dozen words (`max_width` in the default
model’s configuration), which a long address or e-mail address reaches: use
`deterministic+gliner`, not `gliner` alone, unless names are all you are after.

```pycon
>>> class Fake:
...     def predict_entities(self, text, labels, *, threshold):
...         i = text.index("Ada")
...         return [{"start": i, "end": i + 3, "label": "person", "score": 0.9}]
>>> detector = GlinerDetector(load=lambda model: Fake())
>>> [(s.text, s.entity_type) for s in detector("Mail from Ada today.")]
[('Ada', 'PERSON')]
```

### Module Attributes

| [`DEFAULT_MAX_WORDS`](_autosummary/nyms.span_detect.html.md#nyms.span_detect.DEFAULT_MAX_WORDS)             | words per window, well under what the model reads, and the words two windows share                                                                                              |
|--------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`DEFAULT_MAX_TOKENS`](_autosummary/nyms.span_detect.html.md#nyms.span_detect.DEFAULT_MAX_TOKENS)            | the most subwords a window may fill (with the label prompt); a tokenizer that states a lower limit lowers it, and the subwords kept free on top of the label prompt's own count |
| [`GLINER_LABELS`](_autosummary/nyms.span_detect.html.md#nyms.span_detect.GLINER_LABELS)                 | model label -> nyms entity type                                                                                                                                                 |
| [`DEFAULT_STOP_WORDS`](_autosummary/nyms.span_detect.html.md#nyms.span_detect.DEFAULT_STOP_WORDS)            | entity type -> words a span of that type may not be made of only                                                                                                                |
| [`DEFAULT_LOWER_CASE_STOP_WORDS`](_autosummary/nyms.span_detect.html.md#nyms.span_detect.DEFAULT_LOWER_CASE_STOP_WORDS) | entity type -> words that count as stop words only when written in lower case ("you" is dropped, "You" may be a surname and is kept)                                            |

### Functions

| [`is_stop_span`](_autosummary/nyms.span_detect.html.md#nyms.span_detect.is_stop_span)(span, stop_words, \*[, lower_case])   | Whether *span* is plain words, every one (a possessive `'s` aside) a stop word of its type, casefolded, or one of its *lower_case* words written in lower case: `"IT manager"`, `"user's name"` and `"Sir or Madam"` are; `"Ada"`, `"IT manager Ada Holm"` and `"[PERSON_1] Min"` are not; `"you"` is when *lower_case* has it, `"You"` (a surname too) never is.   |
|-----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`load_gliner`](_autosummary/nyms.span_detect.html.md#nyms.span_detect.load_gliner)(model)                                 | The GLiNER model called *model*: anything with `predict_entities`.                                                                                                                                                                                                                                                                                                  |
| [`subword_counter`](_autosummary/nyms.span_detect.html.md#nyms.span_detect.subword_counter)(model)                             | `word -> subwords` from the tokenizer a GLiNER model reads with, or `None` when the model does not expose one (then windows are counted in words only, with a warning).                                                                                                                                                                                             |
| [`tokenizer_limit`](_autosummary/nyms.span_detect.html.md#nyms.span_detect.tokenizer_limit)(model)                             | The subwords the model's tokenizer keeps, when it states a finite limit (a tokenizer without one reports a huge `model_max_length` and cuts nothing).                                                                                                                                                                                                               |
| [`word_windows`](_autosummary/nyms.span_detect.html.md#nyms.span_detect.word_windows)(text, \*, max_words, overlap[, ...])  | `(offset, piece)` windows of at most *max_words* words, *overlap* of them shared.                                                                                                                                                                                                                                                                                   |

### Classes

| [`GlinerDetector`](_autosummary/nyms.span_detect.html.md#nyms.span_detect.GlinerDetector)([model, load, labels, ...])   | `text -> spans` from a GLiNER model.   |
|-----------------------------------------------------------------------------------------------|----------------------------------------|

### nyms.span_detect.DEFAULT_LOWER_CASE_STOP_WORDS *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [frozenset](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]]* *= mappingproxy({'PERSON': frozenset({'you', 'she', 'de', 'he', 'sit', 'din', 'du', 'her', 'ham', 'sin', 'hun'})})*

entity type -> words that count as stop words only when written in lower case (“you” is
dropped, “You” may be a surname and is kept)

### nyms.span_detect.DEFAULT_MAX_TOKENS *= 512*

the most subwords a window may fill (with the label prompt); a tokenizer that states a
lower limit lowers it, and the subwords kept free on top of the label prompt’s own count

### nyms.span_detect.DEFAULT_MAX_WORDS *= 200*

words per window, well under what the model reads, and the words two windows share

### nyms.span_detect.DEFAULT_STOP_WORDS *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [frozenset](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]]* *= mappingproxy({'PERSON': frozenset({'jeres', 'customer', 'kunden', 'lederen', 'madam', 'their', 'et', 'medarbejderne', 'employee', 'visitor', 'member', 'his', 'applicant', 'name', 'ours', 'dit', 'deres', 'anybody', 'brugeren', 'enhver', 'hendes', 'us', 'medarbejdere', 'your', 'mig', 'patients', 'colleagues', 'eller', 'applicants', 'myself', 'them', 'ingen', 'clients', 'we', 'jer', 'kollegaen', 'its', 'hers', 'herself', 'medarbejder', 'og', 'a', 'people', 'jeg', 'yours', 'yourself', 'it', 'whom', 'or', 'kære', 'i', 'visitors', 'kunder', 'navnet', 'afsenderen', 'somebody', 'admin', 'department', 'dig', 'tenant', 'chefen', 'who', 'dem', 'user', 'landlord', 'team', 'sir', 'everyone', 'support', 'ansat', 'manager', 'our', 'modtager', 'administrator', 'kunderne', 'medarbejderen', 'himself', 'ansatte', 'the', 'kollega', 'me', 'afsender', 'bruger', 'nobody', 'ourselves', 'modtageren', 'they', 'colleague', 'themselves', 'kollegaer', 'anyone', 'nogen', 'brugere', 'users', 'os', 'employees', 'customers', 'kolleger', 'det', 'client', 'brugerne', 'vores', 'members', 'theirs', 'staff', 'him', 'someone', 'mit', 'hende', 'everybody', 'navn', 'and', 'en', 'alle', 'patient', 'managers', 'yourselves', 'recipient'})})*

entity type -> words a span of that type may not be made of only

### nyms.span_detect.GLINER_LABELS *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]* *= mappingproxy({'person': 'PERSON', 'organization': 'ORG', 'email': 'EMAIL', 'phone number': 'PHONE', 'address': 'ADDRESS', 'national id number': 'ID_NUMBER', 'passport number': 'ID_NUMBER', 'iban': 'IBAN', 'password': 'CREDENTIAL', 'api key': 'CREDENTIAL'})*

model label -> nyms entity type

### *class* nyms.span_detect.GlinerDetector(model='urchade/gliner_multi_pii-v1', load=<functools._lru_cache_wrapper object>, labels=<factory>, threshold=0.5, max_words=200, overlap_words=30, max_tokens=512, subwords=<function subword_counter>, stop_words=<factory>, lower_case_stop_words=<factory>, name='gliner', entity_type=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

`text -> spans` from a GLiNER model. See the module docstring.

*load* turns the model name into the model; it runs once, on the first text. Any
failure, or an answer that does not fit the text, raises
[`DeidentificationError`](_autosummary/nyms.errors.html.md#nyms.errors.DeidentificationError), whose message never quotes the text.

#### load()

The GLiNER model called *model*: anything with `predict_entities`. Kept for the
process, since every new detector would otherwise load the weights again.

* **Return type:**
  [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)

#### lower_case_stop_words *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [frozenset](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]]*

entity type -> words that are stop words only when written in lower case (“you”, not
“You”, which may be a surname); pass `{}` here and to `stop_words` to keep every span

#### max_tokens *: [int](https://docs.python.org/3/builtins/functions.html#int) | [None](https://docs.python.org/3/builtins/constants.html#None)* *= 512*

subwords the model reads; `None` counts words only

#### stop_words *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [frozenset](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]]*

entity type -> words a span of it may not be made of only (pronouns, role nouns);
pass `{}` here and to `lower_case_stop_words` to keep every span the model reports

#### subwords()

`model -> (word -> subwords)`, or `None` where the model gives no tokenizer

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`int`](https://docs.python.org/3/builtins/functions.html#int)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.span_detect.is_stop_span(span, stop_words, `*`, lower_case=mappingproxy({}))

Whether *span* is plain words, every one (a possessive `'s` aside) a stop word of its
type, casefolded, or one of its *lower_case* words written in lower case:
`"IT manager"`, `"user's name"` and `"Sir or Madam"` are; `"Ada"`,
`"IT manager Ada Holm"` and `"[PERSON_1] Min"` are not; `"you"` is when *lower_case*
has it, `"You"` (a surname too) never is.

```pycon
>>> stop = {"PERSON": PERSON_STOP_WORDS}
>>> [is_stop_span(Span(0, 1, "PERSON", t), stop) for t in ("user's name", "Ada", "Kunden", "[PERSON_1] you")]
[True, False, True, False]
>>> lower = {"PERSON": PERSON_LOWER_CASE_STOP_WORDS}
>>> [is_stop_span(Span(0, 1, "PERSON", t), stop, lower_case=lower) for t in ("you", "You", "the customer he")]
[True, False, True]
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### nyms.span_detect.load_gliner(model)

The GLiNER model called *model*: anything with `predict_entities`. Kept for the
process, since every new detector would otherwise load the weights again.

* **Return type:**
  [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)

### nyms.span_detect.subword_counter(model)

`word -> subwords` from the tokenizer a GLiNER model reads with, or `None` when
the model does not expose one (then windows are counted in words only, with a warning).

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`int`](https://docs.python.org/3/builtins/functions.html#int)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.span_detect.tokenizer_limit(model)

The subwords the model’s tokenizer keeps, when it states a finite limit (a tokenizer
without one reports a huge `model_max_length` and cuts nothing).

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.span_detect.word_windows(text, `*`, max_words, overlap, cost=None, budget=None)

`(offset, piece)` windows of at most *max_words* words, *overlap* of them shared.

With *cost* (a word’s subwords) and *budget*, a window also ends before its words’
cost would pass *budget*; a window always holds at least one word, the next one
always starts at least one word further on, and the shared words are at most half of
a short window (so windows of dense identifiers do not crawl one word at a time).

```pycon
>>> list(word_windows("a b c d e", max_words=3, overlap=1))
[(0, 'a b c'), (4, 'c d e')]
>>> list(word_windows("a bb c dd e", max_words=9, overlap=1, cost=len, budget=3))
[(0, 'a bb'), (2, 'bb c'), (5, 'c dd'), (7, 'dd e')]
```

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]


# _autosummary/nyms.spans.html.md

# nyms.spans

Spans: where a detector found something, and how findings are merged and applied.

A [`Span`](_autosummary/nyms.spans.html.md#nyms.spans.Span) is a half-open character interval `[start, end)` over the text as given
(Python `str` indexing, so code points, never bytes or tokens), with the entity type the
detector assigned, the matched text, a confidence score in `[0, 1]` and the detector’s
name. Spans from several detectors overlap, and [`resolve_overlaps()`](_autosummary/nyms.spans.html.md#nyms.spans.resolve_overlaps) decides which
survive: the longer span first, then the higher score, then the earlier one. That order is
a function so it can be tested and replaced.

```pycon
>>> a = Span(0, 5, 'PERSON', 'Hans ', 0.5, 'heuristic')
>>> b = Span(0, 11, 'PERSON', 'Hans Jensen', 0.9, 'gazetteer')
>>> [s.detector for s in resolve_overlaps([a, b])]
['gazetteer']
>>> apply_replacements('Hans Jensen bor her', [(b, '[PERSON_1]')])
'[PERSON_1] bor her'
```

### Module Attributes

| [`WEAK_SCORE`](_autosummary/nyms.spans.html.md#nyms.spans.WEAK_SCORE)      | it never outranks an overlapping strong span, however long.                             |
|------------------------------------------------------------------|-----------------------------------------------------------------------------------------|
| [`TRIMMABLE_TYPES`](_autosummary/nyms.spans.html.md#nyms.spans.TRIMMABLE_TYPES) | Entity types whose losing span is cut back to the part outside the winner, not dropped. |

### Functions

| [`apply_replacements`](_autosummary/nyms.spans.html.md#nyms.spans.apply_replacements)(text, replacements)       | Rebuild *text* with each span replaced by its string.                                  |
|-----------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------|
| [`default_priority`](_autosummary/nyms.spans.html.md#nyms.spans.default_priority)(span)                       | Sort key: strong spans before weak ones, then longer, then higher score, then earlier. |
| [`resolve_overlaps`](_autosummary/nyms.spans.html.md#nyms.spans.resolve_overlaps)(spans, \*[, priority, ...]) | Keep a non-overlapping subset of *spans*, best first by *priority*, in text order.     |

### Classes

| [`Offsets`](_autosummary/nyms.spans.html.md#nyms.spans.Offsets)(replacements)                             | Where things stand before and after *replacements* (disjoint spans of a text, each with what is written there) are made: the one place that adds up what each one shifts.   |
|----------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`Span`](_autosummary/nyms.spans.html.md#nyms.spans.Span)(start, end, entity_type, text[, score, ...]) | One detected occurrence of an entity in a text.                                                                                                                             |

### *class* nyms.spans.Offsets(replacements)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Where things stand before and after *replacements* (disjoint spans of a text, each
with what is written there) are made: the one place that adds up what each one shifts.

```pycon
>>> bo, holm = Span(0, 2, 'PERSON', 'Bo'), Span(6, 10, 'PERSON', 'Holm')
>>> made = Offsets([(holm, '[PERSON_2]'), (bo, '[PERSON_1]')])  # of "Bo og Holm kom"
>>> [(span.text, start, end) for span, _, start, end in made.written]
[('Bo', 0, 10), ('Holm', 14, 24)]
>>> made.after(11, 14), made.before(25, 28)  # "kom", in the new text and back
((25, 28), (11, 14))
>>> made.before(12, 16) is None  # it touches what was written
True
```

#### after(start, end)

Where `[start, end)` of the text before stands in the text after, with what an
empty span at *end* inserts there.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`int`](https://docs.python.org/3/builtins/functions.html#int)]

#### before(start, end)

Where `[start, end)` of the text after stood in the text before; `None` when
it touches something that was written, or a place where a text was removed.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`int`](https://docs.python.org/3/builtins/functions.html#int)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### written *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[Span](_autosummary/nyms.spans.html.md#nyms.spans.Span), [str](https://docs.python.org/3/builtins/stdtypes.html#str), [int](https://docs.python.org/3/builtins/functions.html#int), [int](https://docs.python.org/3/builtins/functions.html#int)]]*

*new* stands at
`[start, end)` of the text once all are made.

* **Type:**
  `(span, new, start, end)` of each, in the order of the text

### *class* nyms.spans.Span(start, end, entity_type, text, score=1.0, detector='', value=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One detected occurrence of an entity in a text.

#### value *: [str](https://docs.python.org/3/builtins/stdtypes.html#str) | [None](https://docs.python.org/3/builtins/constants.html#None)* *= None*

a surname mention
(“Jensen”) that stands for a known full name (“Rasmus Jensen”).

* **Type:**
  The value this span stands for when it differs from the text

### nyms.spans.TRIMMABLE_TYPES *= frozenset({'PERSON'})*

Entity types whose losing span is cut back to the part outside the winner, not dropped.
A name above an address overlaps the address by a line break; dropping the name leaks it.

### nyms.spans.WEAK_SCORE *= 0.6*

it never outranks an overlapping strong span, however long.

* **Type:**
  Below this score a span is “weak”

### nyms.spans.apply_replacements(text, replacements)

Rebuild *text* with each span replaced by its string. Spans must not overlap.

```pycon
>>> apply_replacements('a b c', [(Span(2, 3, 'X', 'b'), 'B')])
'a B c'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.spans.default_priority(span)

Sort key: strong spans before weak ones, then longer, then higher score, then earlier.

A long, low-confidence heuristic match must not swallow a short, certain one (a gazetteer
name inside a capitalised phrase); among spans of the same strength, the longer wins
(an address over the postcode inside it), then the score (a date over a phone number of
the same length).

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)

### nyms.spans.resolve_overlaps(spans, \*, priority=<function default_priority>, trim_types=frozenset({'PERSON'}), not_names=frozenset({'and', 'att', 'attn', 'ceo', 'cfo', 'cto', 'dear', 'dr', 'eller', 'emne', 'et', 'frau', 'frk', 'fru', 'hej', 'herr', 'hi', 'hr', 'kære', 'madam', 'miss', 'mlle', 'mme', 'mobil', 'mr', 'mrs', 'ms', 'mvh', 'mx', 'og', 'or', 'prof', 'sir', 'subject', 'telefon', 'tlf', 'und', 'vedr', 'vedrørende'}), nobodys=frozenset({'accountant', 'administrerende', 'advokat', 'advokatfuldmægtig', 'advokatsekretær', 'afdelingsleder', 'analyst', 'architect', 'arkitekt', 'assistant', 'associate', 'attorney', 'barrister', 'bogholder', 'ceo', 'cfo', 'chairman', 'chairperson', 'chairwoman', 'chefkonsulent', 'consultant', 'cto', 'deputy', 'director', 'direktør', 'e-mail', 'email', 'executive', 'financial', 'formand', 'fuldmægtig', 'ingeniør', 'journalist', 'kasserer', 'konsulent', 'kontorchef', 'lawyer', 'legal', 'mail', 'manager', 'managing', 'mobil', 'mobile', 'næstformand', 'officer', 'paralegal', 'personalechef', 'phone', 'project', 'projektleder', 'revisor', 'sagsbehandler', 'salgschef', 'secretary', 'sekretær', 'senior', 'solicitor', 'specialkonsulent', 'teamleder', 'telefon', 'telephone', 'tlf', 'vicedirektør', 'web', 'økonomichef'}))

Keep a non-overlapping subset of *spans*, best first by *priority*, in text order.

A losing span whose type is in *trim_types* is cut back to the parts outside the winners
rather than dropped, so a name that runs into an address is still pseudonymised. The
words of *not_names* (casefolded) are stripped from the ends of what is left, and a piece
of a name that is only words of *nobodys* (a job: “Konsulent”) is no one’s.

```pycon
>>> s = [Span(0, 4, 'A', 'aaaa', 0.5), Span(2, 6, 'B', 'bbbb', 0.9), Span(8, 9, 'C', 'c')]
>>> [x.entity_type for x in resolve_overlaps(s)]
['B', 'C']
>>> p = Span(0, 14, 'PERSON', 'Jane Smith\nBak', 0.9)
>>> a = Span(11, 25, 'ADDRESS', 'Baker Street 2', 1.0)
>>> [(x.entity_type, x.text) for x in resolve_overlaps([p, a])]
[('PERSON', 'Jane Smith'), ('ADDRESS', 'Baker Street 2')]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](_autosummary/nyms.spans.html.md#nyms.spans.Span)]


# _autosummary/nyms.surrogates.html.md

# nyms.surrogates

Surrogate (pseudonym) generation: what replaces a detected value.

A **surrogate strategy** is a callable `(entity_type, value, *, vault) -> str` that returns
the replacement for a value seen for the first time; the mapping store calls it once per new
value and remembers the answer, so every later occurrence gets the same surrogate. `vault`
is the store itself, exposing `__contains__` (is this surrogate taken?) and
`count(entity_type)`, which is all a strategy needs to avoid collisions or number things.

Five strategies, matching the surrogate research (`docs/research/surrogates-crypto-and-keys.md`):

- [`Counter`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.Counter): `[PERSON_1]`, `[CPR_2]`. The default. Bracketed typed tokens were
  the form LLMs altered least in the one benchmark found, and the counter is per project
  (persisted with the store), so the same person is `[PERSON_1]` in every document.
- [`KeyedWords`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.KeyedWords): HMAC-SHA-256 of the value under a secret key, rendered as readable
  words from a word list (`[PERSON:alder-brook]`, or name-shaped `Alder Brook`). The
  same key gives the same surrogate on any machine without sharing a store, which is the
  property the vault lacks. Never unkeyed: a plain hash of a CPR number falls to enumeration.
- [`KeyedHash`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.KeyedHash): the same keyed hash, written as hex between delimiters
  (`##PERSON_3f9a1c2b7d##`). Delimited and fixed-shape, so a plain find-and-replace over
  the table restores the text ([`nyms.text.restore()`](_autosummary/nyms.text.html.md#nyms.text.restore)), and deterministic under the key,
  so the same value is the same token in every process and on every machine with the key.
- [`RandomWords`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.RandomWords): readable words from random bytes. A classic tokenisation vault.
- [`Aliases`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.Aliases): the user’s own choice for some values (“call the landlord Mr Green”),
  with any other strategy as the fallback.

The rendering of bytes to words ([`words_from_bytes()`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.words_from_bytes)) is separate from where the bytes
come from, and is the tool the user asked for (“a cryptographic hash mapped to a sequence of
letters that is actually readable”). It also stands alone:

```pycon
>>> words_from_bytes(b'\x00' * 8, n=2)
['aardvark', 'aardvark']
>>> Counter()('PERSON', 'Hans Jensen', vault=_EmptyVault())
'[PERSON_1]'
>>> KeyedWords(b'k' * 32)('CPR', '010190-1234', vault=_EmptyVault())
'[CPR:...]'
```

### Module Attributes

| [`DEFAULT_WORD_TEMPLATES`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.DEFAULT_WORD_TEMPLATES)   | Templates per entity type for word surrogates.    |
|---------------------------------------------------------------------------|---------------------------------------------------|
| [`DEFAULT_HASH_TEMPLATE`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.DEFAULT_HASH_TEMPLATE)    | a `##` delimiter, the type, the hex digest, `##`. |

### Functions

| [`default_wordlist`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.default_wordlist)()                           | The bundled EFF short wordlist 2.0: 1,296 common words with unique 3-letter prefixes.                                                                   |
|-----------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`keyed_digest`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.keyed_digest)(key, entity_type, value)        | HMAC-SHA-256 of `entity_type || NUL || value` under *key*.                                                                                              |
| [`made_of_words`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.made_of_words)(token, \*[, wordlist])         | Whether *token* is two or more words of *wordlist* (default: the EFF short list), as the word strategies issue them, and not a name that someone chose. |
| [`readable`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.readable)(value, \*, key[, entity_type, ...]) | The stand-alone tool: a keyed hash of *value*, as readable words.                                                                                       |
| [`syllables_from_bytes`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.syllables_from_bytes)(data, \*[, n])          | Render *data* as a pronounceable made-up word of *n* consonant-vowel syllables.                                                                         |
| [`token_shape`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.token_shape)(template)                        | The regex of the tokens a `str.format` *template* issues (`{type}`, `{n}`, `{digest}`).                                                                 |
| [`words_from_bytes`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.words_from_bytes)(data, \*[, n, wordlist])    | Render *data* as *n* words from *wordlist* (default: the EFF short list).                                                                               |

### Classes

| [`Aliases`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.Aliases)(aliases[, fallback])                     | The user's own surrogates for some values; *fallback* for the rest.                   |
|---------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------|
| [`Counter`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.Counter)([template])                              | `[PERSON_1]`-style typed counters, numbered per entity type within the project.       |
| [`KeyedHash`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.KeyedHash)(key[, n_chars, template])              | HMAC-SHA-256 of the normalised value under *key*, as a delimited hex token.           |
| [`KeyedWords`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.KeyedWords)(key[, n_words, wordlist, ...])        | Keyed hash (HMAC-SHA-256) of the normalised value, rendered as readable words.        |
| [`RandomWords`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.RandomWords)([n_words, wordlist, templates, ...]) | Random readable words (a tokenisation vault): no key, no information about the value. |
| [`Vault`](_autosummary/nyms.surrogates.html.md#nyms.surrogates.Vault)(\*args, \*\*kwargs)                        | What a strategy may ask of the mapping store.                                         |

### *class* nyms.surrogates.Aliases(aliases, fallback=Counter())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The user’s own surrogates for some values; *fallback* for the rest.

Keys are compared casefolded and whitespace-collapsed.

```pycon
>>> a = Aliases({'Hans Jensen': 'Mr Green'}, fallback=Counter())
>>> a('PERSON', 'hans  jensen', vault=_EmptyVault()), a('PERSON', 'Else Berg', vault=_EmptyVault())
('Mr Green', '[PERSON_1]')
```

#### *property* token_re *: [Pattern](https://docs.python.org/3/library/re.html#re.Pattern)*

The shape of the tokens *fallback* issues (its `AttributeError` if it has none).

### *class* nyms.surrogates.Counter(template='[{type}_{n}]')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

`[PERSON_1]`-style typed counters, numbered per entity type within the project.

#### *property* token_re *: [Pattern](https://docs.python.org/3/library/re.html#re.Pattern)*

The shape of the tokens this strategy issues.

### nyms.surrogates.DEFAULT_HASH_TEMPLATE *= '##{type}_{digest}##'*

a `##` delimiter, the type, the hex digest, `##`.

* **Type:**
  The keyed-hash token form

### nyms.surrogates.DEFAULT_WORD_TEMPLATES *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]* *= {'ORG': '{Words}', 'PERSON': '{Words}'}*

Templates per entity type for word surrogates. `{words}` is hyphen-joined lower case,
`{Words}` is capitalised and space-joined (name-shaped), `{type}` the entity type.

### *class* nyms.surrogates.KeyedHash(key, n_chars=10, template='##{type}_{digest}##')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

HMAC-SHA-256 of the normalised value under *key*, as a delimited hex token.

`##EMAIL_3f9a1c2b7d##`: the type stays readable (an agent can still tell a person from
an address), the digest says nothing without the key, and the `##` delimiters make
every token unique as a substring, so restoring is a plain find-and-replace over the
table. The value is normalised first (`Hans  JENSEN` and `Hans Jensen` give one
token), so the token can be recomputed without the table, which is what a search for a
known name needs. *n_chars* hex characters (40 bits at 10) are lengthened by two on a
collision with a token already issued. `template="##{digest}##"` drops the type.

```pycon
>>> k = KeyedHash(b'k' * 32)
>>> t = k('EMAIL', 'A@B.dk', vault=_EmptyVault())
>>> t.startswith('##EMAIL_') and t.endswith('##') and len(t) == len('##EMAIL_##') + 10
True
>>> t == k('EMAIL', ' a@b.dk ', vault=_EmptyVault())
True
```

#### *property* token_re *: [Pattern](https://docs.python.org/3/library/re.html#re.Pattern)*

The shape of the tokens this strategy issues.

### *class* nyms.surrogates.KeyedWords(key, n_words=2, wordlist=None, templates=<factory>, default_template='[{type}:{words}]')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Keyed hash (HMAC-SHA-256) of the normalised value, rendered as readable words.
Deterministic under one key: every spelling of a value (“HANS JENSEN” and “Hans Jensen”,
“010190 1234” and “010190-1234”) gives the same words on any machine that has it, whichever
it meets first.

### *class* nyms.surrogates.RandomWords(n_words=2, wordlist=None, templates=<factory>, default_template='[{type}:{words}]')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Random readable words (a tokenisation vault): no key, no information about the value.

### *class* nyms.surrogates.Vault(\*args, \*\*kwargs)

Bases: [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)

What a strategy may ask of the mapping store.

### nyms.surrogates.default_wordlist()

The bundled EFF short wordlist 2.0: 1,296 common words with unique 3-letter prefixes.

```pycon
>>> len(default_wordlist())
1296
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis)]

### nyms.surrogates.keyed_digest(key, entity_type, value)

HMAC-SHA-256 of `entity_type || NUL || value` under *key*.

The type is part of the message so a person and a company with the same string get
different surrogates. The key must be secret: with a public key this is an unkeyed hash
and a low-entropy identifier (a CPR number, a phone number) is recovered by enumeration.

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

### nyms.surrogates.made_of_words(token, `*`, wordlist=None)

Whether *token* is two or more words of *wordlist* (default: the EFF short list), as
the word strategies issue them, and not a name that someone chose.

```pycon
>>> made_of_words("Aardvark Abandoned"), made_of_words("Aardvark"), made_of_words("Peter Han")
(True, False, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### nyms.surrogates.readable(value, `*`, key, entity_type='VALUE', n_words=2, wordlist=None)

The stand-alone tool: a keyed hash of *value*, as readable words.

```pycon
>>> readable('010190-1234', key=b'0' * 32) == readable('010190-1234', key=b'0' * 32)
True
>>> readable('010190-1234', key=b'0' * 32) != readable('010190-1234', key=b'1' * 32)
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.surrogates.syllables_from_bytes(data, `*`, n=3)

Render *data* as a pronounceable made-up word of *n* consonant-vowel syllables.

Needs no word list and never collides with a dictionary word, at the cost of looking
invented. 70 syllables, about 6.1 bits each.

```pycon
>>> syllables_from_bytes(b'\x00\x00\x00', n=3)
'bababa'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.surrogates.token_shape(template)

The regex of the tokens a `str.format` *template* issues (`{type}`, `{n}`,
`{digest}`). The one definition of a strategy’s token shape: re-detection shielding,
leftover tokens and the model candidate shield all read it.

A template needs literal text (a delimiter) around its fields: a bare `{digest}` or
`{type}{n}` would match ordinary numbers and codes, so it is refused.

```pycon
>>> bool(token_shape("##{digest}##").fullmatch("##3f9a1c2b7d##"))
True
>>> bool(token_shape("[{type}_{n}]").fullmatch("[PERSON_12]"))
True
>>> bool(token_shape("{{{digest}}}").fullmatch("{3f9a1c2b7d}"))
True
```

* **Return type:**
  [`Pattern`](https://docs.python.org/3/library/re.html#re.Pattern)

### nyms.surrogates.words_from_bytes(data, `*`, n=2, wordlist=None)

Render *data* as *n* words from *wordlist* (default: the EFF short list).

The integer value of the bytes is written in base `len(wordlist)`; the lowest *n*
digits become words. Each word of the default list carries log2(1296) = 10.3 bits, so
two words identify about 1.7 million values and three about 2.2 billion.

```pycon
>>> words_from_bytes(bytes([0, 0, 0, 1]), n=2)
['aardvark', 'abandoned']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]


# _autosummary/nyms.taxonomy.html.md

# nyms.taxonomy

The entity taxonomy: what kinds of things nyms detects, and how sensitive each is.

Three axes, following the terminology research (`docs/research/terminology-and-regulation.md`):
the **identifier class** (credential, direct identifier, quasi-identifier, sensitive attribute,
organisation identifier), a **tier** that says what the default policy does with it, and
**aliases** that map the type onto the names Presidio, Google DLP and HIPAA use, so a reader
coming from those tools finds their footing.

Tiers:

- `0`: block. Credentials. Replaced always, whatever the policy says, unless a policy
  excludes the type explicitly.
- `1`: replace by default. Direct identifiers of a natural person.
- `2`: policy decides. Quasi-identifiers and sensitive attributes. The default policy
  replaces the ones that identify a party (organisation numbers and names, amounts) and keeps
  the ones the reader usually needs to reason (dates, postcodes, URLs), but reports them.

A type can carry the boolean `special_category` (GDPR Art. 9); none of the built-in
types is one, a caller or a model detector adds those it needs.

The registry is a plain dict so a caller can add a type (`ENTITY_TYPES['POLICY_NUMBER'] =
EntityType(...)`) before building detectors for it.

```pycon
>>> ENTITY_TYPES['CPR'].tier, ENTITY_TYPES['DATE'].tier
(1, 2)
```

### Module Attributes

| [`SURROGATE_TYPE`](_autosummary/nyms.taxonomy.html.md#nyms.taxonomy.SURROGATE_TYPE)   | The pseudo-type of a span that is one of the project's own surrogates.   |
|-------------------------------------------------------------------|--------------------------------------------------------------------------|

### Functions

| [`is_special_category`](_autosummary/nyms.taxonomy.html.md#nyms.taxonomy.is_special_category)(entity_type)   | Whether a type is flagged as a GDPR Art.                          |
|-------------------------------------------------------------------------------------|-------------------------------------------------------------------|
| [`tier_of`](_autosummary/nyms.taxonomy.html.md#nyms.taxonomy.tier_of)(entity_type)               | The tier of a type, `2` for an unregistered one (policy decides). |

### Classes

| [`EntityType`](_autosummary/nyms.taxonomy.html.md#nyms.taxonomy.EntityType)(name, identifier_class, tier[, ...])   | One entity type and its place in the taxonomy.   |
|----------------------------------------------------------------------------------------------------|--------------------------------------------------|

### *class* nyms.taxonomy.EntityType(name, identifier_class, tier, description='', aliases=tuple(), special_category=False)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One entity type and its place in the taxonomy.

#### special_category *: [bool](https://docs.python.org/3/builtins/functions.html#bool)* *= False*

Whether the type is a special category of personal data under GDPR Art. 9 (health,
ethnic origin, religion, politics, trade union, genetic, biometric, sex life).
The presets replace such a type whatever its tier; the run report counts them.

### nyms.taxonomy.SURROGATE_TYPE *= 'SURROGATE'*

The pseudo-type of a span that is one of the project’s own surrogates. Such spans take
part in overlap resolution (so a surrogate is never re-detected as a name) and are then
dropped: a policy never acts on them.

### nyms.taxonomy.is_special_category(entity_type)

Whether a type is flagged as a GDPR Art. 9 special category (`False` if unregistered).

```pycon
>>> is_special_category('PERSON')
False
>>> ENTITY_TYPES['DIAGNOSIS'] = EntityType('DIAGNOSIS', SENSITIVE, 2, special_category=True)
>>> is_special_category('DIAGNOSIS')
True
>>> del ENTITY_TYPES['DIAGNOSIS']
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### nyms.taxonomy.tier_of(entity_type)

The tier of a type, `2` for an unregistered one (policy decides).

```pycon
>>> tier_of('CREDENTIAL'), tier_of('UNKNOWN')
(0, 2)
```

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)


# _autosummary/nyms.text.html.md

# nyms.text

The functions other programs call: text in, text out, one function per direction.

Other programs (a mail store that pseudonymises before it writes, an agent that
pseudonymises before every model call) need only these, and a project name. The project’s
settings ([`nyms.settings`](_autosummary/nyms.settings.html.md#module-nyms.settings): detection, surrogate form, policy, encryption) decide the
rest, so every caller of one project issues the same surrogates.

- [`pseudonymise_text()`](_autosummary/nyms.text.html.md#nyms.text.pseudonymise_text) / [`pseudonymise_texts()`](_autosummary/nyms.text.html.md#nyms.text.pseudonymise_texts): original -> pseudonymised. The
  mapping (the table) is extended with every new value. `learn=False` computes surrogates
  without writing anything (a search query), and `detection=` overrides the project’s
  detection for one call (`"deterministic"` where a model call would be too slow).
- [`reidentify_text()`](_autosummary/nyms.text.html.md#nyms.text.reidentify_text): pseudonymised -> original, tolerant of what models do to tokens.
- [`restore()`](_autosummary/nyms.text.html.md#nyms.text.restore): the plain find-and-replace over a `{surrogate: original}` table, no
  model and no tolerance, for anyone holding an exported table ([`table()`](_autosummary/nyms.text.html.md#nyms.text.table)).
- [`unmatched_tokens()`](_autosummary/nyms.text.html.md#nyms.text.unmatched_tokens): tokens left in a text that the project never issued.

Every failure raises [`nyms.errors.DeidentificationError`](_autosummary/nyms.errors.html.md#nyms.errors.DeidentificationError); nothing partial is returned.

```pycon
>>> restore("Write to ##EMAIL_3f9a1c2b7d## today.", {"##EMAIL_3f9a1c2b7d##": "ada@example.org"})
'Write to ada@example.org today.'
```

### Module Attributes

| [`MODEL_INSTRUCTION`](_autosummary/nyms.text.html.md#nyms.text.MODEL_INSTRUCTION)     | One sentence for the prompt of any model that reads pseudonymised text.                 |
|------------------------------------------------------------------------|-----------------------------------------------------------------------------------------|
| [`BATCH_SEPARATOR`](_autosummary/nyms.text.html.md#nyms.text.BATCH_SEPARATOR)       | Joins a batch into one text, so a model pass costs one call per chunk, not per message. |
| [`MAX_TYPED_VALUE_CHARS`](_autosummary/nyms.text.html.md#nyms.text.MAX_TYPED_VALUE_CHARS) | a name, a handle, an address, not a paragraph.                                          |

### Functions

| [`pseudonymise_text`](_autosummary/nyms.text.html.md#nyms.text.pseudonymise_text)(text, \*[, project, learn, ...])   | *text* with every detected identifier replaced by its surrogate.                                                                                                                                           |
|-------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`pseudonymise_texts`](_autosummary/nyms.text.html.md#nyms.text.pseudonymise_texts)(texts, \*[, project, ...])        | [`pseudonymise_text()`](_autosummary/nyms.text.html.md#nyms.text.pseudonymise_text) for many texts, in order, a model pass costing one call per chunk of the joined batch rather than one per text.                       |
| [`reidentify_text`](_autosummary/nyms.text.html.md#nyms.text.reidentify_text)(text, \*[, project])                 | *text* with the project's surrogates replaced by their originals.                                                                                                                                          |
| [`restore`](_autosummary/nyms.text.html.md#nyms.text.restore)(text, table)                                 | Plain find-and-replace of every surrogate in *table* by its original, longest first, in one pass (no replaced text is searched again).                                                                     |
| [`table`](_autosummary/nyms.text.html.md#nyms.text.table)([project])                                     | The project's `{surrogate: original}` table.                                                                                                                                                               |
| [`unmatched_tokens`](_autosummary/nyms.text.html.md#nyms.text.unmatched_tokens)(text, \*[, project])                | Surrogate-shaped tokens in *text* (`[PERSON_3]`, `##EMAIL_ab12cd34ef##`): after [`reidentify_text()`](_autosummary/nyms.text.html.md#nyms.text.reidentify_text), the ones the project never issued or a model invented. |

### nyms.text.BATCH_SEPARATOR *= '\\n\\n~~~~ nyms record break ~~~~\\n\\n'*

Joins a batch into one text, so a model pass costs one call per chunk, not per message.
Punctuation and lower-case words only: no detector fires on it.

### nyms.text.MAX_TYPED_VALUE_CHARS *= 200*

a name, a handle, an address, not a paragraph.

* **Type:**
  The longest value a typed hint accepts

### nyms.text.MODEL_INSTRUCTION *= 'The text uses placeholder tokens (like [PERSON_1] or ##PERSON_3f9a1c2b7d##) in place of names and identifiers: when you refer to one of them, copy its token exactly.'*

One sentence for the prompt of any model that reads pseudonymised text. Without it, models
paraphrase tokens away in summaries (keyed-hash tokens: 0 of 120 kept in summaries); with
it, 79 of 120 (`docs/research/detectors-measured-2026-12-02.md`, round trip).

### nyms.text.pseudonymise_text(text, `*`, project='default', learn=True, detection=None, as_type=None)

*text* with every detected identifier replaced by its surrogate.

*learn*: write new values to the project’s table (`False`: compute the same surrogates
without writing anything; deterministic only under a keyed strategy). *detection*: this
call’s detection (`"deterministic"` for no model call), else the project’s.

*as_type* says what the caller already knows: the whole value is one entity of that type
(`"PERSON"`, `"ORG"`, …), as for an author field or a handle. It is replaced by its
surrogate whatever a detector would make of it, with no detection and no model call, and
entered in the table, so the same value inside any later text of the project is replaced
as a known value (a lower-case handle too, if it is distinctive: six characters or more,
or with a digit or one of `_.-@`). The value must be one short line, and not hold one of
the project’s own tokens.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.text.pseudonymise_texts(texts, `*`, project='default', learn=True, detection=None, batch_chars=24000, as_type=None)

[`pseudonymise_text()`](_autosummary/nyms.text.html.md#nyms.text.pseudonymise_text) for many texts, in order, a model pass costing one call per
chunk of the joined batch rather than one per text. Texts are joined up to about
*batch_chars* characters at a time. *as_type*: as for [`pseudonymise_text()`](_autosummary/nyms.text.html.md#nyms.text.pseudonymise_text), for
every text (a column of authors).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### nyms.text.reidentify_text(text, `*`, project='default')

*text* with the project’s surrogates replaced by their originals.

Tolerant of what models do to tokens (case, lost brackets or `#`, a genitive after the
token). Tokens it cannot place stay as they are: list them with [`unmatched_tokens()`](_autosummary/nyms.text.html.md#nyms.text.unmatched_tokens).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.text.restore(text, table)

Plain find-and-replace of every surrogate in *table* by its original, longest first,
in one pass (no replaced text is searched again). No model, no tolerance: what the
delimited keyed-hash tokens are designed for.

```pycon
>>> restore("##PERSON_ab12## met ##PERSON_ab12##s", {"##PERSON_ab12##": "Ada"})
'Ada met Adas'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.text.table(project='default')

The project’s `{surrogate: original}` table. Sensitive: it is the key to the text.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### nyms.text.unmatched_tokens(text, `*`, project=None)

Surrogate-shaped tokens in *text* (`[PERSON_3]`, `##EMAIL_ab12cd34ef##`): after
[`reidentify_text()`](_autosummary/nyms.text.html.md#nyms.text.reidentify_text), the ones the project never issued or a model invented. With
*project*, the shape of that project’s strategy counts too (a custom token template).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]


# _autosummary/nyms.tools.html.md

# nyms.tools

The SSOT of operations: plain functions, JSON-able in and out, surface-agnostic.

The CLI (`nyms.__main__`, via `cw`) dispatches this module’s `_dispatch_funcs`; an MCP
server (`py2mcp.mk_mcp_from_refs(['nyms.tools:pseudonymise', ...])`) or an HTTP adapter would
reference the same names. Nothing here prints or exits; nothing imports a surface.

Every verb takes the content as positional `text` or, exclusively, a `path` (a UTF-8 file,
or `-` for stdin). The two are never guessed from each other: a value that happens to be an
existing path is still text. The project key is touched only when a verb needs it.

### Module Attributes

| [`TEXT_ENCODING`](_autosummary/nyms.tools.html.md#nyms.tools.TEXT_ENCODING)   | what a file or stdin is read as   |
|------------------------------------------------------------------|-----------------------------------|

### Functions

| [`check`](_autosummary/nyms.tools.html.md#nyms.tools.check)([text, path, project, encrypt])              | Originals of *project* that occur in the text: what would leak if this text were sent.                                  |
|-----------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------|
| [`configure`](_autosummary/nyms.tools.html.md#nyms.tools.configure)(\*[, project, detection, strategy, ...]) | Set a project's defaults (detection, surrogate strategy, policy, encryption, models); prints them all.                  |
| [`detect`](_autosummary/nyms.tools.html.md#nyms.tools.detect)([text, path, names, policy])                | The spans the deterministic pass finds, with the policy's decision for each.                                            |
| [`mapping`](_autosummary/nyms.tools.html.md#nyms.tools.mapping)([project, encrypt])                        | The project's records (surrogate, original, type).                                                                      |
| [`policies`](_autosummary/nyms.tools.html.md#nyms.tools.policies)()                                         | The policy presets: the entity types each replaces, and any other action it takes (`{"DATE": "shift"}`).                |
| [`pseudonymise`](_autosummary/nyms.tools.html.md#nyms.tools.pseudonymise)([text, path, project, out, ...])      | Replace detected identifiers in the text (or the file at *path*) with surrogates; the project's mapping remembers them. |
| [`pseudonymise_text`](_autosummary/nyms.tools.html.md#nyms.tools.pseudonymise_text)([text, path, project, ...])      | The pseudonymised text alone (stdin to stdout with `--path -`), under the project's settings.                           |
| [`pseudonymise_tree`](_autosummary/nyms.tools.html.md#nyms.tools.pseudonymise_tree)(source, \*, out[, project, ...]) | Pseudonymise the text files of the folder *source* into the new folder *out*, with a manifest.                          |
| [`readable`](_autosummary/nyms.tools.html.md#nyms.tools.readable)(value, \*[, project, entity_type, ...])   | A keyed hash of *value* under the project's key, rendered as readable words.                                            |
| [`reidentify`](_autosummary/nyms.tools.html.md#nyms.tools.reidentify)([text, path, project, out, encrypt])    | Put the originals back into the text (an AI's answer, say).                                                             |
| [`reidentify_text`](_autosummary/nyms.tools.html.md#nyms.tools.reidentify_text)([text, path, project])             | The re-identified text alone (stdin to stdout with `--path -`).                                                         |
| [`reidentify_tree`](_autosummary/nyms.tools.html.md#nyms.tools.reidentify_tree)(source, \*, out[, project, ...])   | Put the originals back into the folder *source*, writing the new folder *out*.                                          |
| [`settings`](_autosummary/nyms.tools.html.md#nyms.tools.settings)(\*[, project])                            | A project's settings, defaults filled in.                                                                               |

### nyms.tools.TEXT_ENCODING *= 'utf-8'*

what a file or stdin is read as

### nyms.tools.check(text='', `*`, path='', project='default', encrypt=False)

Originals of *project* that occur in the text: what would leak if this text were sent.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.tools.configure(`*`, project='default', detection=None, strategy=None, policy=None, encrypt=False, claude_model=None, local_model=None, jev_model=None, gliner_model=None, ollama_url=None, names=None)

Set a project’s defaults (detection, surrogate strategy, policy, encryption, models); prints them all.

Configure before the project’s first use: the store records on creation whether it is
encrypted, and the mapping keeps every surrogate form it issued. `--encrypt` turns
encryption at rest on (it cannot be turned off for an existing store).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.tools.detect(text='', `*`, path='', names='', policy='default')

The spans the deterministic pass finds, with the policy’s decision for each. Nothing is stored.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### nyms.tools.mapping(project='default', `*`, encrypt=False)

The project’s records (surrogate, original, type). Sensitive: this is the key to the text.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### nyms.tools.policies()

The policy presets: the entity types each replaces, and any other action it takes
(`{"DATE": "shift"}`).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.tools.pseudonymise(text='', `*`, path='', project='default', out=None, policy=None, names='', strategy=None, aliases='', encrypt=False, detection=None)

Replace detected identifiers in the text (or the file at *path*) with surrogates; the project’s mapping remembers them.

Unset options come from the project’s settings (`nyms configure`). *names*: comma-separated
names you already know (the parties). *aliases*: `Name=Alias,...` surrogates you choose
yourself. *strategy*: `counter` (`[PERSON_1]`), `keyed-hash` (`##PERSON_3f9a1c2b7d##`),
`keyed-words` or `random-words`. *detection*: `deterministic`, `claude`, `local`,
`jev` or a chain such as `deterministic+claude`. The result carries the text (or the
`out` path) and the run report.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.tools.pseudonymise_text(text='', `*`, path='', project='default', dry_run=False, detection=None)

The pseudonymised text alone (stdin to stdout with `--path -`), under the project’s
settings. `--dry-run` computes the surrogates without adding new values to the table.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.tools.pseudonymise_tree(source, `*`, out, project='default', policy=None, names='', strategy=None, encrypt=False, detection=None)

Pseudonymise the text files of the folder *source* into the new folder *out*, with a manifest.

File and folder names are pseudonymised too; anything that is not a UTF-8 text file is
left out, never copied (`left_out` counts them). See [`nyms.tree`](_autosummary/nyms.tree.html.md#module-nyms.tree).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.tools.readable(value, `*`, project='default', entity_type='VALUE', n_words=2)

A keyed hash of *value* under the project’s key, rendered as readable words.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.tools.reidentify(text='', `*`, path='', project='default', out=None, encrypt=False)

Put the originals back into the text (an AI’s answer, say). Lists tokens it could not place.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.tools.reidentify_text(text='', `*`, path='', project='default')

The re-identified text alone (stdin to stdout with `--path -`).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.tools.reidentify_tree(source, `*`, out, project='default', encrypt=False)

Put the originals back into the folder *source*, writing the new folder *out*.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.tools.settings(`*`, project='default')

A project’s settings, defaults filled in.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)


# _autosummary/nyms.tree.html.md

# nyms.tree

A folder in, a pseudonymised sibling folder and a manifest out, and the way back.

Text files (`TEXT_SUFFIXES`, UTF-8) are rewritten under one project, so a person gets
one token in every file. **Everything else is left out of the output**, never copied: another
suffix (e-mail and HTML files included, since they hide text in encodings the detectors do
not read), JSON or YAML with `\u` escapes for the same reason, a file that is not UTF-8
or not readable, hidden files, links. The output appears only when all of it was written,
with a manifest (`MANIFEST_NAME`) of each file’s path, hash and span count, and of the
state of the mapping it was written under ([`mapping_state()`](_autosummary/nyms.tree.html.md#nyms.tree.mapping_state): salted, keyed digests, never
a value, the key or the project’s size). On the way back, a manifest at the top of the folder is compared with the mapping
as it is then: when records were added or set aside since, or another key is in use, the
result says so ([`MAPPING_CHECKS`](_autosummary/nyms.tree.html.md#nyms.tree.MAPPING_CHECKS)) and a [`MappingChangedWarning`](_autosummary/nyms.errors.html.md#nyms.errors.MappingChangedWarning) is
issued.

A Word document, or a PDF with the `pdf` extra, is read as text ([`nyms.documents`](_autosummary/nyms.documents.html.md#module-nyms.documents)) and written as `<name>.docx.txt` or `<name>.pdf.txt`;
the document itself is never copied.

File and folder names get tokens only (a date in a name is not shifted but replaced), from
the first-pass detectors and from what the project knows, in any letter case, the parts of a
person’s name included; `_`, `-` and `.` are also read as spaces, and `20240305` as a
date. **Check names before sharing**: a new value no detector sees there stays
(`HansJensen.txt`). A name comes back as it was written (“Jensen, Hans”, “hans_jensen”): the
manifest says which words of the value each token stood for, in what letter case and with
which separators, never a value (`_spelling()`). For a file moved or renamed since, or
without the manifest, a known value comes back spelt as the mapping knows it. The same holds
for the values in a text (“20 12 34 56” of a number first read as “20123456”): in a file that
was not changed since, each comes back as it stood there (`_spelled_in_text()`), also when
the mapping has another original for it by now ([`as_of()`](_autosummary/nyms.mapping.html.md#nyms.mapping.MappingStore.as_of)).

In a Markdown file the same rule reads the targets of links and images, `src` and `href`,
code spans of one word, URLs and paths ([`nyms.markdown`](_autosummary/nyms.markdown.html.md#module-nyms.markdown)), percent escapes included. The
text pass runs first, on every file, as without this; then the names it left in a target get
tokens (`_pseudonymise_links()`), which the way back undoes first (`_undo_links()`).
So a link target can never change what becomes of the rest of a text. A link to a file of the
folder still points at it, except where a date in the name was moved. The rest is text: a name
in a code span or block is replaced too, since a name in clear costs more than code that does
not run. A file whose front matter writes text as escapes is left out, as YAML is; a token
there (`author: [PERSON_1]`) reads as a YAML list. Under a strategy whose surrogates hold a
space, targets are read as text only. Encodings elsewhere in an accepted file (HTML entities,
percent escapes) are not decoded, so what they hide is not seen. Text already shaped like a
token in the source is taken for one, and is filled in on the way back, also when the value
it then stands for was first read in a link.

Unicode form is normalised, as for any text, and so are mixed line ends; a file written with “rn” throughout keeps them. The tree is read twice, so
that a value first seen in the last file is also replaced in the first: a model detector is
called twice per file.

```pycon
>>> from tempfile import TemporaryDirectory
>>> from nyms.core import Pseudonymiser
>>> p = Pseudonymiser("demo", names=["Hans Jensen"], store={}, key=b"k" * 32)
>>> with TemporaryDirectory() as tmp:
...     _ = (Path(tmp) / "in").mkdir()
...     _ = (Path(tmp) / "in" / "hans_jensen.md").write_text("Hans Jensen called.")
...     _ = pseudonymise_tree(Path(tmp) / "in", Path(tmp) / "out", pseudonymiser=p)
...     [(f.name, f.read_text()) for f in (Path(tmp) / "out").glob("*.md")]
[('[PERSON_1].md', '[PERSON_1] called.')]
```

### Module Attributes

| [`MANIFEST_VERSION`](_autosummary/nyms.tree.html.md#nyms.tree.MANIFEST_VERSION)   | 2 adds `mapping` ([`mapping_state()`](_autosummary/nyms.tree.html.md#nyms.tree.mapping_state)); a manifest without it (version 1) restores as before, reported as `"not recorded"`; 3 adds a file's `spelling`, where a name was written otherwise than the mapping spells it (`_spelling()`), and `targets` and `written`, the same for the link targets of a Markdown file (`_pseudonymise_links()`); 4 has `spelled` in its place, the same for every value in a text of any kind (`_spelled_in_text()`), and `relinks`, which originals the file was written under.   |
|---------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`Spelling`](_autosummary/nyms.tree.html.md#nyms.tree.Spelling)           | `(offset of the token in the new name, first word of the value, number of words, letter case, separators between them)`                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| [`Parts`](_autosummary/nyms.tree.html.md#nyms.tree.Parts)              | What a token in a link target was before `_pseudonymise_links()` put it there: words of the value (`[first, count, case, gaps, encoding]`: a [`Spelling`](_autosummary/nyms.tree.html.md#nyms.tree.Spelling), then an index of `_ENCODINGS`), each followed by the token the text pass had put in for them, if any (`[..., surrogate]`), and the characters between those.                                                                                                                                                                                           |
| [`MAX_MANIFEST_BYTES`](_autosummary/nyms.tree.html.md#nyms.tree.MAX_MANIFEST_BYTES) | the largest manifest read on the way back; a larger one is "not recorded"                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| [`MAPPING_CHECKS`](_autosummary/nyms.tree.html.md#nyms.tree.MAPPING_CHECKS)     | what [`reidentify_tree()`](_autosummary/nyms.tree.html.md#nyms.tree.reidentify_tree) reports under `mapping`, and the warning for each change                                                                                                                                                                                                                                                                                                                                                                                                                               |

### Functions

| [`mapping_state`](_autosummary/nyms.tree.html.md#nyms.tree.mapping_state)(p, \*[, nonce])                     | `{"nonce": hex, "key": id or None, "digest": hex or None}`: which key and which state of the mapping a tree is written under.                        |
|----------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`pseudonymise_tree`](_autosummary/nyms.tree.html.md#nyms.tree.pseudonymise_tree)(source, out, \*, pseudonymiser) | Write the pseudonymised copy of *source* into the new folder *out*; return the manifest with `left_out`, the number of entries that were not copied. |
| [`reidentify_tree`](_autosummary/nyms.tree.html.md#nyms.tree.reidentify_tree)(source, out, \*, pseudonymiser)   | Put the originals back into every text file and name of *source* (edited or new files included), writing into the new folder *out*.                  |

### nyms.tree.MANIFEST_VERSION *= 4*

2 adds `mapping` ([`mapping_state()`](_autosummary/nyms.tree.html.md#nyms.tree.mapping_state)); a manifest without it (version 1) restores
as before, reported as `"not recorded"`; 3 adds a file’s `spelling`, where a name was
written otherwise than the mapping spells it (`_spelling()`), and `targets` and
`written`, the same for the link targets of a Markdown file (`_pseudonymise_links()`);
4 has `spelled` in its place, the same for every value in a text of any kind
(`_spelled_in_text()`), and `relinks`, which originals the file was written under.
A file may also have `line_ends` (`"crlf"`), where its text has none left to show them

### nyms.tree.MAPPING_CHECKS *= mappingproxy({'unchanged': None, 'changed': 'the mapping changed since this folder was written, or it was written in another project: check what came back', 'other key': 'this folder was written under another key of the project: check what came back', 'no key': 'this folder was written under a key or a mapping this project does not have here (or cannot read): check what came back', 'not recorded': None})*

what [`reidentify_tree()`](_autosummary/nyms.tree.html.md#nyms.tree.reidentify_tree) reports under `mapping`, and the warning for each change

### nyms.tree.MAX_MANIFEST_BYTES *= 67108864*

the largest manifest read on the way back; a larger one is “not recorded”

### nyms.tree.Parts

What a token in a link target was before `_pseudonymise_links()` put it there: words of
the value (`[first, count, case, gaps, encoding]`: a [`Spelling`](_autosummary/nyms.tree.html.md#nyms.tree.Spelling), then an index of
`_ENCODINGS`), each followed by the token the text pass had put in for them, if any
(`[..., surrogate]`), and the characters between those.

### nyms.tree.Spelling

`(offset of the token in the new name, first word of
the value, number of words, letter case, separators between them)`

* **Type:**
  how one token in a name was written

alias of [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`int`](https://docs.python.org/3/builtins/functions.html#int), [`int`](https://docs.python.org/3/builtins/functions.html#int), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### nyms.tree.mapping_state(p, `*`, nonce=None)

`{"nonce": hex, "key": id or None, "digest": hex or None}`: which key and which state
of the mapping a tree is written under. Salted with a fresh *nonce*, so two folders cannot
be linked to each other or to a project; the digest
([`state_digest()`](_autosummary/nyms.mapping.html.md#nyms.mapping.MappingStore.state_digest)) is keyed with the project’s key when it
has one (never creating one; one that cannot be read counts as none), else with the
project’s [`state_secret()`](_autosummary/nyms.core.html.md#nyms.core.Pseudonymiser.state_secret), so nothing in it can be guessed.
With neither (a store the caller gave, and no key) the digest is `None`.

```pycon
>>> p = Pseudonymiser("demo", store={}, key=b"k" * 32)
>>> before = mapping_state(p, nonce=b"n")
>>> _ = p.pseudonymise("Mail ada@example.com")
>>> after = mapping_state(p, nonce=b"n")
>>> sorted(before), before["key"] == after["key"], before["digest"] == after["digest"]
(['digest', 'key', 'nonce'], True, False)
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.tree.pseudonymise_tree(source, out, \*, pseudonymiser, suffixes=frozenset({'.csv', '.json', '.jsonl', '.log', '.markdown', '.md', '.rst', '.tsv', '.txt', '.yaml', '.yml'}), extractors=mappingproxy({'.docx': <function docx_text>}))

Write the pseudonymised copy of *source* into the new folder *out*; return the manifest
with `left_out`, the number of entries that were not copied.

*extractors* (`suffix -> path -> text`) reads files that are not text themselves; an
extractor raises `ValueError` for a file it cannot read, which is then left out.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.tree.reidentify_tree(source, out, `*`, pseudonymiser, suffixes=frozenset({'.csv', '.json', '.jsonl', '.log', '.markdown', '.md', '.rst', '.tsv', '.txt', '.yaml', '.yml'}))

Put the originals back into every text file and name of *source* (edited or new files
included), writing into the new folder *out*.

A name whose original would not be one plain path component keeps its token. `mapping`
in the result compares the mapping with the one *source*’s manifest records (one of
[`MAPPING_CHECKS`](_autosummary/nyms.tree.html.md#nyms.tree.MAPPING_CHECKS)); a change is also issued as a
[`MappingChangedWarning`](_autosummary/nyms.errors.html.md#nyms.errors.MappingChangedWarning). What is written is readable by its owner
only, as the mapping is.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)


# ai-agents.html.md

# For AI agents

`nyms` ships artifacts for coding agents alongside its code. This page lists
them, says where each lives in the repository, and points at the
machine-readable copies of this documentation.

## Skills

Skills are folders holding a `SKILL.md` (the [Agent Skills](https://agentskills.io) format): a description that tells an agent when to use it and a body with the procedure. Install one into your agent with `gh skill` (any host: `--agent claude-code`, `copilot`, `cursor`, `codex`, `gemini`), or use the copy bundled in the wheel.

### `nyms`

Pseudonymise documents before any of their content reaches an AI model, re-identify the model’s answer, and check that nothing leaks, with the nyms package (Danish and English; CPR, CVR, names, addresses, phone, e-mail, IBAN, amounts, credentials). Use whenever a user wants to send personal, legal, medical or financial documents to an AI, asks to “anonymise”, “redact”, “remove names”, “mask the CPR numbers”, “de-identify”, “pseudonymise”, “protect privacy before sending to ChatGPT/Claude”, or when you are about to paste someone else’s personal data into a prompt. Also use to put the real names back into an answer (“re-identify”, “restore the names”).

```bash
gh skill install addaix/nyms nyms --agent claude-code
```

Source: [`nyms/data/skills/nyms`](https://github.com/addaix/nyms/tree/HEAD/nyms/data/skills/nyms) (bundled with the pip package).

### `nyms-dev-deidentification`

The expert index for working on de-identification and reversible pseudonymisation in the nyms package, for agents developing or extending it. Routes to the research reports (terminology and regulation, detection libraries and methods, surrogates and key management, pipeline architecture), the seven ADRs, the seam table, the test rules (leakage, round trip, consistency) and the vocabulary to use. Use when adding a detector or entity type, a surrogate strategy, a store backend, the model-based second pass, Danish or English fixtures, or when a question about pseudonymisation, PII detection, CPR/CVR validation, keyed hashing, format-preserving encryption, re-identification risk or key management comes up while developing nyms.

```bash
gh skill install addaix/nyms nyms-dev-deidentification --agent claude-code
```

Source: [`skills/nyms-dev-deidentification`](https://github.com/addaix/nyms/tree/HEAD/skills/nyms-dev-deidentification).

The bundled skills are also on disk after `pip install nyms`, under the package’s `data/skills/` directory; link them into an agent without network access with `skill link-skills <that directory>`.

## Instruction files

Files agents read before working in this repository.

- [`.claude/CLAUDE.md`](https://github.com/addaix/nyms/tree/HEAD/.claude/CLAUDE.md): read by Claude Code

## Machine-readable documentation

This site publishes the same documentation in forms that fit an agent’s context window:

- [`llms.txt`](https://addaix.github.io/nyms/llms.txt): an index of every page with a one-line description ([llms.txt](https://llmstxt.org) format)
- [`nyms.md`](https://addaix.github.io/nyms/nyms.md): the whole documentation as one Markdown file
- `<page>.html.md`: a rendered Markdown twin of every page, advertised from each page’s `<head>` with `<link rel="alternate" type="text/markdown">`
- [`objects.inv`](https://addaix.github.io/nyms/objects.inv): the Sphinx inventory: a symbol-to-URL index (`sphobjinv convert plain objects.inv -`)


# about-this-build.html.md

# About this build

This documentation was built on **2026-12-25 09:01 UTC** from commit 3f26230 on branch main, for **nyms 0.0.102** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 3f26230b5caf813adfced7d3046cef6a94d702eb |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/nyms           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/nyms                                                                   |
| Run          | 51757902993                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 3f26230b5caf813adfced7d3046cef6a94d702eb (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.32  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                                         |
|---------------|-----------------------------------------|
| theme         | auto (Sphinx theme pydata_sphinx_theme) |
| accent        | #7f4b00                                 |
| api_generator | autosummary                             |
| ignore        | tests/, scrap/, examples/               |
| agent_outputs | true                                    |
| aggregates    | md                                      |
| ai_artifacts  | true                                    |

## Package on PyPI

Latest release: 0.0.102, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/addaix/nyms && cd nyms
git checkout 3f26230b5caf813adfced7d3046cef6a94d702eb
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).


