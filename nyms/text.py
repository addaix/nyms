"""The functions other programs call: text in, text out, one function per direction.

Other programs (a mail store that pseudonymises before it writes, an agent that
pseudonymises before every model call) need only these, and a project name. The project's
settings (:mod:`nyms.settings`: detection, surrogate form, policy, encryption) decide the
rest, so every caller of one project issues the same surrogates.

- :func:`pseudonymise_text` / :func:`pseudonymise_texts`: original -> pseudonymised. The
  mapping (the table) is extended with every new value. ``learn=False`` computes surrogates
  without writing anything (a search query), and ``detection=`` overrides the project's
  detection for one call (``"deterministic"`` where a model call would be too slow).
- :func:`reidentify_text`: pseudonymised -> original, tolerant of what models do to tokens.
- :func:`restore`: the plain find-and-replace over a ``{surrogate: original}`` table, no
  model and no tolerance, for anyone holding an exported table (:func:`table`).
- :func:`unmatched_tokens`: tokens left in a text that the project never issued.

Every failure raises :class:`nyms.errors.DeidentificationError`; nothing partial is returned.

>>> restore("Write to ##EMAIL_3f9a1c2b7d## today.", {"##EMAIL_3f9a1c2b7d##": "ada@example.org"})
'Write to ada@example.org today.'
"""

from __future__ import annotations

import copy
import hashlib
import os
import re
import threading
from collections.abc import Iterator, Mapping, MutableMapping, Sequence

from nyms.errors import DeidentificationError

#: One sentence for the prompt of any model that reads pseudonymised text. Without it, models
#: paraphrase tokens away in summaries (keyed-hash tokens: 0 of 120 kept in summaries); with
#: it, 79 of 120 (``docs/research/detectors-measured-2026-12-02.md``, round trip).
MODEL_INSTRUCTION = (
    "The text uses placeholder tokens (like [PERSON_1] or ##PERSON_3f9a1c2b7d##) in place "
    "of names and identifiers: when you refer to one of them, copy its token exactly."
)

#: Joins a batch into one text, so a model pass costs one call per chunk, not per message.
#: Punctuation and lower-case words only: no detector fires on it.
BATCH_SEPARATOR = "\n\n~~~~ nyms record break ~~~~\n\n"

_cache: dict = {}
_cache_lock = threading.Lock()


def _pseudonymiser(project: str, overrides: dict):
    """``(pseudonymiser, lock)``: one set-up pseudonymiser per project, overrides, settings
    version, data and config dirs and key source; calls on it hold its lock."""
    from nyms.keys import (
        DEFAULT_ENV_VAR,
        DEFAULT_ROOT_ENV_VAR,
        config_dir,
        data_dir,
    )
    from nyms.settings import pseudonymiser, settings_path

    path = settings_path(project)
    stamp = path.stat().st_mtime_ns if path.exists() else None
    key_env = tuple(
        hashlib.sha256(os.environ.get(name, "").encode()).hexdigest()[:12]
        for name in (DEFAULT_ENV_VAR, DEFAULT_ROOT_ENV_VAR)
    )
    key = (
        project,
        tuple(sorted(overrides.items())),
        stamp,
        str(data_dir()),
        str(config_dir()),
        key_env,
    )
    with _cache_lock:
        if key not in _cache:
            _cache.clear() if len(_cache) > 32 else None
            _cache[key] = (pseudonymiser(project, **overrides), threading.RLock())
        return _cache[key]


class _Overlay(MutableMapping):
    """Reads the base store, writes to a dict: a run that leaves the base untouched."""

    def __init__(self, base: Mapping):
        self.base, self.new = base, {}

    def __getitem__(self, k):
        return self.new[k] if k in self.new else self.base[k]

    def __setitem__(self, k, v):
        self.new[k] = v

    def __delitem__(self, k):
        del self.new[k]

    def __iter__(self) -> Iterator:
        yield from self.base
        yield from (k for k in self.new if k not in self.base)

    def __len__(self) -> int:
        return len(self.base) + sum(1 for k in self.new if k not in self.base)


