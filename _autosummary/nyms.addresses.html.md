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

| [`CANDIDATE_SCORE`](#nyms.addresses.CANDIDATE_SCORE)    | a judge decides, nothing here is evidence.                          |
|---------------------------------------------------------------------|---------------------------------------------------------------------|
| [`MAX_LOCALITY_PARTS`](#nyms.addresses.MAX_LOCALITY_PARTS) | How many locality parts a street part may be chained to.            |
| [`MAX_MIDDLE_TOKENS`](#nyms.addresses.MAX_MIDDLE_TOKENS)  | How many words a part between the street and the postcode may have. |
| [`LOCALES_PATH`](#nyms.addresses.LOCALES_PATH)       | street words, orders, prefixes, postcodes (data, not regex).        |

### Functions

| [`address_candidates`](#nyms.addresses.address_candidates)(text)   | Whole-address candidates in *text*: street parts, street-plus-locality chains, block lines.                                                                                      |
|-----------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`compile_streets`](#nyms.addresses.compile_streets)([table])   | The street regex (all orders), and the two chain-only regexes of names without a street word (number first, number last), built from a locale table (default: the packaged one). |
| [`has_postcode`](#nyms.addresses.has_postcode)(fragment)     | Whether *fragment* holds a postcode in one of the supported shapes.                                                                                                              |
| [`load_locales`](#nyms.addresses.load_locales)([path])       | The locale table as data (see the `_about` entry of `address_locales.json`).                                                                                                     |
| [`postcode_end`](#nyms.addresses.postcode_end)(fragment)     | Where the first postcode in *fragment* ends, or `None` when it holds none.                                                                                                       |
| [`validate_table`](#nyms.addresses.validate_table)(table)      | *table* if it is a well-formed locale table, else a `ValueError` naming the entry.                                                                                               |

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

### nyms.addresses.address_candidates(text)

Whole-address candidates in *text*: street parts, street-plus-locality chains, block lines.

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

### nyms.addresses.postcode_end(fragment)

Where the first postcode in *fragment* ends, or `None` when it holds none.

```pycon
>>> postcode_end("Edinburgh EH1 2NG Thanks"), postcode_end("Mr Jones")
(17, None)
```

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.addresses.validate_table(table)

*table* if it is a well-formed locale table, else a `ValueError` naming the entry.

Each locale needs an `order` in `_ORDERS`; each of its lists holds non-empty
strings (an empty one would match everywhere); the postcodes must compile; `en` must
exist (its `directions` and `units` serve the number-first streets).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)
