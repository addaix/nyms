"""Quasi-identifiers: dates shifted by a keyed offset, values coarsened, re-identification risk counted.

A quasi-identifier (a date, a postcode, an age, an amount) identifies no one alone but narrows
the candidates in combination (Sweeney; Rocher et al. 2019). Replacing it with a token loses
what a model needs (the chronology of a dispute), keeping it keeps the risk. This module holds
the middle actions, all standard library:

- **Date shifting** (:func:`date_offset`, :func:`shift_date_text`, :func:`shift_dates`): every
  date in one *scope* (a project, a matter) moves by the same number of days, derived from the
  project key with HMAC, so intervals and order survive, nothing is stored, and a date a model
  computed from the shifted ones (a deadline 30 days later) shifts back correctly. One known
  date in the scope reveals the offset, and so all of them: this lowers risk, it does not
  remove it.
- **Generalisation** (:func:`generalise_date_text`, :func:`bucket`, :func:`generalise`): a
  coarser value along a hierarchy (day, month, year; street, town, region). Not reversible.
- **Masking** (:func:`mask_text`): letters and digits replaced by ``*`` with the separators
  and, per type, the last few characters kept (``**** **** **** **62 43``). Not reversible.
- **Risk counting on records** (:func:`equivalence_classes`, :func:`k_anonymity`,
  :func:`uniqueness`, :func:`expected_candidates`): k-anonymity is a group-by, so no library.

Dates are read day first (``03.04.2023`` is 3 April), as written in Danish and in British
English; two-digit years below 70 are 20xx. A date the parser does not read is left to the
caller, which tokenises it (fail closed, see :class:`nyms.core.Pseudonymiser`).

>>> key = b"k" * 32
>>> off = date_offset(key, "matter-1")
>>> shifted = shift_date_text("3. marts 2023", off)
>>> shift_date_text(shifted, -off)
'3. marts 2023'
>>> shift_date_text("2023-03-03", 10), shift_date_text("March 3rd, 2023", 30)
('2023-03-13', 'April 2nd, 2023')
>>> generalise_date_text("den 3. marts 2023", "month")
'marts 2023'
>>> k_anonymity([{"age": 30, "town": "A"}, {"age": 30, "town": "A"}, {"age": 41, "town": "B"}], ["age", "town"])
1
"""

from __future__ import annotations

import datetime as dt
import math
import re
from decimal import ROUND_HALF_UP, Decimal
from collections import Counter
from types import MappingProxyType
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence

from nyms.surrogates import keyed_digest

#: Largest shift, in days, either way. The shift is at least a quarter of this, so a date
#: never moves by a day or two; the year changes for many dates but not for all.
DEFAULT_MAX_SHIFT_DAYS = 400
#: Two-digit years below this are 20xx, the others 19xx.
TWO_DIGIT_YEAR_PIVOT = 70
#: The year assumed for a date written without one: a leap year, so "29 February" parses.
YEARLESS_REFERENCE_YEAR = 2000

_DA_FULL = "januar februar marts april maj juni juli august september oktober november december"
_DA_ABBR = "jan feb mar apr maj jun jul aug sep okt nov dec"
_EN_FULL = "january february march april may june july august september october november december"
_EN_ABBR = "jan feb mar apr may jun jul aug sep oct nov dec"
_NAMES = {
    ("da", False): _DA_FULL.split(),
    ("da", True): _DA_ABBR.split(),
    ("en", False): _EN_FULL.split(),
    ("en", True): _EN_ABBR.split(),
}
_MONTH_WORD: dict[
    str, tuple[int, set[str], bool]
] = {}  # token -> (month, languages, abbr)
for (_lang, _abbr), _ws in _NAMES.items():
    for _i, _w in enumerate(_ws):
        _MONTH_WORD.setdefault(_w, (_i + 1, set(), _abbr))[1].add(_lang)
_MONTH_WORD["sept"] = (9, {"en", "da"}, True)
_DA_ALT = "|".join(
    sorted(
        {w for (lang, _), ws in _NAMES.items() if lang == "da" for w in ws} | {"sept"},
        key=len,
        reverse=True,
    )
)
_EN_ALT = "|".join(
    sorted(
        {w for (lang, _), ws in _NAMES.items() if lang == "en" for w in ws} | {"sept"},
        key=len,
        reverse=True,
    )
)

