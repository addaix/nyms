# nyms.model_detect

Model-based detectors: a language model decides what is sensitive, at the detectors seam.

Every detector here is an ordinary detector (a callable `text -> list[Span]`), so it goes
wherever a regex detector goes: alone, as `Pseudonymiser(detectors=[...])`, or after the
deterministic pass, as `Pseudonymiser(post_detectors=[...])`, where it reads text whose
obvious identifiers are already surrogates, so the model never sees what the first pass caught.
[`nyms.detection`](nyms.detection.html.md#module-nyms.detection) names the useful combinations.

Three model families, one shape each:

- [`ModelDetector`](#nyms.model_detect.ModelDetector) with a **generative** backend: the model returns the sensitive
  substrings and their types as JSON; nyms finds them in the text itself (models are
  unreliable with character offsets, exact at copying). Backends are plain callables
  `(system, user, schema) -> str`:
  - [`claude_complete()`](#nyms.model_detect.claude_complete): Claude through the Claude Code CLI on the subscription
    (`claude -p`, through `aix.claude_cli`; `pip install "nyms[claude]"`). The text
    leaves the machine once, to Anthropic.
  - [`ollama_complete()`](#nyms.model_detect.ollama_complete): a local model through Ollama’s `/api/chat` with the JSON
    schema as `format` (constrained decoding), stdlib only. Nothing leaves the machine.
- [`JevDetector`](#nyms.model_detect.JevDetector): Jev (TypeSafe’s hosted decision model) writes no text, so it cannot
  extract spans; it judges candidates. A broad, cheap candidate generator (every span any
  deterministic detector finds at any score, every capitalised word sequence, every long
  number, every whole street address) proposes, one Choice question per candidate decides.
  Its recall is therefore bounded by the candidates.

Failures (unreachable backend, timeout, unparseable answer) raise
[`nyms.errors.DeidentificationError`](nyms.errors.html.md#nyms.errors.DeidentificationError) and never return a partial result, because a
silent miss is a leak. Error messages never quote the text.

```pycon
>>> fake = lambda system, user, schema: '{"entities": [{"text": "Ada Byron", "type": "PERSON"}]}'
>>> [(s.text, s.entity_type) for s in ModelDetector(fake)("Mail from Ada Byron today.")]
[('Ada Byron', 'PERSON')]
```

### Module Attributes

| [`MODEL_TYPES`](#nyms.model_detect.MODEL_TYPES)        | The types a model detector may report, with the definition the model is given.                          |
|---------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------|
| [`ALIASED_TYPES`](#nyms.model_detect.ALIASED_TYPES)      | "NAME", "EMAIL_ADDRESS") a model may use for them: those every preset policy replaces.                  |
| [`BASE_GENERATORS`](#nyms.model_detect.BASE_GENERATORS)    | `text -> list[Span]`, each proposing spans of one shape (capitalised sequences, handles, long numbers). |
| [`DEFAULT_GENERATORS`](#nyms.model_detect.DEFAULT_GENERATORS) | the base ones and the whole-address generator.                                                          |

### Functions

| [`address_generator`](#nyms.model_detect.address_generator)(text)                            | Whole street addresses, as [`nyms.addresses.address_candidates()`](nyms.addresses.html.md#nyms.addresses.address_candidates) forms them.                                                                                          |
|-----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`candidate_spans`](#nyms.model_detect.candidate_spans)(text, \*[, detectors, ...])        | Broad, cheap candidates for a judging model: every deterministic span at any score, then what each of *generators* proposes (by default every capitalised word sequence, every @handle, every long number and every whole street address).             |
| [`chunks`](#nyms.model_detect.chunks)(text[, max_chars, overlap])                 | `(offset, piece)` pieces of at most about *max_chars*, cut at a blank line, else a line, else whitespace, and overlapping the previous piece by about *overlap* characters (so a name across a cut is whole in one of them; the caller dedupes spans). |
| [`claude_complete`](#nyms.model_detect.claude_complete)([model, timeout, runner])          | Claude through the Claude Code CLI on the subscription (`claude -p`), via `aix`.                                                                                                                                                                       |
| [`claude_detector`](#nyms.model_detect.claude_detector)([model])                           | A [`ModelDetector`](#nyms.model_detect.ModelDetector) on Claude through the subscription.                                                                                                                                                   |
| [`entity_schema`](#nyms.model_detect.entity_schema)(types)                               | The JSON schema of a model detector's answer, for constrained decoding.                                                                                                                                                                                |
| [`is_loopback`](#nyms.model_detect.is_loopback)(url)                                   | Whether *url* names this machine.                                                                                                                                                                                                                      |
| [`jev_post`](#nyms.model_detect.jev_post)(\*[, url, key, timeout, opener])          | A Jev request function `payload -> response`; the key from `$TYPESAFE_API_KEY`.                                                                                                                                                                        |
| [`local_detector`](#nyms.model_detect.local_detector)([model, url, allow_remote])         | A [`ModelDetector`](#nyms.model_detect.ModelDetector) on a local Ollama model.                                                                                                                                                              |
| [`locate`](#nyms.model_detect.locate)(text, entities, \*[, types, detector, ...]) | Every occurrence in *text* of each reported entity, as spans.                                                                                                                                                                                          |
| [`ollama_complete`](#nyms.model_detect.ollama_complete)([model, url, timeout, ...])        | A local model through Ollama's `/api/chat`, the schema as `format`.                                                                                                                                                                                    |
| [`parse_entities`](#nyms.model_detect.parse_entities)(reply)                              | The `entities` list of a model's reply, tolerating code fences and prose around it.                                                                                                                                                                    |

### Classes

| [`JevDetector`](#nyms.model_detect.JevDetector)([post, model, name, types, ...])   | Jev judges candidate spans: one Choice question per candidate, in batches.   |
|-------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------|
| [`ModelDetector`](#nyms.model_detect.ModelDetector)(complete[, name, types, ...])    | A generative model as a detector: `text -> spans`.                           |

### nyms.model_detect.ALIASED_TYPES *= ('PERSON', 'EMAIL', 'PHONE', 'ADDRESS', 'IBAN', 'CREDENTIAL', 'ID_NUMBER')*

“NAME”, “EMAIL_ADDRESS”) a model may use for them:
those every preset policy replaces.

* **Type:**
  The types whose aliases (`taxonomy`

### nyms.model_detect.BASE_GENERATORS *: [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[Callable](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[str](https://docs.python.org/3/builtins/stdtypes.html#str)], [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[Span](nyms.spans.html.md#nyms.spans.Span)]], ...]* *= (<function \_regex_generator.<locals>.generate>, <function \_regex_generator.<locals>.generate>, <function \_regex_generator.<locals>.generate>)*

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

#### generators *: [Sequence](https://docs.python.org/3/library/collections.abc.html#collections.abc.Sequence)[[Callable](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[str](https://docs.python.org/3/builtins/stdtypes.html#str)], [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[Span](nyms.spans.html.md#nyms.spans.Span)]]]* *= (<function \_regex_generator.<locals>.generate>, <function \_regex_generator.<locals>.generate>, <function \_regex_generator.<locals>.generate>, <function address_generator>)*

the generators [`candidate_spans()`](#nyms.model_detect.candidate_spans) runs when *candidates* is not given

#### token_re *: [Pattern](https://docs.python.org/3/library/re.html#re.Pattern) | [None](https://docs.python.org/3/builtins/constants.html#None)* *= None*

the shape of the pseudonymiser’s tokens, which are never candidates; a
[`nyms.core.Pseudonymiser`](nyms.core.html.md#nyms.core.Pseudonymiser) binds its strategy’s shape here when left `None`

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

Whole street addresses, as [`nyms.addresses.address_candidates()`](nyms.addresses.html.md#nyms.addresses.address_candidates) forms them.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](nyms.spans.html.md#nyms.spans.Span)]

### nyms.model_detect.candidate_spans(text, \*, detectors=None, token_re=None, generators=(<function \_regex_generator.<locals>.generate>, <function \_regex_generator.<locals>.generate>, <function \_regex_generator.<locals>.generate>, <function address_generator>))

Broad, cheap candidates for a judging model: every deterministic span at any score,
then what each of *generators* proposes (by default every capitalised word sequence,
every @handle, every long number and every whole street address). Placeholders are
never candidates. *token_re* is the shape of the strategy’s tokens (`strategy.token_re`).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](nyms.spans.html.md#nyms.spans.Span)]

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

A [`ModelDetector`](#nyms.model_detect.ModelDetector) on Claude through the subscription.

* **Return type:**
  [`ModelDetector`](#nyms.model_detect.ModelDetector)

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

A [`ModelDetector`](#nyms.model_detect.ModelDetector) on a local Ollama model.

* **Return type:**
  [`ModelDetector`](#nyms.model_detect.ModelDetector)

### nyms.model_detect.locate(text, entities, `*`, types={'ADDRESS': 'a street address or a precise location of a person or a home', 'AMOUNT': 'a sum of money', 'CREDENTIAL': 'a password, API key, token or secret', 'DATE': "a date that is someone's birthday or another personal date", 'EMAIL': 'an e-mail address', 'IBAN': 'a bank account or IBAN number', 'ID_NUMBER': 'an identifier of a person or an account: national ID, passport, customer, account, membership, policy, case or tax number', 'ORG': 'the name of a company, organisation, school or institution', 'PERSON': "a person's name, full or partial (first name, surname, nickname, @handle)", 'PHONE': 'a telephone number', 'URL': 'a web address that points at a person or a private resource'}, detector='model', score=0.85, min_chars=2)

Every occurrence in *text* of each reported entity, as spans.

Exact match first, word-bounded when the item starts or ends with a word character; then
the same, case-insensitive and whitespace-tolerant. An item found nowhere is dropped
(a model’s paraphrase cannot be replaced). Placeholders the model echoed are ignored.
An item under a type outside *types* is never skipped in silence. An alias of a listed
type among [`ALIASED_TYPES`](#nyms.model_detect.ALIASED_TYPES) is that type; any other raises, unless names (PERSON)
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
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](nyms.spans.html.md#nyms.spans.Span)]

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
