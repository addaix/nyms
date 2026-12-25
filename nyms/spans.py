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
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterable
from dataclasses import dataclass, asdict, replace

from nyms.lexicon import (
    BESIDE_NAMES,
    NAME_TITLES,
    NOBODYS_COMPONENTS,
    MONTHS_AS_NAMES,
    NOT_NAMES,
    PARTICLES,
)  # noqa: F401  (BESIDE_NAMES, NAME_TITLES: re-exported)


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
    type, "chef" is a job title and "Hansen" a surname. Particles alone ("von", when an
    address took "Lund 12") are no name.
    """
    if text.split() and all(w in PARTICLES for w in text.split()):
        return False
    return any(
        w.casefold() not in not_names and (w[0].isupper() or not capitalised)
        for w in _WORD.findall(text)
    )


_FIRST = re.compile(r"[\W\d_]+|[^\W\d_]+")
_LAST = re.compile(r"[\W\d_]+\Z|[^\W\d_]+\Z")


def _strip_ends(
    text: str, a: int, b: int, *, not_names: frozenset[str] = NOT_NAMES
) -> tuple[int, int]:
    """``text[a:b]`` without space, punctuation, digits and words of *not_names* at its ends.

    Words are split at hyphens and apostrophes, as on main: what is left of "Ek-Fru" is "Ek",
    the name a later lone "Ek" is matched with. Role words that are sometimes surnames
    ("Dommer", "Partner", "Klager" of "Klager-Quorndal") are not in *not_names*: told apart
    from a surname only by their context, they stay (a role word stored as a name is a wrong
    placeholder; a surname left in clear is a leak).
    """

    def drop(m: re.Match, words: frozenset[str]) -> bool:
        word = m.group()
        return not word[0].isalpha() or word.casefold() in words

    # a title is written before a name, never after it: once a label has gone from the end,
    # a title-word left there ("Åse Herr" of "Åse Herr CEO") is a surname, and stays
    end_words = not_names
    while a < b:
        m = _FIRST.match(text, a, b)
        if m and drop(m, not_names):
            a = m.end()
            continue
        m = _LAST.search(text, a, b)
        if m and drop(m, end_words):
            if m.group()[0].isalpha() and m.group().casefold() not in BESIDE_NAMES:
                end_words = not_names - BESIDE_NAMES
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


_GENITIVE = re.compile(r"['\u2019]?[sS](?![^\W\d_])")


def _beside_names(span: Span, winners: list[Span]) -> list[Span]:
    """What the names among *winners* leave of the address *span*, where that is a street
    or a town still, with a word and a number: "Skovvej 5" of "Lund Skovvej 5" beside "Zorb
    Lund", or of "Skovvej 5, 4300", then "Christian Lund" on the next line. Not a number
    alone: stored as a value, it would be hidden wherever it stands."""
    names = [w for w in winners if w.entity_type == "PERSON"]
    if not names:
        return []
    # "Ny Vestergade" of "Berg Ny Vestergade": an address that never had a number
    no_number = not any(c.isdigit() for c in span.text)
    out, start = [], span.start
    for end, after in [(n.start, n.end) for n in names] + [(span.end, span.end)]:
        text = span.text[start - span.start : max(end, start) - span.start]
        a = start + len(text) - len(text := text.lstrip(" \t\r\n\xa0\u2009\u202f,.-"))
        text = text.rstrip(" \t\r\n\xa0\u2009\u202f,-")
        if _WORD.search(text.split(",")[0]) and (
            no_number or any(c.isdigit() for c in text)
        ):
            out.append(replace(span, start=a, end=a + len(text), text=text, value=None))
        start = max(start, after)
    return out


def _trim_loser(
    span: Span, chosen: list[Span], *, not_names: frozenset[str] = NOT_NAMES
) -> list[Span]:
    """The parts of *span* outside every span in *chosen*, stripped, each holding a name word.

    Titles, greetings, conjunctions and labels that are never names (``CEO``, ``Vedr``) are
    stripped from its ends. Right beside a winner of the same type, a part must also start with
    a capital ("Hansen", not "chef").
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
        # "s Kontrakt" of "Zerlinda Quists Kontrakt": the genitive is the name's before it
        if sides[0] in same and (s := _GENITIVE.match(span.text, a - span.start)):
            a = min(s.end() + span.start, b)
        a, b = _strip_ends(
            span.text, a - span.start, b - span.start, not_names=not_names
        )
        a, b = a + span.start, b + span.start
        beside = any(_touches((a, b), c, span) for c in same)
        text = span.text[a - span.start : b - span.start]
        joined = span.text[b - span.start : b - span.start + 1] == "-"  # "June-Marie"
        if text in MONTHS_AS_NAMES and not joined:
            continue  # "June" beside "Mette van den Berg": the month in every other text
        if not _is_name_piece(text, not_names=not_names, capitalised=beside):
            continue
        out.append(replace(span, start=a, end=b, text=text, value=None))
    return out