_FORMS = [
    ("iso", re.compile(r"(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})")),
    (
        "numeric",
        re.compile(
            r"(?P<d>\d{1,2})(?P<s1>[./-])(?P<m>\d{1,2})(?P<s2>[./-])(?P<y>\d{4}|\d{2})"
        ),
    ),
    (
        "day_month",  # 3. marts 2023, den 3. marts, 3rd of March, 2023, 3 Mar.
        re.compile(
            rf"(?P<den>den\s)?(?P<d>\d{{1,2}})(?P<ord>st|nd|rd|th|\.)?(?P<sp>\s)(?P<of>of\s)?"
            rf"(?P<mon>(?i:{_DA_ALT}|{_EN_ALT}))(?P<mdot>\.)?(?:(?P<comma>,?)(?P<ysp>\s)(?P<y>\d{{4}}))?"
        ),
    ),
    (
        "month_day",  # March 3, 2023; Mar 3rd
        re.compile(
            rf"(?P<mon>(?i:{_EN_ALT}))(?P<mdot>\.)?(?P<sp>\s)(?P<d>\d{{1,2}})(?P<ord>st|nd|rd|th)?"
            rf"(?:(?P<comma>,?)(?P<ysp>\s)(?P<y>\d{{4}}))?"
        ),
    ),
]


# --------------------------------------------------------------------------- reading dates


def parse_date_text(text: str) -> tuple[dt.date, dict] | None:
    """``(date, form)`` for a date written in one of the detector's forms, else ``None``.

    *form* records how it was written (which form, separators, padding, month word and its
    case, ordinal, year or not) so :func:`render_date` writes another date the same way.

    >>> d, form = parse_date_text("03.04.23")
    >>> d, render_date(dt.date(2024, 12, 9), form)
    (datetime.date(2023, 4, 3), '09.12.24')
    >>> parse_date_text("31.02.2023") is None  # not a date
    True
    """
    text = text.strip()
    for kind, rx in _FORMS:
        m = rx.fullmatch(text)
        if not m:
            continue
        g = m.groupdict()
        form = {"kind": kind, **{k: v for k, v in g.items() if v is not None}}
        if "mon" in g and g["mon"] is not None:
            month, langs, abbr = _MONTH_WORD[g["mon"].lower()]
            # a word both languages share ("jan", "april") is Danish when written the Danish
            # way ("den 3. jan", or in lower case, as Danish writes months), else English
            danish = (
                g.get("ord") == "."
                or g.get("den") is not None
                or (g["mon"].islower() and "da" in langs)
            )
            lang = next(iter(langs)) if len(langs) == 1 else ("da" if danish else "en")
            form.update(lang=lang, abbr=abbr, case=_case_of(g["mon"]))
            if g["mon"].lower() == "sept":
                form["word"] = "sept"
        else:
            month = int(g["m"])
        year = _year(g.get("y"))
        try:
            return dt.date(year, month, int(g["d"])), form
        except ValueError:
            return None
    return None


def _year(y: str | None) -> int:
    if y is None:
        return YEARLESS_REFERENCE_YEAR
    if len(y) == 2:
        n = int(y)
        return (2000 if n < TWO_DIGIT_YEAR_PIVOT else 1900) + n
    return int(y)


def _case_of(word: str) -> str:
    if word.isupper() and len(word) > 1:
        return "upper"
    return "title" if word[:1].isupper() else "lower"


def _month_word(month: int, form: dict) -> str:
    word = _NAMES[(form["lang"], form["abbr"])][month - 1]
    if form.get("word") == "sept" and month == 9:
        word = "sept"
    case = form["case"]
    return (
        word.upper() if case == "upper" else word.title() if case == "title" else word
    )


