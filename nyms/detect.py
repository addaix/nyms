"""Deterministic detectors: regular expressions, checksums and gazetteers, no model.

This is the pre-AI pass. Each :class:`Detector` is a compiled pattern plus an optional
validator (a checksum, a calendar check, a stop list) and optional context words that raise
the score when they appear shortly before the match. Any callable ``text -> Iterable[Span]``
is a detector (:class:`DetectorLike`); :class:`Detector` is the regex-backed one this module
ships. A set of them is run by :func:`detect_raw`; :func:`detect` also resolves overlaps.

Design notes, with the research behind them (``docs/research/detection-libraries-and-methods.md``):

- The Danish CPR modulus-11 check is **not a gate**: numbers issued since 1 October 2007 need
  not pass it. A passing check raises the score; a failing one does not drop the match.
- A bare eight-digit number is ambiguous between a Danish phone number and a CVR number. Both
  detectors match it at a low score; the CVR checksum and context words ("CVR", "tlf.")
  decide, and :func:`nyms.spans.resolve_overlaps` keeps the better one.
- Recall over precision: a missed identifier leaks, a redundant replacement only costs
  readability. The capitalised-sequence name heuristic therefore exists, at a low score, and
  the policy threshold decides whether it acts.
- Letters are the Latin letters of Unicode's Basic Latin, Latin-1 Supplement and Latin
  Extended-A and B blocks, upper and lower case as Unicode classifies them, so Danish, Polish,
  Turkish and Spanish names are all names. Text is NFC-normalised by the facade before
  detection, so a decomposed ``ø`` is the same letter as a composed one.
- Credential patterns follow the design of ``openloops.egress`` (vendor prefixes first, one
  heuristic rule last).

>>> spans = detect("Ring til Rasmus Jensen på 12 34 56 78, CPR 010190-1234.")
>>> [(s.entity_type, s.text) for s in spans]
[('PERSON', 'Rasmus Jensen'), ('PHONE', '12 34 56 78'), ('CPR', '010190-1234')]
"""

from __future__ import annotations

import re
import unicodedata
from contextvars import ContextVar
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field, replace
from functools import lru_cache
from importlib import resources
from typing import Protocol, runtime_checkable

from nyms.lexicon import (
    ASSOCIATION_ENDINGS,
    BESIDE_NAMES,
    CONJUNCTIONS,
    FORM_WORDS,
    NOT_NAMES,
    JOB_WORDS,
    LABEL_HEADS,
    LABELLED_NAME_DETECTOR,
    LISTED_SURNAME_DETECTOR,
    NOBODYS_COMPONENTS,
    NOBODYS_NAMES,
    NOT_GIVEN_NAMES,
    ORGANISATION_ENDINGS,
    PRONOUNS,
    ROLE_NOUNS,
    ROLE_SURNAMES,
    STATUS_WORDS,
    SURNAME_JOB_WORDS,
    fold_apostrophes,
    name_words,
    MONTHS_AS_NAMES,
)
from nyms.spans import WEAK_SCORE, Span, default_priority, resolve_overlaps
from nyms.taxonomy import SURROGATE_TYPE

Validator = Callable[[re.Match], "float | bool | None"]

CONTEXT_WINDOW = 40  # characters before the match in which a context word counts
CONTEXT_BOOST = 0.3
#: from this score on, a reading of a name stands before one from the name's place: the
#: threshold a policy starts with (:data:`nyms.policy.DEFAULT_MIN_SCORE`)
PLACED_NAME_YIELDS_TO = 0.5


@runtime_checkable
class DetectorLike(Protocol):
    """Anything that turns text into spans. ``name`` and ``entity_type`` are optional."""

    def __call__(self, text: str) -> Iterable[Span]: ...


def detector_name(detector) -> str:
    """The name a detector reports under: its ``name`` attribute, else its function name."""
    return (
        getattr(detector, "name", None)
        or getattr(detector, "__name__", None)
        or type(detector).__name__
    )


def detector_entity_type(detector) -> str | None:
    """The single entity type a detector emits, when it declares one (regex detectors do)."""
    return getattr(detector, "entity_type", None)


@dataclass(frozen=True)
class Detector:
    """A regex detector with an optional validator and context words.

    ``validate(match)`` may return ``False`` (drop), ``True``/``None`` (keep the base
    score) or a float (use it as the score). ``group`` picks the capture group that is
    the span (the whole match by default). ``value_of(match)`` may name the canonical value
    the span stands for when it differs from the matched text.
    """

    name: str
    entity_type: str
    pattern: re.Pattern
    score: float = 1.0
    validate: Validator | None = None
    group: int | str = 0
    context: tuple[str, ...] = field(default_factory=tuple)
    value_of: Callable[[re.Match], str | None] | None = None

    def __call__(self, text: str) -> Iterator[Span]:
        ctx = _context_re(self.context) if self.context else None
        for m in self._matches(text):
            score = self.score
            if self.validate is not None:
                v = self.validate(m)
                if v is False:
                    continue
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    score = float(v)
            start, end = m.span(self.group)
            if start == end:
                continue
            if ctx is not None and ctx.search(
                text[max(0, start - CONTEXT_WINDOW) : start]
            ):
                score = min(1.0, score + CONTEXT_BOOST)
            value = self.value_of(m) if self.value_of is not None else None
            yield Span(
                start,
                end,
                self.entity_type,
                text[start:end],
                round(score, 3),
                self.name,
                value,
            )

    def _matches(self, text: str) -> Iterable[re.Match]:
        return self.pattern.finditer(text)


@dataclass(frozen=True)
class LineRestartingDetector(Detector):
    """A regex detector that goes on from the line break inside a match, not from its end:
    what opens the next line is found in full too, whatever the match took of it.

    >>> d = gazetteer_detector(["Mette", "Peter"])
    >>> [s.text for s in d("Mette Holm\\nPeter Bech Krogh ringede")]
    ['Mette Holm\\nPeter Bech', 'Peter Bech Krogh']
    """

    def _matches(self, text: str) -> Iterator[re.Match]:
        at = 0
        while m := self.pattern.search(text, at):
            yield m
            line_end = text.find("\n", *m.span(self.group))
            at = m.end() if line_end < 0 else line_end + 1


@dataclass(frozen=True)
class OverlappingDetector(Detector):
    """A regex detector whose *pattern* is a lookahead read from every start (its span in
    a named group), so candidates may overlap: a number whose first digits another span
    takes ("Nørregade 14 23 45 67 89": the house number) is still found from a later
    start. A candidate inside another is dropped: it is not a second value but a piece of
    the first ("12 34 56 78" of "+45 12 34 56 78", which an allow-list may keep whole).

    >>> d = next(d for d in default_detectors() if d.name == "dk_phone")
    >>> [s.text for s in d("Nørregade 14 23 45 67 89")]
    ['14 23 45 67', '23 45 67 89']
    >>> [s.text for s in d("+45 12 34 56 78")]
    ['+45 12 34 56 78']
    """

    #: The same span read left to right without overlaps (its span in the same named
    #: group), whose candidates are merged in: a number right after another one
    #: ("23 45 67 89-34 56 78 90") is one the overlapping read may not start inside.
    plain: re.Pattern | None = None

    def __call__(self, text: str) -> Iterator[Span]:
        spans = list(super().__call__(text))
        if self.plain is not None:
            spans += Detector.__call__(replace(self, pattern=self.plain), text)
        reach = -1
        for span in sorted(set(spans), key=lambda s: (s.start, -s.end)):
            if span.end <= reach:
                continue
            reach = span.end
            yield span


@dataclass(frozen=True)
class LeftExtendedDetector(Detector):
    """A regex detector whose *pattern* finds an anchor (``@example.dk``) and whose span is
    extended to the left over the characters *left* matches, never into the previous span:
    one pass, linear in the text, where a pattern that may start anywhere in a long run of
    such characters is tried at every position of it (quadratic, nyms#110)."""

    left: re.Pattern = re.compile(r"[\w.+-]")

    def __post_init__(self):
        if self.validate or self.context or self.value_of or self.group:
            raise ValueError(
                f"{type(self).__name__} {self.name!r} reads no validate, context, "
                "value_of or group: its span is the anchor extended to the left"
            )

    def __call__(self, text: str) -> Iterator[Span]:
        prev = 0
        for m in self.pattern.finditer(text):
            start = m.start()
            while start > prev and self.left.match(text, start - 1):
                start -= 1
            if start == m.start():  # nothing before the anchor
                continue
            prev = m.end()
            yield Span(
                start, prev, self.entity_type, text[start:prev], self.score, self.name
            )


@lru_cache(maxsize=None)
def _context_re(words: tuple[str, ...]) -> re.Pattern:
    return re.compile(
        r"(?i)(?<![\w])(?:" + "|".join(re.escape(w) for w in words) + r")"
    )


def uses_crlf(text: str) -> bool:
    """Every line break of *text* is ``\\r\\n`` (and there is one): the output is given the
    same line ends (nyms#87). Mixed line ends are not restored: the output has ``\\n``.

    >>> uses_crlf("a\\r\\nb\\r\\n"), uses_crlf("a\\nb"), uses_crlf("a\\r\\nb\\nc"), uses_crlf("ab")
    (True, False, False, False)
    """
    return "\r\n" in text and "\n" not in text.replace("\r\n", "")


def normalise_text(text: str) -> str:
    """NFC normalisation and CRLF to LF: the form every detector sees.

    >>> normalise_text('o\\u0308') == '\\u00f6'
    True
    """
    return unicodedata.normalize("NFC", text).replace("\r\n", "\n")


def detect_raw(
    text: str,
    detectors: Iterable[DetectorLike] | None = None,
    *,
    phones: Iterable[DetectorLike] | None = None,
) -> list[Span]:
    """Run *detectors* (default: :func:`default_detectors`); every span, overlaps included.

    A date inside a four-pair phone shape ("12.03.24.56") gives way when a phone detector
    of the same pass puts a phone on that shape. *phones* names those detectors (default:
    the regex ``PHONE`` detectors among *detectors*), so a set without one keeps the date
    and its digits are still replaced. Their spans are worked out once per pass and
    forgotten when it ends: no text outlives the call (nyms#133). A date that gave way to
    one of *phones* that is not among *detectors* (it stands in for a detector that may
    find phones) where no detector then found anything is reported as that phone: its
    digits are never left out of both (nyms#135).
    A context copied during the pass (an asyncio task a detector starts) holds them
    until it ends.

    A name that runs on into a number or a street, and a street that runs up into the name
    above it, are cut where one ends (:func:`_end_names`)."""
    detectors = list(default_detectors() if detectors is None else detectors)
    readers = phone_readers(detectors) if phones is None else tuple(phones)
    token = _PHONE_PASS.set((readers, {}))
    try:
        found: list[Span] = []
        for d in detectors:
            found.extend(d(text))
        found.extend(_unclaimed_phones(text, detectors, readers, found))
        ended = [_with_initials_above(s, text) for s in _end_names(found, text)]
        ended = _number_after_name(ended, text)
        placed = _placed_names_last([_without_genitive(s) for s in ended])
        return lone_surnames_last(placed)
    finally:
        _PHONE_PASS.reset(token)


def _unclaimed_phones(
    text: str,
    detectors: list[DetectorLike],
    readers: tuple[DetectorLike, ...],
    found: list[Span],
) -> list[Span]:
    """The phones of the *readers* that are not among *detectors*, where a date gave way to
    one and nothing in *found* covers any of it (see :func:`detect_raw`)."""
    running = {id(d) for d in detectors}
    stand_ins = [d for d in readers if id(d) not in running]
    dates = [d for d in detectors if isinstance(d, _DateDetector)]
    if not stand_ins or not dates:
        return []
    phones = [s for d in stand_ins for s in d(text)]
    if not phones:
        return []
    token = _PHONE_PASS.set((tuple(d for d in readers if id(d) in running), {}))
    try:
        read_alone = [s for d in dates for s in d(text)]
    finally:
        _PHONE_PASS.reset(token)
    seen = {(s.start, s.end) for s in found if s.entity_type == "DATE"}
    lost = _touching([s for s in read_alone if (s.start, s.end) not in seen])
    taken = _touching(found)
    return [
        p
        for p in phones
        if not taken(p.start, p.end)
        and any(p.contains(s) for s in lost(p.start, p.end))
    ]


def _touching(spans: list[Span]):
    """A function giving the spans of *spans* that overlap a range (a bisection, not a scan)."""
    ordered = sorted(spans, key=lambda s: s.start)
    starts = [s.start for s in ordered]
    longest = max((s.length for s in ordered), default=0)

    def touching(start: int, end: int) -> list[Span]:
        near = ordered[bisect_left(starts, start - longest) : bisect_left(starts, end)]
        return [s for s in near if s.end > start]

    return touching


def _placed_names_last(found: list[Span]) -> list[Span]:
    """*found* without the names read from their place (:mod:`nyms.labelled`) that another
    reading strong enough to act covers: what it makes of the lines below stands as it is."""
    if not any(s.detector == LABELLED_NAME_DETECTOR for s in found):
        return found
    others = [
        s
        for s in found
        if s.entity_type == "PERSON"
        and s.detector != LABELLED_NAME_DETECTOR
        and s.score >= PLACED_NAME_YIELDS_TO
    ]
    near = _touching(others)
    return [
        s
        for s in found
        if s.detector != LABELLED_NAME_DETECTOR
        or not any(o.contains(s) for o in near(s.start, s.end))
    ]


def lone_surnames_last(
    found: list[Span],
    accepts: Callable[[Span], bool] = lambda s: s.score >= PLACED_NAME_YIELDS_TO,
) -> list[Span]:
    """*found* without the surnames read alone (:func:`_listed_surname`) that belong to a
    longer name, there or elsewhere in the text: "Jensens" after "Jan Jensen" is that Jan's,
    which what the project knows says (:func:`known_value_detectors`). The names that count
    are those that *accepts* takes."""
    if not any(s.detector == LISTED_SURNAME_DETECTOR for s in found):
        return found
    names = {
        (s.value or s.text).casefold()
        for s in found
        if s.entity_type == "PERSON"
        and s.detector != LISTED_SURNAME_DETECTOR
        and not is_joined_name(
            s.value or s.text
        )  # "Doktor-Jensen" hides no lone "Jensen"
        and accepts(s)
    }
    surnames = {w for name in names for w in re.split(r"[\s\-]+", name)[1:]}
    return [
        s
        for s in found
        if s.detector != LISTED_SURNAME_DETECTOR or s.text.casefold() not in surnames
    ]


def is_listed_surname(name: str) -> bool:
    """Whether *name* is a common surname (:func:`bundled_surnames`) with no first name.

    >>> [is_listed_surname(n) for n in ("Jensen", "A.B. Jensen", "Jensens", "Mette Jensen")]
    [True, True, False, False]
    """
    return _INITIALS_OPEN.sub("", name).casefold() in bundled_surnames()


#: The initials a name opens with: "A.B. " of "A.B. Jensen".
_INITIALS_OPEN = re.compile(r"\A(?:\w\.\s?)+")


def _without_genitive(span: Span) -> Span:
    """*span* without the genitive of a listed surname with no first name ("Hr. Jensens
    bil"): stored with it, the name would lose it when "Jensen" is read later."""
    if span.entity_type != "PERSON" or span.value or span.text[-1:] not in ("s", "S"):
        return span
    stem = span.text[:-1].rstrip("'\u2019")
    if not is_listed_surname(stem):
        return span
    return replace(span, end=span.start + len(stem), text=stem)


def _initials_of(initials: list[str], given: list[str]) -> bool:
    """Whether *initials* are those of the names *given*: the first of them first."""
    letters = [w[0] for w in given]
    return initials[0] == letters[0] and set(initials) <= set(letters)


def _ends_a_name(amount: Span, text: str, names_at, others: Iterable[Span]) -> bool:
    """Whether the names that run into *amount* end before it: it opens with its currency
    and is an amount in full. "NOK 010190-1234" is a surname and a CPR number, and after a
    single word, or before one or two digits, "NOK" may be a surname, so the name keeps it
    (nyms#179)."""
    if not _AMOUNT_AFTER_NAME.match(text, amount.start):
        return False
    if any(o.entity_type != "AMOUNT" and o.overlaps(amount) for o in others):
        return False
    if amount.text[:3] not in ("NOK", "SEK"):
        return True
    if sum(c.isdigit() for c in amount.text) < 3:  # "Mette Holm Nok 12 år"
        return False
    if re.match(r"\D*0\d", amount.text):  # "Mette Holm Nok 010190"
        return False
    return all(
        len(text[n.start : amount.start].split()) > 1
        for n in names_at(amount.start, amount.start + 1)
    )


def _end_names(found: list[Span], text: str) -> list[Span]:
    """*found* with the names ended where something else begins. The longer of two spans that
    overlap wins whole, and what the loser alone covered would stay in clear: here each keeps
    its own words, so neither has to lose (nyms#154, nyms#155):

    - a VAT number or IBAN: "Anne Berg DK 10150817" is a name, then ``DK 10150817``;
    - an amount that opens with its currency: "Mette Holm EUR 12,50" is a name, then
      ``EUR 12,50`` (nyms#179);
    - a street after a particle: "Anne da Vestergade 12" is Anne, then a street;
    - the street on the next line, whichever of the two ran into the other;
    - the same first name again on the next line: "Dear Mette Jensen", then the address
      block's "Mette Jensen", is a name twice;
    - a line that opens with a full name, below another name (:func:`_cut_above_names`);
    - a line of its own below a name (:func:`_line_by_line`).

    A company that ran up into the town of the address above it starts at its own line.

    >>> t = "Anne Berg DK 10150817"
    >>> [(s.entity_type, s.text) for s in detect(t)]
    [('PERSON', 'Anne Berg'), ('CVR', 'DK 10150817')]
    """
    # where a line ends with a full name someone declared
    declared = sorted(
        {
            s.end
            for s in found
            if s.detector == "known_names"
            and " " in s.text
            and text[s.end : s.end + 1] == "\n"
        }
    )
    opened = _names_that_open_lines(found, text)
    to_line_end = _line_reader(found, text)
    found = [
        _without_label(part)
        for whole in _true_postcodes(found, text)
        for s in _cut_below_declared(whole, declared, text)
        for cut in _above_row_label(s, text)
        for one in _cut_above_names(cut, opened, text)
        for part in _line_by_line(to_line_end(one), text)
    ]
    found = [_as_on_one_line(s, text) for s in found]
    # beside the surname, not instead of it: one inside a company nothing hides ("M. Holm" on
    # the line above it) still has to be found there
    found += [longer for s in found if (longer := _with_initials(s, text))]
    # a weak name gives way to any of them as it is, and the resolver keeps its words
    sure = [s.entity_type == "PERSON" and s.score >= WEAK_SCORE for s in found]
    names = [part for s, name in zip(found, sure) if name for part in _lines(s)]
    # weak, but it ends at its surname ("Zorb Holm van der Vexholt | Strandvejen 5")
    weak = [s for s in found if s.detector == "two_particle_name"]
    if not names and not weak:
        return found
    rest = [s for s, name in zip(found, sure) if not name]
    names_at = _touching(names)
    addresses_at = _touching([s for s in rest if s.entity_type == "ADDRESS"])
    before_street = _touching([*names, *weak])
    cuts: list[
        tuple[int, int]
    ] = []  # (where a name ends at the latest, where the next starts)
    for i, s in enumerate(rest):
        if s.entity_type == "ORG" and "\n" in s.text:
            below = _company_below_name(s, text, names_at)
            if below == s.start:
                below = _company_below_address(s, text, addresses_at)
                town_gone = replace(s, start=below, text=text[below : s.end])
                below = _company_below_name(town_gone, text, names_at)
            rest[i] = replace(s, start=below, text=text[below : s.end], value=None)
        elif s.entity_type in ("CVR", "IBAN") and s.score >= WEAK_SCORE:
            cuts.append((s.start, s.start))
        elif s.detector == "amount" and _ends_a_name(s, text, names_at, rest):
            cuts.append((s.start, s.start))
        elif s.detector == "dk_address":
            # the sure names first: a weak one may open with a word that is no name's
            below = _street_below_names(s, text, names_at) or _street_below_names(
                s, text, before_street
            )
            if below:
                m = _DK_ADDRESS.match(text, below)
                town = m and _TOWN.match(text, m.start("number"))
                # "Vestergade 2200 København", not "Holm 4711" above a line of its own
                no_house = bool(town) and "\n" not in town[0].rstrip()
                rest[i] = _street_from(below, s, text, no_house=no_house)
                cuts.append((below - 1, below))
            elif (at := _street_after_particle(s, text, before_street)) is not None:
                m = _DK_ADDRESS.match(text, at)
                # "Vestergade 5. June van der Holm kom": the number is no day of a name
                named = _MONTH_OPENS_A_NAME.match(text, m.end("number"))
                no_house = _TOWN.match(text, m.start("number")) or (
                    _number_goes_on(m) and not named
                )
                rest[i] = _street_from(at, s, text, no_house=bool(no_house))
                cuts.append((at, at))
            elif text[s.start - 1 : s.start] == "\n":  # a name above ran into it
                cuts.append((s.start - 1, s.start))
    cuts.sort()
    starts = [start for _, start in cuts]
    ended = []
    for s in names:
        i = bisect_left(starts, s.start + 1)
        if i < len(cuts) and cuts[i][1] < s.end:
            kept = _TRAILING.sub("", text[s.start : cuts[i][0]])
            if not kept:
                continue
            score = s.score if " " in kept else min(s.score, SINGLE_WORD_SCORE)
            s = replace(s, end=s.start + len(kept), text=kept, score=score, value=None)
        ended.append(_without_label(s))  # the cut may have left one last
    return rest + ended


