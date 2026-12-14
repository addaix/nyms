# nyms.lexicon

Words that stand beside a person’s name without being part of it.

One home for the titles, roles, greetings and labels that the span arithmetic
([`nyms.spans`](nyms.spans.html.md#module-nyms.spans)) and the pipeline ([`nyms.core`](nyms.core.html.md#module-nyms.core)) must not store as a person’s name:
stored as a value, such a word would be replaced everywhere in the project from then on
(“Our CEO agreed.” becoming “Our [PERSON_4] agreed.”), and the round trip would no longer be
exact. [`BESIDE_NAMES`](#nyms.lexicon.BESIDE_NAMES) and [`NEVER_SURNAMES`](#nyms.lexicon.NEVER_SURNAMES) are never a name. Role words
(“Dommer”, “Partner”, “Kasserer”) are sometimes surnames (“Bo Dommer”), so nothing strips them:
telling the two apart needs the text around the name.

Month names and other capitalised words that are also first names (Jan, Maj) are left out
on purpose: rejecting them would leave a real name in clear, which is worse.

### Module Attributes

| [`BESIDE_NAMES`](#nyms.lexicon.BESIDE_NAMES)   | stored as a value, such a word would be replaced everywhere in the project from then on; stripped from a trimmed piece, and never stored as a leftover name part                                           |
|-----------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`NOBODYS_NAMES`](#nyms.lexicon.NOBODYS_NAMES)  | Coo is a surname; not Tel, Fax: rare surnames): a value a detector stored with one ("Jensen CEO", "Brown Tlf") never makes a lone "CEO" or "Tlf" stand for that person                                     |
| [`NEVER_SURNAMES`](#nyms.lexicon.NEVER_SURNAMES) | letter labels that are never a surname, though some are given names elsewhere (not Dato or Hilsen: Dato is a Georgian given name and a Spanish surname): stripped from a trimmed piece wherever they stand |
| [`NOT_NAMES`](#nyms.lexicon.NOT_NAMES)      | what a trimmed piece loses at its ends                                                                                                                                                                     |

### Functions

| [`name_words`](#nyms.lexicon.name_words)(names)   | The words of *names*, casefolded and split at anything not a letter (as a trimmed piece is): a name someone declared ("Anne Mobil") outranks this module's lists, so these words are taken out of them.   |
|----------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|

### nyms.lexicon.BESIDE_NAMES *= frozenset({'and', 'dear', 'dr', 'eller', 'et', 'frau', 'frk', 'fru', 'hej', 'herr', 'hi', 'hr', 'kære', 'madam', 'miss', 'mlle', 'mme', 'mr', 'mrs', 'ms', 'mx', 'og', 'or', 'prof', 'sir', 'und'})*

stored as a value, such a word would be replaced everywhere in the project
from then on; stripped from a trimmed piece, and never stored as a leftover name part

* **Type:**
  never a name

### nyms.lexicon.NEVER_SURNAMES *= frozenset({'att', 'attn', 'ceo', 'cfo', 'cto', 'emne', 'mobil', 'mvh', 'subject', 'telefon', 'tlf', 'vedr', 'vedrørende'})*

letter labels that are never a surname, though some are given names elsewhere (not Dato
or Hilsen: Dato is a Georgian given name and a Spanish surname): stripped from a trimmed
piece wherever they stand

### nyms.lexicon.NOBODYS_NAMES *= frozenset({'ceo', 'cfo', 'cto', 'mobil', 'telefon', 'tlf'})*

Coo is a surname;
not Tel, Fax: rare surnames): a value a detector stored with one (“Jensen CEO”, “Brown
Tlf”) never makes a lone “CEO” or “Tlf” stand for that person

* **Type:**
  abbreviations and labels that are no one’s name in any case (not COO

### nyms.lexicon.NOT_NAMES *= frozenset({'and', 'att', 'attn', 'ceo', 'cfo', 'cto', 'dear', 'dr', 'eller', 'emne', 'et', 'frau', 'frk', 'fru', 'hej', 'herr', 'hi', 'hr', 'kære', 'madam', 'miss', 'mlle', 'mme', 'mobil', 'mr', 'mrs', 'ms', 'mvh', 'mx', 'og', 'or', 'prof', 'sir', 'subject', 'telefon', 'tlf', 'und', 'vedr', 'vedrørende'})*

what a trimmed piece loses at its ends

* **Type:**
  never a name, wherever it stands

### nyms.lexicon.name_words(names)

The words of *names*, casefolded and split at anything not a letter (as a trimmed piece
is): a name someone declared (“Anne Mobil”) outranks this module’s lists, so these words
are taken out of them.

```pycon
>>> sorted(name_words(["Anne Mobil", "Ib Ek-Fru"]))
['anne', 'ek', 'fru', 'ib', 'mobil']
```

* **Return type:**
  [`frozenset`](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
