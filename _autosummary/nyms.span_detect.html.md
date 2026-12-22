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

| [`DEFAULT_MAX_WORDS`](#nyms.span_detect.DEFAULT_MAX_WORDS)             | words per window, well under what the model reads, and the words two windows share                                                                                              |
|--------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`DEFAULT_MAX_TOKENS`](#nyms.span_detect.DEFAULT_MAX_TOKENS)            | the most subwords a window may fill (with the label prompt); a tokenizer that states a lower limit lowers it, and the subwords kept free on top of the label prompt's own count |
| [`GLINER_LABELS`](#nyms.span_detect.GLINER_LABELS)                 | model label -> nyms entity type                                                                                                                                                 |
| [`DEFAULT_STOP_WORDS`](#nyms.span_detect.DEFAULT_STOP_WORDS)            | entity type -> words a span of that type may not be made of only                                                                                                                |
| [`DEFAULT_LOWER_CASE_STOP_WORDS`](#nyms.span_detect.DEFAULT_LOWER_CASE_STOP_WORDS) | entity type -> words that count as stop words only when written in lower case ("you" is dropped, "You" may be a surname and is kept)                                            |

### Functions

| [`is_stop_span`](#nyms.span_detect.is_stop_span)(span, stop_words, \*[, lower_case])   | Whether *span* is plain words, every one (a possessive `'s` aside) a stop word of its type, casefolded, or one of its *lower_case* words written in lower case: `"IT manager"`, `"user's name"` and `"Sir or Madam"` are; `"Ada"`, `"IT manager Ada Holm"` and `"[PERSON_1] Min"` are not; `"you"` is when *lower_case* has it, `"You"` (a surname too) never is.   |
|-----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`load_gliner`](#nyms.span_detect.load_gliner)(model)                                 | The GLiNER model called *model*: anything with `predict_entities`.                                                                                                                                                                                                                                                                                                  |
| [`subword_counter`](#nyms.span_detect.subword_counter)(model)                             | `word -> subwords` from the tokenizer a GLiNER model reads with, or `None` when the model does not expose one (then windows are counted in words only, with a warning).                                                                                                                                                                                             |
| [`tokenizer_limit`](#nyms.span_detect.tokenizer_limit)(model)                             | The subwords the model's tokenizer keeps, when it states a finite limit (a tokenizer without one reports a huge `model_max_length` and cuts nothing).                                                                                                                                                                                                               |
| [`word_windows`](#nyms.span_detect.word_windows)(text, \*, max_words, overlap[, ...])  | `(offset, piece)` windows of at most *max_words* words, *overlap* of them shared.                                                                                                                                                                                                                                                                                   |

### Classes

| [`GlinerDetector`](#nyms.span_detect.GlinerDetector)([model, load, labels, ...])   | `text -> spans` from a GLiNER model.   |
|-----------------------------------------------------------------------------------------------|----------------------------------------|

### nyms.span_detect.DEFAULT_LOWER_CASE_STOP_WORDS *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [frozenset](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]]* *= mappingproxy({'PERSON': frozenset({'she', 'hun', 'sit', 'ham', 'her', 'he', 'du', 'sin', 'de', 'you', 'din'})})*

entity type -> words that count as stop words only when written in lower case (“you” is
dropped, “You” may be a surname and is kept)

### nyms.span_detect.DEFAULT_MAX_TOKENS *= 512*

the most subwords a window may fill (with the label prompt); a tokenizer that states a
lower limit lowers it, and the subwords kept free on top of the label prompt’s own count

### nyms.span_detect.DEFAULT_MAX_WORDS *= 200*

words per window, well under what the model reads, and the words two windows share

### nyms.span_detect.DEFAULT_STOP_WORDS *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [frozenset](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]]* *= mappingproxy({'PERSON': frozenset({'medarbejdere', 'clients', 'kunden', 'modtager', 'brugere', 'applicants', 'it', 'employees', 'whom', 'ourselves', 'colleagues', 'hende', 'theirs', 'alle', 'tenant', 'ansatte', 'applicant', 'yourself', 'jer', 'og', 'kollega', 'hers', 'a', 'their', 'patient', 'customer', 'kunderne', 'himself', 'we', 'me', 'yourselves', 'him', 'ours', 'who', 'name', 'brugeren', 'navnet', 'member', 'us', 'yours', 'patients', 'navn', 'sir', 'kolleger', 'managers', 'client', 'colleague', 'modtageren', 'and', 'chefen', 'mig', 'members', 'medarbejderne', 'its', 'visitors', 'myself', 'dig', 'his', 'hendes', 'our', 'i', 'your', 'nobody', 'employee', 'afsenderen', 'enhver', 'landlord', 'admin', 'support', 'madam', 'deres', 'kollegaen', 'et', 'recipient', 'or', 'themselves', 'someone', 'os', 'visitor', 'everybody', 'administrator', 'medarbejder', 'herself', 'they', 'mit', 'dem', 'customers', 'them', 'team', 'kunder', 'ansat', 'manager', 'anybody', 'people', 'ingen', 'bruger', 'kollegaer', 'medarbejderen', 'the', 'jeres', 'eller', 'everyone', 'dit', 'kære', 'users', 'afsender', 'jeg', 'nogen', 'somebody', 'brugerne', 'anyone', 'vores', 'department', 'staff', 'en', 'lederen', 'user', 'det'})})*

entity type -> words a span of that type may not be made of only

### nyms.span_detect.GLINER_LABELS *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]* *= mappingproxy({'person': 'PERSON', 'organization': 'ORG', 'email': 'EMAIL', 'phone number': 'PHONE', 'address': 'ADDRESS', 'national id number': 'ID_NUMBER', 'passport number': 'ID_NUMBER', 'iban': 'IBAN', 'password': 'CREDENTIAL', 'api key': 'CREDENTIAL'})*

model label -> nyms entity type

### *class* nyms.span_detect.GlinerDetector(model='urchade/gliner_multi_pii-v1', load=<functools._lru_cache_wrapper object>, labels=<factory>, threshold=0.5, max_words=200, overlap_words=30, max_tokens=512, subwords=<function subword_counter>, stop_words=<factory>, lower_case_stop_words=<factory>, name='gliner', entity_type=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

`text -> spans` from a GLiNER model. See the module docstring.

*load* turns the model name into the model; it runs once, on the first text. Any
failure, or an answer that does not fit the text, raises
[`DeidentificationError`](nyms.errors.html.md#nyms.errors.DeidentificationError), whose message never quotes the text.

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
