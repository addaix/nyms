"""The SSOT of operations: plain functions, JSON-able in and out, surface-agnostic.

The CLI (``nyms.__main__``, via ``cw``) dispatches this module's ``_dispatch_funcs``; an MCP
server (``py2mcp.mk_mcp_from_refs(['nyms.tools:pseudonymise', ...])``) or an HTTP adapter would
reference the same names. Nothing here prints or exits; nothing imports a surface.

Every verb takes the content as positional ``text`` or, exclusively, a ``path`` (a UTF-8 file,
or ``-`` for stdin). The two are never guessed from each other: a value that happens to be an
existing path is still text. The project key is touched only when a verb needs it.
"""

from __future__ import annotations

import sys
from pathlib import Path

from nyms.core import Pseudonymiser
from nyms.policy import Policy
from nyms.surrogates import Aliases, readable as _readable

POLICIES = {
    "default": Policy.default,
    "identifiers": Policy.identifiers,
    "narrative": Policy.narrative,
    "strict": Policy.strict,
}
STRATEGIES = ("counter", "keyed-hash", "keyed-words", "random-words")


def _read(text: str, path: str) -> str:
    """Exactly one of *text* (the content itself) or *path* (a file, or ``-`` for stdin)."""
    if bool(text) == bool(path):
        raise ValueError(
            "give either text or --path (a file, or - for stdin), not both"
        )
    # line ends as written (bytes, decoded): a "\r\n" file comes back with "\r\n" (nyms#87)
    if path == "-":
        raw = getattr(sys.stdin, "buffer", None)  # a test's StringIO has none
        return _decode(raw.read(), "stdin") if raw is not None else sys.stdin.read()
    if path:
        return _decode(Path(path).read_bytes(), path)
    return text


#: what a file or stdin is read as
TEXT_ENCODING = "utf-8"


