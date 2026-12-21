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
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field, replace
from functools import lru_cache
from importlib import resources
from typing import Protocol, runtime_checkable

from nyms.lexicon import (
    LABEL_HEADS,
    NOBODYS_NAMES,
    COMMA_SIGN_OFFS,
    PUNCTUATED_SIGN_OFFS,
    NOT_A_NAME_START,
    NOT_GIVEN,
    NOT_GIVEN_NAMES,
    ORGANISATION_ENDINGS,
    PERSON_LABELS,
    PERSON_STOP_WORDS,
    ROLE_NOUNS,
    ROLE_TITLES,
    SIGNATURE_LINE_WORDS,
    SIGN_OFFS,
    name_words,
)
from nyms.spans import WEAK_SCORE, Span, resolve_overlaps
from nyms.taxonomy import SURROGATE_TYPE

Validator = Callable[[re.Match], "float | bool | ReadFrom | None"]

CONTEXT_WINDOW = 40  # characters before the match in which a context word counts
CONTEXT_BOOST = 0.3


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
class ReadFrom:
    """What a validator returns to drop a match and read its text again from *pos* to the
    match's end (a run whose first line belongs to another detector, the rest of it a
    name of its own), scoring what it finds there at most *cap*: what the whole match would
    have scored. *keep_rest*: when the second reading finds nothing, the rest of the match
    is one span itself, at *cap* (as the whole match was)."""

    pos: int
    cap: float = 1.0
    keep_rest: bool = False
    #: when set, the match's first line (up to *pos*) is a span itself at this score
    head_score: float | None = None