def without_cut_names(spans: list[Span]) -> list[Span]:
    """*spans* without a surname and the initials after it ("Holm, M.") that another span
    runs into: in "Bo Holm, M. ringede" the surname is Bo's. The surname alone, read as
    well, is still among them."""
    widened = [
        s
        for s in spans
        if s.entity_type == "PERSON" and s.value and _TURNED.match(s.text)
    ]
    if not widened:
        return spans
    near = _touching(spans)
    cut = {
        id(w)
        for w in widened
        if any(o.start < w.start for o in near(w.start, w.start + 1))
    }
    return [s for s in spans if id(s) not in cut]


def _with_initials(span: Span, text: str) -> Span | None:
    """The surname of the one person who has it, with the initials beside it when they are
    that person's: "M. Holm" and "Holm, M." are Mette Holm, where "M." alone would stay in
    clear."""
    if not span.value or " " in span.text or " " not in span.value:
        return None
    before = _INITIALS_BEFORE.search(text, max(0, span.start - 9), span.start)
    after = None if before else _INITIALS_AFTER.match(text, span.end)
    if not (before or after) or not fold_apostrophes(span.value).casefold().endswith(
        fold_apostrophes(span.text).casefold()
    ):
        return None
    given = [w for w in re.split(r"[\s\-]+", span.value.casefold())[:-1] if w]
    if not _initials_of(re.findall(r"\w", (before or after)[0].casefold()), given):
        return None
    if before and before[0][-1:] == "." and _FILE_SUFFIX.match(text, span.end):
        return None  # "M.Holm.txt" is a file's name, read as file names are
    if after:
        return replace(span, end=after.end(), text=text[span.start : after.end()])
    if _LETTERED.search(text, max(0, before.start() - 12), before.start()):
        return None  # "bilag A. Holm ringede"
    return replace(span, start=before.start(), text=text[before.start() : span.end])


def _as_on_one_line(span: Span, text: str) -> Span:
    """A name over a line break that *text* also has on one line is that name: it is known as
    it stands there, or every mention would come back with the line break in it."""
    if span.entity_type != "PERSON" or span.value or "\n" not in span.text:
        return span
    name = _on_one_line(span.text)
    return replace(span, value=name) if name in text else span


def _cut_below_declared(span: Span, ends: list[int], text: str) -> list[Span]:
    """*span*, a reading of a name, in two at each of *ends* in it: the lines above and below
    the end of a declared name are not one name. The one below is read on from there, as far
    as a name goes."""
    parts = []
    for end in ends[bisect_left(ends, span.start) : bisect_left(ends, span.end)]:
        # a declared name of one word runs on too ("Zerlinda" beside "Zerlinda Quist"); a
        # full one that was declared goes over a line break only where it was wrapped
        one_word = span.detector == "known_names" and not span.value
        if span.entity_type != "PERSON" or (
            span.detector.startswith("known_") and not one_word
        ):
            break
        head = span.text[: end - span.start]
        parts.append(replace(span, end=end, text=head, value=None))
        if one_word:
            return parts
        start = span.end - len(span.text[len(head) :].lstrip())
        run = _HEURISTIC_NAME.match(text, start)
        end = max(span.end, run.end("name") if run else 0)
        below = text[start:end]
        if not re.search(r"\s", below):
            if not _may_go_on(below, text, parts[-1].start, start):
                return parts
            span = replace(span, score=min(span.score, SINGLE_WORD_SCORE))
        span = replace(span, start=start, end=end, text=below, value=None)
    return [s for s in (*parts, span) if s.text]


def _is_read_on(span: Span) -> bool:
    """Whether where *span* ends was read from the text: a guessed name, or a declared one with
    what stands after it. A name that the project knows, or whose detector says which name it
    is (its value), ends where it does."""
    return (
        span.entity_type == "PERSON"
        and span.value is None
        and (not span.detector.startswith("known_") or span.detector == "known_names")
    )


def _names_that_open_lines(found: list[Span], text: str) -> list[int]:
    """Where the full names of *found* start that open a line of *text*, whatever was read as
    their last word ("Peter Bech Krogh DKK")."""

    def on_its_line(s: Span) -> str:
        words = s.text.partition("\n")[0].split()
        while words and words[-1].casefold().rstrip(".") in _NO_NAME_GOES_ON:
            words.pop()
        return " ".join(words)

    return sorted(
        {
            s.start
            for s in found
            if s.entity_type == "PERSON"
            and s.score >= WEAK_SCORE
            and text[s.start - 1 : s.start] == "\n"
            and " " in (line := on_its_line(s))
            and (s.detector.startswith("known_") or _is_full_name(line))
        }
    )


def _cut_above_names(span: Span, opened: list[int], text: str) -> list[Span]:
    """*span*, a reading of a name, in two at each line in it that opens with a full name
    (*opened*), whatever goes on after that name: two people. Not where the line above may
    be only the first half ("Hans Christian\\nAnders Berg").

    >>> [s.text for s in detect("Mette Holm\\nPeter Bech Krogh ringede")]
    ['Mette Holm', 'Peter Bech Krogh']
    """
    if not _is_read_on(span):
        return [span]
    parts, start = [], span.start
    for at in opened[bisect_right(opened, span.start) : bisect_left(opened, span.end)]:
        above = text[start:at].rstrip()
        if _may_end_a_name(above.split()):
            parts.append(
                replace(
                    span, start=start, end=start + len(above), text=above, value=None
                )
            )
            start = at
    if not parts:
        return [span]
    return [*parts, replace(span, start=start, text=text[start : span.end], value=None)]


def towns_beside_no_name(
    spans: list[Span], text: str, replaced: Callable[[Span], bool]
) -> list[Span]:
    """*spans* with a postcode that was cut to its digits before a name or a street
    (:func:`_true_postcodes`) read with its town again, where nothing that is *replaced*
    starts there: a policy that asks for surer names keeps the town."""
    cut = [s for s in spans if s.detector == "dk_postcode_city" and s.length == 4]
    if not cut:
        return spans
    # what covers a name and stays as it is leaves the name in the text too
    kept = _touching(
        [s for s in spans if s.entity_type in ("ADDRESS", "ORG") and not replaced(s)]
    )
    acting = _touching([s for s in spans if replaced(s)])
    starts = {s.end + 1 for s in cut}

    def stands(s: Span) -> bool:
        """Whether no better reading takes the place of the address *s* ("Lund 500 kr")."""
        return s.entity_type == "PERSON" or not any(
            default_priority(o) < default_priority(s) for o in acting(s.start, s.end)
        )

    begins = {
        s.start
        for s in spans
        if s.start in starts
        and s.entity_type in ("PERSON", "ADDRESS")
        and replaced(s)
        and stands(s)
        and not any(o.contains(s) and o.length > s.length for o in kept(s.start, s.end))
    }
    whole = {
        id(s): replace(s, end=m.end(), text=m.group())
        for s in cut
        # not one below a line break: "Sag 4711\nKære Jens Holm" was never a town
        if _DIGITS_ON_LINE.match(text, s.start)
        and s.end + 1 not in begins
        and (m := _TOWN.match(text, s.start))
    }
    return [whole.get(id(s), s) for s in spans]


def _above_row_label(span: Span, text: str) -> list[Span]:
    """A name that ran over a line break into the word its own line opens with, before a
    number in both ("Room 1204 Jens Skov\\nRoom 1205 Bo Lund"), ended at its line: rows of a
    table, and "Room" is no part of him. So does one that ends in the word that opens the first
    of such rows ("Hej\\nKundenr. 4711"). A word that is no known label (:data:`_ROW_WORDS`)
    may be somebody's name, and is given as one of its own.

    >>> [s.text for s in detect("Room 1204 Jens Skov\\nRoom 1205 Bo Lund")]
    ['1204', 'Jens Skov', '1205', 'Bo Lund']
    """
    cut = span.text.find("\n")
    if cut < 0 or not _is_read_on(span):
        return [span]
    below = _ROW_LABEL.match(text, span.start + cut + 1)
    if not below:
        return [span]
    label = below["label"].casefold()
    if label in bundled_first_names() or label in bundled_surnames():
        return [span]
    known = _is_row_word(label)
    if not known and not _SHORT_NUMBER.match(text, below.start("digits")):
        return [span]
    rows = [_ROW_LABEL.match(text, text.rfind("\n", 0, span.start) + 1, span.start)]
    if below.end("label") >= span.end:
        # the name ends in the label: the next row may be below
        rows.append(_ROW_LABEL.match(text, text.find("\n", span.end) + 1 or len(text)))
    rows = [row for row in rows if row and row["label"].casefold() == label]
    if not rows:
        return [span]
    street = _DK_ADDRESS.match(text, below.start("label"))
    if street and _dk_address_validate(street) is not False:
        return [span]  # a list of addresses, "Vestergade 5" on every line
    kept = span.text[:cut].rstrip()
    parts = [replace(span, end=span.start + len(kept), text=kept)]
    if not known:
        for at, end in (row.span("label") for row in (below, *rows)):
            parts.append(replace(span, start=at, end=end, text=text[at:end]))
    return parts


def _is_row_word(label: str) -> bool:
    """Whether *label*, in small letters, is a word that numbers things and names nobody."""
    return label in _ROW_WORDS or label.endswith(("nr", "nummer"))


def _line_reader(found: list[Span], text: str) -> Callable[[Span], Span]:
    """A function giving a name that ran over a line break with the rest of the name on its
    last line. A name is read up to :data:`_NAME_WORDS` words, and the line above used some:
    each line gets as many as it has when nothing stands above it. It stops at a word that
    is in no name, and where another reading of *found* that is sure begins."""
    strong = [s for s in found if s.score >= WEAK_SCORE]
    names = {s.start for s in strong if s.entity_type == "PERSON"}
    others_at = _touching(
        [s for s in strong if s.entity_type not in ("PERSON", "POSTCODE_CITY")]
    )

    def to_line_end(span: Span) -> Span:
        if "\n" not in span.text or span.score < WEAK_SCORE or not _is_read_on(span):
            return span
        end = span.end
        for _ in range(_NAME_WORDS - len(span.text.rpartition("\n")[2].split())):
            step = _STEP_ON_LINE.match(text, end)
            if (
                not step
                or step.start("word") in names
                or step["word"].casefold().rstrip(".") in _NO_NAME_GOES_ON
                or others_at(step.start("word"), step.end())
            ):
                break
            end = step.end()
        return (
            span
            if end == span.end
            else replace(span, end=end, text=text[span.start : end], value=None)
        )

    return to_line_end


def _may_go_on(word: str, text: str, name: int, start: int) -> bool:
    """Whether *word* at *start*, alone below the line of a declared name that starts at
    *name*, may be one more word of a name: all of its line, or all before a number
    ("Trimbolt 23456789"). Not an everyday word, and not the first word of a
    sentence below a line that is nothing but the name, or a greeting and the name ("Kære
    Anne Holm", then "Jeg skriver"), unless it is a listed name."""
    alone = _ALONE.match(text, start + len(word))
    word = word.casefold()
    if word in bundled_first_names() or word in bundled_surnames():
        return True
    if word in _NO_NAME:
        return False
    before = text[text.rfind("\n", 0, name) + 1 : name]
    in_prose = before.strip(" \t>*_#|•-") and not _LETTER_WORDS.match(before)
    return bool(alone or in_prose)


def _without_label(span: Span) -> Span:
    """A name without the label or the job read as its last words ("Jan Jensen Tlf",
    "Hans Jensen Advokat"): a later "Advokat" alone is not that person."""
    name = span.text
    if span.entity_type != "PERSON" or span.detector.startswith("known_"):
        return span
    if (
        span.score < WEAK_SCORE
    ):  # "Direktør\nAnne Holm": the job belongs to the line above
        above, _, below = name.partition("\n")
        if below.strip() and _job_or_contact_line(above):
            below = below.lstrip()
            return replace(span, start=span.end - len(below), text=below, value=None)
    kept = _before_job(_LABEL_AFTER.sub("", name), or_part=span.score < WEAK_SCORE)
    if not kept or kept == name:
        return span
    return replace(span, end=span.start + len(kept), text=kept, value=None)


def _before_job(name: str, *, or_part: bool = False) -> str:
    """*name* without the job words it ends in, where what is left may be a whole name
    (*or_part*: any part of one, "Lindholm\\tDirektør")."""
    words = list(re.finditer(r"\S+", name))
    end = len(words)
    if (
        end > 2
        and words[-1][0].casefold() in ROLE_SURNAMES
        and words[-2][0].casefold() in bundled_surnames()
    ):
        end -= 1  # "Ole Holm Jensen Partner"
    elif end and words[-1][0].casefold() not in SURNAME_JOB_WORDS:
        while end and words[end - 1][0].casefold() in JOB_WORDS:
            end -= 1
    whole = or_part or _may_end_a_name([w[0] for w in words[:end]])
    if not 0 < end < len(words) or not whole:
        return name
    return name[: words[end - 1].end()]


def _true_postcodes(found: list[Span], text: str) -> list[Span]:
    """*found* without the postcodes that are none: the end of a CPR number, or a number at
    the end of a line, read with the name or street of the next line as its town
    ("010190-1234\\nMette Holm", "Karen Holm 4711\\nPeter Bangs Vej 73"). A town that runs over
    a line break into a name ("4300 Holbæk\\nEmma Holm", "4300 Holbæk\\nKære Emma") ends before it,
    and so does the town of an address, also before the street of the next one."""
    if not any(
        s.entity_type == "POSTCODE_CITY" or s.detector == "dk_address" for s in found
    ):
        return found
    better = _touching(
        [
            s
            for s in found
            if s.entity_type in ("CPR", "ADDRESS")
            or (s.entity_type in ("PERSON", "ORG") and s.score >= WEAK_SCORE)
        ]
    )

    full_names = _touching(
        [
            s
            for s in found
            if s.detector in ("first_names", "two_particle_name") and " " in s.text
        ]
    )

    listed_names = _touching([s for s in found if s.detector in _NAMES_NO_TOWN_HAS])

    def street_at(at: int) -> bool:
        """Whether a street with its number stands at *at*, on one line; the number is not
        the postcode of a town ("Holm 4300 Holbæk") or the day of a date ("Holm 12. maj")."""
        m = _DK_ADDRESS.match(text, at)
        return (
            m is not None
            and "\n" not in m["street"]
            and not _TOWN.match(text, m.start("number"))
            and not _number_goes_on(m)
            and _dk_address_validate(m) is not False
        )

    # what stands right after the digits when they are no postcode: a name no town has, or a
    # street with its number
    no_town = {
        s.start
        for s in found
        if s.detector in _NAMES_NO_TOWN_HAS
        or (s.detector == "dk_address" and street_at(s.start))
    }

    def is_one(s: Span) -> bool:
        digits = len(re.match(r"\d*", s.text)[0])
        if any(o.entity_type == "CPR" for o in better(s.start, s.start + 1)):
            return False
        town = s.start + digits + 1
        below = s.text[digits : digits + 1] in "\r\n"
        return not (below and any(o.start == town for o in better(town, town + 1)))

    read_again: set[int] = set()  # where the next address was found on the way

    def next_street(s: Span, at: int) -> Span | None:
        """The address on the line at *at*, which *s* ran into with its town."""
        m = _DK_ADDRESS.match(text, at) if s.detector == "dk_address" else None
        if not m or m.end() <= s.end or "\n" in m.group("street"):
            return None
        score = _dk_address_validate(m)
        if score is False:
            return None
        return replace(s, start=at, end=m.end(), text=m.group(), score=score)

    def before_name(s: Span) -> Span:
        """*s* without the name on its line that its town ran into ("8000 Aarhus Mette
        Holm"): one that opens with a listed first name, or has two particles (nyms#179). Its
        digits alone where a name or a street stands in the town's place ("4711 Mette Holm")."""
        if s.entity_type == "POSTCODE_CITY" and _DIGITS_ON_LINE.match(s.text):
            at = s.start + 5
            if at in no_town:
                return replace(s, end=at - 1, text=text[s.start : at - 1], value=None)
        post = _TOWN_WORD.search(s.text)
        at = s.start + post.end() if post else s.end
        names = [
            o.start
            for o in full_names(at, s.end)
            # "Peter Bangs Vej 73" is the next address
            if o.start >= at and not street_at(o.start)
        ]
        if not names:
            return s
        # "4300 Holbæk Zorb Mette Holm": Zorb is her first name, not the town's second word
        if text[at : min(names)].strip() and not _TOWN_OF_TWO_WORDS.search(
            s.text[: at - s.start]
        ):
            return s
        kept = s.text[: min(names) - s.start].rstrip()
        return replace(s, end=s.start + len(kept), text=kept, value=None)

    def name_in_town(s: Span, digits: Span) -> Span | None:
        """The name that stood in the place of the town of *s*, now cut to its *digits*, with
        every word the town had on that line ("4711 Jensen Vexholt", where only "Jensen" is in
        a list), up to a full name, a currency, a job or a phone label."""
        at = digits.end + 1
        listed = [o for o in listed_names(at, at + 1) if o.start == at]
        if len(digits.text) != 4 or not listed:
            return None
        ends = [o.start for o in full_names(at + 1, s.end) if o.start > at]
        town = text[at : min([s.end, *ends])].partition("\n")[0].rstrip()
        words = town.split()
        while words and words[-1].casefold().rstrip(".") in _BESIDE_A_NAME:
            town = town[: -len(words.pop())].rstrip()
        first = max(listed, key=lambda o: o.end)
        if at + len(town) <= first.end:
            return None
        return replace(first, end=at + len(town), text=town, value=None)

    def address_below(s: Span, stop: int) -> tuple[int, Span] | None:
        """The address on the first line, or column, of *s* that a street opens, from *stop*
        on, and where that starts in *s* ("5, 4300 Holbæk\\nKontor\\nSkovvej 8" reads
        "Holbæk\\nKontor\\nSkovvej" as the town)."""
        while stop:
            at = s.start + stop
            if below := next_street(replace(s, end=at), at):
                return stop, below
            gap = re.compile(r"[\n\t]").search(s.text, stop)
            stop = gap.end() if gap else 0
        return None

    def ended(s: Span) -> list[Span]:
        parts: list[Span] = []
        while (post := _POST_BELOW.search(s.text)) and (
            found_below := address_below(s, post.end())
        ):
            stop, below = found_below
            head = s.text[:stop].rstrip()
            parts.append(replace(s, end=s.start + len(head), text=head))
            if below.start in read_again:
                return parts
            read_again.add(below.start)
            s = below
        whole = town_ended(s)
        last = before_name(whole)
        parts.append(last)
        if name := name_in_town(whole, last):
            parts.append(name)
        # "2000 Holbæk\nSkov\nPeter" cut to its first line: the street that opens with "Peter"
        at = s.start + s.text.rfind("\n") + 1
        if last.end < at and (below := next_street(s, at)):
            if below.start not in read_again:
                read_again.add(below.start)
                parts.append(below)
        return parts

    def town_ended(s: Span) -> Span:
        # or the line ends right after the digits: "Telefon: 9946 4684\nKære Jens Holm"
        post = _TOWN_BELOW.search(s.text) or re.match(r"\d{4}\r?\n", s.text)
        if not post:
            return s
        at = s.start + post.end()
        if s.entity_type == "POSTCODE_CITY":  # up to the line the next address opens
            stop = post.end()
            while stop:
                if street_at(s.start + stop):
                    kept = s.text[:stop].rstrip()
                    return replace(s, end=s.start + len(kept), text=kept, value=None)
                stop = s.text.find("\n", stop) + 1
        below = [
            o.start
            for o in better(at, s.end)
            if o.entity_type == "PERSON" and o.start >= at
        ]
        if not below:
            return s
        kept = s.text[: min(below) - s.start].rstrip()
        if _LETTER_WORDS.fullmatch(kept, post.end()):
            kept = s.text[: post.end()].rstrip()
        return replace(s, end=s.start + len(kept), text=kept, value=None)

    out: list[Span] = []
    ran_to = 0  # where the last address ended as it was read
    for s in found:
        if s.entity_type == "POSTCODE_CITY":
            out += ended(s) if is_one(s) else []
        elif s.detector != "dk_address":
            out.append(s)
        elif s.start not in read_again:
            # "Holbæk\nNørregade 9" opens with the town of the address read just above, and "Skov"
            # of "Kongens Lyngby\nJens Skov\nSkovvej 8" stands where that address stopped reading
            above = out[-1] if out and out[-1].detector == s.detector else None
            inside = above and s.start < above.end
            gap = text[ran_to : s.start] if ran_to else ""
            wraps = "\n" in _DK_ADDRESS.match(s.text)["street"]
            after = wraps and gap.isspace() and "\n" not in gap
            ran_to = s.end
            if "\n" in s.text and (inside or after):
                below = address_below(s, s.text.index("\n") + 1)
                if below and below[1].start not in read_again:
                    s = below[1]
                    read_again.add(s.start)
                elif inside:
                    continue
            out += ended(s)
    return out


