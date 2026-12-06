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
_UNIT_NUMBER = r"[ \t]*[\w\-]{1,5}"
_NUMBER = r"\d{1,4}[A-Za-z]?"
_FLOOR = r"(?:,[ \t]*\d{1,2}\.(?:[ \t]*(?:sal|th|tv|mf))*)"


def _alt(words, *, first_either_case: bool = False) -> str:
    """An alternation of literal words, longest first (so ``Avenue`` wins over ``Ave``)."""
    if not words:
        return "(?!)"  # nothing to alternate: never matches (an empty group would match anywhere)
    out = []
    for w in sorted(set(words), key=lambda w: (-len(w), w)):
        esc = w if w.startswith("\\") or "\\" in w else re.escape(w)
        if first_either_case and w[:1].isalpha():
            esc = f"[{w[0].upper()}{w[0].lower()}]" + (esc[1:] if esc[0] == w[0] else esc)
        out.append(esc)
    return "(?:" + "|".join(out) + ")"


def _gather(table: dict, order: str, key: str) -> list[str]:
    return [w for loc in table["locales"].values() if loc["order"] == order for w in loc.get(key, [])]


def compile_streets(table: dict | None = None) -> tuple[re.Pattern, re.Pattern]:
    """The street regex (all orders) and the chain-only regex of names without a street
    word, built from a locale table (default: the packaged one)."""
    table = table or _TABLE
    en = table["locales"]["en"]
    unit = rf"(?:{_alt(en['units'])})\.?{_UNIT_NUMBER}"
    direction = rf"(?:{_alt(en['directions'])}\.?[ \t]+)"
    name = rf"(?:{_ORDINAL}|{_WORD})"
    first = _gather(table, "number-first", "suffixes")
    en_street = (
        rf"(?:{unit},[ \t]*)?\d{{1,5}}[A-Za-z]?(?:[-–]\d{{1,5}})?[ \t]+"
        rf"{direction}?(?:{name}[ \t]+){{1,3}}{_alt(first)}\b\.?(?:,[ \t]*{unit})?"
    )
    bare = rf"\d{{1,5}}[A-Za-z]?[ \t]+(?:{_WORD}[ \t]+){{0,2}}{_WORD}"
    fr_words = _gather(table, "number-first", "words")
    fr_particles = _gather(table, "number-first", "particles")
    fr_street = (
        r"\d{1,4}(?:[ \t]*(?:bis|ter))?,?[ \t]+" + _alt(fr_words) + r"[ \t]+"
        rf"(?:{_alt(fr_particles)}[ \t]*)?{_WORD}(?:[ \t]+(?:{_WORD}|de|du|des|la|le)){{0,3}}"
    )
    last_suffix = _alt(_gather(table, "number-last", "suffixes"), first_either_case=True)
    free = _alt(_gather(table, "number-last", "words"))
    prefix = rf"(?:{_alt(_gather(table, 'number-last', 'prefixes'))}[ \t]+)"
    particle = _alt(_gather(table, "number-last", "particles"))
    tok = rf"(?:{_INITIALS}|{_NAME_WORD})"
    compound = rf"{prefix}?{_CAP}[^\W\d_]{{0,30}}(?:-[^\W\d_]{{1,30}}){{0,2}}-?{last_suffix}"
    two_words = rf"{prefix}?(?:{tok}[ \t]+){{1,3}}{free}"
    article = rf"{particle}[ \t]+{_WORD}(?:-{_WORD})?"
    last_street = rf"(?:{compound}|{two_words}|{article})[ \t]+{_NUMBER}{_FLOOR}?"
    street = re.compile(rf"(?<![\w])(?:{en_street}|{last_street}|{fr_street})")
    bare_last = rf"{_NAME_WORD}(?:[ \t]+{_NAME_WORD}){{0,2}}[ \t]+{_NUMBER}{_FLOOR}?"
    return street, re.compile(rf"(?<![\w])(?:{bare}|{bare_last})")


STREET_RE, _BARE_RE = compile_streets()

