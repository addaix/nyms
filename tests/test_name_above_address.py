"""A name above an address is pseudonymised and the address keeps all its parts (nyms#84, #86).

Each case checks what a leak hides behind: no word of the name and no part of the address
survives, and the round trip restores the input exactly. Which type covers the name line (a
PERSON of its own, or the ADDRESS that runs up into it, as on main) is not promised here:
a wrong type is noise, a word in clear is a leak. Unknown names after a label or alone on a
line are nyms#87.
"""

import re

import pytest

from nyms import Pseudonymiser
from nyms.detect import detect
from nyms.quasi import generalise_place_text


def _ps():
    return Pseudonymiser("t", store={}, key=b"k" * 32)


def _covered(text, parts):
    """No word of *parts* survives (each word checked alone, with word boundaries), no
    district letter is left beside a token, and the round trip is exact."""
    ps = _ps()
    out = ps.pseudonymise(text).text
    for word in " ".join(parts).split():
        assert not re.search(rf"(?<!\w){re.escape(word)}(?!\w)", out), (word, out)
    assert not re.search(r"\]\s+(?:[NS][ØV]?|[ØVKCMJ])\b", out), out
    assert ps.reidentify(out).text == text


@pytest.mark.parametrize(
    "text, parts",
    [
        # on main "Baker Street 221" was no address and "Jane Smith" was left in clear
        ("Jane Smith\nBaker Street 221", ["Jane", "Smith", "Baker", "221"]),
        (
            "Anne Holm\nH. C. Andersens Boulevard 12",
            ["Anne", "Holm", "Andersens", "12"],
        ),
        # two-letter Danish first names: on main "Ib Ek" stayed in clear
        ("Ib Ek\nH. C. Andersens Boulevard 12", ["Ib Ek", "Andersens", "12"]),
        ("Ib Ek ringede i går.", ["Ib Ek"]),
        ("Bo Ry\nNørregade 4", ["Bo Ry", "Nørregade"]),
        ("Ea Bø\nNørregade 4", ["Ea Bø", "Nørregade"]),
        ("Nørregade 4, 5230 Odense M", ["Nørregade", "5230", "Odense"]),
        ("Vestergade 2, 8260 Viby J", ["Vestergade", "8260", "Viby"]),
        # the district letter: on main the "C" stayed beside the address
        (
            "Mette Holm\nVestergade 12, 8000 Aarhus C",
            ["Mette", "Holm", "Vestergade", "Aarhus C"],
        ),
        (
            "Zerlinda Markovitz\nVestergade 12\n8000 Aarhus C",
            ["Zerlinda", "Markovitz", "Aarhus C"],
        ),
        # round 2 of the review: a role line between the name and the street
        (
            "Med venlig hilsen\nZerlinda Markovitz\nAdvokat\nVestergade 12\n8000 Aarhus C",
            ["Zerlinda", "Markovitz", "Vestergade", "Aarhus C"],
        ),
        ("Zerlinda\nMarkovitz\nVestergade 12", ["Zerlinda", "Markovitz", "Vestergade"]),
        ("Vi talte med Lise\nLund 4 gange i går.", ["Lise", "Lund"]),
        ("Anne\nLane 5", ["Anne"]),
        (
            "Hr. Jens Hansen\nH. C. Andersens\nBoulevard 12",
            ["Jens", "Hansen", "Andersens", "Boulevard"],
        ),
        ("Nørregade\n4, 1165 København K", ["Nørregade", "1165", "København"]),
    ],
)
def test_the_name_and_the_address_are_both_replaced(text, parts):
    _covered(text, parts)


def test_a_name_after_a_postal_district_letter_is_covered():
    for text in (
        "5000 Odense C. Zerlinda Markovitz ringer.",
        "Vi ses i 8000 Aarhus C. K. Holm ringer.",
    ):
        out = _ps().pseudonymise(text).text
        assert "Zerlinda" not in out and "Holm" not in out, out
    # "C. Ring" may be an initial and a name: the letter goes with it, and nothing is in clear
    _covered(
        "kontoret i Ulvsbækgade 22, 5000 Odense C. Ring",
        ["Ulvsbækgade", "5000", "Odense"],
    )


def test_a_lone_english_street_word_is_no_street():
    assert not [
        s for s in detect("Close 3 of the agreement") if s.entity_type == "ADDRESS"
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Fra: Skat\n\nVi skal betale Skat i år.",
        "To: Whom It May Concern",
        "Dear Sir or Madam,",
    ],
)
def test_a_common_word_after_a_label_is_no_person(text):
    assert "PERSON" not in _ps().pseudonymise(text).text


