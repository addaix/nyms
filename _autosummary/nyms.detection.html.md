# nyms.detection

Named detection set-ups: which detectors run first, which run on the pseudonymised text.

The detector seam has two slots on [`nyms.Pseudonymiser`](nyms.html.md#nyms.Pseudonymiser): `detectors` (stage 1, on
the original text) and `post_detectors` (stage 2, on the text stage 1 already
pseudonymised, so a model there never sees what stage 1 caught). A **detection** is a name
for a filled pair, `"<stage 1>[+<stage 2>...]"`:

| detection              | stage 1 (sees the original)           | stage 2 (sees surrogates)   |
|------------------------|---------------------------------------|-----------------------------|
| `deterministic`        | regex, checksum, gazetteer (no model) | none                        |
| `claude`               | Claude via the subscription           | none                        |
| `local`                | a local Ollama model                  | none                        |
| `gliner`               | a GLiNER span model on this machine   | none                        |
| `jev`                  | Jev judging broad candidates          | none                        |
| `deterministic+claude` | regex, checksum, gazetteer            | Claude                      |
| `deterministic+local`  | regex, checksum, gazetteer            | a local Ollama model        |
| `deterministic+jev`    | regex, checksum, gazetteer            | Jev                         |

Any registered name may be chained (`deterministic+local+claude`). A new backend is one
entry in [`DETECTOR_FACTORIES`](#nyms.detection.DETECTOR_FACTORIES).

```pycon
>>> first, then = detection_detectors("deterministic")
>>> len(first) > 10, then
(True, [])
>>> sorted(DETECTOR_FACTORIES)
['claude', 'deterministic', 'gliner', 'jev', 'local']
```

### Module Attributes

| [`DETECTOR_FACTORIES`](#nyms.detection.DETECTOR_FACTORIES)   | names, claude_model, local_model, ollama_url, jev_model, gliner_model (each factory takes what it needs).   |
|-----------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------|

### Functions

| [`detection_detectors`](#nyms.detection.detection_detectors)([detection])   | `(detectors, post_detectors)` for a detection name.                           |
|-------------------------------------------------------------------------------------|-------------------------------------------------------------------------------|
| [`parse_detection`](#nyms.detection.parse_detection)(detection)         | `"deterministic+claude"` -> `["deterministic", "claude"]`, each name checked. |

### nyms.detection.DETECTOR_FACTORIES *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [Callable](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[..., [list](https://docs.python.org/3/builtins/stdtypes.html#list)]]* *= {'claude': <function \_claude>, 'deterministic': <function \_deterministic>, 'gliner': <function \_gliner>, 'jev': <function \_jev>, 'local': <function \_local>}*

names, claude_model,
local_model, ollama_url, jev_model, gliner_model (each factory takes what it needs).

* **Type:**
  name -> factory(\*\*options) -> list of detectors. Options

### nyms.detection.detection_detectors(detection='deterministic', \*\*options)

`(detectors, post_detectors)` for a detection name. Model backends are built
lazily here, but nothing is called until text is processed.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list), [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)]

### nyms.detection.parse_detection(detection)

`"deterministic+claude"` -> `["deterministic", "claude"]`, each name checked.

```pycon
>>> parse_detection(" deterministic + local ")
['deterministic', 'local']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