@dataclass(frozen=True)
class Detector:
    """A regex detector with an optional validator and context words.

    ``validate(match)`` may return ``False`` (drop), ``True``/``None`` (keep the base
    score), a float (use it as the score) or :class:`ReadFrom` (drop it, and read the
    match's text again from a later position). ``group`` picks the capture group that is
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
        yield from self._spans(text, ctx, 0, len(text))

    def _spans(
        self, text: str, ctx, pos: int, endpos: int, cap: float = 1.0
    ) -> Iterator[Span]:
        for m in self.pattern.finditer(text, pos, endpos):
            score = self.score
            if self.validate is not None:
                v = self.validate(m)
                if isinstance(v, ReadFrom):  # the rest of the match is read again
                    end = m.end(self.group)
                    if v.head_score is not None:
                        a = m.start(self.group)
                        b = v.pos - 1
                        while b > a and text[b - 1] in " \t\r":
                            b -= 1
                        if b > a:
                            yield Span(
                                a,
                                b,
                                self.entity_type,
                                text[a:b],
                                round(min(cap, v.head_score), 3),
                                self.name,
                            )
                    if m.start() < v.pos < end:  # always forward
                        found = False
                        for span in self._spans(
                            text, ctx, v.pos, m.end(), min(cap, v.cap)
                        ):
                            found = True
                            yield span
                        if not found and v.keep_rest:
                            yield Span(
                                v.pos,
                                end,
                                self.entity_type,
                                text[v.pos : end],
                                round(min(cap, v.cap), 3),
                                self.name,
                            )
                    continue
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
            score = min(score, cap)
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
    text: str, detectors: Iterable[DetectorLike] | None = None
) -> list[Span]:
    """Run *detectors* (default: :func:`default_detectors`); every span, overlaps included."""
    detectors = default_detectors() if detectors is None else detectors
    found: list[Span] = []
    for d in detectors:
        found.extend(d(text))
    return found


def detect(text: str, detectors: Iterable[DetectorLike] | None = None) -> list[Span]:
    """Run *detectors* (default: :func:`default_detectors`) and resolve overlaps."""
    return resolve_overlaps(detect_raw(text, detectors))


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
    score = 0.9 if "-" in text else 0.7
    return min(1.0, score + (0.1 if cpr_mod11_ok(text) else 0.0))


def _cvr_validate(m: re.Match):
    # One eight-digit number in eleven passes the checksum by chance: below the default
    # threshold on its own, above it with a context word ("CVR", "SE-nr") or the DK prefix.
    return 0.4 if cvr_ok(m.group(0)) else False


def _dk_phone_validate(m: re.Match):
    text = m.group(0)
    if text.startswith("+") or text.startswith("00"):
        return 1.0
    return 0.7 if re.search(r"[\s.-]", text) else 0.4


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
_CAP_WORD = (
    rf"(?:[{_UC}][{_LC}]+(?:-[{_UC}][{_LC}]+)?|[{_UC}]{{2,}}(?:-[{_UC}]{{2,}})?)"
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
_PARTICLE = r"(?:von|van|de|der|den|af|la|le|du|di|da)"
# Each step of a name's tail is a capitalised word or an initial, optionally preceded by a
# particle ("von", "af"); a particle never ends a name ("Mette Holm af 2. september").
_NAME_TAIL = rf"(?:{_NSEP}(?:{_PARTICLE}{_NSEP})?(?:{_CAP_WORD}|[{_UC}]\.)){{0,3}}"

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
_DK_STREET = rf"(?:{_STREET_INITIALS})?{_CAP_WORD}(?:\s{_CAP_WORD}){{0,3}}"
# A floor is "st.", "kl." or "3." (the period is mandatory, or ", 16" of a postcode would be a floor).
_DK_FLOOR = r"(?:,?\s(?:st|kl|\d{1,2})\.(?:\s?(?:th|tv|mf|sal)\.?)?)?"
# Danish towns may end in a postal district letter, on the town's line: "København N",
# "København SV", "Aarhus C", "Odense M", "Viby J" (C, M and J were missing: "8000 Aarhus C"
# left the C beside the address, nyms#86). One of the new letters then ". Capital" may be
# an initial ("8000 Aarhus C. Holm ringer"), as main read it: it stays out, so the name
# keeps it; the letters main knew stay in the address, where they never leak.
_DK_DISTRICT = (
    rf"(?:(?:[NS][ØV]?|[ØVK])(?![{_UC}{_LC}])"
    rf"|[CMJ](?![{_UC}{_LC}]|\.{_HSPACE}*[{_UC}]))"
)
_DK_POSTCODE_CITY = (
    rf"\d{{4}}\s{_CAP_WORD}(?:\s{_CAP_WORD}){{0,2}}(?:{_HSPACE}{_DK_DISTRICT})?"
)
_DK_ADDRESS = re.compile(
    # the number never runs on into more digits, a date or a CPR number ("Holm 010190-1234",
    # "Holm 12.03.2024", "Holm 12-03-2024"); "Nørregade 12.3" and "4/6" stay addresses
    rf"(?<![{_UC}{_LC}])(?P<street>{_DK_STREET})\s(?P<number>\d{{1,4}}[A-Za-z]?)"
    rf"(?!\d|[./-]\d{{1,2}}[./-]\d{{2}}){_DK_FLOOR}"
    rf"(?P<post>,?\s{_DK_POSTCODE_CITY})?(?![{_LC}])"
)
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


def _dk_address_validate(m: re.Match):
    """A street then a number: Danish ("Nørregade 4"), or two words or more ending in an
    English street word ("Baker Street 221"; a lone "Close 3" is not a street).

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

_MONTHS_DA = r"(?:januar|februar|marts|april|maj|juni|juli|august|september|oktober|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|okt|nov|dec)\.?"
_MONTHS_EN = (
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December|"
    r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?"
)
_DATE = re.compile(
    r"(?<!\d)(?:\d{4}-\d{2}-\d{2}|\d{1,2}[./-]\d{1,2}[./-](?:\d{4}|\d{2}))(?!\d)"
    rf"|(?<![\w])(?:den\s)?\d{{1,2}}\.?\s{_MONTHS_DA}(?:\s\d{{4}})?(?![{_LC}])"
    rf"|(?<![\w])\d{{1,2}}(?:st|nd|rd|th)?\s(?:of\s)?{_MONTHS_EN}(?:,?\s\d{{4}})?\b"
    rf"|(?<![\w]){_MONTHS_EN}\s\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s\d{{4}})?\b"
)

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
    r"(?:\b(?:Hr|Fru|Frk|Mr|Mrs|Ms|Mx|Dr|Prof|Adv|Sir)\.?|\b(?:advokat|Advokat|direktør|Direktør|sagsøger|Sagsøger|"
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
_TITLE_NAME = re.compile(
    rf"{_TITLES}{_TITLE_SEP}{_NOT_A_TITLE}(?P<name>(?:{_INITIALS})?{_CAP_WORD}{_NAME_TAIL})"
)