def test_a_place_hierarchy_finds_the_town_inside_a_postal_district():
    assert (
        generalise_place_text("5000 Odense C", {"Odense": ["Odense Kommune"]})
        == "Odense Kommune"
    )
    assert (
        generalise_place_text("8000 Aarhus C", {"8000": ["Aarhus Kommune"]})
        == "Aarhus Kommune"
    )
    # only a trailing district letter is stripped: an inner word is never a key
    assert generalise_place_text("4660 Store Heddinge", {"Store": ["WRONG"]}) is None


@pytest.mark.parametrize(
    "text, parts",
    [
        # round 3: a street word or a street-like surname before a number took its first
        # digits and left the rest of the CPR or phone number in clear (main too for Holm)
        ("Diane Lane 010190-1234", ["010190-1234", "90-1234"]),
        ("Kings Court 0101901234", ["0101901234", "901234"]),
        ("Venue: Crown Court\n010190-1234", ["010190-1234", "90-1234"]),
        ("Mette Holm 010190-1234", ["Mette", "Holm", "010190-1234", "90-1234"]),
        ("Ring til Diane Lane 23 45 67 89", ["Diane", "45 67 89"]),
        ("Ring til Mette Holm 23 45 67 89", ["Mette", "Holm", "45 67 89"]),
        ("Nathan Lane 2345 6789", ["Nathan", "6789"]),
        # the fix review: an address before a phone number keeps its street
        ("Nørregade 4 23 45 67 89", ["Nørregade", "23 45 67 89"]),
        ("Nørregade 4 st. tv. 23 45 67 89", ["Nørregade", "23 45 67 89"]),
        ("Vestergade 112 23 45 67 89", ["Vestergade", "23 45 67 89"]),
        ("Nørregade 14 2345 6789", ["Nørregade", "2345 6789"]),
        ("Strandvejen 123 45 67", ["Strandvejen"]),
        ("Nørregade 12.3", ["Nørregade"]),
        ("Mette Holm 12.03.2024", ["Mette", "Holm"]),
        # a short name in capitals or as an acronym never eats the name after it
        ("IB METTE HANSEN", ["METTE", "HANSEN"]),
        ("SAGSØGER: IB METTE HANSEN", ["METTE", "HANSEN"]),
        ("EA Jens Peter Nielsen", ["Jens", "Peter", "Nielsen"]),
        ("Kursus: IB Anne Hansen underviser", ["Anne", "Hansen"]),
        # a range or a postcode after a hyphen keeps the address
        ("Nørregade 4-2100 København Ø", ["Nørregade"]),  # the postcode: as on main
        ("Mette Holm, Nørregade 4-1234", ["Mette", "Holm", "Nørregade"]),
        # hyphenated short names
        ("Ib-Ole ringede", ["Ib-Ole", "Ole"]),
        ("Bo-Erik ringede i går", ["Bo-Erik", "Erik"]),
        ("Ib-Ole og Bo-Erik", ["Ole", "Erik"]),
        # a district letter main knew stays in the address before the next sentence
        ("Vi bor på Nørregade 4, 1620 København V. Vi ses", ["Nørregade", "1620"]),
        (
            "Nørregade 4, 2300 København S. Mette Holm ringer",
            ["Nørregade", "Mette", "Holm"],
        ),
        # an initial after the town stays with its name
        ("8000 Aarhus\nC. Zylberstein ringer", ["Zylberstein"]),
        ("Vi ses i 8000 Aarhus J. Hansen ringer.", ["Hansen"]),
    ],
)
def test_a_number_after_a_street_word_is_never_split(text, parts):
    _covered(text, parts)


@pytest.mark.parametrize(
    "text, date",
    [
        ("decided in the Supreme Court 12 March 2024", "12 March 2024"),
        ("Venue: Supreme Court\n12.03.2024", "12.03.2024"),
    ],
)
def test_a_date_after_a_court_stays_a_date(text, date):
    assert ("DATE", date) in [(s.entity_type, s.text) for s in detect(text)]


@pytest.mark.parametrize(
    "text",
    [
        "Supreme Court 2021",
        "The Supreme Court 3 judges agreed",
        "European Court 2 times",
        "Times Square 2024 report",
        "Supreme Court 2",
        "Room 3, Supreme Court 2",
        "Nathan Lane 23",
        "Mr Lane 3",
        "Sarah Way 12",
    ],
)
def test_a_title_case_phrase_with_a_number_is_no_address(text):
    assert not [s for s in detect(text) if s.entity_type == "ADDRESS"], text


@pytest.mark.parametrize(
    "text",
    [
        "Hun tog IB i Aarhus.",
        "IB-eksamen er svær.",
        "Bo i en lejlighed er dyrt.",
        "Bo-fællesskabet mødes.",
        "Til Ea\n\nHej",
        "Ib.",
        "EA games",
    ],
)
def test_a_two_letter_name_alone_or_in_capitals_is_a_word(text):
    assert not [s for s in detect(text) if s.entity_type == "PERSON"], text
