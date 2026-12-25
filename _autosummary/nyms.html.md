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

| [`default_detectors`](#nyms.default_detectors)(\*[, names, languages])      | The deterministic detector set.                                                                                       |
|-------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------|
| [`detect`](#nyms.detect)(text[, detectors])                      | Run *detectors* (default: [`default_detectors()`](#nyms.default_detectors)) and resolve overlaps. |
| [`gazetteer_detector`](#nyms.gazetteer_detector)(names, \*[, name, ...])     | A detector for a list of known names (full names or first names), case-insensitive.                                   |
| [`known_values_detectors`](#nyms.known_values_detectors)(records, \*[, ...])     | Detectors for what a project already knows: its values, their name components, its surrogates.                        |
| [`local_mapping_store`](#nyms.local_mapping_store)([project, rootdir, codec]) | A `dol` file store of records under the project dir, optionally through *codec*.                                      |
| [`normalise`](#nyms.normalise)(entity_type, text)                   | The identity of a value for the purpose of "same surrogate".                                                          |
| [`local_probe`](#nyms.local_probe)([model, url, allow_remote])        | A probe on a local Ollama model: the text stays on this machine.                                                      |
| [`qi_report`](#nyms.qi_report)(result, \*[, probe, name])           | The identifying details *result* kept, and with a *probe* what a model infers from them.                              |
| [`apply_replacements`](#nyms.apply_replacements)(text, replacements)         | Rebuild *text* with each span replaced by its string.                                                                 |
| [`resolve_overlaps`](#nyms.resolve_overlaps)(spans, \*[, priority, ...])   | Keep a non-overlapping subset of *spans*, best first by *priority*, in text order.                                    |
| [`readable`](#nyms.readable)(value, \*, key[, entity_type, ...])   | The stand-alone tool: a keyed hash of *value*, as readable words.                                                     |
| [`words_from_bytes`](#nyms.words_from_bytes)(data, \*[, n, wordlist])      | Render *data* as *n* words from *wordlist* (default: the EFF short list).                                             |

### Classes

| [`Pseudonymiser`](#nyms.Pseudonymiser)([project, detectors, ...])          | The facade.                                                                                 |
|----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------|
| [`Reidentified`](#nyms.Reidentified)(text, restored, unmatched[, ...])    | What [`Pseudonymiser.reidentify()`](#nyms.Pseudonymiser.reidentify) returns.   |
| [`Result`](#nyms.Result)(text, replaced, kept, replacements[, ...]) | What [`Pseudonymiser.pseudonymise()`](#nyms.Pseudonymiser.pseudonymise) returns. |
| [`Detector`](#nyms.Detector)(name, entity_type, pattern[, ...])       | A regex detector with an optional validator and context words.                              |
| [`DetectorLike`](#nyms.DetectorLike)(\*args, \*\*kwargs)                  | Anything that turns text into spans.                                                        |
| [`MappingStore`](#nyms.MappingStore)([store, strategy, lock, generation]) | Records keyed by surrogate, with an in-memory index by `(entity_type, normalised)`.         |
| [`Policy`](#nyms.Policy)([name, include, exclude, min_score, ...])  | What to do with detected spans.                                                             |
| [`QiReport`](#nyms.QiReport)([kept_by_type, per_person, ...])         | What [`qi_report()`](#nyms.qi_report) returns.                  |
| [`Span`](#nyms.Span)(start, end, entity_type, text[, score, ...]) | One detected occurrence of an entity in a text.                                             |
| [`Aliases`](#nyms.Aliases)(aliases[, fallback])                      | The user's own surrogates for some values; *fallback* for the rest.                         |
| [`Counter`](#nyms.Counter)([template])                               | `[PERSON_1]`-style typed counters, numbered per entity type within the project.             |
| [`KeyedHash`](#nyms.KeyedHash)(key[, n_chars, template])               | HMAC-SHA-256 of the normalised value under *key*, as a delimited hex token.                 |
| [`KeyedWords`](#nyms.KeyedWords)(key[, n_words, wordlist, ...])         | Keyed hash (HMAC-SHA-256) of the normalised value, rendered as readable words.              |
| [`RandomWords`](#nyms.RandomWords)([n_words, wordlist, templates, ...])  | Random readable words (a tokenisation vault): no key, no information about the value.       |
| [`EntityType`](#nyms.EntityType)(name, identifier_class, tier[, ...])   | One entity type and its place in the taxonomy.                                              |

### Exceptions

| [`DeidentificationError`](#nyms.DeidentificationError)   | Pseudonymisation failed as a whole; no partial result exists.   |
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
  [`MappingStore`](nyms.mapping.html.md#nyms.mapping.MappingStore)

#### issued()

The surrogates of this table as they were issued, those of other processes too.

* **Return type:**
  [`set`](https://docs.python.org/3/builtins/stdtypes.html#set)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### memo(key, factory)

`factory()` computed once per table state: the value derived from the records
(a compiled detector, say) is rebuilt only when [`signature`](#nyms.MappingStore.signature) changes.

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
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`Record`](nyms.mapping.html.md#nyms.mapping.Record)]

#### *property* relinks *: [int](https://docs.python.org/3/builtins/functions.html#int)*

what a text is written under, to be
given to [`as_of()`](#nyms.MappingStore.as_of) when its originals are put back.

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
decision). A span the policy transforms instead ([`transforms()`](#nyms.Policy.transforms)) is not.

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
  [`Policy`](nyms.policy.html.md#nyms.policy.Policy)

#### split(spans)

`(replaced, kept)` under this policy.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](nyms.spans.html.md#nyms.spans.Span)], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](nyms.spans.html.md#nyms.spans.Span)]]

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
  [`Policy`](nyms.policy.html.md#nyms.policy.Policy)

### *class* nyms.Pseudonymiser(project='default', `*`, detectors=None, post_detectors=(), policy=None, strategy=None, store=None, key=None, names=(), rootdir=None, encrypt=False, prefilter=False, quasi_scope=None, max_shift_days=400, places=None, place_level=1, address_locales=None, amount_scale_range=(1.25, 2.5), mask_keep=None, forms_store=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The facade. See the module docstring for the seams.

#### as_of(relinks)

This pseudonymiser with the originals its mapping had when it had seen *relinks*
relinks ([`MappingStore.as_of()`](#nyms.MappingStore.as_of)), for putting back a text written then.

* **Return type:**
  [`Pseudonymiser`](nyms.core.html.md#nyms.core.Pseudonymiser)

#### check(text)

Originals from the mapping that occur in *text*: what would leak if it were sent.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### existing_key()

The project’s key when it has one, else `None`; unlike `key`, never
creates one. Raises `ValueError` as [`resolve_key()`](nyms.keys.html.md#nyms.keys.resolve_key) does (an
environment variable set but empty, say).

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### keep_forms_of_parts(result, given, parts)

Note how each text of *given* wrote its values, when they were pseudonymised as
one (*result*, with `parts_at`) and became *parts*
([`nyms.text.pseudonymise_texts()`](nyms.text.html.md#nyms.text.pseudonymise_texts)).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### pseudonymise(text, `*`, parts_at='')

Replace what the policy wants replaced in *text*. *parts_at*: what stands between
the texts it was joined from, when it is several
([`keep_forms_of_parts()`](#nyms.Pseudonymiser.keep_forms_of_parts) takes them from there).

* **Return type:**
  [`Result`](nyms.core.html.md#nyms.core.Result)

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
  [`Reidentified`](nyms.core.html.md#nyms.core.Reidentified)

#### standing(text)

`(offset, surrogate)` of those [`reidentify()`](#nyms.Pseudonymiser.reidentify) numbers for its *written*.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

#### state_secret(`*`, create=False)

A random secret of the project, kept beside its local mapping and never in what is
shared: what a digest of the mapping is keyed with when the project has no key (see
[`nyms.tree.mapping_state()`](nyms.tree.html.md#nyms.tree.mapping_state)). It is not a key, so making it pins nothing.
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

What [`qi_report()`](#nyms.qi_report) returns.

#### guesses *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[Guess](nyms.probe.html.md#nyms.probe.Guess)]*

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

What [`Pseudonymiser.reidentify()`](#nyms.Pseudonymiser.reidentify) returns.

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

What [`Pseudonymiser.pseudonymise()`](#nyms.Pseudonymiser.pseudonymise) returns. Spans refer to the normalised input
(NFC, line ends `\n`); [`text`](nyms.text.html.md#module-nyms.text) has `\r\n` again when the input used them
throughout, so slice the normalised input (`nyms.detect.normalise_text()`), not it.

#### *property* mapping *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]*

`{surrogate: original}` for this run only. Sensitive.

#### post_replacements *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[Span](nyms.spans.html.md#nyms.spans.Span), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]]*

Stage-2 replacements (`post_detectors`), with offsets in the stage-1 output.

#### spelled *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[list](https://docs.python.org/3/builtins/stdtypes.html#list)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str), [bool](https://docs.python.org/3/builtins/functions.html#bool)]]]*

one part,
unless it was given as several. Sensitive.

* **Type:**
  How each part of the text wrote its values (`Pseudonymiser._spelled()`)

#### transformed *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[Span](nyms.spans.html.md#nyms.spans.Span), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]]*

`(span, new)`.
Not surrogates, so not in [`mapping`](nyms.mapping.html.md#module-nyms.mapping).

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
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Detector`](#nyms.Detector)]

### nyms.detect(text, detectors=None)

Run *detectors* (default: [`default_detectors()`](#nyms.default_detectors)) and resolve overlaps.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](nyms.spans.html.md#nyms.spans.Span)]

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
  [`Detector`](#nyms.Detector)

### nyms.known_values_detectors(records, `*`, extra_names=(), score=1.0, token_re=re.compile('##[A-Z][A-Z_]\*_[0-9a-f]{6,}##'), trades_before_tokens=True)

Detectors for what a project already knows: its values, their name components, its surrogates.

- every original in the mapping, by type: names through [`gazetteer_detector()`](#nyms.gazetteer_detector) (word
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
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Detector`](#nyms.Detector)]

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
written is listed ([`QiReport.unplaced`](#nyms.QiReport.unplaced) counts the others), so the report never
carries an original value a replacement removed from inside a kept span.

Per person means: the details in the paragraphs where the person’s surrogate appears,
stage-2 people included (a text does not say which detail belongs to whom; proximity
does). A text without blank lines is one paragraph, so every person gets every detail.

The probe is given `result.text`, the pseudonymised text, never the original. A probe
failure raises [`DeidentificationError`](nyms.errors.html.md#nyms.errors.DeidentificationError) naming no text, whatever the
backend said. A reply that cannot be read sets [`QiReport.probe_unparsed`](#nyms.QiReport.probe_unparsed).

* **Return type:**
  [`QiReport`](nyms.probe.html.md#nyms.probe.QiReport)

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
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](nyms.spans.html.md#nyms.spans.Span)]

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

| [`addresses`](nyms.addresses.html.md#module-nyms.addresses)       | Candidate generators for whole street addresses: what a judging model needs to be shown.                                                                                                                                                                                                                    |
|----------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`core`](nyms.core.html.md#module-nyms.core)                 | The facade: detect, pseudonymise, re-identify, check.                                                                                                                                                                                                                                                       |
| [`data`](nyms.data.html.md#module-nyms.data)                 | Bundled data files (data), shipped inside the wheel.                                                                                                                                                                                                                                                        |
| [`detection`](nyms.detection.html.md#module-nyms.detection)       | Named detection set-ups: which detectors run first, which run on the pseudonymised text.                                                                                                                                                                                                                    |
| [`documents`](nyms.documents.html.md#module-nyms.documents)       | The text of a document file, for reading only: a `.docx` with the standard library, a `.pdf` with `pypdf` (the `pdf` extra).                                                                                                                                                                                |
| [`errors`](nyms.errors.html.md#module-nyms.errors)             | The one error a caller of the functions other programs call has to handle.                                                                                                                                                                                                                                  |
| [`keys`](nyms.keys.html.md#module-nyms.keys)                 | Key management for a single user or a small team: where the project's secret lives.                                                                                                                                                                                                                         |
| [`labelled`](nyms.labelled.html.md#module-nyms.labelled)         | Names nobody knows, read from their place: after a label only a person follows ("Navn: Zerlinda Markovitz", a "Deltagere:" list), after the close of a letter ("Med venlig hilsen", then the name on the next line), nyms#106 and nyms#123, or above the street of the person the letter greets (nyms#149). |
| [`lexicon`](nyms.lexicon.html.md#module-nyms.lexicon)           | Words that stand beside a person's name without being part of it.                                                                                                                                                                                                                                           |
| [`mapping`](nyms.mapping.html.md#module-nyms.mapping)           | The reversible mapping store: surrogate <-> original, per project, on a `dol` store.                                                                                                                                                                                                                        |
| [`markdown`](nyms.markdown.html.md#module-nyms.markdown)         | Where a Markdown text holds links, and the YAML at its top.                                                                                                                                                                                                                                                 |
| [`mcp_server`](nyms.mcp_server.html.md#module-nyms.mcp_server)     | An MCP server over [`nyms.tools`](nyms.tools.html.md#module-nyms.tools), with its own allow-list (`pip install nyms[mcp]`).                                                                                                                                                        |
| [`model_detect`](nyms.model_detect.html.md#module-nyms.model_detect) | Model-based detectors: a language model decides what is sensitive, at the detectors seam.                                                                                                                                                                                                                   |
| [`policy`](nyms.policy.html.md#module-nyms.policy)             | The sensitivity policy: which detected spans get replaced, which are kept and reported.                                                                                                                                                                                                                     |
| [`probe`](nyms.probe.html.md#module-nyms.probe)               | How identifying the text remains: the quasi-identifiers a run kept, and an optional model's guesses.                                                                                                                                                                                                        |
| [`quasi`](nyms.quasi.html.md#module-nyms.quasi)               | Quasi-identifiers: dates shifted by a keyed offset, values coarsened, re-identification risk counted.                                                                                                                                                                                                       |
| [`routes`](nyms.routes.html.md#module-nyms.routes)             | Model routes by data class: which kind of model may see which data, and on what terms.                                                                                                                                                                                                                      |
| [`settings`](nyms.settings.html.md#module-nyms.settings)         | Per-project settings: how a project pseudonymises when the caller says nothing more.                                                                                                                                                                                                                        |
| [`span_detect`](nyms.span_detect.html.md#module-nyms.span_detect)   | A span-classification model as a detector (GLiNER): labels spans directly, on this machine.                                                                                                                                                                                                                 |
| [`spans`](nyms.spans.html.md#module-nyms.spans)               | Spans: where a detector found something, and how findings are merged and applied.                                                                                                                                                                                                                           |
| [`surrogates`](nyms.surrogates.html.md#module-nyms.surrogates)     | Surrogate (pseudonym) generation: what replaces a detected value.                                                                                                                                                                                                                                           |
| [`taxonomy`](nyms.taxonomy.html.md#module-nyms.taxonomy)         | The entity taxonomy: what kinds of things nyms detects, and how sensitive each is.                                                                                                                                                                                                                          |
| [`text`](nyms.text.html.md#module-nyms.text)                 | The functions other programs call: text in, text out, one function per direction.                                                                                                                                                                                                                           |
| [`tools`](nyms.tools.html.md#module-nyms.tools)               | The SSOT of operations: plain functions, JSON-able in and out, surface-agnostic.                                                                                                                                                                                                                            |
| [`tree`](nyms.tree.html.md#module-nyms.tree)                 | A folder in, a pseudonymised sibling folder and a manifest out, and the way back.                                                                                                                                                                                                                           |