def _dry(p):
    """A copy of *p* whose table writes go to an overlay: ``(copy, overlay)``. The shared
    pseudonymiser is never modified."""
    from nyms.mapping import MappingStore

    q = copy.copy(p)
    overlay = _Overlay(p.mapping._store)
    q.mapping = MappingStore.overlay_of(p.mapping, overlay)
    q._kept_forms = None  # nor does it note how the text wrote its names
    return q, overlay


def _guard(project: str, call):
    """Run *call*; any failure becomes a :class:`DeidentificationError` naming no text, raised
    outside the ``except`` block so no message that might quote the text rides along."""
    failure = None
    try:
        return call()
    except DeidentificationError as e:
        failure = str(e)
    except Exception as e:
        failure = f"project {project!r}: {type(e).__name__}"
    raise DeidentificationError(failure)


#: What a genitive adds to a token, and what it adds to one that reads as a name.
_GENITIVE_END = re.compile(r"['\u2019]?s$|['\u2019]$", re.IGNORECASE)
_MARKED_GENITIVE = re.compile(r"['\u2019]s?$", re.IGNORECASE)

#: The longest value a typed hint accepts: a name, a handle, an address, not a paragraph.
MAX_TYPED_VALUE_CHARS = 200


def _check_as_type(as_type: str | None, texts: Sequence[str]) -> None:
    """Fail loudly before anything runs when a typed hint names no entity type, or a value is not one short line."""
    if as_type is None:
        return
    from nyms.taxonomy import ENTITY_TYPES

    if as_type not in ENTITY_TYPES:
        raise ValueError(
            f"as_type {as_type!r} is not an entity type; known: {sorted(ENTITY_TYPES)}"
        )
    for t in texts:
        if len(t) > MAX_TYPED_VALUE_CHARS or "\n" in t.strip():
            raise ValueError(
                f"as_type says the whole value is one {as_type}, so it must be one short line "
                f"(at most {MAX_TYPED_VALUE_CHARS} characters), not text"
            )


def _takes_bare_s(token: str) -> bool:
    """Whether *token* with an ``s`` after it is that token still: a delimited one, or the
    words of a strategy. "Hans" is a name, not the genitive of the code name "Han"."""
    from nyms.surrogates import made_of_words

    delimited = not (token[0].isalnum() or token[-1].isalnum())
    return delimited or made_of_words(token)


def _tokens_in(p, value: str, issued: set[str], longest: int) -> tuple[list[str], bool]:
    """The tokens in *value*, and whether it is one of them, in the genitive or not: those
    *issued* (the words of ``keyed-words`` have no shape), and what has the shape of one.
    Looked up, not searched for with the project's detectors: those are compiled anew after
    every new record."""
    from nyms.detect import HASH_TOKEN_RE

    tokens = [m[0] for rx in (p.token_re, HASH_TOKEN_RE) for m in rx.finditer(value)]
    parts = [m.span() for m in re.finditer(r"\w+|[^\w\s]", value)]
    for i, (start, _) in enumerate(parts):
        for _, end in parts[i:]:
            if end - start > longest + 1:
                break
            run = value[start:end]
            if run in issued:
                tokens.append(run)
            elif run[-1] in "sS" and run[:-1] in issued and _takes_bare_s(run[:-1]):
                tokens.append(run[:-1])
    bare = _GENITIVE_END.sub("", value)
    whole = (
        value in tokens
        or _MARKED_GENITIVE.sub("", value) in tokens
        or (bare in tokens and _takes_bare_s(bare))
    )
    return tokens, whole


