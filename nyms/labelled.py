"""Names nobody knows, read from their place: after a label only a person follows
("Navn: Zerlinda Markovitz", a "Deltagere:" list), after the close of a letter ("Med venlig
hilsen", then the name on the next line), nyms#106 and nyms#123, or above the street of the
person the letter greets (nyms#149).

The words of such a name are in no list, so the place is all there is to go by, and a form may
hold something else there ("Navn: Ikke oplyst", "Attendees: Sales Director"). So a name here is
one line or part of one, two to four words, none of them an everyday word, a job or a heading.
It is also only ever added: where another detector already reads a name, that reading stands
(:func:`nyms.detect.detect_raw`).

>>> [s.text for s in LabelledNames()("Navn: Zerlinda Markovitz\\nTlf. 12 34 56 78")]
['Zerlinda Markovitz']
>>> [s.text for s in LabelledNames()("Med venlig hilsen\\n\\nZerlinda Markovitz\\nAdvokat")]
['Zerlinda Markovitz']
>>> LabelledNames()("Name: Not Applicable")
[]
>>> [s.text for s in LabelledNames()("Zorbeth Quorndal\\nVestergade 12\\n\\nKære Zorbeth,")]
['Zorbeth Quorndal']
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from nyms.detect import (
    _CAP_WORD,
    _DK_STREET,
    _HSPACE,
    _LABEL,
    _ORG_SUFFIX,
    _PARTICLE,
    _UC,
    BUSINESS_WORDS,
    HEADING_WORDS,
    NAME_STOPWORDS,
)
from nyms.lexicon import (
    ASSOCIATION_ENDINGS,
    FORM_WORDS,
    JOB_WORDS,
    LABELLED_NAME_DETECTOR,
    NOT_GIVEN_NAMES,
    NOT_NAMES,
    ORGANISATION_ENDINGS,
    PEOPLE_LABELS,
    PERSON_LABELS,
    SIGN_OFFS,
    WORDY_SIGN_OFFS,
)
from nyms.spans import WEAK_SCORE, Span

#: how many lines under a label are read as its list
MAX_LISTED = 200
#: how long a label, or a line that is a name, may be
MAX_LINE = 160

_BULLET = r"(?:[-*•–][ \t]+|\d{1,3}[.)][ \t]+)"
_LABEL_LINE = re.compile(
    # at the start of a line, or of a field: after a tab or a wide gap ("Dato: 3/4  Navn: ...")
    rf"(?:^[ \t>#|]*{_BULLET}?|(?<=\t)|(?<=[ \xa0]{{2}}))"
    rf"[*_]{{0,2}}(?P<label>[^\W\d_](?:[^:\n\t*_| \xa0]|[ \xa0](?![ \xa0])){{0,40}}?)[*_]{{0,2}}{_HSPACE}*:[*_]{{0,2}}{_HSPACE}*",
    re.MULTILINE,
)
_SIGN_OFF_LINE = re.compile(
    rf"^[ \t>]*(?P<off>{'|'.join(re.escape(s).replace(chr(92) + ' ', _HSPACE + '+') for s in sorted(SIGN_OFFS, key=len, reverse=True))})"
    rf"(?![^\W_]|-){_HSPACE}*(?P<mark>[,.!]?){_HSPACE}*",
    re.MULTILINE | re.IGNORECASE,
)
_WORD = rf"(?:{_CAP_WORD}|[{_UC}]\.)"
_NAME = re.compile(
    rf"(?P<name>{_CAP_WORD}(?:{_HSPACE}(?:{_PARTICLE}{_HSPACE}){{0,2}}{_WORD}){{0,3}})"
    # the end of the line, a mark, a role in brackets, a number, the next field; never a
    # sentence that goes on
    rf"(?={_HSPACE}*(?:$|[,;(/|&]|[-–]{_HSPACE}|\d|(?:og|and|samt){_HSPACE})"
    rf"|\t|{_HSPACE}{{2}}|{_HSPACE}{_LABEL})",
    re.MULTILINE,
)
_FIRM = re.compile(rf"{_HSPACE}+(?:&{_HSPACE}|{_ORG_SUFFIX}(?!\w))")
_NEXT_ITEM = re.compile(
    rf"{_HSPACE}*(?:\([^()\n]{{0,60}}\){_HSPACE}*)?(?:[,;/&]|(?:og|and|samt)(?!\w)){_HSPACE}*(?:(?:og|and|samt){_HSPACE}+)?"
)
#: A line that may be a name above a street, Danish or English, with one line more between them
#: at most (a role, the initials of the street).
_ABOVE_NUMBER = re.compile(
    rf"^[ \t]*(?P<name>{_CAP_WORD}(?:{_HSPACE}(?:{_PARTICLE}{_HSPACE}){{0,2}}{_WORD}){{1,3}})[ \t]*\n"
    rf"(?=[ \t]*(?:(?P<street>{_DK_STREET}{_HSPACE}\d)|(?:[^\n\d]{{0,40}}\n)?[ \t]*(?:{_DK_STREET}{_HSPACE}\d|\d{{1,5}}[A-Za-z]?{_HSPACE}{_CAP_WORD})))",
    re.MULTILINE,
)
_GREETING = re.compile(
    rf"^[ \t>]*(?i:kære|hej|dear|hi|hello)[ \t]+(?P<name>{_CAP_WORD}(?:{_HSPACE}(?:{_PARTICLE}{_HSPACE}){{0,2}}{_WORD}){{0,3}})"
    rf"(?:{_HSPACE}*[,!.:])?{_HSPACE}*$",  # one way to read a run of blanks
    re.MULTILINE,
)
#: Particles of a name that no association has ("Foreningen af Lejere", "Café de Paris").
_NAME_PARTICLE = re.compile(r"\s(?:von|van)\s")
#: Last words of a firm or a facility that reads as a name ("Grøn Energi", "Smart Parking").
_FIRM_WORDS = frozenset(
    "energi energy parking parkering byg byggeri invest consulting group solutions media design"
    " ejendomme bolig boliger transport service net data finans pension".split()
)
_LOWER_WORD = re.compile(r"(?<!\w)[^\W\d_A-Z][^\W\d_]{2,}")
_NOT_NAME_WORDS = (
    NAME_STOPWORDS
    | HEADING_WORDS
    | JOB_WORDS
    | BUSINESS_WORDS
    | FORM_WORDS
    | NOT_NAMES
    | {word for phrase in PERSON_LABELS | SIGN_OFFS for word in phrase.split()}
)


@dataclass(frozen=True)
class LabelledNames:
    """The detector: ``LabelledNames()(text)`` gives the names read from their place."""

    name: str = LABELLED_NAME_DETECTOR
    entity_type: str = "PERSON"
    #: strong enough to win over a guess that runs on to the next line, and weaker than any
    #: name read by a word of its own
    score: float = WEAK_SCORE

    def __call__(self, text: str) -> list[Span]:
        found = {m.span("name") for m in _candidates(text)}
        if not found:
            return []
        # a word the text also writes in lower case is a word, not a name
        everyday = {m[0] for m in _LOWER_WORD.finditer(text) if m[0].islower()}
        return [
            Span(a, b, self.entity_type, text[a:b], self.score, self.name)
            for a, b in sorted(found)
            if everyday.isdisjoint(_capitalised(text[a:b]))
        ]


def _candidates(text: str) -> Iterator[re.Match]:
    yield from _above_an_address(text)
    for m in _LABEL_LINE.finditer(text):
        label = " ".join(m["label"].casefold().split())
        if label not in PERSON_LABELS:
            continue
        several = label in PEOPLE_LABELS
        if text[m.end() : m.end() + 1] not in ("", "\n"):
            yield from _names_from(text, m.end(), several=several)
            continue
        for start in _lines_below(text, m.end(), several=several):
            yield from _names_from(text, start, several=several)
    for m in _SIGN_OFF_LINE.finditer(text):
        wordy = " ".join(m["off"].casefold().split()) in WORDY_SIGN_OFFS
        if text[m.end() : m.end() + 1] in ("", "\n"):
            if m["off"].casefold() == "best" and not m["mark"]:
                continue  # "Best\nPractice Guide"
            for start in _lines_below(text, m.end(), several=False):
                yield from _names_from(text, start, several=False)
        elif not wordy or m["mark"] in (",", "!") and m["mark"]:
            yield from _names_from(text, m.end(), several=False)


def _above_an_address(text: str) -> Iterator[re.Match]:
    """The names nobody knows on the line above an address: those the text greets, whole or by
    their first name or surname ("Kære Zorbeth,"), and those with a particle above a street
    ("Zorbeth von Lund Jensen")."""
    greeted = {m["name"] for m in _GREETING.finditer(text)}
    for m in _ABOVE_NUMBER.finditer(text):
        words = m["name"].split()
        if (
            _may_be_a_name(m["name"])
            and words[0].casefold() not in NOT_GIVEN_NAMES  # "Bager Jensen"
            and not any(w.casefold().endswith(ASSOCIATION_ENDINGS) for w in words)
            and words[-1].casefold() not in _FIRM_WORDS
            and (
                words[0] in greeted
                or any(" ".join(words[i:]) in greeted for i in range(len(words)))
                or (m["street"] and _NAME_PARTICLE.search(m["name"]))
            )
        ):
            yield m


def _lines_below(text: str, end: int, *, several: bool) -> Iterator[int]:
    """Where the lines under the one that ends at *end* start to say something: the first one
    (after blank lines, two at most), or with *several* every one up to a blank line."""
    blanks = lines = 0
    while end < len(text) and blanks < 3 and lines < MAX_LISTED:
        start = end + 1
        end = text.find("\n", start)
        end = len(text) if end < 0 else end
        if end - start > MAX_LINE:
            return
        if not text[start:end].strip():
            if lines:
                return
            blanks += 1
            continue
        lines += 1
        head = re.compile(rf"[ \t>|]*{_BULLET + '?' if several else ''}").match(
            text, start
        )
        yield head.end()
        if not several:
            return


def _names_from(text: str, at: int, *, several: bool) -> Iterator[re.Match]:
    """The names from *at* to the end of the line: the first item, and with *several* the
    items after it."""
    while m := _NAME.match(text, at):
        if (
            len(m["name"].split()) > 1
            and _may_be_a_name(m["name"])
            and not _FIRM.match(text, m.end())
        ):
            yield m
        step = _NEXT_ITEM.match(text, m.end())
        if not several or not step:
            return
        at = step.end()


def _capitalised(name: str) -> list[str]:
    """The words of *name*, casefolded, without its particles ("van der")."""
    return [w.casefold() for w in name.split() if not w.islower()]


def _may_be_a_name(name: str) -> bool:
    return not any(
        w in _NOT_NAME_WORDS or w.endswith(ORGANISATION_ENDINGS)
        for w in _capitalised(name)
    )