def _line_by_line(span: Span, text: str) -> list[Span]:
    """A name that ran over a line break, ended where the line below is read
    as something else (nyms#114): the opening or the close of a letter, a job or a contact line (no part of any name, so a later
    "Advokat" is nobody), another person's full name, or the company a person writes for.
    Any other line below stays with it, as does everything a caller or the project knows.

    >>> read = lambda t: [(s.entity_type, s.text) for s in detect(t)]
    >>> read("Hans Jensen\\nAdvokat"), read("Hans Jensen\\nOle Madsen")
    ([('PERSON', 'Hans Jensen')], [('PERSON', 'Hans Jensen'), ('PERSON', 'Ole Madsen')])
    """
    if span.entity_type != "PERSON" or span.detector.startswith("known_"):
        return [span]
    if (
        text[max(0, span.start - 1) : span.start] == "\n"
        and span.detector == "title_name"
    ):
        if all(w.casefold() in JOB_WORDS for w in span.text.split()):
            return []  # "Advokat\\nFormand": two jobs, not a title and a name
    if "\n" not in span.text:
        return [span]
    lines = []  # (start, end, text) of each line of *text* that *span* touches
    at = text.rfind("\n", max(0, span.start - LINE_WINDOW), span.start) + 1
    at = max(at, span.start - LINE_WINDOW)
    while at < span.end:
        stop = text.find("\n", at, span.end + LINE_WINDOW)
        stop = min(len(text), span.end + LINE_WINDOW) if stop < 0 else stop
        lines.append((at, stop, text[at:stop]))
        at = stop + 1

    def piece(start: int, end: int) -> Span:
        start += len(text[start:end]) - len(text[start:end].lstrip())
        end = start + len(text[start:end].rstrip())
        return replace(span, start=start, end=end, text=text[start:end], value=None)

    def whole(line: tuple[int, int, str]) -> tuple[int, int] | None:
        """Where the full name that *line* is, or opens with, stands."""
        m = _NAME_LINE.match(line[2])
        if not m:
            return None
        name = _before_job(m["name"])  # "Ole Madsen Direktør"
        start = line[0] + m.start("name")
        return (start, start + len(name)) if _is_full_name(name) else None

    out, sure = [], span.score >= WEAK_SCORE
    start, end = whole(lines[0]) or (0, 0)
    if (
        not start <= span.start < end
    ):  # another name opens the line: "Bo Lund, Ole Madsen"
        start, end = span.start, min(lines[0][1], span.end)
    for line in lines[1:]:
        words = text[start:end].split()
        full = _may_end_a_name(words)
        name = whole(line)
        if opening := _LETTER_WORDS.match(
            line[2]
        ):  # "Tak for sidst.", "Kære Anne Holm"
            if words:
                out.append(piece(start, end))
            below = line[0] + opening.end()
            start, end = whole((below, line[1], text[below : line[1]])) or (
                min(below, span.end),
                min(line[1], span.end),
            )
        elif _job_or_contact_line(line[2]):
            if words:
                out.append(piece(start, end))
            start = end = line[1]  # what is below that line is read anew
        elif (
            start == end
            or full
            and (
                name
                or _is_nobody(text[line[0] : min(line[1], span.end)])
                or sure
                and _ORG_NAME.match(text, line[0])
            )
        ):  # "Hans Holm", then "Budget Godkendt"
            if start < end:
                out.append(piece(start, end))
            start, end = name or (line[0], min(line[1], span.end))
        else:
            end = min(line[1], span.end)
    if not out:
        return [span]
    if text[start:end].strip():
        out.append(piece(start, end))
    return [p if " " in p.text else replace(p, score=min(p.score, SINGLE_WORD_SCORE)) for p in out]  # fmt: skip


def _company_below_name(
    company: Span, text: str, names_at: Callable[[int, int], list[Span]]
) -> int:
    """Where *company* starts once the name of the person who writes for it, on the line
    above, is left to that person ("Anne Holm\\nAcme ApS"), and those of any more persons
    on the lines between."""
    for name in names_at(company.start, company.start + 1):
        at = text.find("\n", name.end, name.end + LINE_WINDOW) + 1
        rest = text[name.end : at].strip(" \t\r\n,;.")
        if name.start > company.start or not at:
            continue
        if rest and not _job_or_contact_line(rest, or_part=True):  # "John Berg Leder"
            continue
        start = company.start
        while at < company.end:
            stop = text.find("\n", at, company.end)
            line = text[at : company.end if stop < 0 else stop]
            first = at + len(line) - len(line.lstrip())
            if not _job_or_contact_line(line):
                if _ORG_NAME.fullmatch(text, first, company.end):
                    start = first
                name = _NAME_LINE.fullmatch(line)
                if not (
                    name and _is_full_name(name["name"]) and names_at(first, first + 1)
                ):
                    break
            at += len(line) + 1
        return start
    return company.start


def _company_below_address(
    company: Span, text: str, addresses_at: Callable[[int, int], list[Span]]
) -> int:
    """Where *company* starts once the town above it is left to its address
    ("Vestergade 4, 4300 Holbæk\\nNordisk Byg ApS")."""
    near = addresses_at(company.start, company.start + 1)
    above = any(a.start < company.start for a in near)
    at = text.find("\n", company.start, company.end) + 1 if above else 0
    while at:
        if _ORG_NAME.fullmatch(text, at, company.end):
            return at
        at = text.find("\n", at, company.end) + 1
    return company.start


def _is_nobody(name: str) -> bool:
    """Whether *name* is several words, every one an everyday word of forms and headings
    ("Budget Godkendt"): no person, whatever its shape. Never with a word that is a first name
    too ("Jan Price", "May Garden")."""
    words = name.casefold().split()
    return (
        len(words) > 1
        and "may" not in words
        and all(w in FORM_WORDS or w in HEADING_WORDS for w in words)
    )


def _may_end_a_name(words: list[str]) -> bool:
    """Whether *words* may be a whole name: not when they end in a first name or an initial,
    whose surname may be on the next line ("Hans Christian\\nAnders Berg")."""
    last = words[-1].casefold() if len(words) > 1 else ""
    return bool(last) and not last.endswith(".") and last not in bundled_first_names()


def _is_full_name(name: str) -> bool:
    """Whether *name*, on a line of its own, is a person's: a listed first name, then a surname."""
    words = [
        w.casefold().rstrip(".") for w in name.split() if not re.fullmatch(_PARTICLE, w)
    ]
    return (
        words[0].split("-")[0] in bundled_first_names()
        and words[0] not in NOT_GIVEN_NAMES
        and not any(
            w in NAME_STOPWORDS or w in HEADING_WORDS or w in JOB_WORDS
            for w in words[1:]
        )
        and words[-1] not in BUSINESS_WORDS | NOBODYS_NAMES
    )


def _lines(span: Span) -> list[Span]:
    """A name read over a line break, as two where the next line opens with its first word."""
    first, *_ = span.text.split(None, 1) or [""]
    again = re.search(rf"\n{re.escape(first)}(?!\S)", span.text, re.IGNORECASE)
    if not first or not again:
        return [span]
    at = again.start()
    head = span.text[:at].rstrip()
    below = replace(span, start=span.start + at + 1, text=span.text[at + 1 :])
    return [
        replace(span, end=span.start + len(head), text=head, value=None),
        *_lines(replace(below, value=None)),
    ]


def _street_after_particle(
    address: Span, text: str, names_at: Callable[[int, int], list[Span]]
) -> int | None:
    """Where the street of *address* starts when a name ran over the particle before it into
    it ("Anne da Vestergade 12", "Anne von Lund Strandvejen 5"); ``None`` when that may be a
    name ("von Lindholm 12"), or the particle opens the street's own line."""
    line = text[max(0, address.start - 60) : address.start].rpartition("\n")[2]
    particle = _AFTER_PARTICLE.search(line)
    if not particle:
        return None
    of_danes = particle[0].strip() in ("da", "af")
    if not of_danes and not line[: particle.start()].strip():  # "de la | Cours Vej 7"
        return None
    m = _DK_ADDRESS.match(text, address.start)
    street = m["street"]
    words = street.split()
    if "\n" in street or not _STREET_ONLY.search(words[-1]):
        return None
    at = address.start
    if re.fullmatch(_DK_STREET_SUFFIX, words[-1], re.IGNORECASE):
        if len(words) > 2:
            # the first is the name's: "von Lund | Nørre Allé", "af Lund | Peter Bangs Vej"; so
            # is a second, before a street not named after a person: "Krogh Quist | Nørre Allé"
            last = 1 if words[-2][-1] == "s" else len(words) - 2
            at += re.match(rf"(?:\S+\s+){{{last}}}", street).end()
    else:  # a street in one word: what stands before it is the name's ("af Dahl Strandvejen")
        at += len(street) - len(words[-1])
    start = address.start  # the name runs over the particle, to the street or into it
    ends = [s.end for s in names_at(start, start + 1) if s.start < start]
    if not ends:
        return None
    # no word is left between the two: "van der Quist | Wrixum Vestergade 5"
    gap = re.compile(r"\s*").match(text, max(ends))
    return min(at, max(start, gap.end()))


def _street_from(at: int, address: Span, text: str, *, no_house: bool) -> Span:
    """*address* from its street at *at* on; with *no_house*, only the street: what follows is
    no house number but the start of a postcode, a date or an amount, and stays whole."""
    end = _DK_ADDRESS.match(text, at).end("street") if no_house else address.end
    return replace(address, start=at, end=end, text=text[at:end])


def _is_nobodys_line(line: str) -> bool:
    """Whether *line* names no person: it says only what the person above or below it is
    ("Modtager", "Lejer:", "Direktør"), or it is an association ("Boligforeningen Fremtiden")."""
    words = re.findall(r"[^\W\d_]+", line.casefold())
    return bool(words) and (
        words[0].endswith(ASSOCIATION_ENDINGS)
        or all(
            w in ROLE_NOUNS
            or w in FORM_WORDS
            or w in JOB_WORDS
            or w in NOT_NAMES
            or w in NAME_STOPWORDS
            for w in words
        )
    )


def _street_below_names(
    address: Span, text: str, names_at: Callable[[int, int], list[Span]]
) -> int | None:
    """Where the street of *address* starts, when all it holds above its last line is names
    (*names_at* gives those that touch a range) and lines that name no one
    (:func:`_is_nobodys_line`); ``None`` when it stands as it is."""
    m = _DK_ADDRESS.match(text, address.start)
    cut = m.group("street").rfind("\n") if m else -1
    if cut < 0:
        return None
    end, below = address.start + cut, address.start + cut + 1

    def names_no_one(start: int, stop: int) -> bool:
        """Every line from *start* to *stop*, read whole, names no person."""
        first = max(text.rfind("\n", max(0, start - LINE_WINDOW), start) + 1, 0)
        lines = text[first:stop].strip("\n").split("\n")
        return all(not line.strip() or _is_nobodys_line(line) for line in lines)

    names = sorted(names_at(address.start, end), key=lambda s: s.start)
    if not names:
        return None
    last = max(s.end for s in names)
    if last < end:  # "Mette Lund\nUdlejer\nVestergade 12": a role between the two
        line_end = text.find("\n", last, end)
        if line_end < 0 or text[last:line_end].strip(" \t,"):
            return None
        if not names_no_one(line_end + 1, end):
            return None
        name_end = line_end
    else:
        name_end = end
    line = max(text.rfind("\n", 0, name_end) + 1, 0)
    above = [s for s in names if s.end >= min(last, name_end) and s.start < name_end]
    start = max(line, min(s.start for s in above))
    placed = any(
        s.end == min(last, name_end)
        and s.detector in (LABELLED_NAME_DETECTOR, "known_names", "known_values")
        for s in above
    )
    if not _is_addressee(
        start, below, address.end, text, is_name=placed, name_end=name_end
    ):
        return None
    pos = (
        address.start
    )  # nothing above the street that no name covers: it would stay in clear
    for s in names:
        gap = text[pos : max(pos, s.start)]
        if gap.strip() and not (gap.endswith("\n") and names_no_one(pos, s.start)):
            return None
        pos = max(pos, s.end)
    return below


def _with_initials_above(address: Span, text: str) -> Span:
    """*address* with the initials its street opens with where they stand apart from it: at the
    end of the line above ("H.C.\\nAndersens Boulevard 27") or before a wide gap ("A.  Strandvej
    12"), nyms#73. One letter alone does so only after a word that leads up to it ("Kontakt
    J.\\nHolm 3", "hos J."): after any other it numbers something or is the district of a town
    ("Bilag A.", "Aarhus C."), and at the start of a line it marks an item of a list.

    >>> t = "Vi bor på H.C.\\nAndersens Boulevard 27"
    >>> [s.text for s in detect(t)]
    ['H.C.\\nAndersens Boulevard 27']
    """
    if address.detector != "dk_address":
        return address
    before = _INITIALS_APART.search(text, max(0, address.start - 20), address.start)
    if not before:
        return address
    start = before.start()
    if _LETTERED.search(text, max(0, start - 16), start) or (
        before[0].count(".") < 2
        and not _LEADS_UP.search(text, max(0, start - 30), start)
    ):
        return address
    return replace(address, start=start, text=text[start : address.end])


def addresses_below_names(found: list[Span], text: str) -> list[Span]:
    """*found* with every address that took in the end of a name on a line above its street
    ("Trimbolt\\nAnne Bergs Allé 143", "Friis\\nCEO\\nNørre Allé 14") started at the line
    below that name, where the name is known, is the span that wins, or is a full name the
    address starts inside: what a winner leaves of an address is dropped, and its number would
    stay in clear, and what an address leaves of a name is no name. A name read on over that
    line ends there."""
    names = [s for s in found if s.entity_type == "PERSON" and s.score >= WEAK_SCORE]
    if not names:
        return found
    names_at = _touching(names)
    known_at = _touching(
        [s for s in names if s.detector in ("known_names", "known_values")]
    )
    streets: set[int] = set()

    def below_winner(s: Span) -> int | None:
        m = _DK_ADDRESS.match(text, s.start)
        ends = [
            line.end()
            for n in names_at(s.start, s.start + 1)
            if n.start <= s.start < n.end
            and (
                default_priority(n) < default_priority(s)
                or (n.start < s.start and " " in n.text)
            )
            and (line := _LINE_END.match(text, n.end))
        ]
        ends = [end for end in ends if m and end < m.end("street")]
        return max(ends, default=None)

    def from_street(s: Span) -> Span:
        if s.entity_type != "ADDRESS":
            return s
        if text[s.start - 1 : s.start] == "\n" and any(
            n.start < s.start and text[n.end : n.end + 1] in ("s", "S")
            for n in names_at(s.start, s.start + 1)
        ):  # "Ole Berg\nLunds Plads 151" beside an Ole Berg Lund
            streets.add(s.start)
        if "\n" not in s.text:
            return s
        below = _street_below_names(s, text, known_at) or below_winner(s)
        if not below:
            return s
        streets.add(below)
        return replace(s, start=below, text=text[below : s.end])

    def to_line_end(s: Span) -> Span:
        i = bisect_left(starts, s.start + 1)
        if s.entity_type != "PERSON" or i == len(starts) or starts[i] >= s.end:
            return s
        kept = text[s.start : starts[i]].rstrip()
        return replace(s, end=s.start + len(kept), text=kept, value=None)

    found = [from_street(s) for s in found]
    starts = sorted(streets)
    return [to_line_end(s) for s in found] if starts else found


def names_before_values(
    found: list[Span], is_hidden: Callable[[Span], bool]
) -> list[Span]:
    """*found* with every guessed name that has two particles ended where it runs into an
    address, an amount, a date or a firm that *is_hidden* ("Mette van der Holm DKK" beside
    "DKK 500"): the longer name would win, and leave the number in clear (nyms#177). Not at
    one that gives way to what else was read there ("Holm 2100" of "Mette van der Holm 2100
    København"), or the surname would stay in clear."""
    names = [
        s
        for s in found
        if s.entity_type == "PERSON" and _HAS_TWO_PARTICLES.search(s.text)
    ]
    if not names:
        return found
    near = _touching(names)
    # "Lund 12" of "Anne van der Lund 12" is her surname and a number (nyms#179)
    found = [
        s
        for s in found
        if s.detector != "dk_address"
        or not _SURNAME_AND_NUMBER.fullmatch(s.text)
        or not any(
            _ENDS_WITH_TWO_PARTICLES.search(o.text[: s.start - o.start])
            for o in near(s.start, s.start + 1)
            if o.start < s.start
        )
    ]
    values = [s for s in found if s.entity_type != "PERSON"]
    near = _touching(values)
    ends = [
        v
        for v in values
        if v.entity_type in ("ADDRESS", "AMOUNT", "DATE", "ORG")
        and is_hidden(v)
        and default_priority(v) == min(map(default_priority, near(v.start, v.end)))
    ]
    near = _touching(ends)
    known = {s.text for s in found if s.detector == "known_values"}
    guessed = {id(s) for s in names if (s.value or s.text) not in known}

    def ended(s: Span) -> Span | None:
        if id(s) not in guessed:
            return s
        starts = [
            v.start for v in near(s.start, s.end) if s.start < v.start < s.end < v.end
        ]
        if not starts:
            return s
        name = _TRAILING.sub("", " " + s.text[: min(starts) - s.start])[1:]
        name = _PARTICLE_BELOW.sub("", name)
        # "de la Cours Vej" beside "Cours Vej 7"; "June" alone is the month everywhere else
        if not name or name in MONTHS_AS_NAMES:
            return None
        return replace(s, end=s.start + len(name), text=name, value=None)

    return [e for s in found if (e := ended(s)) is not None]


def _number_after_name(found: list[Span], text: str) -> list[Span]:
    """*found*, where a Danish phone number or CPR number too plain to be sure of ("23456789",
    "010190 1234") is one when it stands right after a full name (nyms#105), or after that
    and up to three more capitalised words: the job, the firm or the town of a signature
    ("Anne Holm\\nDirektør\\n23456789")."""
    ends = set()
    for s in found:
        if s.entity_type != "PERSON" or s.score < WEAK_SCORE:
            continue
        if len(s.text.split()) < 2:
            continue
        ends.add(s.end)
        end = s.end
        for _ in range(3):
            word = _NAME_STEP_RE.match(text, end)
            if not word:
                break
            end = word.end()
            ends.add(end)

    def sure(s: Span) -> Span:
        if s.score >= WEAK_SCORE or s.detector not in ("dk_phone", "cpr"):
            return s
        if _PLAIN_DATE.fullmatch(s.text):
            return s
        gap = _NAME_GAP.search(text, max(0, s.start - 5), s.start)
        return replace(s, score=WEAK_SCORE) if gap and gap.start() in ends else s

    return [sure(s) for s in found] if ends else found


