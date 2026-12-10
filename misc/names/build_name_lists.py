"""Rebuild the Danish name lists bundled in ``nyms/data/names`` from Wikidata (CC0).

Writes ``surnames_da.txt`` and ``first_names_da_wikidata.txt``: the Danish-language labels of
Wikidata's family-name items (``Q101352``) and given-name items whose language of the name
(``P407``) is Danish, plus the most common Danish surnames, which Wikidata lacks. A Wikidata
name that is also a word is left out: nyms's stop words and heading words, the bundled EFF
list, an English dictionary (``/usr/share/dict/words`` when the system has one: "Frost",
"Hammer", "Kirk", "Due", "Wind") and a few Danish words; a given name that is also a surname
stays a surname only. The common surnames are kept even when a dictionary lists them (Holm,
Toft, Berg are rare as English words); the detector's sentence-start score covers the rest.

Statistics Denmark publishes its statistics under CC BY 4.0, but its complete first-name and
surname lists are not published (only for a fee, under terms that forbid passing them on), so they are not used
here (see ``docs/research/detection-libraries-and-methods.md`` §2).

Run from the repository root (network needed; Wikidata's query service, no key)::

    python misc/names/build_name_lists.py             # query Wikidata, save the snapshot
    python misc/names/build_name_lists.py --offline   # rebuild from the saved snapshot

The raw query results are saved in ``misc/names/wikidata_snapshot.json`` with their date,
so a rebuild reproduces the lists without the network. The English filter reads the
system's word list when there is one, so a machine without it filters less: rebuild where
``/usr/share/dict/words`` exists (macOS and most Linux distributions ship one).

Only distinctive surnames (a patronymic, a ``-gaard`` name, or one of a short list) are
replaced alone at the default threshold; the others are reported at a lower score (see
``nyms.detect.surname_detector``), so a place or brand left in the list does no harm there.
"""

from __future__ import annotations

import csv
import io
import json
import re
import sys
from datetime import date
import urllib.parse
import urllib.request
from pathlib import Path

ENDPOINT = "https://query.wikidata.org/sparql"
USER_AGENT = "nyms-name-list-builder/1.0 (https://github.com/addaix/nyms)"
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))  # nyms from this checkout, not an installed copy
OUT_DIR = ROOT / "nyms" / "data" / "names"
SNAPSHOT = Path(__file__).resolve().parent / "wikidata_snapshot.json"

SURNAMES_QUERY = """SELECT DISTINCT ?l WHERE {
  ?x wdt:P31 wd:Q101352; wdt:P407 wd:Q9035; rdfs:label ?l. FILTER(LANG(?l) = "da")
}"""
GIVEN_NAMES_QUERY = """SELECT DISTINCT ?l WHERE {
  VALUES ?t { wd:Q202444 wd:Q12308941 wd:Q11879590 wd:Q3409032 }
  ?x wdt:P31 ?t; wdt:P407 wd:Q9035; rdfs:label ?l. FILTER(LANG(?l) = "da")
}"""

#: The most common Danish surnames (the -sen patronymics and a few others); facts, not a
#: copied table, added because Wikidata's Danish-language items miss several of them.
COMMON_SURNAMES = (
    "Nielsen Jensen Hansen Pedersen Andersen Christensen Larsen Sørensen Rasmussen "
    "Jørgensen Petersen Madsen Kristensen Olsen Thomsen Christiansen Poulsen Johansen "
    "Møller Mortensen Knudsen Jakobsen Jacobsen Mikkelsen Olesen Frederiksen Laursen "
    "Henriksen Lund Schmidt Eriksen Holm Kristiansen Clausen Simonsen Svendsen Andreasen "
    "Iversen Jeppesen Mogensen Jespersen Nissen Lauridsen Frandsen Østergaard Jepsen "
    "Kjær Carlsen Vestergaard Jessen Nørgaard Dahl Christoffersen Skov Søndergaard "
    "Bertelsen Bruun Lassen Bach Gregersen Friis Johnsen Steffensen Kjeldsen Bech "
    "Krogh Lauritsen Danielsen Mathiesen Andresen Brandt Winther Toft Ravn Mathiasen "
    "Holst Nilsson Lind Berg Schou Overgaard Kristoffersen Schultz Klausen Karlsen "
    "Paulsen Hermansen Thorsen Koch Thygesen"
).split()

