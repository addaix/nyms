"""Candidate generators for whole street addresses: what a judging model needs to be shown.

A judge such as :class:`nyms.model_detect.JevDetector` answers one question per candidate
span and cannot produce a span nobody proposed, so a street address (``9 Corvane Wynd,
Edinburgh EH1 2NG``) is lost unless some generator forms it whole. :func:`address_candidates`
does, from three cheap pieces, none of which decides anything:

- a **street part**: a number and a street word, English order (``221 Quillon Street, Apt
  4B``, ``Flat 2, 18 Thistlewick Lane``; ordinals and directions: ``350 5th Avenue``,
  ``77 W 42nd St``), Danish, Norwegian, Swedish and German compounds (``Tjørnekrogvej 7,
  2. tv``, ``Hauptstraße 5``, ``Karl-Marx-Allee 1``), those written as two words or with a
  prefix or an article phrase (``Karl Johans gate 1``, ``Gl. Kongevej 5``, ``Unter den
  Linden 77``), French (``14 rue des Ormeaux-Bleus``). A number and capitalised words with
  no street word (``1 Broadway``) is a candidate only as the head of a chain that ends in
  a postcode;
- a **locality part**: capitalised words, numbers and postcode tokens after a comma or a line
  break (``Portland, OR 97205``, ``Ranelagh, Dublin 6, D06 X2P4``, ``8000 Aarhus C``,
  ``111 51 Stockholm``);
- a **block line**: a line that is only a locality with a postcode, or a ``PO Box``.

Adjacent parts are merged: a street part followed by up to :data:`MAX_LOCALITY_PARTS` short
locality parts is one candidate when the chain ends in a postcode, and the street part stays a
candidate by itself. A part holding a title, a role or a company suffix (``stop_tokens``) ends
a chain. All carry the type ``ADDRESS`` at score 0.3, like every candidate.

The street words, orders, prefixes and postcode shapes are data, one entry per locale, in
``data/address_locales.json``: a new locale is an entry there, not a regex edit.

>>> [s.text for s in address_candidates("sent to 9 Corvane Wynd, Edinburgh EH1 2NG today")]
['9 Corvane Wynd, Edinburgh EH1 2NG', '9 Corvane Wynd']
>>> [s.text for s in address_candidates("på Karl Johans gate 1, 0154 Oslo.")][0]
'Karl Johans gate 1, 0154 Oslo'
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from nyms.spans import Span

#: Candidates carry this score: a judge decides, nothing here is evidence.
CANDIDATE_SCORE = 0.3
#: How many locality parts a street part may be chained to.
MAX_LOCALITY_PARTS = 4
#: How many words a part between the street and the postcode may have.
MAX_MIDDLE_TOKENS = 3
#: The per-locale table: street words, orders, prefixes, postcodes (data, not regex).
LOCALES_PATH = Path(__file__).parent / "data" / "address_locales.json"


def load_locales(path: str | Path = LOCALES_PATH) -> dict:
    """The locale table as data (see the ``_about`` entry of ``address_locales.json``)."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


_TABLE = load_locales()

_CAP = r"[A-ZÀ-ÖØ-ÞÆØÅ]"
_WORD = rf"{_CAP}[\w'’\-]*"
#: A name word of a street, bounded: an unbounded word makes the two-word form quadratic.
_NAME_WORD = rf"{_CAP}[\w'’\-]{{0,40}}"
_ORDINAL = r"\d{1,3}(?:st|nd|rd|th)"
_INITIALS = rf"(?:{_CAP}\.){{1,3}}"
_UNIT_NUMBER = r"[ \t]*[\w\-/]{1,5}"
_NUMBER = r"\d{1,4}[A-Za-z]?"
_FLOOR = r"(?:,[ \t]*(?:\d{1,2}|st)\.(?:[ \t]*(?:sal|th|tv|mf)\.?)*)"


def _alt(words, *, first_either_case: bool = False) -> str:
    """An alternation of literal words, longest first (so ``Avenue`` wins over ``Ave``)."""
    if not words:
        return "(?!)"  # nothing to alternate: never matches (an empty group would match anywhere)
    out = []
    for w in sorted(set(words), key=lambda w: (-len(w), w)):
        esc = w if w.startswith("\\") or "\\" in w else re.escape(w)
        if first_either_case and w[:1].isalpha():
            esc = f"[{w[0].upper()}{w[0].lower()}]" + (
                esc[1:] if esc[0] == w[0] else esc
            )
        out.append(esc)
    return "(?:" + "|".join(out) + ")"


