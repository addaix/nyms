# nyms.spans

Spans: where a detector found something, and how findings are merged and applied.

A [`Span`](#nyms.spans.Span) is a half-open character interval `[start, end)` over the text as given
(Python `str` indexing, so code points, never bytes or tokens), with the entity type the
detector assigned, the matched text, a confidence score in `[0, 1]` and the detector’s
name. Spans from several detectors overlap, and [`resolve_overlaps()`](#nyms.spans.resolve_overlaps) decides which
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

| [`WEAK_SCORE`](#nyms.spans.WEAK_SCORE)      | it never outranks an overlapping strong span, however long.                             |
|------------------------------------------------------------------|-----------------------------------------------------------------------------------------|
| [`TRIMMABLE_TYPES`](#nyms.spans.TRIMMABLE_TYPES) | Entity types whose losing span is cut back to the part outside the winner, not dropped. |

### Functions

| [`apply_replacements`](#nyms.spans.apply_replacements)(text, replacements)       | Rebuild *text* with each span replaced by its string.                                  |
|-----------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------|
| [`default_priority`](#nyms.spans.default_priority)(span)                       | Sort key: strong spans before weak ones, then longer, then higher score, then earlier. |
| [`resolve_overlaps`](#nyms.spans.resolve_overlaps)(spans, \*[, priority, ...]) | Keep a non-overlapping subset of *spans*, best first by *priority*, in text order.     |

### Classes

| [`Offsets`](#nyms.spans.Offsets)(replacements)                             | Where things stand before and after *replacements* (disjoint spans of a text, each with what is written there) are made: the one place that adds up what each one shifts.   |
|----------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`Span`](#nyms.spans.Span)(start, end, entity_type, text[, score, ...]) | One detected occurrence of an entity in a text.                                                                                                                             |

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

#### written *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[Span](#nyms.spans.Span), [str](https://docs.python.org/3/builtins/stdtypes.html#str), [int](https://docs.python.org/3/builtins/functions.html#int), [int](https://docs.python.org/3/builtins/functions.html#int)]]*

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
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](#nyms.spans.Span)]
