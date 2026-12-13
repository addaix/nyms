"""Spans: where a detector found something, and how findings are merged and applied.

A :class:`Span` is a half-open character interval ``[start, end)`` over the text as given
(Python ``str`` indexing, so code points, never bytes or tokens), with the entity type the
detector assigned, the matched text, a confidence score in ``[0, 1]`` and the detector's
name. Spans from several detectors overlap, and :func:`resolve_overlaps` decides which
survive: the longer span first, then the higher score, then the earlier one. That order is
a function so it can be tested and replaced.

>>> a = Span(0, 5, 'PERSON', 'Hans ', 0.5, 'heuristic')
>>> b = Span(0, 11, 'PERSON', 'Hans Jensen', 0.9, 'gazetteer')
>>> [s.detector for s in resolve_overlaps([a, b])]
['gazetteer']
>>> apply_replacements('Hans Jensen bor her', [(b, '[PERSON_1]')])
'[PERSON_1] bor her'
"""

from __future__ import annotations

import heapq
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, asdict, replace

from nyms.lexicon import BESIDE_NAMES, BESIDE_ROLES, NAME_TITLES, NEVER_SURNAMES  # noqa: F401  (NAME_TITLES: re-exported)


@dataclass(frozen=True)
class Span:
    """One detected occurrence of an entity in a text."""

    start: int
    end: int
    entity_type: str
    text: str
    score: float = 1.0
    detector: str = ""
    #: The value this span stands for when it differs from the text: a surname mention
    #: ("Jensen") that stands for a known full name ("Rasmus Jensen").
    value: str | None = None

    @property
    def length(self) -> int:
        return self.end - self.start

    def overlaps(self, other: Span) -> bool:
        return self.start < other.end and other.start < self.end

    def contains(self, other: Span) -> bool:
        return self.start <= other.start and other.end <= self.end

    def to_dict(self) -> dict:
        d = asdict(self)
        if d["value"] is None:
            d.pop("value")
        return d


#: Below this score a span is "weak": it never outranks an overlapping strong span, however long.
WEAK_SCORE = 0.6


def default_priority(span: Span) -> tuple:
    """Sort key: strong spans before weak ones, then longer, then higher score, then earlier.

    A long, low-confidence heuristic match must not swallow a short, certain one (a gazetteer
    name inside a capitalised phrase); among spans of the same strength, the longer wins
    (an address over the postcode inside it), then the score (a date over a phone number of
    the same length).
    """
    return (span.score < WEAK_SCORE, -span.length, -span.score, span.start)


#: Entity types whose losing span is cut back to the part outside the winner, not dropped.
#: A name above an address overlaps the address by a line break; dropping the name leaks it.
TRIMMABLE_TYPES = frozenset({"PERSON"})


_WORD = re.compile(r"[^\W\d_]{2,}")


def _is_name_piece(
    text: str, *, not_names: frozenset[str], capitalised: bool = False
) -> bool:
    """A piece worth keeping holds a word of two letters or more that is not in *not_names*.

    Two letters, not three: Ib, Bo and Ek are names. A lone initial ("A.") beside a label is not.
    With ``capitalised``, the word must also start with a capital: beside a name of the same
    type, "chef" is a job title and "Hansen" a surname.
    """
    return any(
        w.casefold() not in not_names and (w[0].isupper() or not capitalised)
        for w in _WORD.findall(text)
    )


#: a word, with its hyphen or apostrophe compounds ("Klager-Quorndal", "O'Brien"): stripped
#: whole or not at all, so a surname is never cut in two
_TOKEN = r"[^\W\d_]+(?:[-'\u2019][^\W\d_]+)*"
_FIRST = re.compile(rf"[\W\d_]+|{_TOKEN}")
_LAST = re.compile(rf"[\W\d_]+\Z|(?<![-'\u2019\w]){_TOKEN}\Z")


_COMPOUND_MARKS = ("-", "'", "\u2019")
#: a single-letter initial ("A.") at the end of the text before a word
_INITIAL_END = re.compile(r"(?<![^\W\d_])[^\W\d_]\.\Z")


def _strip_ends(
    text: str, a: int, b: int, *, not_names: frozenset[str]
) -> tuple[int, int]:
    """``text[a:b]`` without space, punctuation, digits and words of *not_names* at its ends.

    Of *not_names*, a never-name (:data:`~nyms.lexicon.BESIDE_NAMES`) and a role word that is
    never a surname (``CEO``, ``Vedr``) are stripped wherever they stand; any other role word only
    in title position (first on its line, or after punctuation): right after a name word or an
    initial, with only blanks between, it is a surname ("Bo Dommer", "Jane A. Lejer"). A word
    joined to the text around it by a hyphen or an apostrophe is part of a compound a winner
    cut ("Klager-" of "Klager-Quorndal"), and is never stripped.
    """

    def drop(m: re.Match) -> bool:
        word = m.group()
        if not word[0].isalpha():
            return True
        folded = word.casefold()
        if folded not in not_names:
            return False
        if text[m.end() : m.end() + 1] in _COMPOUND_MARKS or (
            m.start() and text[m.start() - 1] in _COMPOUND_MARKS
        ):
            return False
        if folded in BESIDE_NAMES or folded in NEVER_SURNAMES:
            return True
        before = text[: m.start()].rstrip(" \t\xa0")
        return not (before and (before[-1].isalnum() or _INITIAL_END.search(before)))

    while a < b:
        m = _FIRST.match(text, a, b)
        if m and drop(m):
            a = m.end()
            continue
        m = _LAST.search(text, a, b)
        if m and drop(m):
            b = m.start()
            continue
        break
    return a, b


