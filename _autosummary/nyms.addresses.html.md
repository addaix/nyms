# nyms.addresses

Candidate generators for whole street addresses: what a judging model needs to be shown.

A judge such as [`nyms.model_detect.JevDetector`](nyms.model_detect.html.md#nyms.model_detect.JevDetector) answers one question per candidate
span and cannot produce a span nobody proposed, so a street address (`9 Corvane Wynd,
Edinburgh EH1 2NG`) is lost unless some generator forms it whole. [`address_candidates()`](#nyms.addresses.address_candidates)
does, from three cheap pieces, none of which decides anything:

- a **street part**: a number and a street word, English order (`221 Quillon Street, Apt
  4B`, `Flat 2, 18 Thistlewick Lane`), Danish, Norwegian, Swedish and German compounds
  (`Tjørnekrogvej 7, 2. tv`, `Hauptstraße 5`), French (`14 rue des Ormeaux-Bleus`);
- a **locality part**: capitalised words, numbers and postcode tokens after a comma or a line
  break (`Portland, OR 97205`, `Ranelagh, Dublin 6, D06 X2P4`, `8000 Aarhus C`);
- a **block line**: a line that is only a locality with a postcode, or a `PO Box`.

Adjacent parts are merged: a street part followed by up to two short locality parts is one
candidate when the chain ends in a postcode, and the street part stays a candidate by itself.
All carry the type `ADDRESS` at score 0.3, like every candidate.

```pycon
>>> [s.text for s in address_candidates("sent to 9 Corvane Wynd, Edinburgh EH1 2NG today")]
['9 Corvane Wynd, Edinburgh EH1 2NG', '9 Corvane Wynd']
```

### Module Attributes

| [`CANDIDATE_SCORE`](#nyms.addresses.CANDIDATE_SCORE)    | a judge decides, nothing here is evidence.                          |
|---------------------------------------------------------------------|---------------------------------------------------------------------|
| [`MAX_LOCALITY_PARTS`](#nyms.addresses.MAX_LOCALITY_PARTS) | How many locality parts a street part may be chained to.            |
| [`MAX_MIDDLE_TOKENS`](#nyms.addresses.MAX_MIDDLE_TOKENS)  | How many words a part between the street and the postcode may have. |

### Functions

| [`address_candidates`](#nyms.addresses.address_candidates)(text)   | Whole-address candidates in *text*: street parts, street-plus-locality chains, block lines.   |
|-----------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------|
| [`has_postcode`](#nyms.addresses.has_postcode)(fragment)     | Whether *fragment* holds a postcode in one of the supported shapes.                           |
| [`postcode_end`](#nyms.addresses.postcode_end)(fragment)     | Where the first postcode in *fragment* ends, or `None` when it holds none.                    |

### nyms.addresses.CANDIDATE_SCORE *= 0.3*

a judge decides, nothing here is evidence.

* **Type:**
  Candidates carry this score

### nyms.addresses.MAX_LOCALITY_PARTS *= 2*

How many locality parts a street part may be chained to.

### nyms.addresses.MAX_MIDDLE_TOKENS *= 3*

How many words a part between the street and the postcode may have.

### nyms.addresses.address_candidates(text)

Whole-address candidates in *text*: street parts, street-plus-locality chains, block lines.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](nyms.spans.html.md#nyms.spans.Span)]

### nyms.addresses.has_postcode(fragment)

Whether *fragment* holds a postcode in one of the supported shapes.

```pycon
>>> has_postcode("Edinburgh EH1 2NG"), has_postcode("Portland, OR 97205"), has_postcode("Mr Jones")
(True, True, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### nyms.addresses.postcode_end(fragment)

Where the first postcode in *fragment* ends, or `None` when it holds none.

```pycon
>>> postcode_end("Edinburgh EH1 2NG Thanks"), postcode_end("Mr Jones")
(17, None)
```

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int) | [`None`](https://docs.python.org/3/builtins/constants.html#None)
