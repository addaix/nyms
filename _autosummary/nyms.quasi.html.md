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
- **Masking** ([`mask_text()`](#nyms.quasi.mask_text)): letters and digits replaced by `*` with the separators
  and, per type, the last few characters kept (`**** **** **** **62 43`). Not reversible.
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

| [`DEFAULT_MAX_SHIFT_DAYS`](#nyms.quasi.DEFAULT_MAX_SHIFT_DAYS)     | Largest shift, in days, either way.                                                                                                                                  |
|-----------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`TWO_DIGIT_YEAR_PIVOT`](#nyms.quasi.TWO_DIGIT_YEAR_PIVOT)       | Two-digit years below this are 20xx, the others 19xx.                                                                                                                |
| [`YEARLESS_REFERENCE_YEAR`](#nyms.quasi.YEARLESS_REFERENCE_YEAR)    | a leap year, so "29 February" parses.                                                                                                                                |
| [`MASK_KEEP`](#nyms.quasi.MASK_KEEP)                  | Characters kept at the end of a masked value, per type; every other type keeps none.                                                                                 |
| [`DEFAULT_AMOUNT_SCALE_RANGE`](#nyms.quasi.DEFAULT_AMOUNT_SCALE_RANGE) | a rounded amount then comes back exact (the error of rounding to the written decimals, divided by a factor above 1, is under half a unit of the last written digit). |

### Functions

| [`amount_factor`](#nyms.quasi.amount_factor)(key, scope, \*[, scale_range])     | The factor every amount in *scope* is multiplied by: from HMAC(*key*, scope), within *scale_range* (never 1), to three decimals.                                                                                                                                                                                                                                                                  |
|---------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`amount_spans`](#nyms.quasi.amount_spans)(text)                               | The AMOUNT spans the deterministic amount detector finds in *text*, minus those inside a URL or a code ([`looks_like_code()`](#nyms.quasi.looks_like_code)).                                                                                                                                                                                                                      |
| [`bucket`](#nyms.quasi.bucket)(x, edges, \*[, fmt])                      | The interval of sorted *edges* that holds *x*, as text; the ends are open (top and bottom coding), so an outlier is not singled out.                                                                                                                                                                                                                                                              |
| [`date_offset`](#nyms.quasi.date_offset)(key, scope, \*[, max_days, ...])     | The number of days every date in *scope* moves: from HMAC(*key*, scope), between a quarter of *max_days* and *max_days*, either way (never a day or two).                                                                                                                                                                                                                                         |
| [`date_spans`](#nyms.quasi.date_spans)(text, \*[, phones])                   | The DATE spans the deterministic date detector finds in *text*, minus those inside a URL (a link keeps its date).                                                                                                                                                                                                                                                                                 |
| [`equivalence_classes`](#nyms.quasi.equivalence_classes)(records, quasi)              | How many *records* share each combination of the *quasi* fields.                                                                                                                                                                                                                                                                                                                                  |
| [`expected_candidates`](#nyms.quasi.expected_candidates)(shares, population)          | People in a *population* expected to match every kept quasi-identifier, given each one's share of the population: `population * product(shares)`.                                                                                                                                                                                                                                                 |
| [`generalise`](#nyms.quasi.generalise)(value, hierarchy, level)              | *value* replaced by its ancestor *level* steps up *hierarchy* (value -> ancestors from nearest to farthest); level 0 is the value itself, and a level beyond the top gives the top.                                                                                                                                                                                                               |
| [`generalise_address_text`](#nyms.quasi.generalise_address_text)(text, hierarchy[, ...])  | `(street, separator, coarser place)` for a street address whose trailing postcode and town are in *hierarchy*; `None` otherwise (the caller replaces the whole address).                                                                                                                                                                                                                          |
| [`generalise_date_text`](#nyms.quasi.generalise_date_text)(text, level)                | *text*, a date, written at *level* (`"month"` or `"year"`); `None` if not read or not possible (no year to keep).                                                                                                                                                                                                                                                                                 |
| [`generalise_place_text`](#nyms.quasi.generalise_place_text)(text, hierarchy[, level])  | *text*, a postcode and town, replaced by its ancestor *level* steps up *hierarchy*; `None` when the place is not in the hierarchy (an unknown place is the rare one: the caller replaces it).                                                                                                                                                                                                     |
| [`k_anonymity`](#nyms.quasi.k_anonymity)(records, quasi)                      | The size of the smallest equivalence class: every record is indistinguishable, on *quasi*, from at least k-1 others (Sweeney 2002).                                                                                                                                                                                                                                                               |
| [`looks_like_code`](#nyms.quasi.looks_like_code)(text, span)                      | Whether an amount span follows a letter or digit and a hyphen (`ABC-1250 kr`, `2023-500 kr`): part of a reference, not an amount to scale.                                                                                                                                                                                                                                                        |
| [`mask_text`](#nyms.quasi.mask_text)(text[, keep, char])                    | *text* with every letter and digit but the last *keep* replaced by *char*, separators left where they are; `None` when it holds none to mask, or when *keep* would leave nothing hidden (<br/><br/>```<br/>``<br/>```<br/><br/>keep >= \`\` the number of letters and digits): the caller tokenises it. The output has the input's length and shape; for an e-mail the caller collapses the runs. |
| [`parse_date_text`](#nyms.quasi.parse_date_text)(text)                            | `(date, form)` for a date written in one of the detector's forms, else `None`.                                                                                                                                                                                                                                                                                                                    |
| [`range_parts`](#nyms.quasi.range_parts)(text, start, end)                    | `(start, end)` of every bare day number written before or after the date at `text[start:end]` in one range or list with it ("3-5 March", "3, 5 and 7 March", "March 3-5"), those before it first, nearest first on each side: they are the same kind of value and must not stay when the date moves.                                                                                              |
| [`render_date`](#nyms.quasi.render_date)(d, form, \*[, level])                | *d* written the way *form* (from [`parse_date_text()`](#nyms.quasi.parse_date_text)) was; `None` if it cannot be (a date with no year asked for at year level).                                                                                                                                                                                                                   |
| [`scale_amount_text`](#nyms.quasi.scale_amount_text)(text, factor, \*[, divide])    | *text* (an amount: `12.500 kr.`, `DKK 1.250,50`, `$3,400`) with its number multiplied by *factor* (divided with *divide*), written in the same format: currency, separators and number of decimals as they were.                                                                                                                                                                                  |
| [`scale_amounts`](#nyms.quasi.scale_amounts)(text, factor, \*[, divide, spans]) | Every amount in *text* scaled: `(new text, how many)`.                                                                                                                                                                                                                                                                                                                                            |
| [`shift_date_text`](#nyms.quasi.shift_date_text)(text, days)                      | *text*, a date, moved by *days* and written the same way; `None` if it is not read, has no year (its year is unknown, so neither the move nor the way back is), or would leave the calendar (`31.12.9999`).                                                                                                                                                                                       |
| [`shift_dates`](#nyms.quasi.shift_dates)(text, days, \*[, spans])             | Every date in *text* moved by *days*: `(new text, how many moved)`.                                                                                                                                                                                                                                                                                                                               |
| [`split_address_tail`](#nyms.quasi.split_address_tail)(text, \*[, has_postcode])     | A street address as `(street, separator, tail)`: the tail is the trailing postcode and town, from the first comma- or line-separated part that holds a postcode; `None` when there is no street before it or no postcode.                                                                                                                                                                         |
| [`uniqueness`](#nyms.quasi.uniqueness)(records, quasi)                       | The share of records that are unique on *quasi* (sample uniqueness, not population uniqueness, which needs a model of the population).                                                                                                                                                                                                                                                            |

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
a URL or a code ([`looks_like_code()`](#nyms.quasi.looks_like_code)).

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

*d* written the way *form* (from [`parse_date_text()`](#nyms.quasi.parse_date_text)) was; `None` if it cannot be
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
is (default: [`nyms.addresses.has_postcode()`](nyms.addresses.html.md#nyms.addresses.has_postcode), the packaged locales; for your own
locale table, [`nyms.addresses.make_has_postcode()`](nyms.addresses.html.md#nyms.addresses.make_has_postcode)).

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