_ORDERS = ("number-first", "number-last")
_LISTS = (
    "suffixes",
    "words",
    "prefixes",
    "particles",
    "directions",
    "units",
    "postcodes",
)


def validate_table(table: dict) -> dict:
    """*table* if it is a well-formed locale table, else a ``ValueError`` naming the entry.

    Each locale needs an ``order`` in :data:`_ORDERS`; each of its lists holds non-empty
    strings (an empty one would match everywhere); the postcodes must compile. The top-level
    ``stop_tokens``, ``months`` and ``not_a_place`` are lists of non-empty strings, and each
    ``not_a_place`` entry compiles as a regular expression.
    """
    if (
        not isinstance(table, dict)
        or not isinstance(table.get("locales"), dict)
        or not table["locales"]
    ):
        raise ValueError("a locale table is a dict with a non-empty 'locales' dict")
    for name, loc in table["locales"].items():
        if loc.get("order") not in _ORDERS:
            raise ValueError(f"locale {name!r}: order must be one of {_ORDERS}")
        for key in _LISTS:
            items = loc.get(key, [])
            if not isinstance(items, list) or not all(
                isinstance(i, str) and i.strip() for i in items
            ):
                raise ValueError(
                    f"locale {name!r}: {key!r} must be a list of non-empty strings"
                )
        for pc in loc.get("postcodes", []):
            try:
                re.compile(pc.replace("{WORD}", "x").replace("{NOT_A_PLACE}", "x"))
            except re.error as e:
                raise ValueError(f"locale {name!r}: postcode {pc!r}: {e}") from e
    for key in ("stop_tokens", "months", "not_a_place"):
        items = table.get(key, [])
        if not isinstance(items, list) or not all(
            isinstance(i, str) and i.strip() for i in items
        ):
            raise ValueError(f"{key!r} must be a list of non-empty strings")
    for entry in table.get("not_a_place", []):
        try:
            re.compile(entry)
        except re.error as e:
            raise ValueError(f"not_a_place {entry!r}: {e}") from e
    return table


def _gather(table: dict, order: str, key: str) -> list[str]:
    return [
        w
        for loc in table["locales"].values()
        if loc["order"] == order
        for w in loc.get(key, [])
    ]


def compile_streets(
    table: dict | None = None,
) -> tuple[re.Pattern, re.Pattern, re.Pattern]:
    """The street regex (all orders), and the two chain-only regexes of names without a
    street word (number first, number last), built from a locale table (default: the
    packaged one)."""
    table = validate_table(table if table is not None else _TABLE)
    unit = rf"(?:{_alt(_gather(table, 'number-first', 'units'))})\.?{_UNIT_NUMBER}"
    direction = rf"(?:{_alt(_gather(table, 'number-first', 'directions'))}\.?[ \t]+)"
    name = rf"(?:{_ORDINAL}|{_WORD})"
    first = _gather(table, "number-first", "suffixes")
    en_street = (
        rf"(?:{unit},[ \t]*)?\d{{1,5}}[A-Za-z]?(?:[-–]\d{{1,5}})?[ \t]+"
        rf"{direction}?(?:{name}[ \t]+){{1,3}}{_alt(first)}\b\.?(?:,?[ \t]*{unit})?"
    )
    bare = rf"\d{{1,5}}[A-Za-z]?[ \t]+(?:{_WORD}[ \t]+){{0,2}}{_WORD}"
    fr_words = _gather(table, "number-first", "words")
    fr_particles = _gather(table, "number-first", "particles")
    fr_street = (
        r"\d{1,4}(?:[ \t]*(?:bis|ter))?,?[ \t]+" + _alt(fr_words) + r"[ \t]+"
        rf"(?:{_alt(fr_particles)}[ \t]*)?{_WORD}(?:[ \t]+(?:{_WORD}|de|du|des|la|le)){{0,3}}"
    )
    last_suffix = _alt(
        _gather(table, "number-last", "suffixes"), first_either_case=True
    )
    free = _alt(_gather(table, "number-last", "words"))
    prefix = rf"(?:{_alt(_gather(table, 'number-last', 'prefixes'))}[ \t]+)"
    particle = _alt(_gather(table, "number-last", "particles"))
    tok = rf"(?:{_INITIALS}|{_NAME_WORD})"
    compound = rf"{prefix}?{_CAP}[^\W\d_]{{0,30}}(?:-[^\W\d_]{{1,30}}){{0,2}}-?{last_suffix}\.?"
    two_words = rf"{prefix}?(?:{tok}[ \t]+){{1,3}}{free}"
    article = rf"{particle}[ \t]+{_NAME_WORD}(?:-{_NAME_WORD})?"
    last_street = rf"(?:{compound}|{two_words}|{article})[ \t]+{_NUMBER}{_FLOOR}?"
    street = re.compile(rf"(?<![\w])(?:{en_street}|{last_street}|{fr_street})")
    bare_last = rf"{_NAME_WORD}[ \t]+\d{{1,3}}[A-Za-z]?{_FLOOR}?"
    return street, re.compile(rf"(?<![\w]){bare}"), re.compile(rf"(?<![\w]){bare_last}")


