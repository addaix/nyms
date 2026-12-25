# nyms.settings

Per-project settings: how a project pseudonymises when the caller says nothing more.

A project’s settings say which detection runs ([`nyms.detection`](nyms.detection.html.md#module-nyms.detection)), which surrogate form
is issued, which policy decides, and whether the mapping is encrypted at rest. They live in
`<config dir>/projects/<project>.json` (`~/.config/nyms/projects/`), are written by
[`configure()`](#nyms.settings.configure) (or `nyms configure`), and are read by [`pseudonymiser()`](#nyms.settings.pseudonymiser), which the
functions other programs call ([`nyms.text`](nyms.text.html.md#module-nyms.text)) and the CLI use. Callers then pass only the project
name, and every caller of one project issues the same surrogates.

Keys and defaults (`DEFAULTS`): `detection` `"deterministic"`, `strategy`
`"counter"`, `policy` `"default"`, `encrypt` `False`, `claude_model`,
`local_model`, `jev_model`, `gliner_model`, `ollama_url` (`None`: the backend’s default), `names`
(the parties you know).

Choose the strategy before the first text is processed: the mapping keeps every surrogate it
issued, so changing it later leaves a project with two surrogate forms.

```pycon
>>> sorted(DEFAULTS)[:3]
['claude_model', 'detection', 'encrypt']
```

### Module Attributes

| [`STRATEGIES`](#nyms.settings.STRATEGIES)   | what [`make_strategy()`](#nyms.settings.make_strategy) makes.   |
|---------------------------------------------------------------|--------------------------------------------------------------------------------|

### Functions

| [`configure`](#nyms.settings.configure)(project, \*\*changes)   | Change some of a project's settings (`None` values are ignored); returns them all.                                                                |
|------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------|
| [`make_strategy`](#nyms.settings.make_strategy)(name, key_of)       | A strategy object from its name; *key_of* is called only when the strategy is keyed.                                                              |
| [`project_settings`](#nyms.settings.project_settings)(project)         | The project's settings, defaults filled in.                                                                                                       |
| [`pseudonymiser`](#nyms.settings.pseudonymiser)([project])          | A [`nyms.Pseudonymiser`](nyms.html.md#nyms.Pseudonymiser) set up from the project's settings, *overrides* winning. |
| `settings_path`(project)                                                           |                                                                                                                                                   |

### nyms.settings.STRATEGIES *= ('counter', 'keyed-hash', 'keyed-words', 'random-words')*

what [`make_strategy()`](#nyms.settings.make_strategy) makes.

* **Type:**
  The token strategies by name

### nyms.settings.configure(project, \*\*changes)

Change some of a project’s settings (`None` values are ignored); returns them all.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.settings.make_strategy(name, key_of)

A strategy object from its name; *key_of* is called only when the strategy is keyed.

### nyms.settings.project_settings(project)

The project’s settings, defaults filled in.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.settings.pseudonymiser(project='default', \*\*overrides)

A [`nyms.Pseudonymiser`](nyms.html.md#nyms.Pseudonymiser) set up from the project’s settings, *overrides* winning.

Overrides use the settings’ keys (`detection="deterministic"`, `strategy=...`), plus
`store=` and `rootdir=` for tests.
