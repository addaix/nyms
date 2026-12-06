"""Candidate generators for whole street addresses: what a judging model needs to be shown.

A judge such as :class:`nyms.model_detect.JevDetector` answers one question per candidate
span and cannot produce a span nobody proposed, so a street address (``9 Corvane Wynd,
Edinburgh EH1 2NG``) is lost unless some generator forms it whole. :func:`address_candidates`
does, from three cheap pieces, none of which decides anything:

- a **street part**: a number and a street word, English order (``221 Quillon Street, Apt
  4B``, ``Flat 2, 18 Thistlewick Lane``), Danish, Norwegian, Swedish and German compounds
  (``Tjørnekrogvej 7, 2. tv``, ``Hauptstraße 5``), French (``14 rue des Ormeaux-Bleus``);
- a **locality part**: capitalised words, numbers and postcode tokens after a comma or a line
  break (``Portland, OR 97205``, ``Ranelagh, Dublin 6, D06 X2P4``, ``8000 Aarhus C``);
- a **block line**: a line that is only a locality with a postcode, or a ``PO Box``.

Adjacent parts are merged: a street part followed by up to four locality parts is one
candidate when the chain ends in a postcode, and the street part stays a candidate by itself.
All carry the type ``ADDRESS`` at score 0.3, like every candidate.

>>> [s.text for s in address_candidates("sent to 9 Corvane Wynd, Edinburgh EH1 2NG today")]
['9 Corvane Wynd, Edinburgh EH1 2NG', '9 Corvane Wynd']
"""

from __future__ import annotations

import re

from nyms.spans import Span

#: Candidates carry this score: a judge decides, nothing here is evidence.
CANDIDATE_SCORE = 0.3
#: How many locality parts a street part may be chained to.
MAX_LOCALITY_PARTS = 4

_CAP = r"[A-ZÀ-ÖØ-ÞÆØÅ]"
_WORD = rf"{_CAP}[\w'’\-]*"
_EN_SUFFIX = (
    r"(?:Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Wynd|Drive|Dr|Court|Ct|Close|Way|Place|Pl|"
    r"Square|Sq|Boulevard|Blvd|Terrace|Crescent|Gardens|Grove|Hill|Park|Row|Mews|Walk|Parade|"
    r"Highway|Hwy|Rise|Green|Gate|Path|Alley)"
)
_UNIT = r"(?:Apt|Apartment|Flat|Unit|Suite|Ste|Floor|Fl|Room|Rm|#)\.?[ \t]*[\w\-]{1,5}"
_EN_STREET = (
    rf"(?:{_UNIT},[ \t]*)?\d{{1,5}}[A-Za-z]?(?:[-–]\d{{1,5}})?[ \t]+"
    rf"(?:{_WORD}[ \t]+){{1,3}}{_EN_SUFFIX}\b\.?(?:,[ \t]*{_UNIT})?"
)
_NORDIC_SUFFIX = (
    r"(?:vej|gade|allé|alle|vænge|torv|stræde|plads|boulevard|vangen|stien|have|park|gård|"
    r"bakke|strasse|straße|gatan|vägen|veien|gate|gaten|weg|platz|ring)"
)
_FLOOR = r"(?:,[ \t]*\d{1,2}\.(?:[ \t]*(?:sal|th|tv|mf))*)"
_NORDIC_STREET = rf"{_CAP}[\w\-]*{_NORDIC_SUFFIX}[ \t]+\d{{1,4}}[A-Za-z]?{_FLOOR}?"
_FR_STREET = (
    r"\d{1,4}(?:[ \t]*(?:bis|ter))?,?[ \t]+(?:[Rr]ue|[Aa]venue|av\.|[Bb]oulevard|bd|[Cc]hemin|"
    r"[Ii]mpasse|[Aa]llée|[Pp]lace|[Qq]uai|[Rr]oute|[Cc]ours|[Pp]assage|[Ss]quare)[ \t]+"
    rf"(?:(?:de la|de l['’]|du|des|de|d['’])[ \t]*)?{_WORD}(?:[ \t]+(?:{_WORD}|de|du|des|la|le)){{0,3}}"
)
STREET_RE = re.compile(rf"(?<![\w])(?:{_EN_STREET}|{_NORDIC_STREET}|{_FR_STREET})")

_TOKEN = rf"(?:{_WORD}|\d{{1,5}}[A-Z]{{0,3}})"
LOCALITY_RE = re.compile(rf"(?<![\w]){_TOKEN}(?:[ \t]+{_TOKEN}){{0,4}}(?![\w])")
_POSTCODE_RES = tuple(
    re.compile(p)
    for p in (
        r"(?<![\w])[A-Z]{1,2}\d[A-Z\d]?[ \t]*\d[A-Z]{2}(?![\w])",  # UK
        r"(?<![\w])[AC-FHKNPRTV-Y]\d{2}[ \t]?[0-9AC-FHKNPRTV-Y]{4}(?![\w])",  # Ireland
        r"(?<![\w])[A-Z]{2}[ \t]+\d{5}(?:-\d{4})?(?![\w])",  # US state and ZIP
        r"(?<![\w])\d{4,5}[ \t]+" + _WORD,  # DK NO SE DE FR: 8000 Aarhus, 75011 Paris
    )
)
_BLOCK_LINE_RE = re.compile(r"(?m)^[ \t]*(P\.?O\.?[ \t]+Box[ \t]+\d+|[^\n]{3,60})[ \t]*$")
_GAP_RE = re.compile(r"[ \t]*,[ \t]*|[ \t]*\n[ \t]*|[ \t]*;[ \t]*")


def has_postcode(fragment: str) -> bool:
    """Whether *fragment* holds a postcode in one of the supported shapes.

    >>> has_postcode("Edinburgh EH1 2NG"), has_postcode("Portland, OR 97205"), has_postcode("Mr Jones")
    (True, True, False)
    """
    return any(rx.search(fragment) for rx in _POSTCODE_RES)


def _span(text: str, a: int, b: int) -> Span:
    return Span(a, b, "ADDRESS", text[a:b], CANDIDATE_SCORE, "candidate")


def _chain(text: str, street_end: int) -> list[int]:
    """Ends of the chains that continue a street part with locality parts and end in a postcode."""
    ends, pos = [], street_end
    for _ in range(MAX_LOCALITY_PARTS):
        gap = _GAP_RE.match(text, pos)
        if gap is None:
            break
        part = LOCALITY_RE.match(text, gap.end())
        if part is None:
            break
        pos = part.end()
        if has_postcode(part.group(0)):
            ends.append(pos)
            break
    return ends


def address_candidates(text: str) -> list[Span]:
    """Whole-address candidates in *text*: street parts, street-plus-locality chains, block lines."""
    found: dict[tuple[int, int], Span] = {}
    for m in STREET_RE.finditer(text):
        found.setdefault(m.span(), _span(text, *m.span()))
        for end in _chain(text, m.end()):
            found.setdefault((m.start(), end), _span(text, m.start(), end))
    for m in _BLOCK_LINE_RE.finditer(text):
        line = m.group(1)
        start = m.start(1)
        if line.upper().startswith(("P.O", "PO")) or (
            LOCALITY_RE.fullmatch(line) and has_postcode(line)
        ):
            found.setdefault((start, start + len(line)), _span(text, start, start + len(line)))
    return sorted(found.values(), key=lambda s: (s.start, -s.end))
