# nyms.tools

The SSOT of operations: plain functions, JSON-able in and out, surface-agnostic.

The CLI (`nyms.__main__`, via `cw`) dispatches this module’s `_dispatch_funcs`; an MCP
server (`py2mcp.mk_mcp_from_refs(['nyms.tools:pseudonymise', ...])`) or an HTTP adapter would
reference the same names. Nothing here prints or exits; nothing imports a surface.

Every verb takes the content as positional `text` or, exclusively, a `path` (a UTF-8 file,
or `-` for stdin). The two are never guessed from each other: a value that happens to be an
existing path is still text. The project key is touched only when a verb needs it.

### Module Attributes

| [`TEXT_ENCODING`](#nyms.tools.TEXT_ENCODING)   | what a file or stdin is read as   |
|------------------------------------------------------------------|-----------------------------------|

### Functions

| [`check`](#nyms.tools.check)([text, path, project, encrypt])              | Originals of *project* that occur in the text: what would leak if this text were sent.                                  |
|-----------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------|
| [`configure`](#nyms.tools.configure)(\*[, project, detection, strategy, ...]) | Set a project's defaults (detection, surrogate strategy, policy, encryption, models); prints them all.                  |
| [`detect`](#nyms.tools.detect)([text, path, names, policy])                | The spans the deterministic pass finds, with the policy's decision for each.                                            |
| [`mapping`](#nyms.tools.mapping)([project, encrypt])                        | The project's records (surrogate, original, type).                                                                      |
| [`policies`](#nyms.tools.policies)()                                         | The policy presets: the entity types each replaces, and any other action it takes (`{"DATE": "shift"}`).                |
| [`pseudonymise`](#nyms.tools.pseudonymise)([text, path, project, out, ...])      | Replace detected identifiers in the text (or the file at *path*) with surrogates; the project's mapping remembers them. |
| [`pseudonymise_text`](#nyms.tools.pseudonymise_text)([text, path, project, ...])      | The pseudonymised text alone (stdin to stdout with `--path -`), under the project's settings.                           |
| [`pseudonymise_tree`](#nyms.tools.pseudonymise_tree)(source, \*, out[, project, ...]) | Pseudonymise the text files of the folder *source* into the new folder *out*, with a manifest.                          |
| [`readable`](#nyms.tools.readable)(value, \*[, project, entity_type, ...])   | A keyed hash of *value* under the project's key, rendered as readable words.                                            |
| [`reidentify`](#nyms.tools.reidentify)([text, path, project, out, encrypt])    | Put the originals back into the text (an AI's answer, say).                                                             |
| [`reidentify_text`](#nyms.tools.reidentify_text)([text, path, project])             | The re-identified text alone (stdin to stdout with `--path -`).                                                         |
| [`reidentify_tree`](#nyms.tools.reidentify_tree)(source, \*, out[, project, ...])   | Put the originals back into the folder *source*, writing the new folder *out*.                                          |
| [`settings`](#nyms.tools.settings)(\*[, project])                            | A project's settings, defaults filled in.                                                                               |

### nyms.tools.TEXT_ENCODING *= 'utf-8'*

what a file or stdin is read as

### nyms.tools.check(text='', `*`, path='', project='default', encrypt=False)

Originals of *project* that occur in the text: what would leak if this text were sent.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.tools.configure(`*`, project='default', detection=None, strategy=None, policy=None, encrypt=False, claude_model=None, local_model=None, jev_model=None, gliner_model=None, ollama_url=None, names=None)

Set a project’s defaults (detection, surrogate strategy, policy, encryption, models); prints them all.

Configure before the project’s first use: the store records on creation whether it is
encrypted, and the mapping keeps every surrogate form it issued. `--encrypt` turns
encryption at rest on (it cannot be turned off for an existing store).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.tools.detect(text='', `*`, path='', names='', policy='default')

The spans the deterministic pass finds, with the policy’s decision for each. Nothing is stored.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### nyms.tools.mapping(project='default', `*`, encrypt=False)

The project’s records (surrogate, original, type). Sensitive: this is the key to the text.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### nyms.tools.policies()

The policy presets: the entity types each replaces, and any other action it takes
(`{"DATE": "shift"}`).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.tools.pseudonymise(text='', `*`, path='', project='default', out=None, policy=None, names='', strategy=None, aliases='', encrypt=False, detection=None)

Replace detected identifiers in the text (or the file at *path*) with surrogates; the project’s mapping remembers them.

Unset options come from the project’s settings (`nyms configure`). *names*: comma-separated
names you already know (the parties). *aliases*: `Name=Alias,...` surrogates you choose
yourself. *strategy*: `counter` (`[PERSON_1]`), `keyed-hash` (`##PERSON_3f9a1c2b7d##`),
`keyed-words` or `random-words`. *detection*: `deterministic`, `claude`, `local`,
`jev` or a chain such as `deterministic+claude`. The result carries the text (or the
`out` path) and the run report.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.tools.pseudonymise_text(text='', `*`, path='', project='default', dry_run=False, detection=None)

The pseudonymised text alone (stdin to stdout with `--path -`), under the project’s
settings. `--dry-run` computes the surrogates without adding new values to the table.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.tools.pseudonymise_tree(source, `*`, out, project='default', policy=None, names='', strategy=None, encrypt=False, detection=None)

Pseudonymise the text files of the folder *source* into the new folder *out*, with a manifest.

File and folder names are pseudonymised too; anything that is not a UTF-8 text file is
left out, never copied (`left_out` counts them). See [`nyms.tree`](nyms.tree.html.md#module-nyms.tree).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.tools.readable(value, `*`, project='default', entity_type='VALUE', n_words=2)

A keyed hash of *value* under the project’s key, rendered as readable words.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.tools.reidentify(text='', `*`, path='', project='default', out=None, encrypt=False)

Put the originals back into the text (an AI’s answer, say). Lists tokens it could not place.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.tools.reidentify_text(text='', `*`, path='', project='default')

The re-identified text alone (stdin to stdout with `--path -`).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.tools.reidentify_tree(source, `*`, out, project='default', encrypt=False)

Put the originals back into the folder *source*, writing the new folder *out*.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.tools.settings(`*`, project='default')

A project’s settings, defaults filled in.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)