def detect(text: str, detectors: Iterable[DetectorLike] | None = None) -> list[Span]:
    """Run *detectors* (default: :func:`default_detectors`) and resolve overlaps."""
    found = addresses_below_names(detect_raw(text, detectors), text)
    found = resolve_overlaps(names_before_values(found, lambda s: True))
    return [part for span in found for part in split_name_above(span, text)]


# --------------------------------------------------------------------------- validators


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def cpr_mod11_ok(cpr: str) -> bool:
    """The historical CPR modulus-11 check. Not required for numbers issued after 2007.

    >>> cpr_mod11_ok('211062-5629')
    True
    >>> cpr_mod11_ok('010190-1234')
    False
    """
    d = _digits(cpr)
    if len(d) != 10:
        return False
    weights = (4, 3, 2, 7, 6, 5, 4, 3, 2, 1)
    return sum(int(c) * w for c, w in zip(d, weights)) % 11 == 0


def cpr_date_ok(cpr: str) -> bool:
    """Whether the first six digits are a plausible DDMMYY date.

    >>> cpr_date_ok('311299-0001'), cpr_date_ok('321299-0001'), cpr_date_ok('011399-0001')
    (True, False, False)
    """
    d = _digits(cpr)
    if len(d) < 6:
        return False
    day, month = int(d[:2]), int(d[2:4])
    return 1 <= day <= 31 and 1 <= month <= 12


def cvr_ok(cvr: str) -> bool:
    """The CVR modulus-11 check (weights 2 7 6 5 4 3 2 1).

    >>> cvr_ok('10150817'), cvr_ok('12345678')
    (True, False)
    """
    d = _digits(cvr)
    if len(d) != 8 or d[0] == "0":
        return False
    weights = (2, 7, 6, 5, 4, 3, 2, 1)
    return sum(int(c) * w for c, w in zip(d, weights)) % 11 == 0


def iban_ok(iban: str) -> bool:
    """ISO 13616 mod-97 check.

    >>> iban_ok('DK50 0040 0440 1162 43'), iban_ok('DK50 0040 0440 1162 44')
    (True, False)
    """
    s = re.sub(r"\s", "", iban).upper()
    if not (15 <= len(s) <= 34) or not s[:2].isalpha() or not s[2:4].isdigit():
        return False
    rearranged = s[4:] + s[:4]
    numeric = "".join(str(int(c, 36)) for c in rearranged)
    return int(numeric) % 97 == 1


def _cpr_validate(m: re.Match):
    text = m.group(0)
    if not cpr_date_ok(text):
        return False
    if re.search(r"[ \xa0]", text):
        # the parts spaced apart are also how date-led voucher, invoice and order numbers
        # are written ("Bilag 230101 0001"): read only beside a CPR word (the context
        # boost), never on the checksum, which one such number in eleven passes (nyms#105)
        return 0.35
    score = 0.9 if "-" in text else 0.7
    return min(1.0, score + (0.1 if cpr_mod11_ok(text) else 0.0))


def _cvr_validate(m: re.Match):
    # One eight-digit number in eleven passes the checksum by chance: below the default
    # threshold on its own, above it with a context word ("CVR", "SE-nr") or the DK prefix.
    return 0.4 if cvr_ok(m.group(0)) else False


#: The Danish phone read from every start (candidates may overlap), and left to right.
_DK_PHONE_READ = re.compile(
    r"(?=(?P<phone>(?<![\d+])(?<!\d[.-])(?:\+45[\s.-]?|0045[\s.-]?)?"
    r"(?:\d{2}[\s.-]?){3}\d{2}(?![\d])))"
)
_DK_PHONE_PLAIN = re.compile(
    r"(?P<phone>(?<![\d+])(?:\+45[\s.-]?|0045[\s.-]?)?(?:\d{2}[\s.-]?){3}\d{2}(?![\d]))"
)


def _dk_phone_validate(m: re.Match):
    text = m.group("phone")
    if text.startswith("+") or text.startswith("00"):
        return 1.0
    return 0.7 if re.search(r"[\s.-]", text) else 0.4


_DK_PHONE = OverlappingDetector(
    "dk_phone",
    "PHONE",
    # read from every start, so candidates may overlap: in "Nørregade 14 23 45 67
    # 89" the house number takes "14" and "23 45 67 89" is still a phone (nyms#105)
    _DK_PHONE_READ,
    0.7,
    _dk_phone_validate,
    group="phone",
    plain=_DK_PHONE_PLAIN,
    context=("tlf", "telefon", "mobil", "mob", "phone", "tel", "ring"),
)
_INTL_PHONE = Detector(
    "intl_phone",
    "PHONE",
    re.compile(
        r"(?<![\d])\+(?!45)\d{1,3}[\s.-]?\(?\d{1,4}\)?(?:[\s.-]?\d{2,4}){2,4}(?![\d])"
    ),
    0.9,
)


#: The phone detectors of the detection pass under way, and what they found in each text
#: (set by :func:`detect_raw`, forgotten when it returns).
_PHONE_PASS: ContextVar[tuple[tuple, dict] | None] = ContextVar(
    "nyms_phone_pass", default=None
)


def phone_readers(detectors: Iterable[DetectorLike]) -> tuple:
    """The detectors a date inside a four-pair phone shape gives way to, in a pass of
    *detectors*: their regex ``PHONE`` detectors, plus the default ones when another of
    them may put a phone (it declares ``PHONE``, or no single type: a model, a wrapper),
    which is never run a second time to find out (nyms#133).

    >>> [d.name for d in phone_readers(default_detectors())]
    ['dk_phone', 'intl_phone']
    >>> phone_readers([d for d in default_detectors() if d.entity_type == "DATE"])
    ()
    """
    detectors = list(detectors)
    found = [
        d for d in detectors if isinstance(d, Detector) and d.entity_type == "PHONE"
    ]
    if any(
        not isinstance(d, Detector) and detector_entity_type(d) in ("PHONE", None)
        for d in detectors
    ):
        found += [d for d in (_DK_PHONE, _INTL_PHONE) if d not in found]
    return tuple(found)


@dataclass(frozen=True)
class _DateDetector(Detector):
    """The date detector: called on its own, outside :func:`detect_raw`, it still works
    the phone spans out once per call (with the default phone detectors)."""

    def __call__(self, text: str) -> Iterator[Span]:
        if _PHONE_PASS.get() is not None:
            yield from super().__call__(text)
            return
        token = _PHONE_PASS.set(((_DK_PHONE, _INTL_PHONE), {}))
        try:
            spans = list(super().__call__(text))
        finally:
            _PHONE_PASS.reset(token)
        yield from spans


def _phone_starts_by_end(text: str) -> dict[int, frozenset[int]]:
    """Where the phone detectors put a phone in *text* (its starts, by its end): those of
    the pass under way, worked out once per text and pass; outside a pass (a detector
    called on its own) the default ones, every time (nyms#130, nyms#133)."""
    passing = _PHONE_PASS.get()
    readers, memo = passing if passing is not None else ((_DK_PHONE, _INTL_PHONE), None)
    if memo is not None and text in memo:
        return memo[text]
    starts: dict[int, set[int]] = {}
    for d in readers:
        for span in d(text):
            starts.setdefault(span.end, set()).add(span.start)
    found = {end: frozenset(v) for end, v in starts.items()}
    if memo is not None:
        memo[text] = found
    return found


def _iban_validate(m: re.Match):
    return 1.0 if iban_ok(m.group(0)) else False


# --------------------------------------------------------------------------- letter classes


def _latin_letters(category: str) -> str:
    """Latin letters of one Unicode category (``Lu`` or ``Ll``) from the blocks up to Extended-B."""
    ranges = (range(0x41, 0x5B), range(0x61, 0x7B), range(0xC0, 0x250))
    return "".join(
        chr(c) for r in ranges for c in r if unicodedata.category(chr(c)) == category
    )


_UC = re.escape(_latin_letters("Lu"))
_LC = re.escape(_latin_letters("Ll"))

#: A capitalised word (``Jensen``, ``Anne-Marie``) or an all-capitals one (``JENSEN``), as in
#: headings; a single capital letter is not a word (so ``N`` in ``København N`` is a suffix).
#: Either half may open with an elided prefix (``O'Brien``, ``d'Angelo``, ``Holm-O'Brien``).
#: "McDonald" and "MacLeod" have one too, a MacBook is none (nyms#114).
_ELIDED = rf"(?:[ODLdl]['\u2019]|Mc(?=[{_UC}])(?!Donald['\u2019]?s(?![{_LC}])|Afee|Kinsey)|Mac(?=[{_UC}][{_LC}])(?!Book|Port|Mini|Pro|Studio))?"
#: A currency and its number, not the start of a longer one (a CPR number, a phone number, a
#: date) or of a postcode and town: Nok and Sek are surnames too.
_AMOUNT_OPENING = (
    rf"(?:DKK|EUR|USD|GBP|SEK|NOK|CHF)[ \t\xa0]?\d{{1,7}}(?:[.,]\d{{3}})*(?:[.,]\d{{1,2}})?"
    rf"(?![\d]|[.,/:-]\d|[ \t\xa0](?:\d|[{_UC}])|,[ \t\xa0]\d{{4}}(?!\d)"
    r"|\.?[ \t\xa0](?i:jan|feb|mar|apr|maj|may|jun|jul|aug|sep|okt|oct|nov|dec))"
)
_AMOUNT_AFTER_NAME = re.compile(_AMOUNT_OPENING)
#: A currency before its number is no half of one ("Holm-EUR 12,50", nyms#179). Nok and Sek
#: may be: :func:`_ends_a_name` decides.
_NO_AMOUNT = rf"(?!(?!NOK|SEK){_AMOUNT_OPENING})"
_CAP_WORD = (
    rf"(?:{_ELIDED}[{_UC}][{_LC}]+(?:-{_ELIDED}[{_UC}][{_LC}]+)?"
    rf"|{_ELIDED}[{_UC}]{{2,}}(?:-{_NO_AMOUNT}{_ELIDED}[{_UC}]{{2,}})?)"
)
#: White space inside a line (a space, a no-break space, a tab), never a line break.
_HSPACE = r"[^\S\r\n\v\f\x1c-\x1e\x85\u2028\u2029]"
#: What separates two words of a name, one character wide like `\s` was (a wider run would
#: stretch a name into an address and lose the overlap): a blank, or one line break (a name wrapped in prose)
#: unless the next line opens a label ("To:", "Subject:"), which a name never swallows
#: (nyms#80). A blank line, and the other line separators, always end a name. A surname
#: that wraps onto a line and takes a colon reads as a label: a shape rule cannot tell them apart.
_LABEL_SHAPE = rf"{_CAP_WORD}(?:[ \t-]{_CAP_WORD}){{0,2}}\.?{_HSPACE}?:"
#: At a line start, also a known label word, capitalised (:data:`~nyms.lexicon.LABEL_HEADS`,
#: never a surname), then up to two lower-case words or numbers and a colon ("Sent from:",
#: "Cpr-nr.:", "Mobile phone number:"), or a lower-case word without one ("Sent from my
#: iPhone", "Note that"): "From: Hans\nSent from: phone" kept "Sent" in the name (nyms#87,
#: nyms#110). Separator and word classes are disjoint: a run of dots ("Bilag .....") is
#: matched one way only, never in polynomially many.
_LABEL = (
    rf"(?:{_LABEL_SHAPE}"
    rf"|(?=[{_UC}])(?i:{'|'.join(re.escape(w) for w in sorted(LABEL_HEADS, key=len, reverse=True))})"
    rf"(?![{_UC}{_LC}\d])(?:(?:[ \t.-]+[{_LC}\d][{_LC}\d]*){{0,2}}\.?{_HSPACE}?:|[ \t]+[{_LC}])"
    # Tel and Fax are surnames too: a label only before a colon ("Tel nr.:", "Fax privat:")
    rf"|(?=[{_UC}])(?i:tel|fax)(?![{_UC}{_LC}\d])(?:[ \t.-]+[{_LC}\d][{_LC}\d]*){{0,2}}\.?{_HSPACE}?:)"
)
_NSEP = rf"(?:{_HSPACE}|(?:\r\n?|\n)(?!{_LABEL}))"
#: Initials take the same separators as the words: "H.\nC. Andersen", wrapped between them,
#: is one name (a line break there left the whole name in clear).
_INITIALS = (  # a blank, or one line break not into a label and never a blank line
    rf"(?:[{_UC}]\.(?:{_HSPACE}|(?:\r\n?|\n)(?!{_LABEL})(?!{_HSPACE}*[\r\n]))?){{1,3}}"
)
#: What stands before a surname in small letters; two together are one ("van der Quist").
_TWO_PARTICLES = rf"(?:v[ao]n{_HSPACE}de[rn]?|de{_HSPACE}la)"
_ONE_PARTICLE = r"(?:von|van|de|der|den|af|la|le|du|di|da)"
_PARTICLE = rf"(?:{_TWO_PARTICLES}|{_ONE_PARTICLE})"
# Each step of a name's tail is a capitalised word or an initial, optionally preceded by a
# particle ("von", "af"); a particle never ends a name ("Mette Holm af 2. september").
# Two particles are part of the surname in capitals too ("HANNE MARIE VAN DER ZEE").
_NAME_STEP = (
    rf"{_NSEP}(?:(?i:{_TWO_PARTICLES}){_NSEP}{_CAP_WORD}"
    rf"|(?:{_PARTICLE}{_NSEP})?(?:{_CAP_WORD}|[{_UC}]\.))"
)
#: Capitalised words that start or end a sequence which is not a person's name.
NAME_STOPWORDS = frozenset(
    w.casefold()
    for w in (
        "Den Det De Der Her Hvis Når Som Men Og Eller For Med Til Fra Ved Om På Af I Jeg Du Vi Han Hun Dette Denne Disse "
        "Kære Hilsen Venlig Mvh Bilag Punkt Side Dato Emne Vedr Vedrørende Att Retten Byretten Landsretten Højesteret "
        "Østre Vestre Sø Danmark Dansk Danske Danmarks København Københavns Aarhus Odense Aalborg Europa Europæiske Ministeriet "
        "Styrelsen Kommune Kommunen Region Regionen Staten Folketinget Regeringen Domstolen Domstolene Nævnet Ankestyrelsen "
        "The This That These Those In On At By For From With To Of And Or But If When Dear Regards Sincerely Best Kind Yours "
        "Subject Re Date Page Attachment Section Article Court High Supreme District Appeal Appeals European Union United Kingdom "
        "States America Denmark Danish English Monday Tuesday Wednesday Thursday Friday Saturday Sunday January February March "
        "April June July August September October November December Mandag Tirsdag Onsdag Torsdag Fredag Lørdag Søndag "
        "Januar Februar Marts Maj Juni Juli Oktober Jan Feb Mar Apr Jun Jul Aug Sep Sept Okt Oct Nov Dec "
        "CPR CVR IBAN BIC SWIFT DKK EUR USD GBP SEK NOK NR Nr ApS IVS LLC Ltd PLC GmbH Google Microsoft Apple Claude Anthropic OpenAI ChatGPT"
    ).split()
)

_NEVER_NAMES = (
    "(?i:"
    + "|".join(
        re.escape(w)
        for w in sorted(
            NAME_STOPWORDS | NOT_NAMES | PRONOUNS | LABEL_HEADS | {"navn", "name"},
            key=len,
            reverse=True,
        )
    )
    + ")"
)
#: Three steps; four where the third has two particles ("Peter Holm Jensen van der Vexholt
#: Krone"): these are one surname, and the word after it stayed in clear (nyms#179). That
#: word ends its run on the line, or it may open the next name, and is no word that is
#: never a name ("Hr", "Navn", "Det").
_LONG_NAME = (
    rf"(?=(?:{_NSEP}(?:{_CAP_WORD}|[{_UC}]\.)){{2}}{_NSEP}{_TWO_PARTICLES}{_NSEP}{_CAP_WORD}"
    rf"{_HSPACE}(?!{_NEVER_NAMES}(?![{_UC}{_LC}])){_CAP_WORD}"
    rf"(?![{_UC}{_LC}\-]|{_NSEP}(?:{_PARTICLE}{_NSEP})?[{_UC}]))"
)
#: How many words a name has at most.
_NAME_WORDS = 4
_NAME_TAIL = rf"(?:{_NAME_STEP}){{0,{_NAME_WORDS - 1}}}"
#: In capitals a word between two names looks like one of them ("ANNE HOLM OG PETER BERG",
#: "FRA PETER BERG TIL METTE HOLM"). Where a name's tail stops at one of these it must stop at
#: all of them, or the next name's tail swallows the first name of the third.
_BETWEEN_NAMES = r"(?i:og|and|samt|eller|or|til|to|fra|from|mod|vs|v|ved|med|with|om|about|for|af|by)"

# --------------------------------------------------------------------------- patterns

