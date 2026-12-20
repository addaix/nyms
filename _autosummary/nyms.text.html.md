# nyms.text

The functions other programs call: text in, text out, one function per direction.

Other programs (a mail store that pseudonymises before it writes, an agent that
pseudonymises before every model call) need only these, and a project name. The project’s
settings ([`nyms.settings`](nyms.settings.html.md#module-nyms.settings): detection, surrogate form, policy, encryption) decide the
rest, so every caller of one project issues the same surrogates.

- [`pseudonymise_text()`](#nyms.text.pseudonymise_text) / [`pseudonymise_texts()`](#nyms.text.pseudonymise_texts): original -> pseudonymised. The
  mapping (the table) is extended with every new value. `learn=False` computes surrogates
  without writing anything (a search query), and `detection=` overrides the project’s
  detection for one call (`"deterministic"` where a model call would be too slow).
- [`reidentify_text()`](#nyms.text.reidentify_text): pseudonymised -> original, tolerant of what models do to tokens.
- [`restore()`](#nyms.text.restore): the plain find-and-replace over a `{surrogate: original}` table, no
  model and no tolerance, for anyone holding an exported table ([`table()`](#nyms.text.table)).
- [`unmatched_tokens()`](#nyms.text.unmatched_tokens): tokens left in a text that the project never issued.

Every failure raises [`nyms.errors.DeidentificationError`](nyms.errors.html.md#nyms.errors.DeidentificationError); nothing partial is returned.

```pycon
>>> restore("Write to ##EMAIL_3f9a1c2b7d## today.", {"##EMAIL_3f9a1c2b7d##": "ada@example.org"})
'Write to ada@example.org today.'
```

### Module Attributes

| [`MODEL_INSTRUCTION`](#nyms.text.MODEL_INSTRUCTION)     | One sentence for the prompt of any model that reads pseudonymised text.                 |
|------------------------------------------------------------------------|-----------------------------------------------------------------------------------------|
| [`BATCH_SEPARATOR`](#nyms.text.BATCH_SEPARATOR)       | Joins a batch into one text, so a model pass costs one call per chunk, not per message. |
| [`MAX_TYPED_VALUE_CHARS`](#nyms.text.MAX_TYPED_VALUE_CHARS) | a name, a handle, an address, not a paragraph.                                          |

### Functions

| [`pseudonymise_text`](#nyms.text.pseudonymise_text)(text, \*[, project, learn, ...])   | *text* with every detected identifier replaced by its surrogate.                                                                                                                                           |
|-------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`pseudonymise_texts`](#nyms.text.pseudonymise_texts)(texts, \*[, project, ...])        | [`pseudonymise_text()`](#nyms.text.pseudonymise_text) for many texts, in order, a model pass costing one call per chunk of the joined batch rather than one per text.                       |
| [`reidentify_text`](#nyms.text.reidentify_text)(text, \*[, project])                 | *text* with the project's surrogates replaced by their originals.                                                                                                                                          |
| [`restore`](#nyms.text.restore)(text, table)                                 | Plain find-and-replace of every surrogate in *table* by its original, longest first, in one pass (no replaced text is searched again).                                                                     |
| [`table`](#nyms.text.table)([project])                                     | The project's `{surrogate: original}` table.                                                                                                                                                               |
| [`unmatched_tokens`](#nyms.text.unmatched_tokens)(text, \*[, project])                | Surrogate-shaped tokens in *text* (`[PERSON_3]`, `##EMAIL_ab12cd34ef##`): after [`reidentify_text()`](#nyms.text.reidentify_text), the ones the project never issued or a model invented. |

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

[`pseudonymise_text()`](#nyms.text.pseudonymise_text) for many texts, in order, a model pass costing one call per
chunk of the joined batch rather than one per text. Texts are joined up to about
*batch_chars* characters at a time. *as_type*: as for [`pseudonymise_text()`](#nyms.text.pseudonymise_text), for
every text (a column of authors).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### nyms.text.reidentify_text(text, `*`, project='default')

*text* with the project’s surrogates replaced by their originals.

Tolerant of what models do to tokens (case, lost brackets or `#`, a genitive after the
token). Tokens it cannot place stay as they are: list them with [`unmatched_tokens()`](#nyms.text.unmatched_tokens).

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
[`reidentify_text()`](#nyms.text.reidentify_text), the ones the project never issued or a model invented. With
*project*, the shape of that project’s strategy counts too (a custom token template).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
