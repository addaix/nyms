# nyms.addresses

Candidate generators for whole street addresses: what a judging model needs to be shown.

A judge such as [`nyms.model_detect.JevDetector`](nyms.model_detect.html.md#nyms.model_detect.JevDetector) answers one question per candidate
span and cannot produce a span nobody proposed, so a street address (`9 Corvane Wynd,
Edinburgh EH1 2NG`) is lost unless some generator forms it whole. [`address_candidates()`](#nyms.addresses.address_candidates)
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

Adjacent parts are merged: a street part followed by up to [`MAX_LOCALITY_PARTS`](#nyms.addresses.MAX_LOCALITY_PARTS) short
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

| [`CANDIDATE_SCORE`](#nyms.addresses.CANDIDATE_SCORE)    | a judge decides, nothing here is evidence.                                |
|---------------------------------------------------------------------|---------------------------------------------------------------------------|
| [`MAX_LOCALITY_PARTS`](#nyms.addresses.MAX_LOCALITY_PARTS) | How many locality parts a street part may be chained to.                  |
| [`MAX_MIDDLE_TOKENS`](#nyms.addresses.MAX_MIDDLE_TOKENS)  | How many words a part between the street and the postcode may have.       |
| [`LOCALES_PATH`](#nyms.addresses.LOCALES_PATH)       | street words, orders, prefixes, postcodes (data, not regex).              |
| [`STREET_RE`](#nyms.addresses.STREET_RE)          | The packaged table's compiled street regexes, kept under their old names. |

### Functions

| [`address_candidates`](#nyms.addresses.address_candidates)(text)                | Whole-address candidates in *text*: street parts, street-plus-locality chains, block lines.                                                                                      |
|------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`compile_streets`](#nyms.addresses.compile_streets)([table])                | The street regex (all orders), and the two chain-only regexes of names without a street word (number first, number last), built from a locale table (default: the packaged one). |
| [`has_postcode`](#nyms.addresses.has_postcode)(fragment)                  | Whether *fragment* holds a postcode in one of the supported shapes.                                                                                                              |
| [`load_locales`](#nyms.addresses.load_locales)([path])                    | The locale table as data (see the `_about` entry of `address_locales.json`).                                                                                                     |
| [`make_address_candidates`](#nyms.addresses.make_address_candidates)([table])        | A candidate generator built from a locale table (default: the packaged one).                                                                                                     |
| [`make_has_postcode`](#nyms.addresses.make_has_postcode)([table])              | [`has_postcode()`](#nyms.addresses.has_postcode) for a locale table (default: the packaged one), compiled once.                                                   |
| [`postcode_end`](#nyms.addresses.postcode_end)(fragment, \*[, postcodes]) | Where the first postcode in *fragment* ends, or `None` when it holds none.                                                                                                       |
| [`validate_table`](#nyms.addresses.validate_table)(table)                   | *table* if it is a well-formed locale table, else a `ValueError` naming the entry.                                                                                               |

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

The packaged locale table’s [`make_address_candidates()`](#nyms.addresses.make_address_candidates).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](nyms.spans.html.md#nyms.spans.Span)]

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
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](nyms.spans.html.md#nyms.spans.Span)]]

### nyms.addresses.make_has_postcode(table=None)

[`has_postcode()`](#nyms.addresses.has_postcode) for a locale table (default: the packaged one), compiled once.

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
