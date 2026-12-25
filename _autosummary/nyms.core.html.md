# nyms.core

The facade: detect, pseudonymise, re-identify, check. One object, six seams.

```default
from nyms import Pseudonymiser
p = Pseudonymiser('case-2026', names=['Rasmus Jensen'])
result = p.pseudonymise(text)      # result.text goes to the AI; result.report says what happened
answer = p.reidentify(ai_output)   # answer.text has the originals back; answer.unmatched lists invented tokens
p.check(outgoing_text)             # originals that would leak, before anything is sent
```

The seams, each one keyword argument of [`Pseudonymiser`](#nyms.core.Pseudonymiser):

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

| [`FORMS_KEPT`](#nyms.core.FORMS_KEPT)           | How many recently pseudonymised texts keep their per-occurrence forms (see [`Pseudonymiser.reidentify()`](#nyms.core.Pseudonymiser.reidentify)).   |
|-----------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`FORMS_ON_DISK`](#nyms.core.FORMS_ON_DISK)        | How many of them the project keeps on disk, for a process that opens it again.                                                                             |
| [`FORMS_DROPPED`](#nyms.core.FORMS_DROPPED)        | How many it has dropped since that it still knows gave their output.                                                                                       |
| [`KNOWN_NAME_DETECTORS`](#nyms.core.KNOWN_NAME_DETECTORS) | exact, so a known name inside a kept span ("2023 Hans Jensen" read as a postcode and town) is still replaced.                                              |
| [`DATE_YIELDING_TYPES`](#nyms.core.DATE_YIELDING_TYPES)  | Types a date beats outright when they overlap it (the date detector is the more specific).                                                                 |
| [`SHIELD_TYPES`](#nyms.core.SHIELD_TYPES)         | Kept types whose spans shield their inside from the stage-2 (model) pass.                                                                                  |
| [`PROMOTABLE_TYPES`](#nyms.core.PROMOTABLE_TYPES)     | structured identifiers, whose match is unambiguous.                                                                                                        |

### Classes

| [`Pseudonymiser`](#nyms.core.Pseudonymiser)([project, detectors, ...])          | The facade.                                                                                 |
|----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------|
| [`Reidentified`](#nyms.core.Reidentified)(text, restored, unmatched[, ...])    | What [`Pseudonymiser.reidentify()`](#nyms.core.Pseudonymiser.reidentify) returns.   |
| [`Result`](#nyms.core.Result)(text, replaced, kept, replacements[, ...]) | What [`Pseudonymiser.pseudonymise()`](#nyms.core.Pseudonymiser.pseudonymise) returns. |

### nyms.core.DATE_YIELDING_TYPES *= frozenset({'PHONE', 'POSTCODE_CITY'})*

Types a date beats outright when they overlap it (the date detector is the more specific).

### nyms.core.FORMS_DROPPED *= 20000*

How many it has dropped since that it still knows gave their output.

### nyms.core.FORMS_KEPT *= 64*

How many recently pseudonymised texts keep their per-occurrence forms (see
[`Pseudonymiser.reidentify()`](#nyms.core.Pseudonymiser.reidentify)).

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
  [`Pseudonymiser`](#nyms.core.Pseudonymiser)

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
([`keep_forms_of_parts()`](#nyms.core.Pseudonymiser.keep_forms_of_parts) takes them from there).

* **Return type:**
  [`Result`](#nyms.core.Result)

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
  [`Reidentified`](#nyms.core.Reidentified)

#### standing(text)

`(offset, surrogate)` of those [`reidentify()`](#nyms.core.Pseudonymiser.reidentify) numbers for its *written*.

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

### *class* nyms.core.Reidentified(text, restored, unmatched, ambiguous=list(), dates_shifted_back=0, amounts_scaled_back=0)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What [`Pseudonymiser.reidentify()`](#nyms.core.Pseudonymiser.reidentify) returns.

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

What [`Pseudonymiser.pseudonymise()`](#nyms.core.Pseudonymiser.pseudonymise) returns. Spans refer to the normalised input
(NFC, line ends `\n`); `text` has `\r\n` again when the input used them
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
Not surrogates, so not in [`mapping`](#nyms.core.Result.mapping).

* **Type:**
  Quasi-identifiers transformed in place (a date shifted or generalised)

### nyms.core.SHIELD_TYPES *= frozenset({'URL'})*

Kept types whose spans shield their inside from the stage-2 (model) pass.