def _ordinal(day: int) -> str:
    if 10 <= day % 100 <= 20:
        return "th"
    return {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")


def _pads(form: Mapping) -> bool:
    """Whether a date's day and month are zero-padded, read from the date where it shows (a
    leading zero, a single digit); else numeric dates pad and written-out ones do not."""
    parts = [form[k] for k in ("d", "m") if k in form]
    if any(len(p) == 2 and p.startswith("0") for p in parts):
        return True
    if any(len(p) == 1 for p in parts):
        return False
    return form["kind"] in ("iso", "numeric")


def render_date(d: dt.date, form: Mapping, *, level: str = "day") -> str | None:
    """*d* written the way *form* (from :func:`parse_date_text`) was; ``None`` if it cannot be
    (a date with no year asked for at year level).

    *level* is ``"day"`` (the full date), ``"month"`` or ``"year"`` (generalised).
    """
    kind = form["kind"]
    has_year = "y" in form
    if level == "year":
        return str(d.year) if has_year else None
    if kind == "iso":
        return f"{d.year:04d}-{d.month:02d}" + (
            f"-{d.day:02d}" if level == "day" else ""
        )
    if kind == "numeric":
        m = f"{d.month:02d}" if _pads(form) else str(d.month)
        y = f"{d.year % 100:02d}" if len(form["y"]) == 2 else f"{d.year:04d}"
        if level == "month":
            return f"{m}{form['s2']}{y}"
        return f"{d.day:0{2 if _pads(form) else 1}d}{form['s1']}{m}{form['s2']}{y}"
    mon = _month_word(d.month, form) + form.get("mdot", "")
    year = f"{form.get('comma', '')}{form['ysp']}{d.year}" if has_year else ""
    if level == "month":
        return mon + (f" {d.year}" if has_year else "")
    ordinal = form.get("ord", "")
    if ordinal and ordinal != ".":
        ordinal = _ordinal(d.day)
    day = f"{d.day:0{2 if _pads(form) else 1}d}{ordinal}"
    if kind == "day_month":
        return f"{form.get('den', '')}{day}{form['sp']}{form.get('of', '')}{mon}{year}"
    return f"{mon}{form['sp']}{day}{year}"


# --------------------------------------------------------------------------- shifting


def date_offset(
    key: bytes,
    scope: str,
    *,
    max_days: int = DEFAULT_MAX_SHIFT_DAYS,
    whole_weeks: bool = False,
) -> int:
    """The number of days every date in *scope* moves: from HMAC(*key*, scope), between a
    quarter of *max_days* and *max_days*, either way (never a day or two). *whole_weeks* keeps
    weekdays (and business-day reasoning), at the cost of seven times fewer offsets.

    >>> date_offset(b"k" * 32, "a") == date_offset(b"k" * 32, "a") != date_offset(b"k" * 32, "b")
    True
    >>> date_offset(b"k" * 32, "a", whole_weeks=True) % 7
    0
    """
    unit = 7 if whole_weeks else 1
    span = max_days // unit
    low = max(1, -(-span // 4))  # ceil(span / 4)
    if span < 1:
        raise ValueError(f"max_days must allow at least one {unit}-day step")
    n = int.from_bytes(keyed_digest(key, "DATE_SHIFT", scope)[:8], "big")
    choices = span - low + 1
    steps = low + (n >> 1) % choices
    return (steps if n & 1 else -steps) * unit


def shift_date_text(text: str, days: int) -> str | None:
    """*text*, a date, moved by *days* and written the same way; ``None`` if it is not read,
    has no year (its year is unknown, so neither the move nor the way back is), or would leave
    the calendar (``31.12.9999``). The caller tokenises a ``None`` (fail closed).
    """
    parsed = parse_date_text(text)
    if parsed is None or "y" not in parsed[1]:
        return None
    d, form = parsed
    try:
        return render_date(d + dt.timedelta(days=days), form)
    except OverflowError:
        return None


#: Characters kept at the end of a masked value, per type; every other type keeps none.
#: (Last four of an account or a phone number is the convention; the last digits of a
#: personal identity number are not kept: they carry the sex and a check digit.)
MASK_KEEP: Mapping[str, int] = MappingProxyType(
    {"IBAN": 4, "BANK_ACCOUNT": 4, "PHONE": 4}
)
MASK_CHAR = "*"


def mask_text(text: str, keep: int = 0, *, char: str = MASK_CHAR) -> str | None:
    """*text* with every letter and digit but the last *keep* replaced by *char*, separators
    left where they are; ``None`` when it holds none to mask, or when *keep* would leave nothing
    hidden (``keep >= `` the number of letters and digits): the caller tokenises it. The
    output has the input's length and shape; for an e-mail the caller collapses the runs.

    >>> mask_text("DK50 0040 0440 1162 43", 4)
    '**** **** **** **62 43'
    >>> mask_text("010190-1234"), mask_text("+45 12 34 56 78", 4)
    ('******-****', '+** ** ** 56 78')
    >>> mask_text("---"), mask_text("1234", 4)
    (None, None)
    """
    spots = [i for i, c in enumerate(text) if c.isalnum()]
    if not spots:
        return None
    if keep >= len(spots):
        return None
    hidden = set(spots[: len(spots) - max(keep, 0)])
    return "".join(char if i in hidden else c for i, c in enumerate(text))


def generalise_date_text(text: str, level: str) -> str | None:
    """*text*, a date, written at *level* (``"month"`` or ``"year"``); ``None`` if not read
    or not possible (no year to keep)."""
    parsed = parse_date_text(text)
    return None if parsed is None else render_date(parsed[0], parsed[1], level=level)


def shift_dates(
    text: str, days: int, *, spans: Iterable | None = None
) -> tuple[str, int]:
    """Every date in *text* moved by *days*: ``(new text, how many moved)``. *spans* are the
    DATE spans to move (default: the date detector's, outside URLs); a span the parser does
    not read is left as it is.

    >>> shift_dates("Notice on 3 March 2023, reply by 20 March 2023.", 7)
    ('Notice on 10 March 2023, reply by 27 March 2023.', 2)
    """
    from nyms.spans import apply_replacements

    if spans is None:
        spans = date_spans(text)
    out = []
    for s in spans:
        new = shift_date_text(s.text, days)
        if new is not None:
            out.append((s, new))
    return apply_replacements(text, out), len(out)


#: ("3,5 and 7 March" is a list too, written without blanks; "12.500,50" and "37,5" are numbers)
_BEFORE_RANGE = re.compile(
    r"(?:(?<![\w.,])|(?<=(?<![\w.,])[1-9],)|(?<=(?<![\w.,])[12]\d,)|(?<=(?<![\w.,])3[01],))(\d{1,2})(?:st|nd|rd|th|\.)?\s*(?:-|–|—|&|,|and|og|to|til)\s*$"
)
_AFTER_RANGE = re.compile(
    r"^\s*(?:-|–|—|&|and|og|to|til)\s*(\d{1,2})(?:st|nd|rd|th|\.)?(?![\d.,]\d)(?!\w)"
)
#: a day after a comma is one only in a list that goes on to its "and" ("March 3, 5 and 7"):
#: "March 3, 12 people" is a count
_AFTER_LIST = re.compile(
    r"^,\s*(\d{1,2})(?:st|nd|rd|th|\.)?"
    r"(?=((?:,\s*\d{1,2}(?:st|nd|rd|th|\.)?)*,?\s*(?:&|and|og)\s*\d{1,2})(?!\d|[.,]\d|\w))"
)
#: the date such a list follows ends with its month or with a day after it; after a year there
#: are only counts ("3 March 2024, 12 and 14 year olds")
_NO_YEAR = re.compile(r"[^\W\d_]\.?\s*(?:\d{1,2}(?:st|nd|rd|th|\.)?)?\Z")
#: how far beside a day its neighbour in a range or list may stand, in characters, and how
#: far on the "and" of a list is looked for
_RANGE_REACH, _LIST_REACH = 12, 120
LAST_DAY = 31


def range_parts(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """``(start, end)`` of every bare day number written before or after the date at
    ``text[start:end]`` in one range or list with it ("3-5 March", "3, 5 and 7 March",
    "March 3-5"), those before it first, nearest first on each side: they are the same kind
    of value and must not stay when the date moves.

    >>> t = "from 3.-5. marts 2023"
    >>> [t[a:b] for a, b in range_parts(t, 8, 21)]
    ['3']
    >>> t = "March 3-5, 2023"
    >>> [t[a:b] for a, b in range_parts(t, 0, 7)]
    ['5']
    >>> t = "on 3, 5 and 7 March"
    >>> [t[a:b] for a, b in range_parts(t, 12, 19)]
    ['5', '3']
    """

    def goes_on(m: re.Match | None, side: list) -> bool:
        # right beside the date any number is hidden; further on, one that can be a day
        return m is not None and (not side or int(m.group(1)) <= LAST_DAY)

    def day_list(at: int) -> re.Match | None:
        """The next day of a list that starts at *at*, when all its numbers can be days."""
        m = _AFTER_LIST.match(text[at : at + _LIST_REACH]) if opens_list else None
        if m and all(int(n) <= LAST_DAY for n in re.findall(r"\d+", m[1] + m[2])):
            return m
        return None

    opens_list = _NO_YEAR.search(text[start:end]) is not None
    before, after = [], []
    while True:
        base = max(0, start - _RANGE_REACH)
        m = _BEFORE_RANGE.search(text[base:start])
        if not goes_on(m, before):
            break
        start = base + m.start(1)
        before.append((start, base + m.end(1)))
    while True:
        m = _AFTER_RANGE.match(text[end : end + _RANGE_REACH]) or day_list(end)
        if not goes_on(m, after):
            return before + after
        after.append((end + m.start(1), end + m.end(1)))
        end += m.end()


def date_spans(text: str, *, phones=None) -> list:
    """The DATE spans the deterministic date detector finds in *text*, minus those inside a
    URL (a link keeps its date). A date inside a four-pair phone shape that one of *phones*
    reads is that phone (default: the default phone detectors); pass the phone readers of
    the pass that found the dates (:func:`nyms.detect.phone_readers`), so both directions
    see the same dates."""
    from nyms.detect import default_detectors, detect_raw, phone_readers
    from nyms.spans import resolve_overlaps

    every = default_detectors()
    dets = [d for d in every if d.entity_type in ("DATE", "URL")]
    phones = phone_readers(every) if phones is None else phones
    return [
        s
        for s in resolve_overlaps(detect_raw(text, dets, phones=phones))
        if s.entity_type == "DATE"
    ]


# --------------------------------------------------------------------------- amounts

#: The keyed factor lies in this range. Above 1 on purpose: a rounded amount then comes back
#: exact (the error of rounding to the written decimals, divided by a factor above 1, is
#: under half a unit of the last written digit).
DEFAULT_AMOUNT_SCALE_RANGE = (1.25, 2.5)
_FACTOR_PLACES = 3
_NUMBER = re.compile(
    r"\d{1,3}(?:[.,\s\u00a0\u202f]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?"
)
_CURRENCY_WORDS = re.compile(r"DKK|kr|EUR|USD|GBP|SEK|NOK|CHF", re.I)


def amount_factor(
    key: bytes,
    scope: str,
    *,
    scale_range: tuple[float, float] = DEFAULT_AMOUNT_SCALE_RANGE,
) -> Decimal:
    """The factor every amount in *scope* is multiplied by: from HMAC(*key*, scope), within
    *scale_range* (never 1), to three decimals. One known amount reveals it, and so all of
    them: this lowers risk, it does not remove it.

    >>> f = amount_factor(b"k" * 32, "a")
    >>> f == amount_factor(b"k" * 32, "a") != amount_factor(b"k" * 32, "b")
    True
    >>> Decimal("1.25") <= f <= Decimal("2.5")
    True
    """
    low, high = scale_range
    if not 1 < low < high:
        raise ValueError("scale_range must satisfy 1 < low < high")
    n = int.from_bytes(keyed_digest(key, "AMOUNT_SCALE", scope)[:8], "big") / 2**64
    return Decimal(str(round(low + n * (high - low), _FACTOR_PLACES)))


def _parse_number(num: str):
    """``(value, thousands separator, decimal separator, decimals)`` of a written number, or
    ``None`` when it is ambiguous. White space groups thousands (a decimal separator may
    follow); with one other separator followed by exactly three digits, that is the thousands
    separator (``12.500`` is twelve thousand five hundred, as in Danish); ``0,125`` is
    not read."""
    spaces = [c for c in num if c.isspace()]
    rest = "".join(c for c in num if not c.isspace())
    seps = [c for c in rest if c in ".,"]
    thousands = spaces[0] if spaces else ""
    decimal = ""
    if thousands:
        if len(seps) > 1:
            return None
        decimal = seps[0] if seps else ""
    elif "." in seps and "," in seps:
        decimal = "." if rest.rfind(".") > rest.rfind(",") else ","
        thousands = "," if decimal == "." else "."
    elif len(seps) > 1:
        thousands = seps[0]
    elif seps:
        before, after = rest.split(seps[0])
        if len(after) == 3 and len(before) <= 3:
            if before.startswith("0"):
                return None
            thousands = seps[0]
        else:
            decimal = seps[0]
    digits = rest.replace(thousands, "") if thousands and not spaces else rest
    if decimal:
        digits = digits.replace(decimal, ".")
    places = len(digits.split(".")[1]) if "." in digits else 0
    return Decimal(digits), thousands, decimal, places


def _format_number(value: Decimal, thousands: str, decimal: str, places: int) -> str:
    q = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    whole, _, frac = f"{q:f}".partition(".")
    if thousands:
        whole = f"{int(whole):,}".replace(",", thousands)
    return whole + (decimal + frac if places else "")


def scale_amount_text(
    text: str, factor: Decimal | float | str, *, divide: bool = False
) -> str | None:
    """*text* (an amount: ``12.500 kr.``, ``DKK 1.250,50``, ``$3,400``) with its number
    multiplied by *factor* (divided with *divide*), written in the same format: currency,
    separators and number of decimals as they were. ``None`` when it is not read (more than
    one number, or a scale word such as ``mio``), so the caller replaces it (fail closed).

    >>> scale_amount_text("12.500 kr.", "1.5")
    '18.750 kr.'
    >>> scale_amount_text("DKK 1.250,50", "2")
    'DKK 2.501,00'
    >>> scale_amount_text("$3,400", "1.25")
    '$4,250'
    >>> scale_amount_text("18.750 kr.", "1.5", divide=True)
    '12.500 kr.'
    >>> scale_amount_text("2 mio. kr.", "1.5") is None
    True
    """
    found = list(_NUMBER.finditer(text))
    if len(found) != 1:
        return None
    m = found[0]
    if re.search(
        r"[^\W\d_]", _CURRENCY_WORDS.sub("", text[: m.start()] + text[m.end() :])
    ):
        return None  # a scale word ("mio"): the number is not the whole amount
    parsed = _parse_number(m.group(0))
    if parsed is None:
        return None
    value, thousands, decimal, places = parsed
    f = Decimal(str(factor))
    new = value / f if divide else value * f
    return (
        text[: m.start()]
        + _format_number(new, thousands, decimal, places)
        + text[m.end() :]
    )


def scale_amounts(
    text: str,
    factor: Decimal | float | str,
    *,
    divide: bool = False,
    spans: Iterable | None = None,
) -> tuple[str, int]:
    """Every amount in *text* scaled: ``(new text, how many)``. *spans* are the AMOUNT spans
    to scale (default: the amount detector's); one that is not read is left as it is.

    >>> scale_amounts("Pay 12.500 kr. by Friday; 3 % interest.", "2")
    ('Pay 25.000 kr. by Friday; 3 % interest.', 1)
    """
    from nyms.spans import apply_replacements

    if spans is None:
        spans = amount_spans(text)
    out = []
    for s in spans:
        new = scale_amount_text(s.text, factor, divide=divide)
        if new is not None:
            out.append((s, new))
    return apply_replacements(text, out), len(out)


def looks_like_code(text: str, span) -> bool:
    """Whether an amount span follows a letter or digit and a hyphen (``ABC-1250 kr``,
    ``2023-500 kr``): part of a reference, not an amount to scale."""
    i = span.start
    return i >= 2 and text[i - 1] == "-" and text[i - 2].isalnum()


def amount_spans(text: str) -> list:
    """The AMOUNT spans the deterministic amount detector finds in *text*, minus those inside
    a URL or a code (:func:`looks_like_code`)."""
    from nyms.detect import default_detectors, detect_raw
    from nyms.spans import resolve_overlaps

    dets = [d for d in default_detectors() if d.entity_type in ("AMOUNT", "URL")]
    return [
        s
        for s in resolve_overlaps(detect_raw(text, dets))
        if s.entity_type == "AMOUNT" and not looks_like_code(text, s)
    ]


# --------------------------------------------------------------------------- generalisation


def bucket(
    x: float,
    edges: Sequence[float],
    *,
    fmt: Callable[[float], str] = lambda v: f"{v:g}",
) -> str:
    """The interval of sorted *edges* that holds *x*, as text; the ends are open (top and
    bottom coding), so an outlier is not singled out.

    >>> [bucket(v, [18, 30, 65]) for v in (12, 18, 40, 90)]
    ['under 18', '18-30', '30-65', '65 or more']
    """
    edges = sorted(edges)
    if not edges:
        raise ValueError("edges must not be empty")
    if x < edges[0]:
        return f"under {fmt(edges[0])}"
    for lo, hi in zip(edges, edges[1:]):
        if lo <= x < hi:
            return f"{fmt(lo)}-{fmt(hi)}"
    return f"{fmt(edges[-1])} or more"


def generalise(
    value: Hashable, hierarchy: Mapping[Hashable, Sequence], level: int
) -> Hashable:
    """*value* replaced by its ancestor *level* steps up *hierarchy* (value -> ancestors from
    nearest to farthest); level 0 is the value itself, and a level beyond the top gives the
    top. A value missing from the hierarchy raises ``KeyError``: an unknown value is the
    rare one.

    >>> h = {"Nørrebro": ["Copenhagen", "Capital Region", "Denmark"]}
    >>> generalise("Nørrebro", h, 1), generalise("Nørrebro", h, 9)
    ('Copenhagen', 'Denmark')
    """
    if level <= 0:
        return value
    chain = hierarchy[value]
    return chain[min(level, len(chain)) - 1]


def generalise_place_text(
    text: str, hierarchy: Mapping[str, Sequence[str]], level: int = 1
) -> str | None:
    """*text*, a postcode and town, replaced by its ancestor *level* steps up *hierarchy*;
    ``None`` when the place is not in the hierarchy (an unknown place is the rare one:
    the caller replaces it). The hierarchy maps a postcode (``"2200"``) or a town to its
    ancestors from nearest to farthest, e.g. municipality, region, country.

    >>> h = {"2200": ["Copenhagen", "Capital Region", "Denmark"]}
    >>> generalise_place_text("2200 København N", h), generalise_place_text("2200 København N", h, 2)
    ('Copenhagen', 'Capital Region')
    >>> generalise_place_text("9999 Nowhere", h) is None
    True

    The postcode and the town are found by trying each split of the words, so a postcode
    of any shape works, before or after the town (#65):

    >>> h = {"10115": ["Berlin", "Germany"], "ZZ100": ["Zedland"], "Helsinki": ["Finland"]}
    >>> [generalise_place_text(t, h) for t in ("10115 Berlin", "ZZ100 Town", "00100, Helsinki")]
    ['Berlin', 'Zedland', 'Finland']
    >>> generalise_place_text("5000 Odense C", {"Odense": ["Odense Municipality"]})
    'Odense Municipality'
    """
    norm = " ".join(text.split())
    words = [w for w in re.split(r"[\s,;]+", norm) if w]
    # a Danish postal district letter after the town ("5000 Odense C") is not part of its key
    if len(words) > 2 and re.fullmatch(r"[NS][ØV]?|[ØVKCMJ]", words[-1]):
        words = words[:-1]
        norm = " ".join(words)
    keys = [norm]
    for i in range(1, len(words)):  # head and tail of each split: postcode, town
        keys += [" ".join(words[:i]), " ".join(words[i:])]
    lowered = {k.casefold(): k for k in hierarchy}
    for key in keys:
        found = key if key in hierarchy else lowered.get(key.casefold())
        if found is not None:
            return str(generalise(found, hierarchy, level))
    return None


def split_address_tail(
    text: str, *, has_postcode: Callable[[str], bool] | None = None
) -> tuple[str, str, str] | None:
    """A street address as ``(street, separator, tail)``: the tail is the trailing postcode
    and town, from the first comma- or line-separated part that holds a postcode; ``None``
    when there is no street before it or no postcode. *has_postcode* decides what a postcode
    is (default: :func:`nyms.addresses.has_postcode`, the packaged locales; for your own
    locale table, :func:`nyms.addresses.make_has_postcode`).

    >>> split_address_tail("Nørregade 10, 1165 København K")
    ('Nørregade 10', ', ', '1165 København K')
    >>> split_address_tail("Nørregade 10") is None
    True
    """
    if has_postcode is None:
        from nyms.addresses import has_postcode

    for m in re.finditer(r"[ \t]*(?:,|\n)[ \t]*", text):
        tail = text[m.end() :]
        head = text[: m.start()]
        part = re.split(r"[ \t]*(?:,|\n)[ \t]*", tail, maxsplit=1)[0]
        if head.strip() and has_postcode(part):
            return head, m.group(0), tail
    return None


def generalise_address_text(
    text: str,
    hierarchy: Mapping[str, Sequence[str]],
    level: int = 1,
    *,
    has_postcode: Callable[[str], bool] | None = None,
) -> tuple[str, str, str] | None:
    """``(street, separator, coarser place)`` for a street address whose trailing postcode
    and town are in *hierarchy*; ``None`` otherwise (the caller replaces the whole address).
    The caller replaces the street by a surrogate.

    >>> h = {"1165": ["Copenhagen", "Capital Region", "Denmark"]}
    >>> generalise_address_text("Nørregade 10, 1165 København K", h)
    ('Nørregade 10', ', ', 'Copenhagen')
    >>> generalise_address_text("Nørregade 10, 9999 Nowhere", h) is None
    True
    """
    split = split_address_tail(text, has_postcode=has_postcode)
    if split is None:
        return None
    place = generalise_place_text(split[2], hierarchy, level)
    return None if place is None else (split[0], split[1], place)


# --------------------------------------------------------------------------- risk on records


def equivalence_classes(records: Iterable[Mapping], quasi: Sequence[str]) -> Counter:
    """How many *records* share each combination of the *quasi* fields."""
    return Counter(tuple(r.get(f) for f in quasi) for r in records)


def k_anonymity(records: Iterable[Mapping], quasi: Sequence[str]) -> int:
    """The size of the smallest equivalence class: every record is indistinguishable, on
    *quasi*, from at least k-1 others (Sweeney 2002). ``0`` for no records."""
    classes = equivalence_classes(records, quasi)
    return min(classes.values(), default=0)


def uniqueness(records: Iterable[Mapping], quasi: Sequence[str]) -> float:
    """The share of records that are unique on *quasi* (sample uniqueness, not population
    uniqueness, which needs a model of the population).

    >>> uniqueness([{"a": 1}, {"a": 1}, {"a": 2}], ["a"])
    0.3333333333333333
    """
    classes = equivalence_classes(records, quasi)
    total = sum(classes.values())
    return sum(1 for n in classes.values() if n == 1) / total if total else 0.0


def expected_candidates(shares: Iterable[float], population: int) -> float:
    """People in a *population* expected to match every kept quasi-identifier, given each one's
    share of the population: ``population * product(shares)``.

    A rough screen that assumes the attributes are independent; real ones are correlated, so
    the figure can be badly off either way. Useful to rank which value to coarsen first.

    >>> expected_candidates([0.01, 0.5], 600_000)
    3000.0
    """
    shares = list(shares)
    if any(not 0 <= s <= 1 for s in shares):
        raise ValueError("shares must lie in [0, 1]")
    return population * math.prod(shares)