_DK_STREET_SUFFIX = (
    r"(?:vej|vejen|gade|gaden|allé|alle|plads|boulevard|stræde|vænge|vænget|vang|vangen|parken|park|haven|have|"
    r"torv|torvet|bakke|bakken|høj|højen|holm|holmen|stien|sti|marken|mark|dalen|dal|lund|lunden|gården|gård|"
    r"kær|kæret|skoven|skov|ager|ageren|toften|toft|engen|eng|bro|broen|strand|stranden|kvarter|kvarteret|"
    r"centret|center|krogen|krog|hegnet|hegn|gyde|gyden|led|leddet|husene|huse)"
)
# A street named after a person may open with initials: "H.C. Andersens Boulevard".
# Initials here are followed by horizontal white space only (a space, a no-break space, a
# tab): across a line break, a stray capital ("Bilag A." above the address) would be
# pulled into the street.
_STREET_INITIALS = rf"(?:[{_UC}]\.{_HSPACE}?){{1,3}}"
#: No street word starts with "Mc" or "Mac" and a second capital: "Zorb McQuist" on the line above
#: a street is a name, and in the address the model pass would never see it.
_STREET_WORD = rf"(?!Ma?c[{_UC}]){_CAP_WORD}"
_DK_STREET = rf"(?:{_STREET_INITIALS})?{_STREET_WORD}(?:\s{_STREET_WORD}){{0,3}}"
_MONTHS_DA = r"(?:januar|februar|marts|april|maj|juni|juli|august|september|oktober|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|okt|nov|dec)\.?"
_MONTHS_EN = (
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December|"
    r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?"
)
# A floor is "st.", "kl." or "3." (the period is mandatory, or ", 16" of a postcode would be a floor),
# never the day of a date ("Nørregade 4 3.4.2024", nyms#105; "Nørregade 4 3. maj"); a floor and door ("2.1") stay
# one, so a time written "12.30" right after an address is taken into it (over, not under).
_DK_FLOOR = (
    r"(?:,?\s(?:st|kl|\d{1,2}(?!\.\d{1,3}\.)"
    rf"(?!\.{_HSPACE}?{_MONTHS_DA}(?![{_LC}])))"
    r"\.(?:\d{1,3}(?![.\d]))?"
    r"(?:\s?(?:th|tv|mf|sal)\.?)?)?"
)
# Danish towns may end in a postal district letter, on the town's line: "København N",
# "København SV", "Aarhus C", "Odense M", "Viby J" (C, M and J were missing: "8000 Aarhus C"
# left the C beside the address, nyms#86). One of the new letters then ". Capital" may be
# an initial ("8000 Aarhus C. Holm ringer"), as main read it: it stays out, so the name
# keeps it; the letters main knew stay in the address, where they never leak.
_DK_DISTRICT = (
    rf"(?:(?:[NS][ØV]?|[ØVK])(?![{_UC}{_LC}])"
    rf"|[CMJF](?![{_UC}{_LC}]|\.{_HSPACE}*[{_UC}]))"
)
#: The last word of a street that is a surname as well ("Holm", "Lindholm", "Skov").
_STREET_OR_SURNAME = re.compile(
    r"(?:holm|lund|skov|dal|bakke|høj|krog|strand|bro|gård|mark|kær|eng|toft|ager|hegn|led"
    r"|vang|have|park)$",
    re.IGNORECASE,
)
_DK_POSTCODE_CITY = (
    rf"\d{{4}}\s{_CAP_WORD}(?:\s{_CAP_WORD}){{0,2}}(?:{_HSPACE}{_DK_DISTRICT})?"
)
_BARE_POST = (
    rf"(?:(?:,{_HSPACE}?|\r?\n)\d{{4}}|(?<!\d{{4}}){_HSPACE}(?!20[1-4]\d)[1-9]\d{{3}})"
)
_DK_ADDRESS = re.compile(
    # the number never runs on into more digits, a date or a CPR number ("Holm 010190-1234",
    # "Holm 12.03.2024", "Holm 12-03-2024"); "Nørregade 12.3" and "4/6" stay addresses
    rf"(?<![{_UC}{_LC}])(?P<street>{_DK_STREET})\s(?P<number>\d{{1,4}}[A-Za-z]?)"
    rf"(?!\d|[./-]\d{{1,2}}[./-]\d{{2}}){_DK_FLOOR}"
    rf"(?:(?P<post>,?\s{_DK_POSTCODE_CITY})"
    # a postcode without its town ends its line ("Vestergade 5, 4300", "Vestergade 5\\n4300");
    # after a blank alone ("Vestergade 5 4300") a year is none ("Vestergade 5 2024"), nor is
    # the end of a phone number ("Mette Holm\\n4684 9946")
    rf"|{_BARE_POST}(?={_HSPACE}*(?:\r?\n|\Z)))?(?![{_LC}])"
)
#: Towns that may stand between a postcode and a name of two particles. A short list: after
#: a word that is not on it the name keeps that word ("Zorb" in "4412 Zorb Dahl van der Holm").
_LARGE_TOWN = (
    r"(?:København|Frederiksberg|Aarhus|Århus|Odense|Aalborg|Ålborg|Esbjerg|Randers|Horsens"
    r"|Vejle|Roskilde|Herning|Silkeborg|Helsingør|Næstved|Fredericia|Køge|Holstebro"
    r"|Slagelse|Hillerød|Sønderborg|Svendborg|Hjørring)"
)
#: Up to the line break inside a town ("8800 Viborg\\n").
_TOWN_BELOW = re.compile(rf"\d{{4}}\s{_CAP_WORD}(?:{_HSPACE}{_CAP_WORD})?{_HSPACE}?\n")
#: The same, or a postcode alone at the end of its line ("Vestergade 5, 4300\\n") or on its own.
_POST_BELOW = re.compile(rf"{_TOWN_BELOW.pattern}|{_BARE_POST}{_HSPACE}?\r?\n")
_TOWN_OF_TWO_WORDS = re.compile(
    r"\s(?:Kongens|Nykøbing|Kirke|Store|Lille|Nørre|Sønder|Øster|Vester|Gammel|Ny|Høje)\s$"
)
_TOWN = re.compile(_DK_POSTCODE_CITY)
#: The digits before a town, and the blank after them, on its line.
_DIGITS_ON_LINE = re.compile(rf"\d{{4}}{_HSPACE}")
#: A town's first word and the blank after it, on its line.
_TOWN_WORD = re.compile(rf"\d{{4}}\s{_CAP_WORD}{_HSPACE}")
_EN_STREET_SUFFIX = (
    r"(?:Street|St\.?|Road|Rd\.?|Avenue|Ave\.?|Lane|Ln\.?|Drive|Dr\.?|Boulevard|Blvd\.?|Court|Ct\.?|"
    r"Place|Pl\.?|Way|Square|Sq\.?|Terrace|Close|Crescent|Gardens|Row)"
)
#: English street words written in full: in the street-then-number order of a Danish or
#: continental letter ("Baker Street 221") they make a street (nyms#86).
#: (not Court: "Supreme Court 2" is everywhere in legal text)
_EN_STREET_WORD = (
    r"(?:Street|Road|Avenue|Lane|Drive|Boulevard|Place|Way|Square|Terrace|Close|"
    r"Crescent|Gardens|Row)"
)
_EN_ADDRESS = re.compile(
    rf"\b\d{{1,5}}[A-Za-z]?\s(?:[A-Z][a-z]+\s){{1,3}}{_EN_STREET_SUFFIX}\b"
    r"(?:,\s[A-Z][a-z]+(?:\s[A-Z][a-z]+)*)?(?:,?\s(?:[A-Z]{2}\s\d{5}|[A-Z]{1,2}\d{1,2}[A-Z]?\s\d[A-Z]{2}))?"
)


#: Four digits or a word right before a street, on its line.
_WORD_BEFORE_STREET = re.compile(rf"(?<![\w-])(\d{{4}}|[{_UC}][{_LC}]+){_HSPACE}\Z")


def _number_is_a_day(m: re.Match) -> bool:
    """Whether the number that ends the address *m* is the day of a date ("Holm 12. maj")."""
    return (
        m.end() == m.end("number")
        and m["number"].isdigit()
        and 1 <= int(m["number"]) <= 31
        and _MONTH_AFTER_DAY.match(m.string, m.end()) is not None
    )


def _number_goes_on(m: re.Match) -> bool:
    """Whether the number of the address *m* is the start of an amount, a date, or a longer
    number (an account's, a phone's): no house number."""
    at = m.start("number")
    return (
        _number_is_a_day(m)
        or _AMOUNT.match(m.string, at) is not None
        or _LONG_NUMBER.match(m.string, at) is not None
    )


def _is_postcode_of_name(m: re.Match, before: re.Match) -> bool:
    """Whether the word *before* the address *m* is four digits that are read with what follows
    as a postcode and a town ("4711 Jensen Lund 500 kr"): only then are the words still covered
    when they are no street. Not the year of a date or a house number ("Lund 4712"), and not
    before the number of an account."""
    if not before[1].isdigit() or before.end() - before.end(1) != 1:
        return False
    above = before.string[: before.start(1)]
    town = _TOWN.match(m.string, m.start() - 5)  # the four digits and the blank
    return (
        town is not None
        and town.end() >= m.end("street")
        and not _DATE_BEFORE_YEAR.search(above)
        and not _STREET_OR_SURNAME.search(above.rstrip(" \t"))
        and not _LONG_NUMBER.match(m.string, m.start("number"))
    )


def _is_name_and_value(m: re.Match, words: list[str]) -> bool:
    """Whether what reads as the address *m* is a name and what a list or a letter says beside
    it: "Mette Holm 12. maj 2024", "4711 Jensen Lund 1.250,00 kr". Its last word is a surname
    as well, its number goes on, and a listed first name or four digits come before."""
    if not _STREET_OR_SURNAME.search(words[-1]) or not _number_goes_on(m):
        return False
    first_names = bundled_first_names()

    def is_first_name(word: str) -> bool:
        return word.casefold() in first_names and not (
            len(word) <= SHORT_NAME_LETTERS and word.isupper()
        )

    before = _WORD_BEFORE_STREET.search(m.string[max(0, m.start() - 40) : m.start()])
    after = before is not None and (
        is_first_name(before[1]) or _is_postcode_of_name(m, before)
    )
    if "\n" in m["street"]:  # the line below may open with a street
        return False
    if "\n" in m.string[m.end("street") : m.start("number")]:
        return after
    return after or any(map(is_first_name, words[:-1]))


def _dk_address_validate(m: re.Match):
    """A street then a number: Danish ("Nørregade 4"), or two words or more ending in an
    English street word ("Baker Street 221"; a lone "Close 3" is not a street).

    A name and the date, amount or long number beside it are no address
    (:func:`_is_name_and_value`).

    Without a postcode, a number that is the first group of an eight-digit phone number
    is no house number ("Ring til Mette Holm 23 45 67 89", "Holm 2345 6789"), and the
    English order counts only for a house number of up to three digits that ends the line
    or comes before a comma, after a first word that is no first name or title: Lane and Way
    are surnames too ("Nathan Lane 23"), and "the Square 3 judges" is no address.
    """
    street = m.group("street")
    words = street.split()
    danish = re.search(_DK_STREET_SUFFIX + r"$", words[-1], re.IGNORECASE) is not None
    english = len(words) > 1 and re.fullmatch(_EN_STREET_WORD, words[-1]) is not None
    if m.group("post"):
        return 0.95
    rest = m.string[m.end() :]
    digits = re.match(r"\d+", m.group("number")).group()
    if _is_name_and_value(m, words):
        return False
    if (
        len(digits) == 2
        and re.match(r"[ \t]\d{2}[ \t]\d{2}[ \t]\d{2}(?![ \t]?\d)", rest)
    ) or (len(digits) == 4 and re.match(r"[ \t-]\d{4}(?![ \t]?\d)", rest)):
        return False
    if danish:
        return 0.8
    if (
        english
        and len(digits) <= 3
        and words[-2].casefold() not in bundled_first_names()
        and not re.fullmatch(_TITLES + r"\.?", words[-2])
        and re.match(r"[ \t]*(?:$|[,;\r\n])", rest)
    ):
        return 0.8
    return False


_CUR = r"(?:DKK|kr\.?|EUR|€|USD|\$|£|GBP|SEK|NOK|CHF)"
# As a suffix, "kr." keeps its period only when the sentence goes on in lower case; before an
# upper-case word or the end of the text the period is the sentence's, not the unit's.
_CUR_SUFFIX = rf"(?:DKK|kr\.(?!\s*(?:[{_UC}]|$))|kr|EUR|€|USD|\$|£|GBP|SEK|NOK|CHF)"
_NUM = r"(?:\d{1,3}(?:[.,\s]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)"
_SCALE = r"(?:\s?(?:mio|mia|mill|millioner|million|billion|tusind|thousand|k)\.?(?=[\s,;)]|$))?"
_AMOUNT = re.compile(
    rf"(?<![\w.,]){_CUR}\s?{_NUM}{_SCALE}(?![\d])|(?<![\w.,]){_NUM}{_SCALE}\s?(?:{_CUR_SUFFIX}|,-)(?![{_LC}])"
)

#: What follows the day of a date: "12. maj", "12 May".
_MONTH_AFTER_DAY = re.compile(
    rf"\.?{_HSPACE}?(?:{_MONTHS_DA}|{_MONTHS_EN})(?![{_UC}{_LC}])"
)
#: Four digits that more digits follow: an account, or a phone with its country.
_LONG_NUMBER = re.compile(r"\d{4}[ \t-]\d{4,}")
#: What stands before the year of a date: "12. maj ", "12/5-".
_DATE_BEFORE_YEAR = re.compile(rf"(?:\d[./-]|(?:{_MONTHS_DA}|{_MONTHS_EN}),?\s)\Z")
_YEAR = r"(?!00)\d{4}"  # "0045" opens a phone
_DATE = re.compile(
    r"(?<!\d)(?:\d{4}-\d{2}-\d{2}|\d{1,2}[./-]\d{1,2}[./-](?:\d{4}|\d{2}))(?!\d)"
    rf"|(?<![\w])(?:den\s)?\d{{1,2}}\.?\s{_MONTHS_DA}(?:\s{_YEAR})?(?![{_LC}])"
    rf"|(?<![\w])\d{{1,2}}(?:st|nd|rd|th)?\s(?:of\s)?{_MONTHS_EN}(?:,?\s{_YEAR})?\b"
    rf"|(?<![\w]){_MONTHS_EN}\s\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s{_YEAR})?\b"
)

_NUMERIC_DATE = re.compile(r"(\d{1,4})[./-](\d{1,2})[./-](\d{1,4})")
#: A phone written as four pairs (dots or dashes, maybe after +45): never a date and two more digits.
_DOTTED_PHONE = re.compile(
    # four pairs with one separator, a dot or a dash, all through ("12-03-24-56"), and the
    # country prefix glued or not ("+4512.03.24.56", "0045.12.03.24.56"); never slashes,
    # which dk_phone does not read, so dropping the date there would leave it in clear
    # (only the phone's own separator joins it to more digits: "12.03.24.56-12.03.24.57" is two)
    "|".join(
        rf"(?:(?<![\d+])(?:\+45|0045)[\s.-]?|(?<!\d)(?<!\d{e}))"
        rf"\d{{2}}{e}\d{{2}}{e}\d{{2}}{e}\d{{2}}(?!\d|{e}\d)"
        for e in (r"\.", "-")
    )
)


def _date_validate(m: re.Match):
    """Drop a numeric date that is part of a phone written with dots (``Tlf.
    12.03.24.56``: four pairs, nothing more on either side), or that no calendar has:
    neither day-month (``23.04``) nor month-day (``04/23``) fits. Either would beat the
    phone and leave it in clear (nyms#127). Bounds only (31 days, 12 months): a day the
    month lacks (``30.02``) is still a date as written.

    >>> ok = lambda t: bool(_date_validate(_DATE.search(t)))
    >>> [ok(t) for t in ("23.04.24", "04/23/2024", "2024-03-05", "23.45.67", "12.34.56")]
    [True, True, True, False, False]
    >>> [ok(t) for t in ("Tlf. 12.03.24.56", "1.2.2024.2.2.2024", "12.03.2024.14.30")]
    [False, True, True]
    """
    num = _NUMERIC_DATE.fullmatch(m.group(0))
    if num is None:
        return True  # a date written with a month name
    if _inside_dotted_phone(m):
        return False
    a, b, c = (int(x) for x in num.groups())
    if len(num.group(1)) == 4:  # ISO: year-month-day
        return 1 <= b <= 12 and 1 <= c <= 31
    return (1 <= a <= 31 and 1 <= b <= 12) or (1 <= a <= 12 and 1 <= b <= 31)


_PLUS_CODE = re.compile(r"\+\d{0,3}[\s.-]?")
#: the longest text _DOTTED_PHONE reads ("0045." and four pairs with three separators), and
#: how far past its end its lookahead looks (a separator and a digit)
_DOTTED_PHONE_LONGEST = len("0045.") + len("12.34.56.78")
_DOTTED_PHONE_LOOKAHEAD = 2


def _inside_dotted_phone(m: re.Match) -> bool:
    """The date *m* lies inside a four-pair phone shape that a phone detector itself puts a
    phone on, so the phone is replaced in its place. Where none does ("Tlf.
    23456789+12-03-24-56"), the date stays, or nothing would replace the digits."""
    start = max(0, m.start() - 9)
    # a shape holding the date starts at or before it and is at most _DOTTED_PHONE_LONGEST
    # long; the search stops there, with room for the lookahead at the shape's end, rather
    # than at the end of the text (once per date: quadratic in a long document, nyms#91)
    stop = min(
        len(m.string), m.start() + _DOTTED_PHONE_LONGEST + _DOTTED_PHONE_LOOKAHEAD
    )
    for shape in _DOTTED_PHONE.finditer(m.string, start, stop):
        if shape.start() > m.start():
            return False
        if m.end() > shape.end():
            continue
        # a phone detector puts a phone exactly on the shape, or on it after a "+" country
        # code: one starting earlier ("Den 12/03/24.12-03-24-56" reads "24.12-03-24") may
        # lose to a date beside it, and then nothing would replace these digits
        for a in _phone_starts_by_end(m.string).get(shape.end(), ()):
            if a == shape.start() or _PLUS_CODE.fullmatch(m.string, a, shape.start()):
                return True
    return False


_CASE_ID_CODE = re.compile(r"\b(?:BS|SS|B|S|K|V)-\d{1,6}/\d{4}(?:-[A-Z]{3})?\b")
_CASE_ID_LABELLED = re.compile(
    r"(?i:(?:sagsnr|sags\s?nr|j\.?\s?nr|journalnr|sag\s?nr|case\s(?:no|number)|ref\.?\s?nr)\.?\s*:?\s*)(?P<id>[A-Z0-9][\w\-/]{3,}(?<![.,;]))"
)

