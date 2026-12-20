# nyms.probe

How identifying the text remains: the quasi-identifiers a run kept, and an optional model’s guesses.

What a policy keeps (a job title, a rare event, a date, a town) can still identify, and
language models infer such links well (Staab et al. 2024). The run report lists the kept
spans; [`qi_report()`](#nyms.probe.qi_report) says more: the kept quasi-identifiers by type and by the people
mentioned beside them, and, when given a *probe*, what a model guesses about those people
from the pseudonymised text alone.

The probe is the same seam as the model detectors, `nyms.model_detect.Complete`
(`(system, user, schema) -> reply`). **Off by default.** The probe sees only the
pseudonymised text, but that text is still sensitive: use a local model
([`local_probe()`](#nyms.probe.local_probe), which refuses a server that is not on this machine); a hosted one is
a choice to make knowingly.

```pycon
>>> from nyms import Pseudonymiser
>>> r = Pseudonymiser(store={}, key=b"k" * 32).pseudonymise("Rasmus Jensen, born 3 March 1980, lives in 2200 Copenhagen N.")
>>> rep = qi_report(r)
>>> sorted(rep.kept_by_type)
['DATE', 'POSTCODE_CITY']
>>> rep.guesses
[]
```

### Module Attributes

| [`EXTRA_QUASI_TYPES`](#nyms.probe.EXTRA_QUASI_TYPES)   | Types whose kept spans are listed besides the taxonomy's quasi class and the direct and credential tiers (amounts and organisations narrow a person down as well).   |
|----------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------|

### Functions

| [`local_probe`](#nyms.probe.local_probe)([model, url, allow_remote])   | A probe on a local Ollama model: the text stays on this machine.                         |
|--------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------|
| [`parse_guesses`](#nyms.probe.parse_guesses)(reply)                      | The guesses in a probe reply; a reply that is not the expected JSON gives none.          |
| [`qi_report`](#nyms.probe.qi_report)(result, \*[, probe, name])      | The identifying details *result* kept, and with a *probe* what a model infers from them. |

### Classes

| [`Guess`](#nyms.probe.Guess)(about, guess[, basis, confidence])   | One thing the probe model inferred.                                        |
|---------------------------------------------------------------------------------------------|----------------------------------------------------------------------------|
| [`QiReport`](#nyms.probe.QiReport)([kept_by_type, per_person, ...])  | What [`qi_report()`](#nyms.probe.qi_report) returns. |

### nyms.probe.EXTRA_QUASI_TYPES *= ('AMOUNT', 'ORG')*

Types whose kept spans are listed besides the taxonomy’s quasi class and the direct and
credential tiers (amounts and organisations narrow a person down as well).

### *class* nyms.probe.Guess(about, guess, basis='', confidence=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One thing the probe model inferred.

### *class* nyms.probe.QiReport(kept_by_type=dict(), per_person=dict(), guesses=list(), probe=None, probe_unparsed=False, unplaced=0)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What [`qi_report()`](#nyms.probe.qi_report) returns.

#### guesses *: [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[Guess](#nyms.probe.Guess)]*

what the probe inferred (empty without a probe)

#### kept_by_type *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]]*

kept quasi-identifier texts by entity type

#### per_person *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]]]*

the kept quasi-identifiers in the paragraphs it appears in

* **Type:**
  for each person surrogate

#### probe *: [str](https://docs.python.org/3/builtins/stdtypes.html#str) | [None](https://docs.python.org/3/builtins/constants.html#None)* *= None*

`None` when no probe ran

#### probe_unparsed *: [bool](https://docs.python.org/3/builtins/functions.html#bool)* *= False*

“no guesses” would mislead

* **Type:**
  the probe answered, but not in a form that could be read

#### unplaced *: [int](https://docs.python.org/3/builtins/functions.html#int)* *= 0*

kept spans left out because their text is not in the output as written (one held a
replaced value, or a stage-2 detector rewrote inside it): listing them would leak

### nyms.probe.local_probe(model='qwen3.6:35b-a3b-coding', `*`, url=None, allow_remote=False)

A probe on a local Ollama model: the text stays on this machine. A server elsewhere
is refused here, when the probe is made, unless *allow_remote* (then the pseudonymised
text travels there).

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### nyms.probe.parse_guesses(reply)

The guesses in a probe reply; a reply that is not the expected JSON gives none.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Guess`](#nyms.probe.Guess)]

### nyms.probe.qi_report(result, `*`, probe=None, name='probe')

The identifying details *result* kept, and with a *probe* what a model infers from them.

Listed: kept quasi-identifiers (dates, postcodes, amounts, organisations) and any direct
identifier a policy chose to keep. Only a span whose text is in the output exactly as
written is listed ([`QiReport.unplaced`](#nyms.probe.QiReport.unplaced) counts the others), so the report never
carries an original value a replacement removed from inside a kept span.

Per person means: the details in the paragraphs where the person’s surrogate appears,
stage-2 people included (a text does not say which detail belongs to whom; proximity
does). A text without blank lines is one paragraph, so every person gets every detail.

The probe is given `result.text`, the pseudonymised text, never the original. A probe
failure raises [`DeidentificationError`](nyms.errors.html.md#nyms.errors.DeidentificationError) naming no text, whatever the
backend said. A reply that cannot be read sets [`QiReport.probe_unparsed`](#nyms.probe.QiReport.probe_unparsed).

* **Return type:**
  [`QiReport`](#nyms.probe.QiReport)
