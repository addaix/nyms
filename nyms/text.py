"""The fleet-facing functions: text in, text out, one function per direction.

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

import re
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


def _pseudonymiser(project: str, overrides: dict):
    """One set-up pseudonymiser per project and overrides, rebuilt when the settings change."""
    from nyms.settings import pseudonymiser, settings_path

    path = settings_path(project)
    stamp = path.stat().st_mtime_ns if path.exists() else None
    key = (project, tuple(sorted(overrides.items())), stamp)
    if key not in _cache:
        _cache.clear() if len(_cache) > 32 else None
        _cache[key] = pseudonymiser(project, **overrides)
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


def _run(texts: Sequence[str], project: str, *, learn: bool, detection: str | None):
    overrides = {"detection": detection} if detection else {}
    try:
        p = _pseudonymiser(project, overrides)
        if learn:
            return [p.pseudonymise(t).text for t in texts]
        from nyms.mapping import MappingStore

        real = p.mapping
        p.mapping = MappingStore(_Overlay(real._store), strategy=real.strategy)
        try:
            return [p.pseudonymise(t).text for t in texts]
        finally:
            p.mapping = real
    except DeidentificationError:
        raise
    except Exception as e:
        raise DeidentificationError(
            f"pseudonymising for project {project!r} failed ({type(e).__name__})"
        ) from None


def pseudonymise_text(
    text: str,
    *,
    project: str = "default",
    learn: bool = True,
    detection: str | None = None,
) -> str:
    """*text* with every detected identifier replaced by its surrogate.

    *learn*: write new values to the project's table (``False``: compute the same surrogates
    without writing anything; deterministic only under a keyed strategy). *detection*: this
    call's detection (``"deterministic"`` for no model call), else the project's.
    """
    return _run([text], project, learn=learn, detection=detection)[0]


def pseudonymise_texts(
    texts: Sequence[str],
    *,
    project: str = "default",
    learn: bool = True,
    detection: str | None = None,
    batch_chars: int = 24000,
) -> list[str]:
    """:func:`pseudonymise_text` for many texts, in order, a model pass costing one call per
    chunk of the joined batch rather than one per text. Texts are joined up to about
    *batch_chars* characters at a time."""
    texts = list(texts)
    out: list[str] = []
    group: list[str] = []
    size = 0

    def flush():
        nonlocal group, size
        if not group:
            return
        if len(group) == 1:
            out.extend(_run(group, project, learn=learn, detection=detection))
        else:
            joined = _run(
                [BATCH_SEPARATOR.join(group)], project, learn=learn, detection=detection
            )[0]
            parts = joined.split(BATCH_SEPARATOR)
            if len(parts) != len(group):  # a detector crossed a separator: one by one
                parts = _run(group, project, learn=learn, detection=detection)
            out.extend(parts)
        group, size = [], 0

    for t in texts:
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
    try:
        return _pseudonymiser(project, {}).reidentify(text).text
    except Exception as e:
        raise DeidentificationError(
            f"re-identifying for project {project!r} failed ({type(e).__name__})"
        ) from None


def unmatched_tokens(text: str) -> list[str]:
    """Surrogate-shaped tokens in *text* (``[PERSON_3]``, ``##EMAIL_ab12cd34ef##``): after
    :func:`reidentify_text`, the ones the project never issued or a model invented."""
    from nyms.core import _leftover_tokens

    return _leftover_tokens(text)


def table(project: str = "default") -> dict[str, str]:
    """The project's ``{surrogate: original}`` table. Sensitive: it is the key to the text."""
    return _pseudonymiser(project, {}).mapping.to_dict()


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
