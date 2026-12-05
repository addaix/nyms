# nyms.quasi

Quasi-identifiers: dates shifted by a keyed offset, values coarsened, re-identification risk counted.

A quasi-identifier (a date, a postcode, an age, an amount) identifies no one alone but narrows
the candidates in combination (Sweeney; Rocher et al. 2019). Replacing it with a token loses
what a model needs (the chronology of a dispute), keeping it keeps the risk. This module holds
the middle actions, all standard library:

- **Date shifting** ([`date_offset()`](#nyms.quasi.date_offset), [`shift_date_text()`](#nyms.quasi.shift_date_text), [`shift_dates()`](#nyms.quasi.shift_dates)): every
  date in one *scope* (a project, a matter) moves by the same number of days, derived from the
  project key with HMAC, so intervals and order survive, nothing is stored, and a date a model
  computed from the shifted ones (a deadline 30 days later) shifts back correctly. One known
  date in the scope reveals the offset, and so all of them: this lowers risk, it does not
  remove it.
- **Generalisation** ([`generalise_date_text()`](#nyms.quasi.generalise_date_text), [`bucket()`](#nyms.quasi.bucket), [`generalise()`](#nyms.quasi.generalise)): a
  coarser value along a hierarchy (day, month, year; street, town, region). Not reversible.
- **Risk counting on records** ([`equivalence_classes()`](#nyms.quasi.equivalence_classes), [`k_anonymity()`](#nyms.quasi.k_anonymity),
  [`uniqueness()`](#nyms.quasi.uniqueness), [`expected_candidates()`](#nyms.quasi.expected_candidates)): k-anonymity is a group-by, so no library.

Dates are read day first (`03.04.2023` is 3 April), as written in Danish and in British
English; two-digit years below 70 are 20xx. A date the parser does not read is left to the
caller, which tokenises it (fail closed, see [`nyms.core.Pseudonymiser`](nyms.core.html.md#nyms.core.Pseudonymiser)).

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

| [`DEFAULT_MAX_SHIFT_DAYS`](#nyms.quasi.DEFAULT_MAX_SHIFT_DAYS)   | Largest shift, in days, either way.                   |
|---------------------------------------------------------------------------|-------------------------------------------------------|
| [`TWO_DIGIT_YEAR_PIVOT`](#nyms.quasi.TWO_DIGIT_YEAR_PIVOT)     | Two-digit years below this are 20xx, the others 19xx. |
| [`YEARLESS_REFERENCE_YEAR`](#nyms.quasi.YEARLESS_REFERENCE_YEAR)  | a leap year, so "29 February" parses.                 |

### Functions

| [`bucket`](#nyms.quasi.bucket)(x, edges, \*[, fmt])                     | The interval of sorted *edges* that holds *x*, as text; the ends are open (top and bottom coding), so an outlier is not singled out.                                                                                                   |
|--------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`date_offset`](#nyms.quasi.date_offset)(key, scope, \*[, max_days, ...])    | The number of days every date in *scope* moves: from HMAC(*key*, scope), between a quarter of *max_days* and *max_days*, either way (never a day or two).                                                                              |
| [`date_spans`](#nyms.quasi.date_spans)(text)                                | The DATE spans the deterministic date detector finds in *text*, minus those inside a URL (a link keeps its date).                                                                                                                      |
| [`equivalence_classes`](#nyms.quasi.equivalence_classes)(records, quasi)             | How many *records* share each combination of the *quasi* fields.                                                                                                                                                                       |
| [`expected_candidates`](#nyms.quasi.expected_candidates)(shares, population)         | People in a *population* expected to match every kept quasi-identifier, given each one's share of the population: `population * product(shares)`.                                                                                      |
| [`generalise`](#nyms.quasi.generalise)(value, hierarchy, level)             | *value* replaced by its ancestor *level* steps up *hierarchy* (value -> ancestors from nearest to farthest); level 0 is the value itself, and a level beyond the top gives the top.                                                    |
| [`generalise_date_text`](#nyms.quasi.generalise_date_text)(text, level)               | *text*, a date, written at *level* (`"month"` or `"year"`); `None` if not read or not possible (no year to keep).                                                                                                                      |
| [`generalise_place_text`](#nyms.quasi.generalise_place_text)(text, hierarchy[, level]) | *text*, a postcode and town, replaced by its ancestor *level* steps up *hierarchy*; `None` when the place is not in the hierarchy (an unknown place is the rare one: the caller replaces it).                                          |
| [`k_anonymity`](#nyms.quasi.k_anonymity)(records, quasi)                     | The size of the smallest equivalence class: every record is indistinguishable, on *quasi*, from at least k-1 others (Sweeney 2002).                                                                                                    |
| [`parse_date_text`](#nyms.quasi.parse_date_text)(text)                           | `(date, form)` for a date written in one of the detector's forms, else `None`.                                                                                                                                                         |
| [`range_parts`](#nyms.quasi.range_parts)(text, start, end)                   | `(start, end)` of a bare day number written next to the date at `text[start:end]` as the other end of a range or list ("3-5 March", "3 and 5 March", "March 3-5"): it is the same kind of value and must not stay when the date moves. |
| [`render_date`](#nyms.quasi.render_date)(d, form, \*[, level])               | *d* written the way *form* (from [`parse_date_text()`](#nyms.quasi.parse_date_text)) was; `None` if it cannot be (a date with no year asked for at year level).                                                        |
| [`shift_date_text`](#nyms.quasi.shift_date_text)(text, days)                     | *text*, a date, moved by *days* and written the same way; `None` if it is not read, has no year (its year is unknown, so neither the move nor the way back is), or would leave the calendar (`31.12.9999`).                            |
| [`shift_dates`](#nyms.quasi.shift_dates)(text, days, \*[, spans])            | Every date in *text* moved by *days*: `(new text, how many moved)`.                                                                                                                                                                    |
| [`uniqueness`](#nyms.quasi.uniqueness)(records, quasi)                      | The share of records that are unique on *quasi* (sample uniqueness, not population uniqueness, which needs a model of the population).                                                                                                 |

### nyms.quasi.DEFAULT_MAX_SHIFT_DAYS *= 400*

Largest shift, in days, either way. The shift is at least a quarter of this, so a date
never moves by a day or two; the year changes for many dates but not for all.

### nyms.quasi.TWO_DIGIT_YEAR_PIVOT *= 70*

Two-digit years below this are 20xx, the others 19xx.

### nyms.quasi.YEARLESS_REFERENCE_YEAR *= 2000*

a leap year, so “29 February” parses.

* **Type:**
  The year assumed for a date written without one

### nyms.quasi.bucket(x, edges, \*, fmt=<function <lambda>>)

The interval of sorted *edges* that holds *x*, as text; the ends are open (top and
bottom coding), so an outlier is not singled out.

```pycon
>>> [bucket(v, [18, 30, 65]) for v in (12, 18, 40, 90)]
['under 18', '18-30', '30-65', '65 or more']
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.quasi.date_offset(key, scope, , max_days=400, whole_weeks=False)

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

### nyms.quasi.date_spans(text)

The DATE spans the deterministic date detector finds in *text*, minus those inside a
URL (a link keeps its date).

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

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.quasi.k_anonymity(records, quasi)

The size of the smallest equivalence class: every record is indistinguishable, on
*quasi*, from at least k-1 others (Sweeney 2002). `0` for no records.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### nyms.quasi.parse_date_text(text)

`(date, form)` for a date written in one of the detector’s forms, else `None`.

*form* records how it was written (which form, separators, padding, month word and its
case, ordinal, year or not) so [`render_date()`](#nyms.quasi.render_date) writes another date the same way.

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

`(start, end)` of a bare day number written next to the date at
`text[start:end]` as the other end of a range or list (“3-5 March”, “3 and 5 March”,
“March 3-5”): it is the same kind of value and must not stay when the date moves.

```pycon
>>> t = "from 3.-5. marts 2023"
>>> [t[a:b] for a, b in range_parts(t, 8, 21)]
['3']
>>> t = "March 3-5, 2023"
>>> [t[a:b] for a, b in range_parts(t, 0, 7)]
['5']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`int`](https://docs.python.org/3/builtins/functions.html#int)]]

### nyms.quasi.render_date(d, form, , level='day')

*d* written the way *form* (from [`parse_date_text()`](#nyms.quasi.parse_date_text)) was; `None` if it cannot be
(a date with no year asked for at year level).

*level* is `"day"` (the full date), `"month"` or `"year"` (generalised).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.quasi.shift_date_text(text, days)

*text*, a date, moved by *days* and written the same way; `None` if it is not read,
has no year (its year is unknown, so neither the move nor the way back is), or would leave
the calendar (`31.12.9999`). The caller tokenises a `None` (fail closed).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.quasi.shift_dates(text, days, , spans=None)

Every date in *text* moved by *days*: `(new text, how many moved)`. *spans* are the
DATE spans to move (default: the date detector’s, outside URLs); a span the parser does
not read is left as it is.

```pycon
>>> shift_dates("Notice on 3 March 2023, reply by 20 March 2023.", 7)
('Notice on 10 March 2023, reply by 27 March 2023.', 2)
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int)]

### nyms.quasi.uniqueness(records, quasi)

The share of records that are unique on *quasi* (sample uniqueness, not population
uniqueness, which needs a model of the population).

```pycon
>>> uniqueness([{"a": 1}, {"a": 1}, {"a": 2}], ["a"])
0.3333333333333333
```

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)