class _Disjoint:
    """Spans that never overlap one another, sorted by ``(start, end)``, with an overlap query
    in logarithmic time plus the hits: sorted so, their ends are sorted too (two spans with
    ``a.start <= b.start`` and ``a.end > b.end`` would overlap), so the spans that overlap
    ``[a, b)`` are a run that ends just before the first start at or after ``b``. Replaces the
    scan of every winner for every span: ``resolve_overlaps`` on a dense 300,000-character
    text went from 20.6 s to 0.14 s (nyms#91).
    """

    def __init__(self) -> None:
        self._keys: list[tuple[int, int]] = []
        self._spans: list[Span] = []

    def __iter__(self):
        return iter(self._spans)

    def overlapping(self, span: Span) -> list[Span]:
        """The spans here that overlap *span* (:meth:`Span.overlaps`), in text order."""
        i = bisect_left(self._keys, (span.end, -1))  # every start before span.end
        hits = []
        while i > 0 and self._keys[i - 1][1] > span.start:
            i -= 1
            if self._spans[i].overlaps(span):
                hits.append(self._spans[i])
        return hits[::-1]

    def add(self, span: Span) -> None:
        i = bisect_left(self._keys, (span.start, span.end))
        self._keys.insert(i, (span.start, span.end))
        self._spans.insert(i, span)

    def remove(self, span: Span) -> None:
        """Remove every span here equal to *span*."""
        i = bisect_left(self._keys, (span.start, span.end))
        while i < len(self._keys) and self._keys[i] == (span.start, span.end):
            if self._spans[i] == span:
                del self._keys[i], self._spans[i]
            else:
                i += 1