#: Where the system keeps an English word list (absent on some systems: then only the EFF list).
SYSTEM_WORDS = Path("/usr/share/dict/words")
#: Danish words that Wikidata also lists as names.
DANISH_WORDS = frozenset("lykke vår sejr storm sommer bellis ide due lucia bue malte".split())
#: Labels that are not a name as written (a truncated label).
NOT_NAMES = frozenset({"carl-mar"})
#: Surnames Wikidata lists as Danish given names (its family-name items for them lack a
#: language): kept out of the given names, which are replaced alone at a higher score.
ALSO_SURNAMES = frozenset(
    "Holten Brostrup Alsing Ancher Gravers Hardenack Oddsdatter Sigurdsdatter".split()
)

_NAME = re.compile(r"^[A-ZÆØÅÄÖÜÉ][a-zæøåäöüéè]+(?:-[A-ZÆØÅÄÖÜÉ][a-zæøåäöüéè]+)?$")


def _query(sparql: str) -> list[str]:
    url = ENDPOINT + "?" + urllib.parse.urlencode({"query": sparql})
    request = urllib.request.Request(
        url, headers={"Accept": "text/csv", "User-Agent": USER_AGENT}
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        rows = csv.reader(io.StringIO(response.read().decode("utf-8")))
        next(rows, None)  # the header
        return [row[0] for row in rows if row]


def _everyday_words() -> frozenset[str]:
    from importlib import resources

    from nyms.detect import HEADING_WORDS, NAME_STOPWORDS

    eff = (
        resources.files("nyms.data.wordlists")
        .joinpath("eff_short_wordlist_2_0.txt")
        .read_text("utf-8")
    )
    english = {line.split("\t")[-1].strip() for line in eff.splitlines() if line}
    if SYSTEM_WORDS.is_file():
        english |= {w for w in SYSTEM_WORDS.read_text().split() if w.islower()}
    else:
        print(f"warning: no {SYSTEM_WORDS}: only the EFF list filters English words")
    return frozenset(NAME_STOPWORDS | HEADING_WORDS | english | DANISH_WORDS)


def clean(names, *, everyday: frozenset[str], minimum: int = 3) -> list[str]:
    """The names that look like one Danish name and are not an everyday word, sorted.

    >>> clean(['Hansen', 'Frost', 'von Kauffmann', 'Bo', 'Møller-Christensen'], everyday=frozenset({'frost'}))
    ['Hansen', 'Møller-Christensen']
    """
    return sorted(
        {
            n.strip()
            for n in names
            if len(n.strip()) >= minimum
            and _NAME.match(n.strip())
            and n.strip().casefold() not in everyday
        }
    )


def main(argv: list[str] | None = None) -> None:
    offline = "--offline" in (sys.argv[1:] if argv is None else argv)
    if offline:
        raw = json.loads(SNAPSHOT.read_text("utf-8"))
    else:
        raw = {
            "fetched": date.today().isoformat(),
            "source": ENDPOINT,
            "surnames": sorted(set(_query(SURNAMES_QUERY))),
            "given_names": sorted(set(_query(GIVEN_NAMES_QUERY))),
        }
        SNAPSHOT.write_text(
            json.dumps(raw, ensure_ascii=False, indent=0) + "\n", "utf-8"
        )
    everyday = _everyday_words() | NOT_NAMES
    surnames = sorted(
        {*clean(raw["surnames"], everyday=everyday), *COMMON_SURNAMES, *ALSO_SURNAMES}
    )
    # a given name that is also a family name (Holten, Brostrup) is a surname only
    taken = {n.casefold() for n in [*surnames, *raw["surnames"]]}
    given = clean(raw["given_names"], everyday=everyday | taken)
    (OUT_DIR / "surnames_da.txt").write_text(" ".join(surnames) + "\n", "utf-8")
    (OUT_DIR / "first_names_da_wikidata.txt").write_text(
        " ".join(given) + "\n", "utf-8"
    )
    print(f"{len(surnames)} surnames, {len(given)} given names -> {OUT_DIR}")


if __name__ == "__main__":
    main()
