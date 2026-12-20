# nyms.mcp_server

An MCP server over [`nyms.tools`](nyms.tools.html.md#module-nyms.tools), with its own allow-list (`pip install nyms[mcp]`).

Where [`nyms.tools`](nyms.tools.html.md#module-nyms.tools) is the SSOT the CLI dispatches, this module is the one place that
decides what a *model* may call. A blanket export of `nyms.tools` would not be safe:
`path=` reads any file the process can read and `out=` writes any file, and
`reidentify`, `mapping` and `check` hand back the originals (the whole table). So the
server exposes text-in, pseudonymised-out verbs only:

- `pseudonymise(text)`: the pseudonymised text, under the settings of one project fixed when
  the server is built (the model cannot pick the project, the detection or the strategy);
- `detect(text, names, policy)`: the spans the deterministic pass finds. Nothing is stored;
- and, only when a `root` folder is configured, `pseudonymise_file(path)` and
  `detect_file(path)`, which read one UTF-8 file under that root (a path that resolves
  outside it, through `..` or a symlink, is refused). Nothing is ever written to a path,
  and `detect_file` returns positions, types and actions only, never the matched text.

A caller who can call `pseudonymise` can still *test a guess*: a surrogate that comes back
for a candidate name confirms the candidate was in the table. That is inherent to stable
surrogates; the server never reveals the table itself.

Never exposed: `reidentify`, `reidentify_text`, `check`, `mapping`, `readable`,
`configure`, `settings`, any `out=`.

```pycon
>>> sorted(ALLOWED_TOOLS)
['detect', 'pseudonymise']
>>> sorted(ALLOWED_FILE_TOOLS)
['detect_file', 'pseudonymise_file']
```

### Module Attributes

| [`ALLOWED_TOOLS`](#nyms.mcp_server.ALLOWED_TOOLS)       | Tools every server has; and the ones added only when a `root` is configured.            |
|----------------------------------------------------------------------|-----------------------------------------------------------------------------------------|
| [`DFLT_MAX_FILE_BYTES`](#nyms.mcp_server.DFLT_MAX_FILE_BYTES) | A file larger than this is refused (characters of UTF-8 text are far fewer than bytes). |

### Functions

| [`confine`](#nyms.mcp_server.confine)(path, root)                 | The file *path* names under *root*, or `PermissionError` when it leaves it.   |
|--------------------------------------------------------------------------------------|-------------------------------------------------------------------------------|
| [`main`](#nyms.mcp_server.main)()                              | `python -m nyms.mcp_server [--project P] [--root DIR]`: serve over stdio.     |
| [`mk_server`](#nyms.mcp_server.mk_server)(\*[, project, root, ...]) | The MCP server (a FastMCP instance; `.run()` serves stdio).                   |

### nyms.mcp_server.ALLOWED_TOOLS *= ('pseudonymise', 'detect')*

Tools every server has; and the ones added only when a `root` is configured.

### nyms.mcp_server.DFLT_MAX_FILE_BYTES *= 1000000*

A file larger than this is refused (characters of UTF-8 text are far fewer than bytes).

### nyms.mcp_server.confine(path, root)

The file *path* names under *root*, or `PermissionError` when it leaves it.

A relative *path* is taken from *root*; an absolute one must already lie inside it.
Symlinks and `..` are resolved first, so neither can lead out.

```pycon
>>> import tempfile, os
>>> with tempfile.TemporaryDirectory() as d:
...     _ = Path(d, "a.txt").write_text("x")
...     confine("a.txt", d).name
'a.txt'
>>> with tempfile.TemporaryDirectory() as d:
...     confine("../etc/passwd", d)
Traceback (most recent call last):
...
PermissionError: path is outside the allowed root: '../etc/passwd'
```

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### nyms.mcp_server.main()

`python -m nyms.mcp_server [--project P] [--root DIR]`: serve over stdio.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### nyms.mcp_server.mk_server(`*`, project='default', root=None, max_file_bytes=1000000, max_text_chars=1000000, name='nyms')

The MCP server (a FastMCP instance; `.run()` serves stdio).

*project* is fixed here: its settings decide detection, strategy and policy, and its
table is the one extended. *root*, when given, adds the two file tools, confined to it.