def _touches(piece: tuple[int, int], other: Span, span: Span) -> bool:
    """Whether only non-letters lie, inside *span*, between *piece* and *other* (one name to the eye)."""
    a, b = piece
    lo, hi = (b, other.start) if b <= other.start else (other.end, a)
    gap = span.text[max(lo, span.start) - span.start : max(hi, span.start) - span.start]
    return not any(ch.isalnum() for ch in gap)


def _trim_loser(span: Span, chosen: list[Span]) -> list[Span]:
    """The parts of *span* outside every span in *chosen*, stripped, each holding a name word.

    Titles, greetings and conjunctions are stripped everywhere. A role word ("Advokat",
    "Partner") is stripped only right beside a winner of the same type: that stronger reading
    left it out, while beside an address or a date it may be a surname ("Jane Judge"). Right
    beside a winner of the same type, a part must also start with a capital ("Hansen", not
    "chef").
    """
    near = sorted((c for c in chosen if c.overlaps(span)), key=lambda c: c.start)
    # one sweep in text order: the gaps between the winners, with the winners either side
    pieces, position, left = [], span.start, None
    for c in near:
        if position < c.start:
            pieces.append((position, c.start, left, c))
        if c.end > position:
            position, left = c.end, c
    if position < span.end:
        pieces.append((position, span.end, left, None))
    out = []
    for a, b, *sides in pieces:
        same = [c for c in sides if c and c.entity_type == span.entity_type]
        # never-names first; then role words, if what is left touches a same-type winner
        a, b = _strip_ends(
            span.text, a - span.start, b - span.start, not_names=BESIDE_NAMES
        )
        beside = any(_touches((a + span.start, b + span.start), c, span) for c in same)
        if beside:
            a, b = _strip_ends(span.text, a, b, not_names=BESIDE_ROLES)
        a, b = a + span.start, b + span.start
        beside = any(_touches((a, b), c, span) for c in same)
        text = span.text[a - span.start : b - span.start]
        if not _is_name_piece(text, not_names=BESIDE_NAMES, capitalised=beside):
            continue
        out.append(replace(span, start=a, end=b, text=text, value=None))
    return out


def resolve_overlaps(
    spans: Iterable[Span],
    *,
    priority: Callable[[Span], tuple] = default_priority,
    trim_types: frozenset[str] | set[str] = TRIMMABLE_TYPES,
) -> list[Span]:
    """Keep a non-overlapping subset of *spans*, best first by *priority*, in text order.

    A losing span whose type is in *trim_types* is cut back to the parts outside the winners
    rather than dropped, so a name that runs into an address is still pseudonymised.

    >>> s = [Span(0, 4, 'A', 'aaaa', 0.5), Span(2, 6, 'B', 'bbbb', 0.9), Span(8, 9, 'C', 'c')]
    >>> [x.entity_type for x in resolve_overlaps(s)]
    ['B', 'C']
    >>> p = Span(0, 14, 'PERSON', 'Jane Smith\\nBak', 0.9)
    >>> a = Span(11, 25, 'ADDRESS', 'Baker Street 2', 1.0)
    >>> [(x.entity_type, x.text) for x in resolve_overlaps([p, a])]
    [('PERSON', 'Jane Smith'), ('ADDRESS', 'Baker Street 2')]
    """
    chosen: list[Span] = []
    losers: list[Span] = []
    for span in sorted(spans, key=priority):
        if not any(span.overlaps(c) for c in chosen):
            chosen.append(span)
        elif span.entity_type in trim_types:
            losers.append(span)
    # Second pass: what the losers leave outside the winners. It only ever adds coverage, so
    # a span that won on its own is never lost to a leftover.
    queue = [(priority(loser), n, loser, False) for n, loser in enumerate(losers)]
    heapq.heapify(queue)
    count = len(queue)
    seen: set[tuple[int, int, str]] = set()
    while queue:
        _, _, piece, trimmed = heapq.heappop(queue)
        key = (piece.start, piece.end, piece.entity_type)
        if key in seen:  # many losers leave the same piece: settle it once
            continue
        seen.add(key)
        blocking = [c for c in chosen if c.overlaps(piece)]
        # a stronger reading of the same name replaces the weaker one it covers
        replaced = [
            c
            for c in blocking
            if c.entity_type == piece.entity_type
            and piece.contains(c)
            and piece.score > c.score
        ]
        hard = [c for c in blocking if c not in replaced]
        if not hard:
            chosen = [c for c in chosen if c not in replaced] + [piece]
            continue
        # ... and a trimmed piece lends its score to a weaker one that covers it: stripped of a role word
        # ("Line" of "Line Partner H. C."), it no longer covers "Line Partner", which a later
        # score threshold would otherwise drop, leaving the name in clear
        cover = [
            c
            for c in hard
            if c.entity_type == piece.entity_type
            and c.contains(piece)
            and piece.score > c.score
        ]
        if cover and trimmed:
            chosen = [c for c in chosen if c not in cover] + [
                replace(c, score=piece.score) for c in cover
            ]
            continue
        for rest in _trim_loser(piece, hard):  # always shorter than *piece*: this ends
            heapq.heappush(queue, (priority(rest), count, rest, True))
            count += 1
    return sorted(chosen, key=lambda s: s.start)


def apply_replacements(text: str, replacements: Iterable[tuple[Span, str]]) -> str:
    """Rebuild *text* with each span replaced by its string. Spans must not overlap.

    >>> apply_replacements('a b c', [(Span(2, 3, 'X', 'b'), 'B')])
    'a B c'
    """
    out: list[str] = []
    pos = 0
    for span, new in sorted(replacements, key=lambda t: t[0].start):
        if span.start < pos:
            raise ValueError(f"overlapping replacement at {span.start}")
        out.append(text[pos : span.start])
        out.append(new)
        pos = span.end
    out.append(text[pos:])
    return "".join(out)