# _BARE_LAST_RE (``Bryggen 3, 5003 Bergen``: a name with no street word, number last) is built
# but not used: with a number-first postcode it proposes ``Error 404, 5000 Requests`` as well
# (four such lines in the independent prose set), so those addresses are a known miss.

_TOKEN = rf"(?:{_WORD}|\d{{1,5}}(?:-\d{{4}})?[A-Z]{{0,3}})"
LOCALITY_RE = re.compile(rf"(?<![\w]){_TOKEN}(?:[ \t]+{_TOKEN}){{0,4}}(?![\w])")
_BLOCK_LINE_RE = re.compile(
    r"(?m)^[ \t]*(P\.?O\.?[ \t]+Box[ \t]+\d+|[^\n]{3,60})[ \t]*$"
)
_GAP_RE = re.compile(r"[ \t]*,[ \t]*|[ \t]*\n[ \t]*|[ \t]*;[ \t]*")


@dataclass(frozen=True)
class _Compiled:
    """Everything the generator reads from a locale table, compiled once."""

    street: re.Pattern
    bare: re.Pattern
    postcodes: tuple[re.Pattern, ...]
    stop: frozenset[str]
    months: frozenset[str]


def _compile(table: dict | None = None) -> _Compiled:
    """The compiled form of *table* (default: the packaged one): street regexes, postcodes,
    and the stop and month words, all from the table, none frozen at import."""
    table = validate_table(table if table is not None else _TABLE)
    street, bare, _ = compile_streets(table)
    not_a_place = (
        "|".join(table.get("not_a_place", [])) or "(?!)"
    )  # none: excludes nothing
    return _Compiled(
        street=street,
        bare=bare,
        postcodes=tuple(
            re.compile(p.replace("{WORD}", _WORD).replace("{NOT_A_PLACE}", not_a_place))
            for loc in table["locales"].values()
            for p in loc.get("postcodes", [])
        ),
        stop=frozenset(table.get("stop_tokens", [])),
        months=frozenset(table.get("months", [])),
    )


_DEFAULT = _compile()
#: The packaged table's compiled street regexes, kept under their old names.
STREET_RE, _BARE_RE = _DEFAULT.street, _DEFAULT.bare


def postcode_end(
    fragment: str, *, postcodes: tuple[re.Pattern, ...] | None = None
) -> int | None:
    """Where the first postcode in *fragment* ends, or ``None`` when it holds none.

    *postcodes* are the compiled shapes of a locale table (default: the packaged ones).

    >>> postcode_end("Edinburgh EH1 2NG Thanks"), postcode_end("Mr Jones")
    (17, None)
    """
    shapes = _DEFAULT.postcodes if postcodes is None else postcodes
    ends = [m.end() for rx in shapes if (m := rx.search(fragment))]
    return min(ends) if ends else None


def make_has_postcode(table: dict | None = None) -> Callable[[str], bool]:
    """:func:`has_postcode` for a locale table (default: the packaged one), compiled once.

    >>> table = load_locales()
    >>> table["locales"]["x"] = {"order": "number-last", "postcodes": [r"ZZ\\d{3}\\b"]}
    >>> make_has_postcode(table)("ZZ100 Helsinki"), has_postcode("ZZ100 Helsinki")
    (True, False)
    """
    postcodes = _compile(table).postcodes

    def check(fragment: str) -> bool:
        return postcode_end(fragment, postcodes=postcodes) is not None

    return check