def _run_typed(texts: Sequence[str], project: str, *, learn: bool, as_type: str):
    """Each text as one declared entity: its surrogate, no detection (surrounding spaces dropped).

    The value enters the table (an overlay under ``learn=False``), so the project's detectors
    know it in every later text. A blank value stays as it is; a value that already is a
    token of the project stays as it is; one that holds a token among other text is refused.
    """
    from nyms.detect import normalise_text

    def call():
        p, lock = _pseudonymiser(project, {})
        with lock:
            q = p if learn else _dry(p)[0]
            out = []
            issued = q.mapping.issued()  # once: a column may hold thousands of values
            longest = max(map(len, issued), default=0)
            for t in texts:
                value = normalise_text(t).strip()
                tokens, whole = _tokens_in(q, value, issued, longest)
                # a genitive written after a token is the token's own ("Alder Brooks")
                if not value or whole:
                    out.append(t)
                # a code name may be a part of a real one ("Eva Green")
                elif any(map(_takes_bare_s, tokens)):
                    raise DeidentificationError(
                        f"project {project!r}: a typed value holds a token of the project among other text"
                    )
                else:
                    surrogate, _ = q.mapping.resolve(as_type, value)
                    issued.add(surrogate)
                    longest = max(longest, len(surrogate))
                    out.append(surrogate)
            return out

    return _guard(project, call)


def _run(texts: Sequence[str], project: str, *, learn: bool, detection: str | None):
    overrides = {"detection": detection} if detection else {}

    def call():
        p, lock = _pseudonymiser(project, overrides)
        with lock:
            q = p if learn else _dry(p)[0]
            return [q.pseudonymise(t).text for t in texts]

    return _guard(project, call)


def _runs_alone(text: str) -> bool:
    """*text* cannot be joined with others: a separator is read in it, or across its end and
    the start of the separator that would follow it (it ends in part of one, nyms#117), so
    the split would cut in the wrong place; or it ends in a lone "\\r", which would read as
    one "\\r\\n" with the separator's line break (nyms#110). Line ends are compared as the
    detectors see them.

    >>> _runs_alone("Hello"), _runs_alone("a" + BATCH_SEPARATOR), _runs_alone("a" + BATCH_SEPARATOR[:-1])
    (False, True, True)
    """
    if text.endswith("\r"):
        return True
    text = text.replace("\r\n", "\n")
    return (text + BATCH_SEPARATOR).find(BATCH_SEPARATOR) != len(text)


def _run_joined(group: Sequence[str], project: str, *, learn: bool, detection):
    """The group joined into one text, run on an overlay; ``None`` if the parts do not come
    back aligned (then nothing was written). Under *learn*, the overlay's new records are
    merged into the table only when aligned and not in conflict with another writer."""
    overrides = {"detection": detection} if detection else {}

    def call():
        p, lock = _pseudonymiser(project, overrides)
        with lock:
            q, overlay = _dry(p)
            result = q.pseudonymise(
                BATCH_SEPARATOR.join(group), parts_at=BATCH_SEPARATOR
            )
            parts = result.text.split(BATCH_SEPARATOR)
            if len(parts) != len(group):
                return None
            # the joined text has mixed line ends: each part gets its own back
            from nyms.detect import uses_crlf

            parts = [
                part.replace("\n", "\r\n") if uses_crlf(given) else part
                for part, given in zip(parts, group)
            ]
            if learn and overlay.new and not p.mapping.merge(overlay.new):
                return None
            (p if learn else q).keep_forms_of_parts(result, group, parts)
            return parts

    return _guard(project, call)


def pseudonymise_text(
    text: str,
    *,
    project: str = "default",
    learn: bool = True,
    detection: str | None = None,
    as_type: str | None = None,
) -> str:
    """*text* with every detected identifier replaced by its surrogate.

    *learn*: write new values to the project's table (``False``: compute the same surrogates
    without writing anything; deterministic only under a keyed strategy). *detection*: this
    call's detection (``"deterministic"`` for no model call), else the project's.

    *as_type* says what the caller already knows: the whole value is one entity of that type
    (``"PERSON"``, ``"ORG"``, ...), as for an author field or a handle. It is replaced by its
    surrogate whatever a detector would make of it, with no detection and no model call, and
    entered in the table, so the same value inside any later text of the project is replaced
    as a known value (a lower-case handle too, if it is distinctive: six characters or more,
    or with a digit or one of ``_.-@``). The value must be one short line, and not hold one of
    the project's own tokens.
    """
    _check_as_type(as_type, [text])
    if as_type is not None:
        return _run_typed([text], project, learn=learn, as_type=as_type)[0]
    return _run([text], project, learn=learn, detection=detection)[0]