#: Words after a 4-5 digit number that make it a sum, not a postcode.
_NOT_A_PLACE = "|".join(_TABLE["not_a_place"])
_TOKEN = rf"(?:{_WORD}|\d{{1,5}}(?:-\d{{4}})?[A-Z]{{0,3}})"
LOCALITY_RE = re.compile(rf"(?<![\w]){_TOKEN}(?:[ \t]+{_TOKEN}){{0,4}}(?![\w])")
_POSTCODE_RES = tuple(
    re.compile(p.replace("{WORD}", _WORD).replace("{NOT_A_PLACE}", _NOT_A_PLACE))
    for loc in _TABLE["locales"].values()
    for p in loc.get("postcodes", [])
)
_STOP = frozenset(_TABLE["stop_tokens"])
_MONTHS = frozenset(_TABLE["months"])
_BLOCK_LINE_RE = re.compile(
    r"(?m)^[ \t]*(P\.?O\.?[ \t]+Box[ \t]+\d+|[^\n]{3,60})[ \t]*$"
)
_GAP_RE = re.compile(r"[ \t]*,[ \t]*|[ \t]*\n[ \t]*|[ \t]*;[ \t]*")


def postcode_end(fragment: str) -> int | None:
    """Where the first postcode in *fragment* ends, or ``None`` when it holds none.

    >>> postcode_end("Edinburgh EH1 2NG Thanks"), postcode_end("Mr Jones")
    (17, None)
    """
    ends = [m.end() for rx in _POSTCODE_RES if (m := rx.search(fragment))]
    return min(ends) if ends else None


def has_postcode(fragment: str) -> bool:
    """Whether *fragment* holds a postcode in one of the supported shapes.

    >>> has_postcode("Edinburgh EH1 2NG"), has_postcode("Portland, OR 97205"), has_postcode("Mr Jones")
    (True, True, False)
    """
    return postcode_end(fragment) is not None


def _span(text: str, a: int, b: int) -> Span:
    return Span(a, b, "ADDRESS", text[a:b], CANDIDATE_SCORE, "candidate")


def _chain(text: str, street_end: int) -> list[int]:
    """The end of the chain that continues a street part with up to
    :data:`MAX_LOCALITY_PARTS` short parts and a part holding a postcode, cut at the postcode."""
    pos = street_end
    for n in range(MAX_LOCALITY_PARTS + 1):
        gap = _GAP_RE.match(text, pos)
        if gap is None:
            break
        part = LOCALITY_RE.match(text, gap.end())
        if part is None:
            break
        end = postcode_end(part.group(0))
        if end is not None:
            return [part.start() + end]
        words = part.group(0).split()
        if n == MAX_LOCALITY_PARTS or len(words) > MAX_MIDDLE_TOKENS or _STOP & set(words):
            break
        pos = part.end()
    return []


def address_candidates(text: str) -> list[Span]:
    """Whole-address candidates in *text*: street parts, street-plus-locality chains, block lines."""
    found: dict[tuple[int, int], Span] = {}
    for m in STREET_RE.finditer(text):
        found.setdefault(m.span(), _span(text, *m.span()))
        for end in _chain(text, m.end()):
            found.setdefault((m.start(), end), _span(text, m.start(), end))
    for m in _BARE_RE.finditer(text):
        words = [w for w in m.group(0).split() if not w[0].isdigit()]
        if _MONTHS & set(words) or _STOP & set(words):
            continue
        for end in _chain(text, m.end()):
            found.setdefault((m.start(), end), _span(text, m.start(), end))
    for m in _BLOCK_LINE_RE.finditer(text):
        line = m.group(1)
        start = m.start(1)
        end = len(line)
        if not line.upper().startswith(("P.O", "PO")):
            end = postcode_end(line) if LOCALITY_RE.fullmatch(line) else None
        if end:
            found.setdefault((start, start + end), _span(text, start, start + end))
    return sorted(found.values(), key=lambda s: (s.start, -s.end))
