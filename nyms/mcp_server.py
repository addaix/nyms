"""An MCP server over :mod:`nyms.tools`, with its own allow-list (``pip install nyms[mcp]``).

Where :mod:`nyms.tools` is the SSOT the CLI dispatches, this module is the one place that
decides what a *model* may call. A blanket export of ``nyms.tools`` would not be safe:
``path=`` reads any file the process can read and ``out=`` writes any file, and
``reidentify``, ``mapping`` and ``check`` hand back the originals (the whole table). So the
server exposes text-in, pseudonymised-out verbs only:

- ``pseudonymise(text)``: the pseudonymised text, under the settings of one project fixed when
  the server is built (the model cannot pick the project, the detection or the strategy);
- ``detect(text, names, policy)``: the spans the deterministic pass finds. Nothing is stored;
- and, only when a ``root`` folder is configured, ``pseudonymise_file(path)`` and
  ``detect_file(path)``, which read one UTF-8 file under that root (a path that resolves
  outside it, through ``..`` or a symlink, is refused). Nothing is ever written to a path,
  and ``detect_file`` returns positions, types and actions only, never the matched text.

A caller who can call ``pseudonymise`` can still *test a guess*: a surrogate that comes back
for a candidate name confirms the candidate was in the table. That is inherent to stable
surrogates; the server never reveals the table itself.

Never exposed: ``reidentify``, ``reidentify_text``, ``check``, ``mapping``, ``readable``,
``configure``, ``settings``, any ``out=``.

>>> sorted(ALLOWED_TOOLS)
['detect', 'pseudonymise']
>>> sorted(ALLOWED_FILE_TOOLS)
['detect_file', 'pseudonymise_file']
"""

from __future__ import annotations

import os
from functools import wraps
from pathlib import Path

from nyms import tools
from nyms.errors import KeyTextError
from nyms.keys import _check_project_name

#: Tools every server has; and the ones added only when a ``root`` is configured.
ALLOWED_TOOLS = ("pseudonymise", "detect")
ALLOWED_FILE_TOOLS = ("pseudonymise_file", "detect_file")
#: A file larger than this is refused (characters of UTF-8 text are far fewer than bytes).
DFLT_MAX_FILE_BYTES = 1_000_000


def confine(path: str, root: str | Path) -> Path:
    """The file *path* names under *root*, or ``PermissionError`` when it leaves it.

    A relative *path* is taken from *root*; an absolute one must already lie inside it.
    Symlinks and ``..`` are resolved first, so neither can lead out.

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
    """
    base = Path(root).resolve()
    resolved = (
        base / path
    ).resolve()  # an absolute *path* replaces base: still checked
    if not resolved.is_relative_to(base):
        raise PermissionError(f"path is outside the allowed root: {path!r}")
    if not resolved.is_file():
        raise FileNotFoundError(f"no such file under the root: {path!r}")
    return resolved


def _strip_originals(spans: list[dict]) -> list[dict]:
    """Spans without the matched text: where, what type and what the policy does."""
    return [{k: v for k, v in s.items() if k not in ("text", "value")} for s in spans]


def _read_confined(path: str, root: Path, max_bytes: int) -> str:
    """UTF-8 text of the file *path* names under *root*, read through one descriptor."""
    file = confine(path, root)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(file, flags)
    with os.fdopen(fd, "rb") as f:
        data = f.read(max_bytes + 1)  # never more than the cap, however the file grows
    if len(data) > max_bytes:
        raise ValueError(f"file is larger than {max_bytes} bytes")
    return data.decode("utf-8")


#: What a model is told when a call fails: the class of failure, never a path or a value.
_SAFE_ERRORS = {
    PermissionError: "path is outside the allowed root",
    FileNotFoundError: "no such file under the root",
    UnicodeDecodeError: "the file is not UTF-8 text",
    KeyTextError: "the project's key cannot be read",  # how to make one is the host's
    ValueError: None,  # our own messages (size caps) pass through
}


def _guarded(func):
    """Re-raise any failure as a short message that cannot carry a path or a value."""

    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            for cls, message in _SAFE_ERRORS.items():
                if isinstance(e, cls):
                    raise ValueError(message or str(e)) from None
            raise RuntimeError(f"nyms failed ({type(e).__name__})") from None

    return wrapper


def mk_server(
    *,
    project: str = "default",
    root: str | Path | None = None,
    max_file_bytes: int = DFLT_MAX_FILE_BYTES,
    max_text_chars: int = DFLT_MAX_FILE_BYTES,
    name: str = "nyms",
):
    """The MCP server (a FastMCP instance; ``.run()`` serves stdio).

    *project* is fixed here: its settings decide detection, strategy and policy, and its
    table is the one extended. *root*, when given, adds the two file tools, confined to it.
    """
    from py2mcp import mk_mcp_server

    _check_project_name(project)
    root_dir = None if root is None else Path(root).resolve()

    def _bounded(text: str) -> str:
        if len(text) > max_text_chars:
            raise ValueError(f"text is longer than {max_text_chars} characters")
        return text

    @_guarded
    def pseudonymise(text: str) -> str:
        """Replace the personal identifiers in the text with surrogates and return the text.

        The originals are kept in the project's table, which this server never reveals."""
        if not _bounded(text).strip():
            return text
        return tools.pseudonymise_text(text, project=project)

    @_guarded
    def detect(text: str, names: str = "", policy: str = "default") -> list[dict]:
        """The identifier spans found in the text (deterministic pass; the project's settings
        are not used), each with the action the policy takes.

        *names*: comma-separated names you already know. *policy*: default, identifiers,
        narrative or strict. Nothing is stored."""
        if not _bounded(text).strip():
            return []
        return tools.detect(text, names=names, policy=policy)

    funcs = [pseudonymise, detect]
    if root_dir is not None:

        @_guarded
        def pseudonymise_file(path: str) -> str:
            """Like pseudonymise, for a UTF-8 text file under the configured root."""
            return pseudonymise(_read_confined(path, root_dir, max_file_bytes))

        @_guarded
        def detect_file(
            path: str, names: str = "", policy: str = "default"
        ) -> list[dict]:
            """Like detect, for a UTF-8 text file under the configured root; the spans carry
            no matched text (only where, type, score and action)."""
            text = _read_confined(path, root_dir, max_file_bytes)
            return _strip_originals(detect(text, names=names, policy=policy))

        funcs += [pseudonymise_file, detect_file]

    # Detection by a model (claude, local, jev) reaches outside this process.
    open_world = tools.settings(project=project).get("detection") not in (
        None,
        "deterministic",
    )
    return mk_mcp_server(
        funcs,
        name=name,
        instructions=(
            "Pseudonymise text before it goes anywhere else. The mapping back to the "
            "originals is never available through this server (a caller can still test "
            "whether a guessed original is in it)."
        ),
        annotations={
            f.__name__: {
                "readOnlyHint": f.__name__.startswith("detect"),
                "openWorldHint": open_world and f.__name__.startswith("pseudonymise"),
            }
            for f in funcs
        },
    )


def main() -> None:  # pragma: no cover - thin process entry
    """``python -m nyms.mcp_server [--project P] [--root DIR]``: serve over stdio."""
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--project", default="default")
    ap.add_argument("--root", default=None, help="folder the file tools may read")
    ns = ap.parse_args()
    mk_server(project=ns.project, root=ns.root).run()


if __name__ == "__main__":  # pragma: no cover
    main()