def pseudonymise_texts(
    texts: Sequence[str],
    *,
    project: str = "default",
    learn: bool = True,
    detection: str | None = None,
    batch_chars: int = 24000,
    as_type: str | None = None,
) -> list[str]:
    """:func:`pseudonymise_text` for many texts, in order, a model pass costing one call per
    chunk of the joined batch rather than one per text. Texts are joined up to about
    *batch_chars* characters at a time. *as_type*: as for :func:`pseudonymise_text`, for
    every text (a column of authors)."""
    texts = list(texts)
    _check_as_type(as_type, texts)
    if as_type is not None:
        return _run_typed(texts, project, learn=learn, as_type=as_type)
    out: list[str] = []
    group: list[str] = []
    size = 0

    def flush():
        nonlocal group, size
        if not group:
            return
        parts = None
        if len(group) > 1:
            parts = _run_joined(group, project, learn=learn, detection=detection)
        if (
            parts is None
        ):  # one text, or a span crossed a separator, or a writer conflict
            parts = _run(group, project, learn=learn, detection=detection)
        out.extend(parts)
        group, size = [], 0

    for t in texts:
        if _runs_alone(t):
            flush()
            out.extend(_run([t], project, learn=learn, detection=detection))
            continue
        if group and size + len(t) > batch_chars:
            flush()
        group.append(t)
        size += len(t) + len(BATCH_SEPARATOR)
    flush()
    return out


def reidentify_text(text: str, *, project: str = "default") -> str:
    """*text* with the project's surrogates replaced by their originals.

    Tolerant of what models do to tokens (case, lost brackets or ``#``, a genitive after the
    token). Tokens it cannot place stay as they are: list them with :func:`unmatched_tokens`.
    """

    def call():
        p, lock = _pseudonymiser(project, {})
        with lock:
            return p.reidentify(text).text

    return _guard(project, call)


def unmatched_tokens(text: str, *, project: str | None = None) -> list[str]:
    """Surrogate-shaped tokens in *text* (``[PERSON_3]``, ``##EMAIL_ab12cd34ef##``): after
    :func:`reidentify_text`, the ones the project never issued or a model invented. With
    *project*, the shape of that project's strategy counts too (a custom token template)."""
    from nyms.core import _leftover_tokens

    if project is None:
        return _leftover_tokens(text)
    p, lock = _pseudonymiser(project, {})
    return _leftover_tokens(text, p.token_re)


def table(project: str = "default") -> dict[str, str]:
    """The project's ``{surrogate: original}`` table. Sensitive: it is the key to the text."""
    p, lock = _pseudonymiser(project, {})
    with lock:
        return p.mapping.to_dict()


def restore(text: str, table: Mapping[str, str]) -> str:
    """Plain find-and-replace of every surrogate in *table* by its original, longest first,
    in one pass (no replaced text is searched again). No model, no tolerance: what the
    delimited keyed-hash tokens are designed for.

    >>> restore("##PERSON_ab12## met ##PERSON_ab12##s", {"##PERSON_ab12##": "Ada"})
    'Ada met Adas'
    """
    if not table:
        return text
    alt = "|".join(re.escape(k) for k in sorted(table, key=len, reverse=True))
    return re.sub(alt, lambda m: table[m.group(0)], text)


def _version() -> str:
    """``"nyms <version>"``: from the source checkout's ``pyproject.toml`` when there is one
    (an editable install's metadata keeps the version it was installed at), else from the
    installed metadata."""
    from importlib.metadata import PackageNotFoundError, version
    from pathlib import Path

    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    if pyproject.exists():
        m = re.search(r'^version\s*=\s*"([^"]+)"', pyproject.read_text("utf-8"), re.M)
        if m:
            return f"nyms {m.group(1)}"
    try:
        return f"nyms {version('nyms')}"
    except PackageNotFoundError:  # pragma: no cover
        return "nyms"


#: Callers that tag what they stored with the de-identifier read this attribute.
pseudonymise_texts.version = pseudonymise_text.version = _version()