def _decode(data: bytes, where: str) -> str:
    """*data* as text, or a ``ValueError`` that names the encoding and where (never the
    bytes themselves: they may be part of a name)."""
    wide = data[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" in data
    source = "utf-16 (or utf-32)" if wide else "latin1"
    hint = f"convert it first, for example with iconv -f {source} -t {TEXT_ENCODING}"
    if b"\x00" in data:  # UTF-16 without a byte-order mark decodes, as letters and NULs
        raise ValueError(
            f"{where} holds NUL bytes, so it is no {TEXT_ENCODING.upper()} text (it may be "
            f"UTF-16 or UTF-32, or binary); {hint}"
        )
    try:
        return data.decode(TEXT_ENCODING)
    except UnicodeDecodeError as e:
        raise ValueError(
            f"{where} is not {TEXT_ENCODING.upper()} text (an invalid byte at offset {e.start}); {hint}"
        ) from None


def _split(csv: str) -> list[str]:
    return [x.strip() for x in csv.split(",") if x.strip()] if csv else []


def _pseudonymiser(
    project: str,
    *,
    policy: str | None = None,
    names: str = "",
    strategy: str | None = None,
    encrypt: bool | None = None,
    aliases: str = "",
    detection: str | None = None,
) -> Pseudonymiser:
    """A pseudonymiser from the project's settings (:mod:`nyms.settings`), arguments winning."""
    from nyms.settings import pseudonymiser

    if policy is not None:
        _policy(policy)
    if strategy is not None and strategy not in STRATEGIES:
        raise ValueError(f"unknown strategy {strategy!r}; one of {STRATEGIES}")
    name_list = _split(names)
    p = pseudonymiser(
        project,
        policy=policy,
        strategy=strategy,
        encrypt=encrypt or None,
        detection=detection,
        names=name_list or None,
    )
    alias_pairs = dict(x.split("=", 1) for x in _split(aliases) if "=" in x)
    if alias_pairs:
        p.mapping.strategy = Aliases(alias_pairs, fallback=p.mapping.strategy)
    return p


def _policy(name: str) -> Policy:
    """The policy preset *name*; ``ValueError`` naming the presets when there is none."""
    if name not in POLICIES:
        raise ValueError(f"unknown policy {name!r}; one of {sorted(POLICIES)}")
    return POLICIES[name]()


def _emit(text: str, out: str | None) -> dict:
    if out:
        Path(out).write_text(text, "utf-8", newline="")
        return {"out": out, "chars": len(text)}
    return {"text": text}


def pseudonymise(
    text: str = "",
    *,
    path: str = "",
    project: str = "default",
    out: str | None = None,
    policy: str | None = None,
    names: str = "",
    strategy: str | None = None,
    aliases: str = "",
    encrypt: bool = False,
    detection: str | None = None,
) -> dict:
    """Replace detected identifiers in the text (or the file at *path*) with surrogates; the project's mapping remembers them.

    Unset options come from the project's settings (``nyms configure``). *names*: comma-separated
    names you already know (the parties). *aliases*: ``Name=Alias,...`` surrogates you choose
    yourself. *strategy*: ``counter`` (``[PERSON_1]``), ``keyed-hash`` (``##PERSON_3f9a1c2b7d##``),
    ``keyed-words`` or ``random-words``. *detection*: ``deterministic``, ``claude``, ``local``,
    ``jev`` or a chain such as ``deterministic+claude``. The result carries the text (or the
    ``out`` path) and the run report.
    """
    p = _pseudonymiser(
        project,
        policy=policy,
        names=names,
        strategy=strategy,
        encrypt=encrypt,
        aliases=aliases,
        detection=detection,
    )
    r = p.pseudonymise(_read(text, path))
    return {**_emit(r.text, out), "report": r.report}


def reidentify(
    text: str = "",
    *,
    path: str = "",
    project: str = "default",
    out: str | None = None,
    encrypt: bool = False,
) -> dict:
    """Put the originals back into the text (an AI's answer, say). Lists tokens it could not place."""
    p = _pseudonymiser(project, encrypt=encrypt)
    r = p.reidentify(_read(text, path))
    return {**_emit(r.text, out), "restored": r.restored, "unmatched": r.unmatched}


def pseudonymise_tree(
    source: str,
    *,
    out: str,
    project: str = "default",
    policy: str | None = None,
    names: str = "",
    strategy: str | None = None,
    encrypt: bool = False,
    detection: str | None = None,
) -> dict:
    """Pseudonymise the text files of the folder *source* into the new folder *out*, with a manifest.

    File and folder names are pseudonymised too; anything that is not a UTF-8 text file is
    left out, never copied (``left_out`` counts them). See :mod:`nyms.tree`.
    """
    from nyms.tree import pseudonymise_tree as run

    p = _pseudonymiser(
        project,
        policy=policy,
        names=names,
        strategy=strategy,
        encrypt=encrypt,
        detection=detection,
    )
    manifest = run(source, out, pseudonymiser=p)
    return {
        "out": out,
        "files": len(manifest["files"]),
        "spans": sum(f["spans"] for f in manifest["files"]),
        "left_out": manifest["left_out"],
    }


def reidentify_tree(
    source: str, *, out: str, project: str = "default", encrypt: bool = False
) -> dict:
    """Put the originals back into the folder *source*, writing the new folder *out*."""
    from nyms.tree import reidentify_tree as run

    p = _pseudonymiser(project, encrypt=encrypt)
    return {"out": out, **run(source, out, pseudonymiser=p)}


def detect(
    text: str = "", *, path: str = "", names: str = "", policy: str = "default"
) -> list[dict]:
    """The spans the deterministic pass finds, with the policy's decision for each. Nothing is stored."""
    pol = _policy(policy)
    p = Pseudonymiser("detect-only", store={}, policy=pol, names=_split(names))
    return [
        {**s.to_dict(), "action": _action(pol, s)} for s in p.detect(_read(text, path))
    ]


def _action(pol: Policy, span) -> str:
    if pol.accepts(span):
        return "replace"
    return pol.action_for(span.entity_type) if pol.transforms(span) else "keep"


def check(
    text: str = "", *, path: str = "", project: str = "default", encrypt: bool = False
) -> dict:
    """Originals of *project* that occur in the text: what would leak if this text were sent."""
    p = _pseudonymiser(project, encrypt=encrypt)
    leaks = p.check(_read(text, path))
    return {"ok": not leaks, "leaks": leaks}


def mapping(project: str = "default", *, encrypt: bool = False) -> list[dict]:
    """The project's records (surrogate, original, type). Sensitive: this is the key to the text."""
    p = _pseudonymiser(project, encrypt=encrypt)
    return [r.to_dict() for r in p.mapping.records()]


def readable(
    value: str,
    *,
    project: str = "default",
    entity_type: str = "VALUE",
    n_words: int = 2,
) -> str:
    """A keyed hash of *value* under the project's key, rendered as readable words."""
    from nyms.keys import resolve_key

    return _readable(
        value, key=resolve_key(project), entity_type=entity_type, n_words=n_words
    )


def policies() -> dict:
    """The policy presets: the entity types each replaces, and any other action it takes
    (``{"DATE": "shift"}``)."""

    def describe(p: Policy):
        replaced = sorted(t for t in (p.include or []) if p.action_for(t) == "replace")
        out = {"replaces": replaced or "all detected"}
        return {**out, "actions": dict(p.actions)} if p.actions else out

    return {name: describe(make()) for name, make in POLICIES.items()}


def pseudonymise_text(
    text: str = "",
    *,
    path: str = "",
    project: str = "default",
    dry_run: bool = False,
    detection: str | None = None,
) -> str:
    """The pseudonymised text alone (stdin to stdout with ``--path -``), under the project's
    settings. ``--dry-run`` computes the surrogates without adding new values to the table."""
    from nyms.text import pseudonymise_text as _pt

    return _pt(
        _read(text, path), project=project, learn=not dry_run, detection=detection
    )


def reidentify_text(text: str = "", *, path: str = "", project: str = "default") -> str:
    """The re-identified text alone (stdin to stdout with ``--path -``)."""
    from nyms.text import reidentify_text as _rt

    return _rt(_read(text, path), project=project)


def configure(
    *,
    project: str = "default",
    detection: str | None = None,
    strategy: str | None = None,
    policy: str | None = None,
    encrypt: bool = False,
    claude_model: str | None = None,
    local_model: str | None = None,
    jev_model: str | None = None,
    gliner_model: str | None = None,
    ollama_url: str | None = None,
    names: str | None = None,
) -> dict:
    """Set a project's defaults (detection, surrogate strategy, policy, encryption, models); prints them all.

    Configure before the project's first use: the store records on creation whether it is
    encrypted, and the mapping keeps every surrogate form it issued. ``--encrypt`` turns
    encryption at rest on (it cannot be turned off for an existing store).
    """
    from nyms.settings import configure as _configure

    return _configure(
        project,
        detection=detection,
        strategy=strategy,
        policy=policy,
        encrypt=encrypt or None,
        claude_model=claude_model,
        local_model=local_model,
        jev_model=jev_model,
        gliner_model=gliner_model,
        ollama_url=ollama_url,
        names=_split(names) if names is not None else None,
    )


def settings(*, project: str = "default") -> dict:
    """A project's settings, defaults filled in."""
    from nyms.settings import project_settings

    return project_settings(project)


_dispatch_funcs = [
    pseudonymise,
    reidentify,
    pseudonymise_tree,
    reidentify_tree,
    pseudonymise_text,
    reidentify_text,
    detect,
    check,
    mapping,
    readable,
    policies,
    configure,
    settings,
]