def has_postcode(fragment: str) -> bool:
    """Whether *fragment* holds a postcode in one of the supported shapes.

    >>> has_postcode("Edinburgh EH1 2NG"), has_postcode("Portland, OR 97205"), has_postcode("Mr Jones")
    (True, True, False)
    """
    return postcode_end(fragment) is not None


def _span(text: str, a: int, b: int) -> Span:
    return Span(a, b, "ADDRESS", text[a:b], CANDIDATE_SCORE, "candidate")


_YEAR_FIRST = re.compile(r"(?:19|20)\d{2}\b")


def _chain(
    text: str, street_end: int, c: _Compiled, *, bare: str | None = None
) -> list[int]:
    """The end of the chain that continues a street part with up to
    :data:`MAX_LOCALITY_PARTS` short parts and a part holding a postcode, cut at the postcode.

    *bare* is set for a head with no street word (``"first"``: ``1 Broadway``; ``"last"``:
    ``Bryggen 3``), which is believed only on thinner evidence: at most one part between it
    and the postcode, and no number-first postcode after a number-first head (``3 Large
    Boxes, 1200 Labels``), nor a year as a postcode after either (``Seite 3, 2019 Urteil``).
    """
    pos = street_end
    for n in range(2 if bare else MAX_LOCALITY_PARTS + 1):
        gap = _GAP_RE.match(text, pos)
        if gap is None:
            break
        part = LOCALITY_RE.match(text, gap.end())
        if part is None:
            break
        end = postcode_end(part.group(0), postcodes=c.postcodes)
        if end is not None:
            first = part.group(0)
            if (
                bare
                and first[:1].isdigit()
                and (bare == "first" or _YEAR_FIRST.match(first))
            ):
                break
            return [part.start() + end]
        words = part.group(0).split()
        if (
            n == (1 if bare else MAX_LOCALITY_PARTS)
            or len(words) > MAX_MIDDLE_TOKENS
            or c.stop & set(words)
        ):
            break
        pos = part.end()
    return []


def make_address_candidates(table: dict | None = None) -> Callable[[str], list[Span]]:
    """A candidate generator built from a locale table (default: the packaged one).

    The street words, orders, prefixes, units, directions, postcodes, stop tokens, months and
    not-a-place words all come from *table*, so a new locale is data only. The table is
    validated and compiled when the generator is made, not on every call.

    >>> text = "asuu Satamakatu 12, ZZ100 Helsinki"
    >>> [s.text for s in address_candidates(text)]
    ['Satamakatu 12']
    >>> table = load_locales()
    >>> table["locales"]["fi"] = {"order": "number-last", "suffixes": ["katu"],
    ...                           "postcodes": [r"ZZ\\d{3}[ \\t]+{WORD}"]}
    >>> [s.text for s in make_address_candidates(table)(text)]
    ['Satamakatu 12, ZZ100 Helsinki', 'Satamakatu 12']
    """
    c = _compile(table)

    def candidates(text: str) -> list[Span]:
        found: dict[tuple[int, int], Span] = {}
        for m in c.street.finditer(text):
            found.setdefault(m.span(), _span(text, *m.span()))
            for end in _chain(text, m.end(), c):
                found.setdefault((m.start(), end), _span(text, m.start(), end))
        for rx, kind in ((c.bare, "first"),):  # _BARE_LAST_RE: see the note on it
            for m in rx.finditer(text):
                words = [w for w in m.group(0).split() if not w[0].isdigit()]
                if c.months & set(words) or c.stop & set(words):
                    continue
                for end in _chain(text, m.end(), c, bare=kind):
                    found.setdefault((m.start(), end), _span(text, m.start(), end))
        for m in _BLOCK_LINE_RE.finditer(text):
            line = m.group(1)
            start = m.start(1)
            end = len(line)
            if not line.upper().startswith(("P.O", "PO")):
                end = (
                    postcode_end(line, postcodes=c.postcodes)
                    if LOCALITY_RE.fullmatch(line)
                    else None
                )
            if end:
                found.setdefault((start, start + end), _span(text, start, start + end))
        return sorted(found.values(), key=lambda s: (s.start, -s.end))

    return candidates


def address_candidates(text: str) -> list[Span]:
    """Whole-address candidates in *text*: street parts, street-plus-locality chains, block lines.

    The packaged locale table's :func:`make_address_candidates`.
    """
    return _default_candidates(text)


_default_candidates = make_address_candidates()
