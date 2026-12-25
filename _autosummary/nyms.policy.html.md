# nyms.policy

The sensitivity policy: which detected spans get replaced, which are kept and reported.

A [`Policy`](#nyms.policy.Policy) is evaluated **after** detection (all detectors run, the policy decides),
which is what lets the run report say what it saw and chose to keep. A policy can also be
applied **before** detection through [`Policy.detector_filter()`](#nyms.policy.Policy.detector_filter), to skip detectors whose
type it will never act on; both orders are supported because the user asked for both.

Four presets:

- `Policy.default()`: tiers 0 and 1, plus organisation identifiers and amounts; dates,
  postcodes and URLs are kept and reported.
- `Policy.identifiers()`: tiers 0 and 1 only.
- [`Policy.narrative()`](#nyms.policy.Policy.narrative): tiers 0 and 1, and every date shifted by the project’s keyed
  offset ([`nyms.quasi`](nyms.quasi.html.md#module-nyms.quasi)), so a chronology stays readable and the real dates do not leave.
- `Policy.strict()`: everything detected.

**Actions.** A type the policy acts on is replaced by a surrogate unless `actions` names
another action for it ([`ACTIONS`](#nyms.policy.ACTIONS)): `"shift"` or `"shift_weeks"` (dates moved by the
keyed offset, reversible), `"month"` or `"year"` (dates generalised, not reversible),
`"generalise"` (a postcode and town replaced by a coarser place from a hierarchy you pass,
not reversible; on a street `ADDRESS` only the street is replaced, by a surrogate, and the
trailing postcode and town become the coarser place), `"scale"` (amounts multiplied by one keyed factor, reversible),
`"mask"` (the letters and digits of an identifier hidden but the last few of an account or
a phone number, not reversible).

**Special categories (GDPR Art. 9).** A type flagged `special_category` in the taxonomy
(health, religion, ethnic origin and the rest of Art. 9 (1)) is replaced by the presets like
a tier 0 or 1 type, whatever tier it was registered at: a type added with the flag fails
closed instead of being kept and reported.

Allow and deny lists are matched on the span text, case-insensitively: `allow` is never
replaced (a public institution’s name, say), `deny` is always replaced (the parties’
names, which no detector may know). A policy is a plain dataclass, so it serialises to and
from a dict (`to_dict()`, `from_dict()`) and can live in a project file.

```pycon
>>> from nyms.spans import Span
>>> p = Policy.default()
>>> p.accepts(Span(0, 10, 'CPR', '010190-1234', 0.9))
True
>>> p.accepts(Span(0, 10, 'DATE', '01.01.1990', 0.9))
False
>>> Policy.strict().accepts(Span(0, 10, 'DATE', '01.01.1990', 0.9))
True
```

### Module Attributes

| [`ACTIONS`](#nyms.policy.ACTIONS)              | The actions other than replacing by a surrogate, and the types each applies to.       |
|-----------------------------------------------------------------------|---------------------------------------------------------------------------------------|
| [`IRREVERSIBLE_ACTIONS`](#nyms.policy.IRREVERSIBLE_ACTIONS) | The actions that cannot be undone by `Pseudonymiser.reidentify()` (reported as such). |
| [`POLICIES`](#nyms.policy.POLICIES)             | what a project's settings and the verbs offer.                                        |

### Classes

| [`Policy`](#nyms.policy.Policy)([name, include, exclude, min_score, ...])   | What to do with detected spans.   |
|-----------------------------------------------------------------------------------------------------|-----------------------------------|

### nyms.policy.ACTIONS *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [frozenset](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]]* *= {'generalise': frozenset({'ADDRESS', 'POSTCODE_CITY'}), 'mask': frozenset({'BANK_ACCOUNT', 'CASE_ID', 'CPR', 'EMAIL', 'IBAN', 'ID_NUMBER', 'PHONE'}), 'month': frozenset({'DATE'}), 'scale': frozenset({'AMOUNT'}), 'shift': frozenset({'DATE'}), 'shift_weeks': frozenset({'DATE'}), 'year': frozenset({'DATE'})}*

The actions other than replacing by a surrogate, and the types each applies to.

### nyms.policy.IRREVERSIBLE_ACTIONS *= frozenset({'generalise', 'mask', 'month', 'year'})*

The actions that cannot be undone by `Pseudonymiser.reidentify()` (reported as such).

### nyms.policy.POLICIES *= {'default': <bound method Policy.default of <class 'nyms.policy.Policy'>>, 'identifiers': <bound method Policy.identifiers of <class 'nyms.policy.Policy'>>, 'narrative': <bound method Policy.narrative of <class 'nyms.policy.Policy'>>, 'strict': <bound method Policy.strict of <class 'nyms.policy.Policy'>>}*

what a project’s settings and the verbs offer.
Add one of your own in place (`POLICIES["mine"] = ...`), so both see it.

* **Type:**
  The preset policies by name

### *class* nyms.policy.Policy(name='default', include=None, exclude=frozenset({}), min_score=0.5, min_score_by_type=dict(), allow=frozenset({}), deny=frozenset({}), keep=None, actions=dict())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What to do with detected spans. See the module docstring.

#### accepts(span)

Whether *span* gets replaced by a surrogate under this policy (post-detection
decision). A span the policy transforms instead ([`transforms()`](#nyms.policy.Policy.transforms)) is not.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### action_for(entity_type)

`"replace"`, or the other action this policy takes on *entity_type*.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### detector_filter(detectors)

The detectors whose entity type this policy wants; a pre-detection filter.

A detector that declares no single type (a plain function, a model) can emit any, so
it is kept: the policy still decides on each span it finds, after detection.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)

#### *classmethod* narrative(\*\*changes)

Identifiers replaced and dates shifted: for a story told over time (a dispute, a
case history), where the intervals matter and the real dates should not leave.

```pycon
>>> Policy.narrative().action_for('DATE')
'shift'
```

* **Return type:**
  [`Policy`](#nyms.policy.Policy)

#### split(spans)

`(replaced, kept)` under this policy.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](nyms.spans.html.md#nyms.spans.Span)], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Span`](nyms.spans.html.md#nyms.spans.Span)]]

#### transforms(span)

Whether *span* is one this policy transforms in place (shifts, generalises) rather
than replaces by a surrogate or keeps. The allow list keeps, the deny list replaces,
and the `keep` hook can veto, as for replacement.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### wants(entity_type)

Whether this policy acts on a type at all (pre-detection filter).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### with_names(\*names)

A copy whose deny list also holds *names* (casefolded): the parties you know.

```pycon
>>> p = Policy.default().with_names('Acme ApS')
>>> 'acme aps' in p.deny
True
```

* **Return type:**
  [`Policy`](#nyms.policy.Policy)