def resolve_overlaps(
    spans: Iterable[Span],
    *,
    priority: Callable[[Span], tuple] = default_priority,
    trim_types: frozenset[str] | set[str] = TRIMMABLE_TYPES,
    not_names: frozenset[str] = NOT_NAMES,
    nobodys: frozenset[str] = NOBODYS_COMPONENTS,
) -> list[Span]:
    """Keep a non-overlapping subset of *spans*, best first by *priority*, in text order.

    A losing span whose type is in *trim_types* is cut back to the parts outside the winners
    rather than dropped, so a name that runs into an address is still pseudonymised. The
    words of *not_names* (casefolded) are stripped from the ends of what is left, and a piece
    of a name that is only words of *nobodys* (a job: "Konsulent") is no one's.

    >>> s = [Span(0, 4, 'A', 'aaaa', 0.5), Span(2, 6, 'B', 'bbbb', 0.9), Span(8, 9, 'C', 'c')]
    >>> [x.entity_type for x in resolve_overlaps(s)]
    ['B', 'C']
    >>> p = Span(0, 14, 'PERSON', 'Jane Smith\\nBak', 0.9)
    >>> a = Span(11, 25, 'ADDRESS', 'Baker Street 2', 1.0)
    >>> [(x.entity_type, x.text) for x in resolve_overlaps([p, a])]
    [('PERSON', 'Jane Smith'), ('ADDRESS', 'Baker Street 2')]
    """
    chosen = _Disjoint()
    losers: list[Span] = []
    addresses: list[Span] = []
    # a span of no characters replaces nothing (and its place among spans that start where
    # it stands would be arbitrary)
    for span in sorted((s for s in spans if s.end > s.start), key=priority):
        if not chosen.overlapping(span):
            chosen.add(span)
        elif span.entity_type in trim_types:
            losers.append(span)
        elif span.entity_type == "ADDRESS":
            addresses.append(span)
    for span in addresses:
        won = [c for c in chosen.overlapping(span) if priority(c) < priority(span)]
        for rest in _beside_names(span, won):
            # it takes in its postcode, and ends before what it only runs into ("Skovvej" of
            # "Skovvej 2200" beside "2200 København N")
            others = [
                c
                for c in chosen.overlapping(rest)
                if not (rest.contains(c) and priority(rest) < priority(c))
            ]
            if others:
                end = min(c.start for c in others)
                text = rest.text[: max(0, end - rest.start)].rstrip(
                    " \t\r\n\xa0\u2009\u202f,-"
                )
                if not _WORD.search(text):
                    continue
                rest = replace(rest, end=rest.start + len(text), text=text)
            for c in chosen.overlapping(rest):
                chosen.remove(c)
            chosen.add(rest)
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
        blocking = chosen.overlapping(piece)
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
            for c in replaced:
                chosen.remove(c)
            chosen.add(piece)
            continue
        # ... and a trimmed piece lends its score to a weaker one that covers it: stripped of
        # a label ("Hr. Kim Kasserer" of "Hr. Kim Kasserer CEO"), it lies inside a weaker
        # reading of the same name, which a later score threshold would otherwise drop,
        # leaving the name in clear
        cover = [
            c
            for c in hard
            if c.entity_type == piece.entity_type
            and c.contains(piece)
            and piece.score > c.score
        ]
        if cover and trimmed:
            for c in cover:
                chosen.remove(c)
                chosen.add(replace(c, score=piece.score))
            continue
        for rest in _trim_loser(
            piece, hard, not_names=not_names
        ):  # always shorter than *piece*: this ends
            if rest.entity_type == "PERSON" and all(
                w in nobodys for w in rest.text.casefold().split()
            ):
                continue
            heapq.heappush(queue, (priority(rest), count, rest, True))
            count += 1
    return list(chosen)


class Offsets:
    """Where things stand before and after *replacements* (disjoint spans of a text, each
    with what is written there) are made: the one place that adds up what each one shifts.

    >>> bo, holm = Span(0, 2, 'PERSON', 'Bo'), Span(6, 10, 'PERSON', 'Holm')
    >>> made = Offsets([(holm, '[PERSON_2]'), (bo, '[PERSON_1]')])  # of "Bo og Holm kom"
    >>> [(span.text, start, end) for span, _, start, end in made.written]
    [('Bo', 0, 10), ('Holm', 14, 24)]
    >>> made.after(11, 14), made.before(25, 28)  # "kom", in the new text and back
    ((25, 28), (11, 14))
    >>> made.before(12, 16) is None  # it touches what was written
    True
    """

    def __init__(self, replacements: Iterable[tuple[Span, str]]):
        #: ``(span, new, start, end)`` of each, in the order of the text: *new* stands at
        #: ``[start, end)`` of the text once all are made.
        self.written: list[tuple[Span, str, int, int]] = []
        self._shifts = [0]  # after so many of them
        for span, new in sorted(replacements, key=lambda r: (r[0].start, r[0].end)):
            start = span.start + self._shifts[-1]
            self.written.append((span, new, start, start + len(new)))
            self._shifts.append(self._shifts[-1] + len(new) - span.length)
        self._old_ends = [span.end for span, *_ in self.written]
        self._new_starts = [start for *_, start, _ in self.written]

    def after(self, start: int, end: int) -> tuple[int, int]:
        """Where ``[start, end)`` of the text before stands in the text after, with what an
        empty span at *end* inserts there."""
        return (
            start + self._shifts[bisect_right(self._old_ends, start)],
            end + self._shifts[bisect_right(self._old_ends, end)],
        )

    def before(self, start: int, end: int) -> tuple[int, int] | None:
        """Where ``[start, end)`` of the text after stood in the text before; ``None`` when
        it touches something that was written, or a place where a text was removed."""
        i = bisect_left(self._new_starts, start)
        if i and start < self.written[i - 1][3]:
            return None
        if i < len(self.written) and self._new_starts[i] < end:
            return None
        return start - self._shifts[i], end - self._shifts[i]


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