_CREDENTIAL_PATTERNS = [
    ("aws_access_key_id", r"(?<![A-Z0-9])(?:AKIA|ASIA)[0-9A-Z]{16}(?![A-Z0-9])"),
    ("github_token", r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    ("github_pat", r"\bgithub_pat_[A-Za-z0-9_]{22,}\b"),
    ("anthropic_api_key", r"\bsk-ant-[A-Za-z0-9_\-]{20,}\b"),
    ("openai_api_key", r"\bsk-(?!ant-)[A-Za-z0-9_\-]{20,}\b"),
    ("stripe_key", r"\b[srp]k_(?:live|test)_[A-Za-z0-9]{16,}\b"),
    ("slack_token", r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b"),
    ("google_api_key", r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    (
        "json_web_token",
        r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]+",
    ),
    (
        "private_key_block",
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----",
    ),
    (
        "secret_assignment",
        r"(?i)(?<![A-Za-z0-9])(?:[A-Za-z0-9]+[_-])*(?:api[_-]?key|secret[_-]?\w*|passwd|password|access[_-]?token|auth[_-]?token|token|credential\w*)\b\s*[:=]\s*['\"]?((?=[^'\"\s]*[A-Za-z])(?=[^'\"\s]*\d)[A-Za-z0-9+/=_\-.]{16,})['\"]?",
    ),
]

_TITLES = (
    r"(?:\b(?:Hr|Fru|Frk|Mr|Mrs|Ms|Mx|Dr|Prof|Adv|Sir|hr|fru|frk|dr|prof|adv)\.?|\b(?:advokat|Advokat|direktør|Direktør|sagsøger|Sagsøger|"
    r"sagsøgte|Sagsøgte|klager|Klager|indklagede|Indklagede|lejer|Lejer|udlejer|Udlejer|vidne|Vidne|dommer|Dommer))"
)
#: After a title: one blank (as on main; "Dommer Quorndal: ..." is a speaker line, so no
#: label guard there beyond an abbreviation label such as "Sagsnr.:"), two or three blanks
#: ("Hr.  Holm", typed or justified text) but not into any label ("Advokat  Telefon:"), or
#: one line break with up to three blanks around it but not into a label line.
_TITLE_SEP = (
    rf"(?:{_HSPACE}(?!{_HSPACE})(?!{_CAP_WORD}\.{_HSPACE}?:)"
    rf"|{_HSPACE}{{2,3}}(?!{_HSPACE})(?!{_LABEL_SHAPE})"
    rf"|{_HSPACE}{{0,3}}(?:\r\n?|\n){_HSPACE}{{0,3}}(?!{_LABEL}))"
)
#: The name never starts with a title word that is used as one (abbreviated with a period, or
#: opening another name): in "Dommer   Hr. Quorndal" (a role column, then the person) the
#: name is the one after the second title, but "Fru Klager-Quorndal" and "Hr. Dommer kom"
#: are surnames.
_NOT_A_TITLE = rf"(?!{_TITLES}(?:(?<=\.)|{_TITLE_SEP}[{_UC}]))"
_ORG_SUFFIX = r"(?:ApS|A/S|I/S|IVS|K/S|P/S|Ltd\.?|Limited|Inc\.?|LLC|LLP|PLC|GmbH|AG|SA|S\.A\.|BV|B\.V\.|AB|AS|ASA|Oy|Oyj|Corp\.?|Co\.|Holding|Fonden|Foundation)"
#: "Hr. von Lund", not "Hr. von Lund ApS", which is a company.
_TITLED_PARTICLES = (
    rf"(?:{_TWO_PARTICLES}|v[ao]n){_HSPACE}"
    rf"(?!{_CAP_WORD}(?:{_NSEP}{_CAP_WORD}){{0,3}}{_NSEP}(?:&{_NSEP}{_CAP_WORD}{_NSEP})?"
    rf"{_ORG_SUFFIX}(?![{_UC}{_LC}]))"
)
_TITLE_NAME = re.compile(
    rf"{_TITLES}{_TITLE_SEP}{_NOT_A_TITLE}(?P<name>(?:{_INITIALS}|{_TITLED_PARTICLES})?{_CAP_WORD}{_NAME_TAIL})"
)

#: two to four capitalised words; ``first`` and ``rest`` split them for
#: :func:`_described_name_validate`
_HEURISTIC_NAME = re.compile(
    rf"(?<![{_UC}{_LC}\-])(?P<name>(?P<first>{_INITIALS}|{_CAP_WORD}){_NSEP}(?P<rest>(?:{_PARTICLE}{_NSEP})?{_CAP_WORD}(?:{_NSEP}(?:{_PARTICLE}{_NSEP})?{_CAP_WORD}){{0,2}}))(?![{_UC}{_LC}])"
)

#: A trade, a title or a job joined to a surname by a hyphen ("Nurse-Holm"): as often
#: a surname of two parts ("Bager-Lund"), so it is one value, never cut (nyms#147).
JOINED_NAME_DETECTOR = "joined_name"
_JOINED_NAME = re.compile(
    rf"(?<![\w\-'\u2019&@/.])(?P<name>(?P<first>[{_UC}][{_UC}{_LC}]+)-(?P<rest>[{_UC}][{_UC}{_LC}]+))"
    rf"(?=(?:['\u2019]?s)?(?![\w\-'\u2019@/]|\.\w))"
)


#: Words that a hyphen joins to a thing and not to a surname ("Hotel-Booking", "Senior-Level").
_JOINED_TO_THINGS = frozenset(
    "hotel kro kroen restaurant café cafe bageri gården gård familien familie familierne family"
    " families sales senior junior managing deputy project legal financial chief associate"
    " executive administrerende".split()
)
#: What a hyphen joins to a job without a name ("Nurse-Led Clinic").
_JOINED_NO_NAMES = frozenset(
    "led run based style patient assisted involved approved level only like friendly owned"
    " general practitioner midwife assistant aide arbejde kok uddannelse gerning".split()
)
#: Danish nouns in the definite form ("Advokat-Sagen", "Direktør-Kontrakten"), never "-sen".
_DEFINITE = re.compile(r"(?:erne|et|(?<![sez])en)\Z")
#: Surnames that end like one, and the words before a hyphen that are titles, never the first part
#: of such a noun ("Mrs-Hayden", "Nurse-Bennet").
_LIKE_DEFINITE = frozenset(
    "allen bowen bennet cohen cullen dalen hayden holten nguyen owen warren".split()
)
_ONLY_TITLES = BESIDE_NAMES | {"doktor", "doctor", "nurse"}


def _joined_name_validate(m: re.Match) -> bool:
    before, after = m.group("first").casefold(), m.group("rest").casefold()
    if m.group("first").isupper() and len(before) < 4:
        return False  # a code ("MRS-REK")
    return (
        before in (NOT_GIVEN_NAMES | JOB_WORDS | BESIDE_NAMES) - CONJUNCTIONS
        and before not in _JOINED_TO_THINGS
        and not after.endswith(ORGANISATION_ENDINGS)
        and not (
            _DEFINITE.search(after)
            and before not in _ONLY_TITLES
            and after not in _LIKE_DEFINITE
        )
        and not any(
            after in words
            for words in (
                *(NAME_STOPWORDS, HEADING_WORDS, BUSINESS_WORDS, FORM_WORDS),
                *(JOB_WORDS, NOT_GIVEN_NAMES, BESIDE_NAMES, _JOINED_NO_NAMES),
            )
        )
    )


def is_joined_name(name: str) -> bool:
    """Whether *name* is a trade or a title joined to a surname.

    >>> [is_joined_name(n) for n in ("Nurse-Holm", "Nurse-Led", "Anne-Holm")]
    [True, False, False]
    """
    m = _JOINED_NAME.fullmatch(name)
    return bool(m and _joined_name_validate(m))


#: A name typed with a wide gap between two of its words ("Anne  Berg", "Anne Marie  Berg",
#: "Anne  Berg Jensen"). The gap may be the edge of a table's column too, so
#: :func:`_spaced_name_validate` wants nothing but given names before it. A company's
#: suffix after it makes it no person ("Anne  Berg ApS").
_WIDE = rf"{_HSPACE}{{2,3}}"
_SPACED_NAME = re.compile(
    rf"(?<![{_UC}{_LC}\-])(?P<name>(?P<first>{_CAP_WORD})"
    rf"(?:(?:{_HSPACE}(?:{_CAP_WORD}|[{_UC}]\.)){{1,2}}{_WIDE}(?P<one>(?:{_PARTICLE}{_HSPACE})?{_CAP_WORD})(?!{_HSPACE}{_CAP_WORD})"
    rf"|{_WIDE}(?P<rest>(?:{_PARTICLE}{_HSPACE})?{_CAP_WORD}(?:{_HSPACE}{_CAP_WORD}){{0,2}})))"
    rf"(?![{_UC}{_LC}\-\d]|\.?{_HSPACE}?:|{_HSPACE}+{_ORG_SUFFIX}(?![{_UC}{_LC}]))"
)

_ORG_NAME = re.compile(
    rf"(?<![{_UC}{_LC}\-])(?P<name>{_CAP_WORD}(?:{_NSEP}(?:(?:&|og|and|{_ONE_PARTICLE}){_NSEP})?{_CAP_WORD}){{0,4}}{_NSEP}{_ORG_SUFFIX})(?![{_UC}{_LC}])"
)

#: Words of headings and form fields ("Medical Record Number", "Employment Contract"): a
#: Title Case sequence starting or ending with one is a heading, not a person.
HEADING_WORDS = frozenset(
    (
        "number numbers no name names id form details detail information info summary review "
        "results result comments comment instructions instruction terms services service "
        "portal system systems contract certificate notice application record records "
        "address email phone date reading price issue criteria components component "
        "section chapter appendix report agreement policy statement order consent "
        "guardian parent employee customer applicant account routing security social "
        "medical backup recovery onboarding"
    ).split()
)


#: How far either side of a name a line's ends are looked for (characters).
LINE_WINDOW = 256


def _is_heading_or_label(m: re.Match, *, min_words: int = 3) -> bool:
    """The match is a whole line of at least *min_words* words ("Quarterly Review Summary")
    or a label before a colon ("Medical Record Number: 123"): Title Case, but a heading or a
    form field, not a name. A two-word line alone may be a signature, so it stays a name."""
    text, start, end = m.string, m.start("name"), m.end("name")
    if text[end : end + 1] == ":":
        return True
    # the line's ends, looked for within LINE_WINDOW only: a name with that much text
    # beside it on its line is no whole line (and a long line costs no full scan)
    lo, hi = max(0, start - LINE_WINDOW), min(len(text), end + LINE_WINDOW)
    nl = text.rfind("\n", lo, start)
    line_end = text.find("\n", end, hi)
    if (nl < 0 and lo > 0) or (line_end < 0 and hi < len(text)):
        return False
    line_start = nl + 1
    line_end = hi if line_end < 0 else line_end
    i = line_start  # the last character before the line, past white space, never copied
    floor = max(0, line_start - LINE_WINDOW)
    while i > floor and text[i - 1].isspace():
        i -= 1
    if i == floor and floor > 0 and text[i - 1].isspace():
        return False  # that much white space above: read as no heading, the name stays
    signature = i > 0 and text[i - 1] == ","  # "Regards," then the sender's name below
    whole_line = (
        not signature
        and len(m.group("name").split()) >= min_words
        and not text[line_start:start].strip(" \t#*-•>")
        and not text[end:line_end].strip()
    )
    return whole_line


def _described(m: re.Match) -> bool:
    """The match opens with a word that is no given name and stands before a surname
    (:data:`~nyms.lexicon.NOT_GIVEN_NAMES`: "Bager Jensen", "Familien Jensen") that is not
    also one of the name's own words ("Smed Smed Hansen": Smed is a surname too)."""
    first = m.group("first").casefold()
    return first in NOT_GIVEN_NAMES and first not in re.split(
        r"[\s-]+", m.group("rest").casefold()
    )


#: "O'Hara Smith", "Holm-O'Hara Smith", from the name itself: the heuristic's run may open
#: one word earlier ("Kontakt O'Hara Smith"), or score low because it opens a sentence. A
#: stopword ends it, in capitals too ("ROSE O'HARA SMITH OG PETER HOLM").
_ELIDED_NAME = re.compile(
    rf"(?<![{_UC}{_LC}\-])(?P<name>(?=(?:[{_UC}][{_UC}{_LC}]+-)?[ODLdl]['\u2019]){_CAP_WORD}"
    rf"(?:{_NSEP}(?:{_PARTICLE}{_NSEP})?"
    rf"(?!(?i:{'|'.join(map(re.escape, sorted(NAME_STOPWORDS)))})(?![{_UC}{_LC}])){_CAP_WORD}"
    rf"){{1,3}})(?![{_UC}{_LC}])"
)


def _elided_name_validate(m: re.Match):
    """An elided prefix marks a name even where a sentence opens; a heading or a stopword at
    its end is judged as :func:`_heuristic_score` judges it."""
    words = m.group("name").split()
    last = words[-1].casefold()
    return last not in NAME_STOPWORDS and not (
        last in HEADING_WORDS and len(words) >= 3
    )


def _title_name_validate(m: re.Match):
    """No name when all that follows the title is another title ("Direktør Hr"), or when a
    word in small letters is no title there ("kl. 3 hr. Det ...", "min fru. Hun ...")."""
    words = {w.strip(".").casefold() for w in m.group("name").split()}
    first = m.group("name").split()[0]
    if (
        m.group()[0].islower()
        and first[0].isupper()  # "advokat de la Cour" is one
        and first.casefold() in NAME_STOPWORDS | PRONOUNS
    ):
        return False
    return False if words <= BESIDE_NAMES else None


def _heuristic_name_validate(m: re.Match):
    """The heuristic's score for a capitalised run, or ``False``; a run that opens with a
    word that is no given name is :func:`_described_name_validate`'s."""
    words = {w.casefold() for w in m.group("name").split()}
    if words <= BESIDE_NAMES | JOB_WORDS and words & BESIDE_NAMES:
        return False  # "Direktør Hr"
    return False if _described_name_validate(m) else _heuristic_score(m)


def _two_particle_name_validate(m: re.Match) -> bool:
    """Whether a run with two particles opens as a name does, not with a word of sentences,
    headings, trades, forms or firms."""
    first = m.group("name").split()[0].casefold().rstrip(".")
    return (
        first not in _OPENS_NO_NAME
        or _MONTH_NAME.match(m.string, m.start("name")) is not None
    )


def _described_name_validate(m: re.Match):
    """ "Bager Jensen", "Hotel Christiansen": the surname alone, at the score the whole run
    would have had, so the word before it never stands for the person (nyms#108)."""
    if not _described(m):
        return False
    # the first capitalised word of the rest (after a particle: "Familien de Quorndahl")
    rest = [
        w
        for w in m.group("rest").split()
        if not re.fullmatch(_PARTICLE, w, re.IGNORECASE)
    ]
    if not rest or rest[0].casefold() in NAME_STOPWORDS:
        return False
    if all(w.casefold() in BESIDE_NAMES for w in rest):
        return False  # "Direktør Hr"
    return _heuristic_score(m)


def _spaced_name_validate(m: re.Match):
    """ "Anne  Berg": a listed first name, a wide gap, then what can be a surname. Two
    columns of a table are no one name: two people ("Anne  Mette", "Anne Berg  Mette Holm"),
    or a person and a role or a status ("Anne Berg  Partner", "Anne  Betalt"). Where an address starts
    after the gap ("Jens  Baggesens Vej 12"), it keeps its words; so does
    anything else that is no person (:meth:`nyms.core.Pseudonymiser._decide`)."""
    before = m.string[max(0, m.start() - 2) : m.start()]
    if before[-1:].isspace() and before[:1].isupper():
        return False  # "B Anne  Berg": the run starts earlier
    listed = bundled_first_names()
    words = [w.casefold() for w in m.group("name").split()]
    after = (m.group("one") or m.group("rest")).casefold().split()
    middle = words[1 : len(words) - len(after)]
    while len(after) > 1 and re.fullmatch(_PARTICLE, after[0], re.IGNORECASE):
        after = after[1:]  # "Anne  da Peter Holm" is two people too
    if (
        words[0].split("-")[0] not in listed
        or words[0] in NAME_STOPWORDS
        or not all(w.endswith(".") or w in listed for w in middle)
        or after[0] in listed
        or re.fullmatch(_TITLES, after[-1], re.IGNORECASE)
        or _DK_ADDRESS.match(m.string, m.start("one" if m.group("one") else "rest"))
    ):
        return False
    no_name = (
        NAME_STOPWORDS | HEADING_WORDS | NOBODYS_NAMES | NOT_GIVEN_NAMES | STATUS_WORDS
    )
    return False if any(w in no_name for w in words[1:]) else 0.9


#: What a letter numbers: "bilag A."
_LETTERED = re.compile(
    r"\b(?:bilag|litra|punkt|pkt\.?|afsnit|opgang|bygning|annex|appendix|section|exhibit"
    r"|schedule|afdeling|afd\.?|plan|hold|gruppe|blok|lejlighed|lokale|fase|trin|model|type"
    r"|klasse|zone|vitamin|group|block|room|unit|phase|step|class|team)[ \t\xa0]\Z",
    re.IGNORECASE,
)
#: The initials that end where a surname starts.
_INITIALS_BEFORE = re.compile(rf"(?<![\w.\-'\u2019])(?:[{_UC}]\.{_HSPACE}?){{1,3}}\Z")


#: The initials after a surname that a comma turned round ("Holm, M. K."), not those of the
#: next name of a list ("Holm, M. Jensen").
_INITIALS_AFTER = re.compile(
    rf",{_HSPACE}[{_UC}]\.(?:{_HSPACE}?[{_UC}]\.){{0,2}}(?!{_HSPACE}?-?(?:{_PARTICLE}{_HSPACE})?(?:[dl]['\u2019])?[{_UC}])(?!\w)"
)

_FILE_SUFFIX = re.compile(r"\.\w")
_TURNED = re.compile(rf"[^\s,]+,{_HSPACE}[{_UC}]\.")

#: Initials that stand apart from the word after them: a line break, a wide gap or a
#: zero-width space between.
_INITIALS_APART = re.compile(
    rf"(?<![\w.\-'\u2019])(?:[{_UC}]\.(?:{_HSPACE}|\u200b){{0,3}}){{1,3}}(?:\n{_HSPACE}{{0,3}})?\Z"
)
#: A word that leads up to a person or an address.
_LEADS_UP = re.compile(
    rf"(?:(?<![\w-])[{_LC}]+|\b(?i:kontakt|ring|adresse|bor|att\.?|contact|call|address)):?"
    rf"(?:{_HSPACE})+\Z"
)


#: Last words of a company named after someone ("Peter Hansen Auto"): no surname.
BUSINESS_WORDS = frozenset(
    (
        "auto bank bageri børnehave cafe café forsikring frisør hotel kiosk klinik "
        "revision skole vvs school shop garage"
    ).split()
)

#: Words of sentences, headings, trades, forms and firms, which open no name.
_OPENS_NO_NAME = (
    NAME_STOPWORDS | HEADING_WORDS | JOB_WORDS | FORM_WORDS | BUSINESS_WORDS
)
#: First names that are months too: not after the day of a date, or a word before a month.
_MONTH_FIRST_NAME = (
    r"(?<!\d[ \t\xa0])(?<!\d\.)(?<!\d\.[ \t\xa0])(?<!\d\.[ \t\xa0]{2})"
    + "".join(
        rf"(?<!\b(?i:{w})\s)"
        for w in ("in", "since", "until", "during", "last", "next")
    )
    + rf"(?:{'|'.join(MONTHS_AS_NAMES)})"
)
#: "Zorb Dahl van der Holm", from the first word that can open a name (nyms#179) up to the surname: what follows it ("DKK", "Det") would make
#: :data:`_HEURISTIC_NAME` refuse the whole run (nyms#177).
_TWO_PARTICLE_NAME = re.compile(
    # not from a town before it ("8000 Aarhus Zorb van der Holm", nyms#179)
    rf"(?<![{_UC}{_LC}\-])(?:(?<=\d{{4}}\s){_LARGE_TOWN}{_HSPACE})?"
    rf"(?P<name>(?:{_MONTH_FIRST_NAME}{_NSEP}(?:(?:{_CAP_WORD}|[{_UC}]\.){_NSEP}){{0,2}}"
    rf"|(?!(?i:{'|'.join(map(re.escape, sorted(_OPENS_NO_NAME)))})(?![{_UC}{_LC}\-]|\.[{_UC}]))"
    rf"(?:{_INITIALS}|{_CAP_WORD}){_NSEP}(?:(?:{_CAP_WORD}|[{_UC}]\.){_NSEP})?)"
    rf"{_TWO_PARTICLES}{_NSEP}{_CAP_WORD})(?![{_UC}{_LC}])"
)


#: A line that is a full name, alone or before a mark or a number ("- Bent Hansen, formand",
#: "Bent Hansen 23 45 67 89").
_NAME_LINE = re.compile(
    rf"[ \t]*(?:[-*•][ \t]+)?(?P<name>{_CAP_WORD}(?:{_HSPACE}(?:{_PARTICLE}{_HSPACE})?"
    rf"(?:{_CAP_WORD}|[{_UC}]\.)){{0,3}}{_HSPACE}(?:{_PARTICLE}{_HSPACE})?{_CAP_WORD})[ \t]*(?=[,;:.(+\d\r]|$)"
)
#: The start of a line that says how to reach the person above.
_CONTACT_LINE = re.compile(
    r"[ \t]*(?:tlf|tel|telefon|telephone|mobil|mobile|mob|phone|fax|e-?mail|mail|direkte|direct|cvr|web)"
    r"(?:\.|\b)(?:[ \t]*(?:nr|no)\b\.?)?[ \t]*(?:[:+\d(]|[ \t\r]*$)",
    re.IGNORECASE,
)


#: The words a line of a letter opens with, which are no part of the name or the town above.
_LETTER_WORDS = re.compile(
    r"[ \t]*(?:kære|hej|hejsa|goddag|dear|hello|tak(?![ \t]+(?-i:(?:(?:van|von|de|der|den|da|af|la|le|di|du)[ \t]+){0,2}[A-ZÆØÅ]))|mvh|hilsen|hilsner|thanks|thank you|regards"
    r"|(?:med |de )?(?:venlig|venlige|kærlig|kærlige|bedste) (?:hilsen|hilsner)"
    r"|mange (?:tak|hilsner)|many thanks|(?:best|kind|warm|warmest) (?:regards|wishes)"
    r"|(?:yours )?sincerely)(?![^\W_]|-)[.,!]?",
    re.IGNORECASE,
)


def _job_or_contact_line(line: str, *, or_part: bool = False) -> bool:
    """A line that names no one: a job ("Advokat", "Senior Engineer") or a way to reach the
    person ("Tlf. 12 34 56 78"). With *or_part* it is the end of a name's line, where
    "Partner" is a job too."""
    words = re.findall(r"[^\W\d_]+", line.casefold())
    jobs = JOB_WORDS | ROLE_SURNAMES if or_part else JOB_WORDS
    return bool(_CONTACT_LINE.match(line)) or (
        bool(words) and all(w in jobs or w in ("og", "and", "for") for w in words)
    )


#: The second line of a street wrapped in a sentence: "Vej 3", "Andersens Vej 3".
_WRAPPED_STREET = re.compile(rf"(?:\S*s\s)?{_DK_STREET_SUFFIX}\s\d", re.IGNORECASE)


def split_name_above(span: Span, text: str) -> list[Span]:
    """An address that runs up into the addressee's name on the line above it, as the two
    it is: the name, and the address from the street line on (nyms#121). The address
    pattern reads "Peter Jensen\\nVej 1" whole, because a street may have several words;
    inside it the name was never known, and stayed in clear wherever it came back.

    Only a line that opens with a listed first name is a name: a heading, a company or an
    association above a street is not told from an unlisted one. A line between the name and
    the street (a role) stays with the address. The start of a street over two lines ("Peter
    Bangs\\nVej 10", "på Hans Christian\\nAndersens Vej 3") is no name.

    >>> t = "Peter Smed Jensen\\nVej 1"
    >>> [(s.entity_type, s.text) for s in split_name_above(Span(0, len(t), 'ADDRESS', t, 0.8, 'dk_address'), t)]
    [('PERSON', 'Peter Smed Jensen'), ('ADDRESS', 'Vej 1')]
    """
    if span.detector != "dk_address" or "\n" not in span.text:
        return [span]
    m = _DK_ADDRESS.fullmatch(text, span.start, span.end)
    if m is None:
        return [span]
    cut = m.group("street").find("\n")
    end, below = span.start + cut, span.start + cut + 1
    if cut < 0 or not _is_addressee(span.start, below, span.end, text):
        return [span]
    return [
        replace(span, end=end, entity_type="PERSON", text=text[span.start : end]),
        replace(span, start=below, text=text[below : span.end]),
    ]


def _is_addressee(
    start: int,
    below: int,
    end: int,
    text: str,
    *,
    is_name: bool = False,
    name_end: int | None = None,
) -> bool:
    """Whether *text* has a person's name from *start* to the end of its line, and from
    *below*, the start of the next line, to *end* a street of its own. With *is_name* the
    line was read as a name already, from its place. *name_end* is where that line ends,
    when a role stands between it and the street."""
    written = text[start : below - 1 if name_end is None else name_end].split()
    # "der" of "Rasmus van der Berg" is no word of a sentence
    particles = {
        i
        for i, (word, after) in enumerate(zip(written, written[1:]))
        if re.fullmatch(_PARTICLE, word)
        and (after[0].isupper() or re.fullmatch(_PARTICLE, after))
    }
    words = [w.casefold() for i, w in enumerate(written) if i not in particles]
    listed = bool(words) and (
        words[0].split("-")[0] in bundled_first_names()
        or _MONTH_NAME.match(text, start) is not None
    )
    street = _DK_ADDRESS.fullmatch(text, below, end)
    before = text[text.rfind("\n", 0, start) + 1 : start].strip(" \t#*-•>")
    return not (
        len(words) < 2
        # "Jan" is a month and a first name
        or any(w in NAME_STOPWORDS or w in HEADING_WORDS for w in words[listed:])
        or words[0] in NOT_GIVEN_NAMES
        or words[-1] in NOBODYS_NAMES
        or street is None
        or _dk_address_validate(street) is False
        or (
            words[-1].endswith("s")
            and re.fullmatch(_DK_STREET_SUFFIX, street.group("street"), re.IGNORECASE)
        )
        or not (listed or is_name)
        or words[-1] in BUSINESS_WORDS
        or (before and not is_name and _WRAPPED_STREET.match(text, below))
    )


def _at_sentence_start(text: str, i: int) -> bool:
    """Only white space between the start of *text* or the end of a sentence (``.!?:``) and
    position *i*; reads back over the white space only, never copies the text."""
    while i > 0 and text[i - 1].isspace():
        i -= 1
    return i == 0 or text[i - 1] in ".!?:"


def _heuristic_score(m: re.Match):
    words = m.group("name").split()
    if (
        words[0].casefold().rstrip(".") in NAME_STOPWORDS
        or words[-1].casefold() in NAME_STOPWORDS
    ):
        return False
    if all(w.casefold() in NAME_STOPWORDS for w in words):
        return False
    first_name = words[0].casefold() in bundled_first_names()
    if words[0].casefold() in HEADING_WORDS:
        return False
    if _HAS_TWO_PARTICLES.search(m.group("name")) and _two_particle_name_validate(m):
        return 0.5
    # A heading word at the end is also a surname often enough (Price, Parent, Reading,
    # Order): it makes a heading only on a line or label of its own, or in three words or
    # more that do not open with a first name. "Tom Parent called" stays a name; a phrase
    # replaced by mistake comes back, a name left in clear does not.
    if words[-1].casefold() in HEADING_WORDS and (
        _is_heading_or_label(m, min_words=2) or (len(words) >= 3 and not first_name)
    ):
        return False
    if _is_heading_or_label(m, min_words=3) and not first_name:
        return False
    return 0.4 if _at_sentence_start(m.string, m.start()) else 0.5


#: Street words that are hardly ever a surname's end ("Vestergade", never "Lindholm").
_STREET_ONLY = re.compile(
    r"(?:gaden?|vej(?:en)?|allé|stræde|boulevard|plads)$", re.IGNORECASE
)
#: "van der Holm" of "Mette van der Holm".
_PARTICLES_AND_SURNAME = re.compile(
    rf"(?<!\S){_PARTICLE}\s+(?P<surname>{_CAP_WORD})(?!\S)"
)
#: ". June Holm van der Vexholt" after a number: her name, not a date.
_MONTH_OPENS_A_NAME = re.compile(
    rf"[.\s]*(?:{'|'.join(MONTHS_AS_NAMES)})\s+(?:{_CAP_WORD}\s+){{0,2}}{_TWO_PARTICLES}\s"
)
_AFTER_PARTICLE = re.compile(rf"(?<!\S)(?i:{_PARTICLE})\s\Z")
#: White space and particles a name cannot end with.
_TRAILING = re.compile(rf"(?:\s+{_PARTICLE})*\s*$")
#: "\nVan" of "Peter de la Cour\nVan der Goes Vej 3" opens the street, once its rest is one.
_PARTICLE_BELOW = re.compile(rf"\s*\n\s*(?i:{_PARTICLE})\Z")
_MONTH_NAME = re.compile(rf"{_MONTH_FIRST_NAME}\s")
#: Two particles in a row stand in a name ("Zorb van der Quist"), hardly ever in a heading.
_HAS_TWO_PARTICLES = re.compile(rf"(?<!\S){_TWO_PARTICLES}\s")
_ENDS_WITH_TWO_PARTICLES = re.compile(rf"(?<!\S){_TWO_PARTICLES}\s\Z")
#: A street of one word that is a surname as often ("Lund 12"), and nothing after the number.
_SURNAME_AND_NUMBER = re.compile(
    rf"(?!\S*(?i:gade|gaden|vej|vejen|allé|alle|stræde|boulevard|plads)\s){_CAP_WORD}\s\d+"
)
#: "20261014", a date without its marks.
_PLAIN_DATE = re.compile(r"(?:19|20)\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])")
#: A label read as the last word of the name before it ("Jan Jensen\\tTlf. 23 45 67 89").
_LABEL_AFTER = re.compile(
    rf"{_HSPACE}+(?:tlf|tel|telefon|telephone|mobile?|phone|fax|e-?mail|mail|web|cvr|cpr)$",
    re.IGNORECASE,
)
#: Between a name and the number after it: a blank, a comma, a line break.
_NAME_GAP = re.compile(r"(?:[,:]?[ \t\xa0]{1,2}|[ \t]?\n)$")
#: What a phone number is said to be, beside the labels of :data:`nyms.lexicon.FORM_WORDS`.
PHONE_WORDS = frozenset(
    "arbejde privat direkte lokal lokalnummer kontor hjem hjemme fax omstilling hovednummer"
    " vagt vagttelefon work home office direct ext extension switchboard cell".split()
)
#: Nothing more on the line, and its end.
_LINE_END = re.compile(r"[ \t\xa0,]*(?:\n|\Z)")
_ALONE = re.compile(
    rf"{_LINE_END.pattern}|[.;:]?[ \t]*(?:\n|\Z)"
    r"|,?[ \t]+(?:(?i:tlf|tel|telefon|mobil|phone)[.:]*[ \t]*)?[+(]?\d"
)
_NAME_STEP_RE = re.compile(_NAME_STEP)
#: What a row of a table opens with: "Room 1204", "Kundenr. 4711", "Kunde nr. 12", "Sag #7".
#: Before a longer number (a phone's, a person's) only a known label counts: another word is a
#: name (:data:`_SHORT_NUMBER`).
_ROW_LABEL = re.compile(
    rf"{_HSPACE}*(?P<label>{_CAP_WORD}(?:-[{_LC}]+)?)[.:]?{_HSPACE}?"
    rf"(?:(?:(?i:nr|no)[.:]{{0,2}})?{_HSPACE}?|#)(?P<digits>\d)"
)
#: A number of a row, not a phone's or a person's.
_SHORT_NUMBER = re.compile(rf"\d{{1,5}}(?![\d-]|{_HSPACE}\d)")
#: One more word of a name, on its line.
_STEP_ON_LINE = re.compile(
    rf"{_HSPACE}(?:{_PARTICLE}{_HSPACE})?(?P<word>{_CAP_WORD}|[{_UC}]\.)(?![{_UC}{_LC}])"
)
#: The words of texts and forms, which are no part of a name.
_NO_NAME = (
    NAME_STOPWORDS | HEADING_WORDS | JOB_WORDS | NOT_NAMES | FORM_WORDS | PHONE_WORDS
)
#: What ends a name on its line.
_NO_NAME_GOES_ON = _NO_NAME | {"samt", "mod", "vs", "v", "about"}
#: What numbers the rows of a table and names nobody ("Room 1204"); any word that ends in "nr"
#: or "nummer" is one as well.
_ROW_WORDS = frozenset(
    """
    room apartment apt flat unit seat order invoice row batch record question answer version
    item ref reference id no number account customer client patient member employee tenant
    phone tlf telefon mobil mobile journal
    kunde kunden klient klienten patienten medlem medarbejder lejer lejemål lejlighed værelse
    bolig etage plads bord faktura ordre linje række side sag sagen gruppe spørgsmål svar bilag
    punkt konto
    """.split()
)
#: What stands right after a name on its line and is no word of it.
_BESIDE_A_NAME = (
    JOB_WORDS
    | PHONE_WORDS
    | frozenset("dkk kr eur usd gbp sek nok chf cpr cvr".split())
)
#: The detectors of a name that is in a list, or has the shape of one, which no town has.
_NAMES_NO_TOWN_HAS = frozenset(
    {"first_names", "two_particle_name", "elided_name", LISTED_SURNAME_DETECTOR}
)
#: What a listed first name alone scores.
SINGLE_WORD_SCORE = 0.85

#: a bundled first name this short ("Ib", "Bo", "Ea") is also a word: it counts only in
#: Title Case and with a surname (nyms#86)
SHORT_NAME_LETTERS = 2


def _bundled_names(kind: str, languages: tuple[str, ...]) -> frozenset[str]:
    """Every ``{kind}_{lang}.txt`` and ``{kind}_{lang}_<source>.txt`` in ``nyms.data.names``
    (sources and licences: its ``NOTICE.md``), casefolded."""
    folder = resources.files("nyms.data.names")
    names: set[str] = set()
    for lang in languages:
        pattern = re.compile(rf"{kind}_{lang}(?:_[a-z]+)?\.txt")
        for f in folder.iterdir():
            if pattern.fullmatch(f.name):
                names.update(w.casefold() for w in f.read_text("utf-8").split())
    return frozenset(names)


@lru_cache(maxsize=None)
def bundled_first_names(*languages: str) -> frozenset[str]:
    """The bundled first-name gazetteers (``da``, ``en``), casefolded.

    >>> 'rasmus' in bundled_first_names('da')
    True
    """
    return _bundled_names("first_names", languages or ("da", "en"))


@lru_cache(maxsize=None)
def bundled_surnames(*languages: str) -> frozenset[str]:
    """The bundled surnames (``da``: Statistics Denmark's most common), casefolded. The
    detector ``listed_surname`` reads one that stands alone (:func:`_listed_surname`).

    >>> 'jensen' in bundled_surnames('da')
    True
    """
    return _bundled_names("surnames", languages or ("da",))


def _listed_surname(*languages: str) -> Detector:
    """A common surname with no first name or title before it ("Ifølge Pedersen", "Bager
    Jensen"). Whatever stands before it stays, an initial too: at the start of a sentence
    nothing tells "Zerlinda Hansen" from "Yesterday Jensen", and a word taken into a name
    would stand for that person from then on (nyms#109). No
    stronger than a guess, so a company, an address or a model's reading wins. Not the
    company named after someone ("Jensens Bøfhus", "Hansen & Søn").

    >>> d = _listed_surname("da")
    >>> [s.text for s in d("Bager Jensen kender M. Hansen. Pedersens bil. Jensens Bøfhus.")]
    ['Jensen', 'Hansen', 'Pedersen']
    """
    words = sorted(bundled_surnames(*languages), key=len, reverse=True)
    alt = "|".join(
        f"{re.escape(w[0].upper())}(?:{re.escape(w[1:])}|{re.escape(w[1:].upper())})"
        for w in words
    )
    return Detector(
        LISTED_SURNAME_DETECTOR,
        "PERSON",
        re.compile(
            rf"(?<![\w\-'\u2019&@/.])(?P<name>{alt})"
            rf"(?=(?:['\u2019]?[sS](?!{_HSPACE}+[{_UC}])|['\u2019](?![{_UC}{_LC}]))?"
            rf"(?![\w\-'\u2019@/]|\.\w|{_HSPACE}*&(?!{_HSPACE}*(?:{alt})(?!\w))"
            rf"|{_HSPACE}+{_ORG_SUFFIX}(?!\w)))"
        ),
        0.5,
        None,
        "name",
    )


#: "d'Angelo" opens a name as a capital does.
_ELIDED_WORD = re.compile(rf"[ODLdl]['\u2019][{_UC}]")


def _either_apostrophe(patterns: Iterable[str]) -> str:
    """The alternation of *patterns*, a typed apostrophe in them matching either kind.

    >>> _either_apostrophe(["O'Brien", "Holm"]) == "O['\u2019]Brien|Holm"
    True
    """
    return "|".join(patterns).replace("'", "['\u2019]")


def gazetteer_detector(
    names: Iterable[str],
    *,
    name: str = "gazetteer",
    entity_type: str = "PERSON",
    score: float = 1.0,
    surname_tail: bool = True,
    value_of_name: Callable[[str], str | None] | None = None,
    single_word_score: float = SINGLE_WORD_SCORE,
    short_name_letters: int = 0,
    tail_over_lines: bool = True,
    next_names: Iterable[str] = (),
) -> Detector:
    """A detector for a list of known names (full names or first names), case-insensitive.

    A first name followed by capitalised words extends to the full name when *surname_tail*
    is true. A genitive ``s`` on the last word stays in the span; the mapping store decides
    whether it is a genitive of a known value. *value_of_name* may map the matched text to the
    canonical value it stands for (a surname to the full name). A first word of at most
    *short_name_letters* letters ("Ib", "Bo", "Ea") is a name only in Title Case and with
    a surname after it: alone, or in capitals, it is a word ("Bo i en lejlighed", "IB",
    "EA Games"). With *tail_over_lines* false the surname must be on its line. A tail ends before a conjunction and one of *names* or *next_names*.

    >>> d = gazetteer_detector(['Rasmus'])
    >>> [s.text for s in d('Rasmus Jensens bil, og Rasmus selv.')]
    ['Rasmus Jensens', 'Rasmus']
    """
    alts = sorted(
        {fold_apostrophes(n.strip()) for n in names if n.strip()}, key=len, reverse=True
    )
    if not alts:
        return Detector(name, entity_type, re.compile(r"(?!x)x"), score)
    # a short name is matched in Title Case only, and only before a capitalised word or a
    # hyphenated part: refused later, it would have eaten the name after it ("IB METTE
    # HANSEN" left in clear), so it must not match at all
    short = [n for n in alts if len(n) <= short_name_letters]
    alts = [n for n in alts if len(n) > short_name_letters]
    # "O'Brien" is found as "O\u2019Brien" too, the way word processors write it
    # and a name of several words over a line break ("Bo\\nSmith")
    alt = _either_apostrophe(re.escape(n).replace(r"\ ", r"[ \n]") for n in alts)
    alt = alt or r"(?!x)x"
    short_alt, listed = "", rf"(?i:{alt})"
    if short:
        titled = sorted({n[:1].upper() + n[1:].lower() for n in short})
        names_ = "|".join(map(re.escape, titled))
        before = rf"(?=-[{_UC}]|{_HSPACE}+(?:[ODLdl]['\u2019])?[{_UC}])"
        short_alt = f"|(?P<short>{names_}){before}"
        listed = rf"(?:{listed}|(?:{names_}){before})"
    others = sorted(
        {fold_apostrophes(n.strip()) for n in next_names if n.strip()}
        - {*alts, *short},
        key=len,
        reverse=True,
    )
    if others:
        listed = rf"(?:{listed}|(?i:{_either_apostrophe(map(re.escape, others))}))"
    # the tail never runs over a conjunction into the next listed name
    next_name = rf"{_NSEP}{_BETWEEN_NAMES}{_NSEP}{listed}(?![{_UC}{_LC}])"
    one_line = "" if tail_over_lines else r"(?![\r\n])"
    step = rf"(?:(?!{next_name}){one_line}{_NAME_STEP})"
    tail = rf"(?:{_LONG_NAME}{step}{{4}}|{step}{{0,3}})" if surname_tail else ""
    if tail and short:
        # a short name alone is refused: before a conjunction it keeps that word, and the
        # next name is left whole ("Bo And", "Anne")
        tail = rf"(?(short)(?:(?={next_name}){_NAME_STEP}|{tail})|{tail})"
    # The list is matched case-insensitively (headings are upper case) but the head must start
    # with a capital: "jan" in "1. jan. 2024" is a month, "Jan" is a name. A genitive "s" after
    # the name is matched but left outside the span.
    pattern = re.compile(
        rf"(?<![{_UC}{_LC}])(?P<name>(?:(?i:{alt}){short_alt})(?:-{_NO_AMOUNT}{_CAP_WORD})?{tail})(?:(?:'s|’s|s)(?![{_UC}{_LC}])|(?![{_UC}{_LC}]))"
    )

    def validate(m: re.Match):
        name = m.group("name")
        if not name[0].isupper() and not _ELIDED_WORD.match(name):
            return False
        words = name.split()
        head = words[0]
        # "Ib-Ole", "Bo-Erik": a compound with a capitalised second part is a name
        if len(head) <= short_name_letters and (
            len(words) < 2 or not head[1:].islower()
        ):
            return False
        return score if len(words) > 1 else min(score, single_word_score)

    value_of = (lambda m: value_of_name(m.group("name"))) if value_of_name else None
    over_lines = surname_tail and tail_over_lines and entity_type == "PERSON"
    return (LineRestartingDetector if over_lines else Detector)(
        name, entity_type, pattern, score, validate, "name", value_of=value_of
    )


def default_detectors(
    *, names: Iterable[str] = (), languages: tuple[str, ...] = ("da", "en")
) -> list[Detector]:
    """The deterministic detector set. *names* are the parties you already know.

    Order does not matter for the result (overlaps are resolved afterwards), only for the
    report's grouping.
    """
    from nyms.labelled import LabelledNames  # it is written with this module's patterns

    detectors = [
        Detector(
            "cpr",
            "CPR",
            # a space between the parts too ("CPR 010190 1234", a no-break space in Word and
            # PDF text), as the mapping already reads it; scored by _cpr_validate
            re.compile(r"(?<![\d])\d{6}(?:-|[ \xa0](?=\d{4}(?![\d])))?\d{4}(?![\d])"),
            0.9,
            _cpr_validate,
            context=(
                "cpr",
                "cpr-nr",
                "cpr-nummer",
                "personnummer",
                "personnr",
                "person nr",
                "pers.nr",
                "pers. nr",
                "fødselsnummer",
            ),
        ),
        Detector(
            "cvr",
            "CVR",
            re.compile(r"(?<![\w])\d{8}(?![\d])"),
            0.4,
            _cvr_validate,
            context=(
                "cvr",
                "cvr-nr",
                "cvr-nummer",
                "se-nr",
                "se-nummer",
                "vat",
                "moms",
            ),
        ),
        Detector("dk_vat", "CVR", re.compile(r"\bDK\s?\d{8}\b"), 0.95),
        # starts only where its run starts: a long run of dots or letters without an "@" is
        # read once, not once from every character (nyms#110)
        LeftExtendedDetector(
            "email", "EMAIL", re.compile(r"@[\w-]+(?:\.[\w-]+)+"), 1.0
        ),
        _DK_PHONE,
        _INTL_PHONE,
        Detector(
            "iban",
            "IBAN",
            re.compile(
                r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){2,7}(?:\s?[A-Z0-9]{1,4})?\b"
            ),
            1.0,
            _iban_validate,
        ),
        Detector(
            "dk_bank_account",
            "BANK_ACCOUNT",
            re.compile(
                r"(?<![\d])\d{4}(?:[\s-]|\s?(?i:konto(?:nr|nummer)?\.?)\s?)\d{6,10}(?![\d])"
            ),
            0.6,
            context=(
                "konto",
                "kontonr",
                "kontonummer",
                "reg",
                "reg.nr",
                "registreringsnummer",
                "account",
                "bank",
            ),
        ),
        Detector("dk_address", "ADDRESS", _DK_ADDRESS, 0.9, _dk_address_validate),
        Detector("en_address", "ADDRESS", _EN_ADDRESS, 0.9),
        Detector(
            "dk_postcode_city",
            "POSTCODE_CITY",
            re.compile(rf"(?<![\d]){_DK_POSTCODE_CITY}(?![{_LC}])"),
            0.6,
        ),
        Detector("amount", "AMOUNT", _AMOUNT, 0.95),
        _DateDetector("date", "DATE", _DATE, 0.9, _date_validate),
        Detector("case_id", "CASE_ID", _CASE_ID_CODE, 0.9),
        Detector("case_id_labelled", "CASE_ID", _CASE_ID_LABELLED, 0.9, None, "id"),
        Detector(
            "url",
            "URL",
            re.compile(r"\bhttps?://[^\s<>\"')\]]+|\bwww\.[^\s<>\"')\]]+"),
            1.0,
        ),
        Detector("org_name", "ORG", _ORG_NAME, 0.9, None, "name"),
        Detector(
            "title_name", "PERSON", _TITLE_NAME, 0.9, _title_name_validate, "name"
        ),
        LabelledNames(),
        Detector(
            "spaced_name", "PERSON", _SPACED_NAME, 0.9, _spaced_name_validate, "name"
        ),
        Detector(
            "heuristic_name",
            "PERSON",
            _HEURISTIC_NAME,
            0.5,
            _heuristic_name_validate,
            "name",
        ),
        Detector(
            "two_particle_name",
            "PERSON",
            _TWO_PARTICLE_NAME,
            0.5,
            _two_particle_name_validate,
            "name",
        ),
        Detector(
            "described_name",
            "PERSON",
            _HEURISTIC_NAME,
            0.5,
            _described_name_validate,
            "rest",
        ),
        Detector(
            *(JOINED_NAME_DETECTOR, "PERSON", _JOINED_NAME, 0.5),
            *(_joined_name_validate, "name"),
        ),
        Detector(
            "elided_name", "PERSON", _ELIDED_NAME, 0.5, _elided_name_validate, "name"
        ),
    ]
    detectors.extend(
        Detector(
            f"credential:{n}",
            "CREDENTIAL",
            re.compile(p),
            1.0,
            None,
            1 if n == "secret_assignment" else 0,
        )
        for n, p in _CREDENTIAL_PATTERNS
    )
    if languages:
        detectors.append(
            gazetteer_detector(
                bundled_first_names(*languages),
                name="first_names",
                score=0.9,
                short_name_letters=SHORT_NAME_LETTERS,
            )
        )
        if "da" in languages:
            detectors.append(_listed_surname("da"))
    names = [n for n in names if n and n.strip()]
    if names:
        # a full name ends with its line: what is below it is a job, a company or a street as
        # often as one more surname. One found over a line break is stored as it was declared
        full = [n for n in names if len(n.split()) > 1]
        for some, over_lines in ((full, False), (set(names) - set(full), True)):
            if some:
                detectors.append(
                    gazetteer_detector(
                        sorted(some),
                        name="known_names",
                        score=1.0,
                        tail_over_lines=over_lines,
                        next_names=names,
                        value_of_name=None if over_lines else _on_one_line,
                    )
                )
        if (
            full
        ):  # what may be a name below it is read as any guess is: anything else wins
            detectors.append(
                gazetteer_detector(
                    full, name="below_known_name", score=0.5, next_names=names
                )
            )
    return detectors


def _on_one_line(name: str) -> str | None:
    return " ".join(name.split()) if "\n" in name else None


def _not_before_a_name(
    validate: Validator,
    *,
    value_of: Callable[[str], str | None],
    is_person: Callable[[str, int], bool] = lambda text, at: False,
) -> Validator:
    """*validate*, refusing a match where it opens a run that ``described_name`` takes
    ("Smed" in "Smed Hansen": the word describes the surname after it, with the same
    pattern, particles and line breaks included), unless every word of that surname stands
    for the same known person as the match (*value_of*: "Smed Jensen" after "Peter Smed
    Jensen"); and one before a token that stands for a person (*is_person*, of a text and a
    place): that is such a run, replaced once already."""

    def refuse_before_a_name(m: re.Match):
        gap = re.match(_HSPACE, m.string[m.end() : m.end() + 1])
        if gap and is_person(m.string, m.end() + 1):
            return False
        run = _HEURISTIC_NAME.match(m.string, m.start("name"))
        if run is not None and run.start("first") == m.start("name"):
            if _described_name_validate(run) is not False:
                own = value_of(m.group("name"))
                own_words = {w.casefold() for w in (own or "").split()}
                if not own_words:
                    return False
                for w in run.group("rest").split():
                    if re.fullmatch(_PARTICLE, w, re.IGNORECASE):
                        continue
                    key = w.casefold()
                    if key not in own_words:
                        key = re.sub(r"(?:'s|’s|s)$", "", key)
                    # the person's own word, standing for no one else
                    other = value_of(key)
                    if key not in own_words or other not in (None, own):
                        return False
        return validate(m)

    return refuse_before_a_name


#: A month with its year (never the start of a phone number or an amount), and what only dates
#: open with before one ("In May 2024", "3 May 2024"): together no surname, unlike "Zorb May
#: 2024". "Signed by May 2024" and "to May 2000 Frederiksberg" may be the person: replaced.
_MONTH_AND_YEAR = re.compile(
    rf"{_MONTHS_EN}\s(?:19|20)\d\d(?!\w|[ ./-]?\d|\s?(?i:kr|dkk|eur|usd|gbp)\b|,-)"
)
_OPENS_A_DATE = re.compile(
    r"(?<!\w)(?:(?i:in|since|until|till|during|early|late|mid)"
    r"|\d{1,2}(?:st|nd|rd|th|\.)?)\s\Z"
)
#: the longest text _OPENS_A_DATE reads ("during "), and the character before it
_OPENS_A_DATE_REACH = 8


def _not_in_a_date(validate: Validator) -> Validator:
    """*validate*, refusing a word that is a month there ("May" of a known "Hans May" in "In
    May 2024"): replaced, it would come back as "In Hans May 2024" (nyms#177)."""

    def refuse_a_month(m: re.Match):
        start = m.start("name")
        if _MONTH_AND_YEAR.match(m.string, start) and _OPENS_A_DATE.search(
            m.string[max(0, start - _OPENS_A_DATE_REACH) : start]
        ):
            return False
        return validate(m)

    return refuse_a_month


def name_components(
    full_names: Iterable[str], *, nobodys_names: frozenset[str] = NOBODYS_COMPONENTS
) -> dict[str, str]:
    """``{component: full name}`` for the tokens that identify exactly one of *full_names*.

    A surname or first name alone stands for the person when no other known name shares it;
    stop words, short tokens, particles, abbreviations and jobs that are nobody's name
    (*nobodys_names*: ``CEO``, ``Tlf``, ``Advokat``) never do. Titles that are also surnames (Herr, Sir)
    stay components: a known "Hugh Herr" is found as "Herr".

    >>> name_components(['Rasmus Jensen', 'Mette Jensen'])
    {'rasmus': 'Rasmus Jensen', 'mette': 'Mette Jensen'}
    """
    owners = _component_owners(full_names, nobodys_names=nobodys_names)
    return {k: next(iter(v)) for k, v in owners.items() if len(v) == 1}


def compound_parts(
    full_names: Iterable[str], *, nobodys_names: frozenset[str] = NOBODYS_COMPONENTS
) -> frozenset[str]:
    """The parts (casefolded) of the hyphenated words of *full_names*, and a surname's parts
    in a row ("smed jensen" of "Peter Smed-Jensen"). Each stands for itself: "Marie" is not
    known to be Anne-Marie, but it is part of a known name, so it is not left in clear.

    >>> sorted(compound_parts(['Peter Smed-Jensen', 'Anne-Marie Holm']))
    ['anne', 'jensen', 'marie', 'smed', 'smed jensen']
    """
    out: set[str] = set()
    for words in (fold_apostrophes(full.casefold()).split() for full in full_names):
        if len(words) < 2:
            continue
        for w in words:
            parts = w.strip(".,").split("-")
            if len(parts) > 1:
                out.update(  # a word the name also has whole is its person's already
                    p
                    for p in parts
                    if p not in words and _may_be_component(p, nobodys_names)
                )
        surname = words[-1].strip(".,").split("-")
        if len(surname) > 1 and all(
            _may_be_component(p, nobodys_names) for p in surname
        ):
            out.add(" ".join(surname))
    return frozenset(out)


#: Initials written together ("H.C.", "a.p").
_DOTTED = re.compile(r"(?:\w\.)+\w?")


def _may_be_component(word: str, nobodys_names: frozenset[str]) -> bool:
    return not (
        len(word) < 3
        or _DOTTED.fullmatch(word)  # "H.C." is the start of many a name
        or word in NAME_STOPWORDS
        or word in nobodys_names
        or re.fullmatch(_PARTICLE, word)
    )


#: The detector of :func:`shared_components`.
SHARED_NAME_DETECTOR = "shared_components"


def shared_components(
    full_names: Iterable[str], *, nobodys_names: frozenset[str] = NOBODYS_COMPONENTS
) -> frozenset[str]:
    """The words (casefolded) that several of *full_names* share.

    Such a word alone says which name but not which person: it stands for itself, as a
    value of its own, never for one of them and never left in clear (nyms#119, nyms#122).
    The same words are left out as by :func:`name_components`.

    >>> sorted(shared_components(['Rasmus Jensen', 'Mette JENSEN', 'Mette Holm']))
    ['jensen', 'mette']
    """
    owners = _component_owners(full_names, nobodys_names=nobodys_names)
    return frozenset(k for k, v in owners.items() if len(v) > 1)


def _component_owners(
    full_names: Iterable[str], *, nobodys_names: frozenset[str]
) -> dict[str, set[str]]:
    """``{component: the full names it is a word of}``."""
    owners: dict[str, set[str]] = {}
    full_names = list(full_names)
    # a name that is the tail of a longer known name ("Smed Jensen" of "Peter Smed Jensen")
    # is that person's; it owns no word, or the person's own words would have two owners
    tails = {
        " ".join(w.casefold() for w in words[i:])
        for words in (f.split() for f in full_names)
        for i in range(1, len(words) - 1)
        if words[i].casefold() in NOT_GIVEN_NAMES  # "Marie Holm" may be someone else
    }
    for full in full_names:
        words = full.split()
        if len(words) < 2 or full.casefold() in tails:
            continue
        for w in words:
            key = fold_apostrophes(w.casefold()).strip(".,")
            if _may_be_component(key, nobodys_names):
                owners.setdefault(key, set()).add(full)
    return owners


#: The shape of a :class:`nyms.surrogates.KeyedHash` token (default template).
HASH_TOKEN_RE = re.compile(r"##[A-Z][A-Z_]*_[0-9a-f]{6,}##")


#: A lower-case known value shorter than this, with no digit or ``_.-@``, is not matched
#: inside other text: it may be a common word.
MIN_HANDLE_CHARS = 6


def _is_handle(value: str) -> bool:
    """Whether a known value is a lower-case handle distinctive enough to match in any text.

    >>> _is_handle("nodefan"), _is_handle("ada_l"), _is_handle("will"), _is_handle("Nodefan")
    (True, True, False, False)
    """
    v = value.strip()
    if not v or v[0].isupper():
        return False
    return len(v) >= MIN_HANDLE_CHARS or any(c.isdigit() or c in "_.-@" for c in v)


def _with_particles(
    persons: Iterable[str], components: Mapping[str, str]
) -> dict[str, str]:
    """``{"van der holm": "Mette van der Holm"}``: the surnames that stand for one known
    person, with the particles that person's name has before them; or that are a value as
    they are ("von Lund", after "Hr. von Lund")."""
    out, whole = {}, {}
    for name in persons:
        for m in _PARTICLES_AND_SURNAME.finditer(name):
            surname = fold_apostrophes(m["surname"].casefold())
            phrase = fold_apostrophes(" ".join(m.group().split()).casefold())
            if m.group() == name:
                whole[phrase] = name
            # "skrevet af Holm", "de Holm": a word of the sentence as often as of the name
            elif phrase.split()[:-1] in (["af"], ["da"], ["de"], ["den"]):
                continue
            elif components.get(surname) == name:
                out[phrase] = name
    return out | whole


def _particle_names(value_of: Mapping[str, str]) -> Detector:
    """Finds the names of :func:`_with_particles`, each for its person: "Hr. von Lund" was
    ``Hr. von [PERSON_1]``, which came back with "von" twice (nyms#179)."""

    def key(m: re.Match) -> str:
        return fold_apostrophes(" ".join(m["name"].split()).casefold())

    alt = _either_apostrophe(
        re.escape(p).replace(r"\ ", _HSPACE + "+")
        for p in sorted(value_of, key=len, reverse=True)
    )
    return Detector(
        "known_components",
        "PERSON",
        re.compile(
            rf"(?<![\w])(?P<name>(?i:{alt}))(?!-[{_UC}])(?=(?:'s|\u2019s|s)?(?![{_UC}{_LC}]))"
            rf"(?!{_NSEP}{_ORG_SUFFIX}(?![{_UC}{_LC}]))"  # "von Lund ApS" is a company
        ),
        0.95,
        lambda m: (
            m["name"].split()[-1][0].isupper()
            or bool(_ELIDED_WORD.match(m["name"].split()[-1]))
        ),
        "name",
        # "VON YILDIZ" for "von Y\u0131ld\u0131z": the pattern ignores case more widely
        value_of=lambda m: value_of.get(key(m)),
    )


def known_values_detectors(
    records: Iterable,
    *,
    extra_names: Iterable[str] = (),
    score: float = 1.0,
    token_re: re.Pattern = HASH_TOKEN_RE,
    trades_before_tokens: bool = True,
) -> list[Detector]:
    """Detectors for what a project already knows: its values, their name components, its surrogates.

    - every original in the mapping, by type: names through :func:`gazetteer_detector` (word
      boundaries, genitive), everything else literally;
    - for persons, each component (first name or surname) that identifies exactly one known
      person, standing for the full name (``Span.value``), scored above a lone first name from
      the bundled list so the known person wins; a component several known persons share
      stands for itself (:func:`shared_components`, under a detector name of its own,
      :data:`SHARED_NAME_DETECTOR`: it may be part of an unknown person's name);
    - every surrogate already issued, as :data:`SURROGATE_TYPE`, so the project's own
      surrogates are never re-detected as names when pseudonymised text is processed again.
      *token_re* is the shape of the tokens the project's strategy issues
      (``strategy.token_re``), so tokens issued elsewhere are protected too.

    With *trades_before_tokens* a known word that is a trade too ("Smed") is left alone right
    before a person's token: an earlier run left it there, describing that person.
    """
    recs = list(getattr(records, "records", lambda: records)())
    by_type: dict[str, set[str]] = {}
    for rec in recs:
        by_type.setdefault(rec.entity_type, set()).add(rec.original)
    # "O'Brien" and "O\u2019Brien" are one name: one spelling of it owns its words, and a
    # word stands for the spelling it is written in where the store holds both
    spellings: dict[str, list[str]] = {}
    for p in sorted(
        by_type.get("PERSON", set()) | {n for n in extra_names if n and n.strip()}
    ):
        spellings.setdefault(fold_apostrophes(p), []).append(p)
    declared = {fold_apostrophes(n) for n in extra_names}
    # a phrase read as a name spreads no word of it (nyms#114), unless someone declared it
    persons = [
        same[0]
        for folded, same in spellings.items()
        if folded in declared or not _is_nobody(folded)
    ]
    # a name someone declared is a name, whatever the lists say ("Anne Mobil")
    nobodys = NOBODYS_COMPONENTS - name_words(extra_names)
    shared = shared_components(persons, nobodys_names=nobodys)
    # so does a part of a hyphenated name ("Jensen" of "Peter Smed-Jensen")
    shared |= compound_parts(persons, nobodys_names=nobodys)
    out: list[Detector] = []
    for entity_type, values in sorted(by_type.items()):
        if entity_type in ("PERSON", "ORG"):
            out.append(
                gazetteer_detector(
                    # a shared word stays one when it has been a value of its own
                    values
                    if entity_type == "ORG"
                    else {
                        v
                        for v in values
                        if fold_apostrophes(v.strip().casefold()) not in shared
                    },
                    name="known_values",
                    entity_type=entity_type,
                    score=score,
                    surname_tail=False,
                )
            )
            # a handle (``nodefan``) was declared a name, so it is matched whatever its case;
            # the gazetteer above skips a lower-case head ("jan" in a date is a month), and a
            # short common word declared a name stays out of other text for the same reason
            handles = {v for v in values if _is_handle(v)}
            if handles:
                alt = _either_apostrophe(
                    re.escape(fold_apostrophes(v))
                    for v in sorted(handles, key=len, reverse=True)
                )
                out.append(
                    Detector(
                        "known_values",
                        entity_type,
                        re.compile(rf"(?<![\w])(?i:{alt})(?![\w])"),
                        score,
                    )
                )
        else:
            alt = "|".join(re.escape(v) for v in sorted(values, key=len, reverse=True))
            out.append(
                Detector(
                    "known_values",
                    entity_type,
                    re.compile(rf"(?<![\w])(?:{alt})(?![\w])"),
                    score,
                )
            )
    components = {
        k: v
        for k, v in name_components(persons, nobodys_names=nobodys).items()
        if k not in shared
    }
    # a word the project holds as a value of its own ("Holm", after "Hr. Holm") stands for
    # that value, not for a longer name that shares it: the same text, the same token
    lone = {fold_apostrophes(p.casefold()): p for p in persons if len(p.split()) == 1}
    components = {k: lone.get(k, v) for k, v in components.items()}

    def value_of_component(text: str) -> str | None:
        # a name may itself end in "s": the word as it is first
        word = fold_apostrophes(text.casefold())
        if word in shared:
            return None  # it stands for itself
        value = components.get(word, components.get(re.sub(r"(?:'s|s)$", "", word)))
        same = spellings[fold_apostrophes(value)] if value else ()
        if len(same) < 2:
            return value
        as_typed = next((c for c in text if c in "'\u2019"), "'")
        return next((p for p in same if as_typed in p), value)

    # a word that is no given name ("Smed", "Familien") stands for its person only when no
    # capitalised word follows it: before one, it describes that name ("Familien Jensen").
    # A shared one the project holds as a value of its own is a name there too ("Smed CEO")
    describing = shared & NOT_GIVEN_NAMES - lone.keys()
    kind_of = {r.surrogate: r.entity_type for r in recs}

    def is_person(text: str, at: int) -> bool:
        if not trades_before_tokens:
            return False
        token = token_re.match(text, at) or HASH_TOKEN_RE.match(text, at)
        return bool(token) and kind_of.get(token[0]) == "PERSON"

    for detector, part, followed in (
        ("known_components", components.keys() - NOT_GIVEN_NAMES, True),
        ("known_components", components.keys() & NOT_GIVEN_NAMES, False),
        (SHARED_NAME_DETECTOR, shared - describing, True),
        (SHARED_NAME_DETECTOR, describing, False),
    ):
        if not part:
            continue
        d = gazetteer_detector(
            part,
            name=detector,
            entity_type="PERSON",
            score=0.95,
            surname_tail=False,
            single_word_score=0.95,
            value_of_name=value_of_component,
        )
        if not followed:
            d = replace(
                d,
                validate=_not_before_a_name(
                    d.validate, value_of=value_of_component, is_person=is_person
                ),
            )
        if detector == "known_components":
            d = replace(d, validate=_not_in_a_date(d.validate))
        out.append(d)
    if with_particles := _with_particles(persons, components):
        out.append(_particle_names(with_particles))
    # the tail of a known name that opens with a word that is no given name ("Smed Jensen"
    # of "Peter Smed Jensen") is matched whole, standing for itself: described_name would
    # leave the word out and the surname would stand alone
    tails = {
        " ".join(words[i:])
        for words in (p.split() for p in persons)
        for i in range(1, len(words) - 1)
        if words[i].casefold() in NOT_GIVEN_NAMES
    }
    # so is a known name without its middle names ("Zerlinda Quist" of "Zerlinda Lund
    # Quist"): read word by word, one person would be two. It may be someone else, so it
    # stands for itself, as "Anders Jensen" beside "Anders Lund Jensen" does (nyms#167). Not
    # where several known people share both words: those cut no name, and a longer name with
    # both ("Zerlinda Quist Holm") may be someone else's
    short_forms = set()
    for words in (p.split() for p in persons):
        if len(words) < 3:
            continue
        ends = [
            fold_apostrophes(w.casefold()).strip(".,") for w in (words[0], words[-1])
        ]
        if all(_may_be_component(w, nobodys) for w in ends) and not shared.issuperset(
            ends
        ):
            short_forms.add(f"{words[0]} {words[-1]}")
    if tails | short_forms:
        out.append(
            gazetteer_detector(
                tails | short_forms,
                name="known_components",
                entity_type="PERSON",
                score=0.95,
                surname_tail=False,
            )
        )
    surrogates = sorted({r.surrogate for r in recs}, key=len, reverse=True)
    if surrogates:
        alt = "|".join(re.escape(s) for s in surrogates)
        out.append(
            Detector(
                "surrogates",
                SURROGATE_TYPE,
                re.compile(rf"(?<![\w])(?:{alt})(?![\w])"),
                1.0,
            )
        )
    # tokens are protected by shape too, issued here or by another machine's store: the
    # strategy's own shape, and the default keyed-hash one (tokens of an earlier template)
    for shape in dict.fromkeys((token_re, HASH_TOKEN_RE)):
        out.append(Detector("surrogates", SURROGATE_TYPE, shape, 1.0))
    return out