#: two to four capitalised words; ``first`` and ``rest`` split them for
#: :func:`_described_name_validate`
_HEURISTIC_NAME = re.compile(
    rf"(?<![{_UC}{_LC}\-])(?P<name>(?P<first>{_INITIALS}|{_CAP_WORD}){_NSEP}(?P<rest>(?:{_PARTICLE}{_NSEP})?{_CAP_WORD}(?:{_NSEP}(?:{_PARTICLE}{_NSEP})?{_CAP_WORD}){{0,2}}))(?![{_UC}{_LC}])"
)

_ORG_SUFFIX = r"(?:ApS|A/S|I/S|IVS|K/S|P/S|Ltd\.?|Limited|Inc\.?|LLC|LLP|PLC|GmbH|AG|SA|S\.A\.|BV|B\.V\.|AB|AS|ASA|Oy|Oyj|Corp\.?|Co\.|Holding|Fonden|Foundation)"
_ORG_NAME = re.compile(
    rf"(?<![{_UC}{_LC}\-])(?P<name>{_CAP_WORD}(?:{_NSEP}(?:(?:&|og|and|{_PARTICLE}){_NSEP})?{_CAP_WORD}){{0,4}}{_NSEP}{_ORG_SUFFIX})(?![{_UC}{_LC}])"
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


def _heuristic_name_validate(m: re.Match):
    """The heuristic's score for a capitalised run, or ``False``; a run whose first line is
    a name read from its place (:func:`_labels_its_first_line`) is that name's, a run of
    job words only ("Senior Partner") is no name, and a run that opens with a word that is
    no given name is :func:`_described_name_validate`'s."""
    if all(
        w.casefold().strip(".,") in _JOB_WORDS for w in m.group("name").split()
    ):
        return False
    if "\n" in m.group("name") and _labels_its_first_line(m):
        # the first line is that name's; the lines under it are read on their own, scored
        # at most as the whole run was (never replaced where the run was not)
        whole = _prose_score(m)
        if whole is False:
            return False
        pos = m.string.index("\n", m.start("name")) + 1
        return ReadFrom(pos, cap=whole, keep_rest=_rest_is_a_name(m, pos))
    # a run that opens with a word that is no given name is described_name's (nyms#108)
    return False if _described_name_validate(m) else _prose_score(m)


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
    return _prose_score(m)


def _at_sentence_start(text: str, i: int) -> bool:
    """Only white space between the start of *text* or the end of a sentence (``.!?:``) and
    position *i*; reads back over the white space only, never copies the text."""
    while i > 0 and text[i - 1].isspace():
        i -= 1
    return i == 0 or text[i - 1] in ".!?:"


def _rest_is_a_name(m: re.Match, pos: int) -> bool:
    """Whether the lines of *m* from *pos* on, when nothing reads a name there alone
    ("Olek", "Maj Hansen", "Olek van Quorndal"), stay the name main's whole match held:
    not when every word is a role, heading or job word, or every word a stop word, or
    when they open a company ("Acme ApS")."""
    rest = [w.casefold().strip(".,") for w in m.string[pos : m.end("name")].split()]
    return (
        not all(w in _NOT_A_REST for w in rest)
        and not all(w in NAME_STOPWORDS for w in rest)
        and not _ORG_NAME.match(m.string, pos)
    )


#: Words that alone are never a name under a labelled one ("Senior Partner", "Summary").
_JOB_WORDS = ROLE_TITLES | SIGNATURE_LINE_WORDS
_NOT_A_REST = HEADING_WORDS | ROLE_TITLES | ROLE_NOUNS | SIGNATURE_LINE_WORDS


#: the heuristic's score for a run that does not open a sentence (one that does scores less)
PROSE_NAME_SCORE = 0.5


def _prose_score(m: re.Match):
    """The heuristic's own reading of a capitalised run, as it was before names were read
    from their place: ``False``, 0.4 at a sentence start, :data:`PROSE_NAME_SCORE` else."""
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
    return 0.4 if _at_sentence_start(m.string, m.start()) else PROSE_NAME_SCORE


def prose_shadows(text: str) -> list[Span]:
    """The runs the heuristic reads over a line break and gives up because their first line
    is a name read from its place ("Mvh.\\nZerlinda Markovitz\\nTlf. ..."), with the score
    it would have given them: not spans to replace, but evidence that the name in them is a
    name like any other, whose words spread (:attr:`nyms.mapping.Record.whole`). The caller
    tests them against its policy."""
    out = []
    for m in _HEURISTIC_NAME.finditer(text):
        if "\n" in m.group("name") and _labels_its_first_line(m):
            score = _prose_score(m)
            if score is not False:
                a, b = m.span("name")
                out.append(Span(a, b, "PERSON", text[a:b], score, "heuristic_name"))
    return out


def _labels_its_first_line(m: re.Match) -> bool:
    """The first line of a heuristic match that runs over a line break is a name the
    ``labelled_name`` detector reads ("Best regards,\\nZerlinda Markovitz\\nLawyer"): the
    rest of the match is the next line (a title, an address), never part of that name."""
    text, start = m.string, m.start("name")
    first = _LABELLED_NAME.match(text, start)
    if first and _name_context(first):
        return True
    # the match opens inside that name ("B. Markovitz\nAcme" under "Zerlinda B. Markovitz")
    line_start = text.rfind("\n", max(0, start - LABEL_LINE_WINDOW), start) + 1
    head = _LINE_HEAD.match(text, line_start).end()
    if not line_start and start > LABEL_LINE_WINDOW or head >= start:
        return False
    line_end = text.find("\n", start)
    for first in _LABELLED_NAME.finditer(text, head, len(text) if line_end < 0 else line_end):
        if first.start() < start < first.end() and _name_context(first):
            return True
    return False


def _org_name_validate(m: re.Match):
    """A company name that runs over a line break from a name read from its place
    ("Zerlinda B. Markovitz\nAcme ApS" under a sign-off) is read again from its next line:
    the name above is a person's, the company is the line below."""
    if "\n" in m.group("name") and _labels_its_first_line(m):
        return ReadFrom(m.string.index("\n", m.start("name")) + 1)
    return None


#: How far back the start of a name's line is looked for (characters).
LABEL_LINE_WINDOW = 256


#: what a line may hold before its words: blanks, list bullets, quote marks, a list number
_LINE_HEAD = re.compile(r"[ \t#*•>-]*(?:\d{1,3}[.)](?:[ \t]+|$))?")
#: a name word, an initial, or a particle between them ("Zerlinda B. van Markovitz")
_NAME_TOKEN = rf"(?:{_CAP_WORD}|[{_UC}]\.)"
_ONE_LINE_NAME = (
    rf"{_NAME_TOKEN}(?:{_HSPACE}+(?:{_PARTICLE}{_HSPACE}+){{0,2}}{_NAME_TOKEN}){{1,3}}"
)
#: what may follow a name on its line: a comma or a stop, a role or an address in brackets,
#: a role after a comma ("Ada Quorndal, formand"); each blank run is read once
#: a job title after a comma ("Ada Holm, formand"); any other lower-case word after one
#: ("Budget Godkendt, men …") is a sentence, not a name line
_ROLE_TAIL = rf"[ \t]*,[ \t]*(?i:{'|'.join(map(re.escape, sorted(ROLE_TITLES, key=len, reverse=True)))})(?![{_LC}])"
_NAME_LINE_END = rf"(?=[ \t]*(?:[,;.][ \t]*)?(?:\r?\n|\Z)|[ \t]+[(<]|{_ROLE_TAIL})"
#: a line of a list of names under a person label ("Zerlinda Markovitz (formand)")
_NAME_LINE = re.compile(
    rf"{_ONE_LINE_NAME}(?:[ \t]*[,;.])?(?:[ \t]+[(<].*|{_ROLE_TAIL}.*)?"
)
#: the most lines of names a list under a person label is read through
MAX_LIST_LINES = 30
#: the most capitalised words a name alone on its line has ("Referat Godkendt Uden
#: Bemærkninger" is a heading)
MAX_LINE_NAME_WORDS = 3


def _phrase(s: str) -> str:
    return " ".join(s.split()).casefold()


def _is_sign_off(line: str, *, same_line: bool = False) -> bool:
    """A closing line ("Med venlig hilsen", "Mvh.", "Hilsen", "Thanks!"). Before a name on the
    same line, a sign-off that is also an ordinary word (:data:`~nyms.lexicon.COMMA_SIGN_OFFS`)
    needs a comma or "!" after it; above the name only
    :data:`~nyms.lexicon.PUNCTUATED_SIGN_OFFS` do."""
    phrase = _phrase(line.rstrip(",.!"))
    needs = COMMA_SIGN_OFFS if same_line else PUNCTUATED_SIGN_OFFS
    return phrase in SIGN_OFFS and (phrase not in needs or line[-1:] in ",!")


def _under_person_label(text: str, line_start: int) -> str | None:
    """``"sign-off"`` when the line opening at *line_start* follows a sign-off
    (:data:`~nyms.lexicon.SIGN_OFFS`), ``"label"`` when it follows a person label alone on its
    line ("Deltagere:"), with blank lines allowed only right after it and at most
    :data:`MAX_LIST_LINES` lines of names between; else ``None``. Reads back line by line,
    never the whole text.

    >>> _under_person_label("Med venlig hilsen\\n\\nZerlinda Markovitz", 19)
    'sign-off'
    >>> _under_person_label("Deltagere:\\nAda Holm\\nZerlinda Markovitz", 20)
    'label'
    >>> [_under_person_label(t, t.rindex("\\n") + 1) for t in ("Referat\\nVigtig Besked", "Deltagere:\\nAda Holm\\n\\nNæste Møde")]
    [None, None]
    """
    end, names, blank = (
        line_start - 1,
        0,
        False,
    )  # end: the break before the next line read
    while end >= 0 and names <= MAX_LIST_LINES:
        begin = text.rfind("\n", 0, end) + 1
        raw = text[begin:end].strip(" \t\r")
        line = raw[_LINE_HEAD.match(raw).end() :]
        end = begin - 1
        if raw and not line:  # a list number alone ("12."): no name, no blank
            return None
        if not line:  # blank lines only between the label or sign-off and the names
            blank = True
            continue
        if line.endswith(":") and _phrase(line[:-1]) in PERSON_LABELS:
            return "label"
        if not names and _is_sign_off(line):
            # a closing word that is also a word ("Tak", "Thanks" without a comma) may be
            # a heading's neighbour: what follows it is read from its place only
            bare = _phrase(line.rstrip(",.!")) in COMMA_SIGN_OFFS and line[-1:] not in ",!"
            return "bare sign-off" if bare else "sign-off"
        if blank or not _NAME_LINE.fullmatch(line):
            return None
        names += 1
    return None


def _labelled_name_validate(m: re.Match) -> bool:
    """A name read from its place (see :func:`_name_context`): stored whole unless another
    detector, or the heuristic's run over it (:func:`prose_shadows`), finds it too."""
    return _name_context(m) is not None


def _name_context(m: re.Match) -> str | None:
    """``"label"``, ``"sign-off"``, ``"bare sign-off"`` or ``None``: what makes the match a
    name alone on its line (2 to 4 words, at most :data:`MAX_LINE_NAME_WORDS` of them
    capitalised) after a person label on that line ("Navn: "), a sign-off on that line
    ("Mvh. "), or under a sign-off or a person label line: never a stop word, a heading
    word, a job title, a title (:data:`_TITLE_NAME` reads "Advokat Zerlinda Markovitz"),
    or what a form writes for no name."""
    text, start = m.string, m.start("name")
    name = m.group("name")
    words = [w for w in name.split() if not re.fullmatch(_PARTICLE, w)]
    folded = [w.casefold().rstrip(".") for w in words]
    caps = [w for w in words if not w.endswith(".")]
    if not caps or len(caps) > MAX_LINE_NAME_WORDS or _phrase(name) in NOT_GIVEN:
        return None
    if folded[0] in NOT_A_NAME_START or any(
        f.endswith(ORGANISATION_ENDINGS) for f in folded
    ):
        return None
    if any(
        f in NAME_STOPWORDS
        or f in PERSON_STOP_WORDS
        or f in HEADING_WORDS
        or f in ROLE_TITLES
        for f in folded
    ) or re.match(_TITLES, name):
        return None
    line_start = text.rfind("\n", 0, start) + 1
    raw = text[line_start:start].strip(" \t\r")
    head = raw[_LINE_HEAD.match(raw).end() :]
    if (
        not head
    ):  # a list marker before the name only under a person label, never a sign-off
        above = _under_person_label(text, line_start)
        return above if above == "label" or (above and not raw) else None
    if head.endswith(":"):
        return "label" if _phrase(head[:-1]) in PERSON_LABELS else None
    if head[-1:] in ",.!" and _is_sign_off(head, same_line=True):
        return "sign-off"
    return None


#: two to four name words, the rest of their line (validated by :func:`_labelled_name_validate`)
_LABELLED_NAME = re.compile(
    rf"(?<![{_UC}{_LC}\-.])(?P<name>{_ONE_LINE_NAME}){_NAME_LINE_END}"
)
#: detectors that read a value from where it stands only: what they store is replaced as the
#: whole value, its words never on their own (:attr:`nyms.mapping.Record.whole`)
WHOLE_ONLY_DETECTORS = frozenset({"labelled_name"})
#: strong (at :data:`nyms.spans.WEAK_SCORE`), so the name wins over a weak heuristic match
#: that runs on to the next line ("Zerlinda Markovitz\nAdvokat"), which keeps only its
#: weak leftover
LABELLED_NAME_SCORE = WEAK_SCORE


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
    """The bundled surnames (``da``: Statistics Denmark's most common), casefolded. Data for
    detectors and callers (a ``gazetteer_detector``, a check); no default detector reads them
    yet: a capitalised word before one is not yet a name (nyms#109).

    >>> 'jensen' in bundled_surnames('da')
    True
    """
    return _bundled_names("surnames", languages or ("da",))


def gazetteer_detector(
    names: Iterable[str],
    *,
    name: str = "gazetteer",
    entity_type: str = "PERSON",
    score: float = 1.0,
    surname_tail: bool = True,
    value_of_name: Callable[[str], str | None] | None = None,
    single_word_score: float = 0.85,
    short_name_letters: int = 0,
    whole_names: Iterable[str] = (),
) -> Detector:
    """A detector for a list of known names (full names or first names), case-insensitive.

    A match that runs over a line break from a name read from its place (under a sign-off
    or a person label) gives up its next line, which is read on its own, unless the whole
    match is one of *whole_names* (names declared whole, "Anne Holm\\nJensen") or the
    detector is one of a project's known names (``known_*``).

    A first name followed by capitalised words extends to the full name when *surname_tail*
    is true. A genitive ``s`` on the last word stays in the span; the mapping store decides
    whether it is a genitive of a known value. *value_of_name* may map the matched text to the
    canonical value it stands for (a surname to the full name). A first word of at most
    *short_name_letters* letters ("Ib", "Bo", "Ea") is a name only in Title Case and with
    a surname after it: alone, or in capitals, it is a word ("Bo i en lejlighed", "IB",
    "EA Games").

    >>> d = gazetteer_detector(['Rasmus'])
    >>> [s.text for s in d('Rasmus Jensens bil, og Rasmus selv.')]
    ['Rasmus Jensens', 'Rasmus']
    """
    alts = sorted({n.strip() for n in names if n.strip()}, key=len, reverse=True)
    if not alts:
        return Detector(name, entity_type, re.compile(r"(?!x)x"), score)
    # a short name is matched in Title Case only, and only before a capitalised word or a
    # hyphenated part: refused later, it would have eaten the name after it ("IB METTE
    # HANSEN" left in clear), so it must not match at all
    short = [n for n in alts if len(n) <= short_name_letters]
    alts = [n for n in alts if len(n) > short_name_letters]
    alt = "|".join(re.escape(n) for n in alts) or r"(?!x)x"
    short_alt = ""
    if short:
        titled = sorted({n[:1].upper() + n[1:].lower() for n in short})
        short_alt = (
            f"|(?:{'|'.join(map(re.escape, titled))})(?=-[{_UC}]|{_HSPACE}+[{_UC}])"
        )
    tail = _NAME_TAIL if surname_tail else ""
    # The list is matched case-insensitively (headings are upper case) but the head must start
    # with a capital: "jan" in "1. jan. 2024" is a month, "Jan" is a name. A genitive "s" after
    # the name is matched but left outside the span.
    pattern = re.compile(
        rf"(?<![{_UC}{_LC}])(?P<name>(?:(?i:{alt}){short_alt})(?:-{_CAP_WORD})?{tail})(?:(?:'s|’s|s)(?![{_UC}{_LC}])|(?![{_UC}{_LC}]))"
    )

    # what a project already knows is matched whole, never cut at a line (nyms#113)
    known = name.startswith("known_")
    whole = {" ".join(n.split()).casefold() for n in whole_names}

    def validate(m: re.Match):
        name = m.group("name")
        if not name[0].isupper():
            return False
        if (
            not known
            and "\n" in name
            and " ".join(name.split()).casefold() not in whole
            and _labels_its_first_line(m)
        ):
            # the first line is a name read from its place, and this name; the next line
            # is read on its own, and stays this name's when nothing reads it alone
            pos = m.string.index("\n", m.start("name")) + 1
            head = m.string[m.start("name") : pos].split()
            return ReadFrom(
                pos,
                cap=score,
                keep_rest=_rest_is_a_name(m, pos),
                head_score=score if len(head) > 1 else min(score, single_word_score),
            )
        words = name.split()
        head = words[0]
        # "Ib-Ole", "Bo-Erik": a compound with a capitalised second part is a name
        if len(head) <= short_name_letters and (
            len(words) < 2 or not head[1:].islower()
        ):
            return False
        return score if len(words) > 1 else min(score, single_word_score)

    value_of = (lambda m: value_of_name(m.group("name"))) if value_of_name else None
    return Detector(
        name, entity_type, pattern, score, validate, "name", value_of=value_of
    )


def default_detectors(
    *, names: Iterable[str] = (), languages: tuple[str, ...] = ("da", "en")
) -> list[Detector]:
    """The deterministic detector set. *names* are the parties you already know.

    Order does not matter for the result (overlaps are resolved afterwards), only for the
    report's grouping.
    """
    detectors = [
        Detector(
            "cpr",
            "CPR",
            re.compile(r"(?<![\d])\d{6}-?\d{4}(?![\d])"),
            0.9,
            _cpr_validate,
            context=(
                "cpr",
                "cpr-nr",
                "cpr-nummer",
                "personnummer",
                "person nr",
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
        Detector(
            "dk_phone",
            "PHONE",
            re.compile(
                r"(?<![\d+])(?:\+45[\s.-]?|0045[\s.-]?)?(?:\d{2}[\s.-]?){3}\d{2}(?![\d])"
            ),
            0.7,
            _dk_phone_validate,
            context=("tlf", "telefon", "mobil", "mob", "phone", "tel", "ring"),
        ),
        Detector(
            "intl_phone",
            "PHONE",
            re.compile(
                r"(?<![\d])\+(?!45)\d{1,3}[\s.-]?\(?\d{1,4}\)?(?:[\s.-]?\d{2,4}){2,4}(?![\d])"
            ),
            0.9,
        ),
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
        Detector("date", "DATE", _DATE, 0.9),
        Detector("case_id", "CASE_ID", _CASE_ID_CODE, 0.9),
        Detector("case_id_labelled", "CASE_ID", _CASE_ID_LABELLED, 0.9, None, "id"),
        Detector(
            "url",
            "URL",
            re.compile(r"\bhttps?://[^\s<>\"')\]]+|\bwww\.[^\s<>\"')\]]+"),
            1.0,
        ),
        Detector("org_name", "ORG", _ORG_NAME, 0.9, _org_name_validate, "name"),
        Detector("title_name", "PERSON", _TITLE_NAME, 0.9, None, "name"),
        Detector(
            "labelled_name",
            "PERSON",
            _LABELLED_NAME,
            LABELLED_NAME_SCORE,
            _labelled_name_validate,
            "name",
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
            "described_name",
            "PERSON",
            _HEURISTIC_NAME,
            0.5,
            _described_name_validate,
            "rest",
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
    names = [n for n in names if n and n.strip()]
    if languages:
        detectors.append(
            gazetteer_detector(
                bundled_first_names(*languages),
                name="first_names",
                score=0.9,
                short_name_letters=SHORT_NAME_LETTERS,
                whole_names=names,
            )
        )
    if names:
        detectors.append(gazetteer_detector(names, name="known_names", score=1.0))
    return detectors


def _not_before_a_name(
    validate: Validator, *, value_of: Callable[[str], str | None]
) -> Validator:
    """*validate*, refusing a match where it opens a run that ``described_name`` takes
    ("Smed" in "Smed Hansen": the word describes the surname after it, with the same
    pattern, particles and line breaks included), unless every word of that surname stands
    for the same known person as the match (*value_of*: "Smed Jensen" after "Peter Smed
    Jensen")."""

    def refuse_before_a_name(m: re.Match):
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


def name_components(
    full_names: Iterable[str], *, nobodys_names: frozenset[str] = NOBODYS_NAMES
) -> dict[str, str]:
    """``{component: full name}`` for the tokens that identify exactly one of *full_names*.

    A surname or first name alone stands for the person when no other known name shares it;
    stop words, short tokens, particles and abbreviations that are nobody's name
    (*nobodys_names*: ``CEO``, ``Tlf``) never do. Titles that are also surnames (Herr, Sir)
    stay components: a known "Hugh Herr" is found as "Herr".

    >>> name_components(['Rasmus Jensen', 'Mette Jensen'])
    {'rasmus': 'Rasmus Jensen', 'mette': 'Mette Jensen'}
    """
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
            key = w.casefold().strip(".,")
            if (
                len(key) < 3
                or key in NAME_STOPWORDS
                or key in nobodys_names
                or re.fullmatch(_PARTICLE, key)
            ):
                continue
            owners.setdefault(key, set()).add(full)
    return {k: next(iter(v)) for k, v in owners.items() if len(v) == 1}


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


def known_values_detectors(
    records: Iterable,
    *,
    extra_names: Iterable[str] = (),
    score: float = 1.0,
    token_re: re.Pattern = HASH_TOKEN_RE,
) -> list[Detector]:
    """Detectors for what a project already knows: its values, their name components, its surrogates.

    - every original in the mapping, by type: names through :func:`gazetteer_detector` (word
      boundaries, genitive), everything else literally;
    - for persons, each component (first name or surname) that identifies exactly one known
      person, standing for the full name (``Span.value``), scored above a lone first name from
      the bundled list so the known person wins;
    - every surrogate already issued, as :data:`SURROGATE_TYPE`, so the project's own
      surrogates are never re-detected as names when pseudonymised text is processed again.
      *token_re* is the shape of the tokens the project's strategy issues
      (``strategy.token_re``), so tokens issued elsewhere are protected too.
    """
    recs = list(getattr(records, "records", lambda: records)())
    by_type: dict[str, set[str]] = {}
    for rec in recs:
        by_type.setdefault(rec.entity_type, set()).add(rec.original)
    out: list[Detector] = []
    for entity_type, values in sorted(by_type.items()):
        if entity_type in ("PERSON", "ORG"):
            out.append(
                gazetteer_detector(
                    values,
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
                alt = "|".join(
                    re.escape(v) for v in sorted(handles, key=len, reverse=True)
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
    # a person stored whole (nyms#106) is matched as itself above, never by its words alone
    persons = {
        r.original
        for r in recs
        if r.entity_type == "PERSON" and not getattr(r, "whole", False)
    } | {n for n in extra_names if n and n.strip()}
    # a name someone declared is a name, whatever the lists say ("Anne Mobil")
    components = name_components(
        persons, nobodys_names=NOBODYS_NAMES - name_words(extra_names)
    )
    # a word the project holds as a value of its own ("Holm", after "Hr. Holm") stands for
    # that value, not for a longer name that shares it: the same text, the same token
    lone = {p.casefold(): p for p in persons if len(p.split()) == 1}
    components = {k: lone.get(k, v) for k, v in components.items()}
    # a word that is no given name ("Smed", "Familien") stands for its person only when no
    # capitalised word follows it: before one, it describes that name ("Familien Jensen")
    described = {k: v for k, v in components.items() if k in NOT_GIVEN_NAMES}

    def value_of_component(text: str) -> str | None:
        return components.get(
            re.sub(r"(?:'s|’s|s)$", "", text.casefold()),
            components.get(text.casefold()),
        )

    for part, followed in (
        (components.keys() - described.keys(), True),
        (described, False),
    ):
        if not part:
            continue
        d = gazetteer_detector(
            part,
            name="known_components",
            entity_type="PERSON",
            score=0.95,
            surname_tail=False,
            single_word_score=0.95,
            value_of_name=value_of_component,
        )
        if not followed:
            d = replace(
                d, validate=_not_before_a_name(d.validate, value_of=value_of_component)
            )
        out.append(d)
    # the tail of a known name that opens with a word that is no given name ("Smed Jensen"
    # of "Peter Smed Jensen") is matched whole, standing for itself: described_name would
    # leave the word out and the surname would stand alone
    tails = {
        " ".join(words[i:])
        for words in (p.split() for p in persons)
        for i in range(1, len(words) - 1)
        if words[i].casefold() in NOT_GIVEN_NAMES
    }
    if tails:
        out.append(
            gazetteer_detector(
                tails,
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
