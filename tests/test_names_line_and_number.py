"""A name that opens a line is a person of its own, whatever stands above it and whatever goes
on after it; and a name after four digits is a name (nyms#187)."""

import re
import time

import pytest

from nyms import Pseudonymiser
from nyms.detect import Detector, default_detectors, detect, gazetteer_detector
from nyms.policy import Policy

POLICIES = [Policy.default(), Policy.strict(), Policy.narrative(), Policy.identifiers()]
each_policy = pytest.mark.parametrize("policy", POLICIES, ids=lambda p: p.name)


def _p(policy=None, **kwargs):
    return Pseudonymiser("t", store={}, key=b"k" * 32, policy=policy, **kwargs)


ABOVE = [
    "Mette Holm",
    "Bent McAllister",
    "Bent van der Zee",
    "Sofie de la Cour",
    "Karen O'Neill",
    "Anne Marie Holm",
    "Hr. Bent Holm",
]
AFTER = [
    " ringede i går.",
    " - formand",
    " / kasserer",
    " | formand",
    " <peter@example.dk>",
    "s brev kom i går.",
    " og Karen Dahl kom.",
    " DKK 500",
    " Tlf. 23456789",
    " CPR 010190-1234",
    " Direktør ringede.",
    "",
]


@each_policy
@pytest.mark.parametrize("above", ABOVE)
@pytest.mark.parametrize("after", AFTER)
def test_a_full_name_that_opens_a_line_is_a_person_of_its_own(policy, above, after):
    p, text = _p(policy), f"{above}\nPeter Bech Krogh{after}"
    out = p.pseudonymise(text).text
    title = "Hr. " if above.startswith("Hr.") else ""
    alone = _p(policy).pseudonymise("\n" + text.partition("\n")[2]).text
    alone = alone.replace("PERSON_2", "PERSON_3").replace("PERSON_1", "PERSON_2")
    assert out == f"{title}[PERSON_1]{alone}" and alone.startswith("\n[PERSON_2]")
    assert "Krogh" not in out and "Bech" not in out
    assert p.reidentify(out).text == text


@each_policy
@pytest.mark.parametrize(
    "text, expected",
    [
        # no listed first name below: who is who is not known, and nothing is left over
        ("Mette Holm\nZorb Bech Vexholt ringede.", "[PERSON_1] ringede."),
        # the line above is the first half of the name
        ("Hans Christian\nAnders Berg Vexholt kom.", "[PERSON_1] kom."),
        # the rest of the second person's name is on a third line
        ("Mette Holm\nPeter Bech\nVexholt ringede.", "[PERSON_1]\n[PERSON_2] ringede."),
        ("Karen O'Neill\nDear Tom Hill,", "[PERSON_1]\nDear [PERSON_2],"),
        ("Mette Holm\nKære Tom Bech Hill,", "[PERSON_1]\nKære [PERSON_2],"),
        (
            "METTE HOLM\nPETER BECH KROGH OG KAREN DAHL",
            "[PERSON_1]\n[PERSON_2] OG [PERSON_3]",
        ),
    ],
)
def test_the_name_below_is_read_to_its_end(policy, text, expected):
    p = _p(policy)
    out = p.pseudonymise(text).text
    assert out == expected and p.reidentify(out).text == text


@pytest.mark.parametrize("names", [["Bent"], ["Peter"], ["Krogh"], ["Bent McAllister"]])
def test_the_same_with_a_name_the_caller_gives(names):
    p, text = _p(names=names), "Bent McAllister\nPeter Bech Krogh ringede."
    out = p.pseudonymise(text).text
    assert out == "[PERSON_1]\n[PERSON_2] ringede." and p.reidentify(out).text == text


def test_the_same_with_a_name_an_earlier_text_had():
    p = _p()
    p.pseudonymise("Bent McAllister kom.")
    out = p.pseudonymise("Bent McAllister\nPeter Bech Krogh ringede.").text
    assert out == "[PERSON_1]\n[PERSON_2] ringede."


@pytest.mark.parametrize(
    "below, kept",
    [
        ("Zorb Bech DKK 500", "DKK"),
        ("Zorb Bech Direktør", "Direktør"),
        ("Zorb Bech Tlf. 23 45 67 89", "Tlf."),
    ],
)
def test_the_last_line_of_a_name_ends_at_what_is_no_name(below, kept):
    out = _p(Policy.identifiers()).pseudonymise(f"Mette Holm\n{below}").text
    assert kept in out and not any(w in out for w in ("Holm", "Zorb", "Bech"))


NAMES = [
    "Mette Holm",
    "Karen Bech Vexholt",
    "Mary O'Brien",
    "Peter van der Zee",
    "Mette",
]


@each_policy
@pytest.mark.parametrize("name", [*NAMES, "Jensen"])
@pytest.mark.parametrize(
    "before", ["Kundenr. 4711 ", "Room 1204 ", "Mødet i maj 2024 ", "Født 1985\t"]
)
def test_a_name_after_four_digits_is_a_name(policy, name, before):
    p, text = _p(policy), f"{before}{name} ringede."
    out = p.pseudonymise(text).text
    assert out.endswith("[PERSON_1] ringede.")
    assert (before.split()[-1] in out) is (policy.name != "strict")
    assert p.reidentify(out).text == text


@pytest.mark.parametrize(
    "town",
    ["8000 Aarhus", "8000 Aarhus C", "2800 Kongens Lyngby", "8260 Viby J"],
)
def test_a_postcode_and_its_town_stay_one(town):
    text = f"Vi ses i {town} i morgen."
    assert _p().pseudonymise(text).text == text
    out = _p(Policy.strict()).pseudonymise(text).text
    assert out == "Vi ses i [POSTCODE_CITY_1] i morgen."


@pytest.mark.parametrize("street", ["Peter Bangs Vej 73", "Vestergade 12"])
def test_a_street_after_four_digits_is_an_address(street):
    p, text = _p(), f"Kundenr. 4711 {street}"
    out = p.pseudonymise(text).text
    assert out == "Kundenr. 4711 [ADDRESS_1]" and p.reidentify(out).text == text


def test_a_long_list_of_names_takes_linear_time():
    def seconds(n):
        lines = (
            "Bent McAllister\nPeter Bech Krogh ringede\nZorb Bech\n2024 Karen Bech\n"
            * n
        )
        start = time.perf_counter()
        detect(lines)
        return time.perf_counter() - start

    seconds(50)
    assert seconds(1600) < 12 * seconds(400) + 0.5


@each_policy
@pytest.mark.parametrize("label", ["Room", "Kundenr.", "Sag"])
@pytest.mark.parametrize("sep", [" ", ", ", "\t"])
@pytest.mark.parametrize("digits", ["12", "4711"])
def test_the_word_that_opens_every_row_is_in_no_name(policy, label, sep, digits):
    p = _p(policy)
    names = ["Mette Holm", "Bo Lund", "Karen Bech Krogh"]
    text = "\n".join(f"{label} {digits}{sep}{name}" for name in names)
    out = p.pseudonymise(text).text
    assert [row.split()[0] for row in out.split("\n")] == [label] * 3
    assert [row.split()[-1] for row in out.split("\n")] == [
        f"[PERSON_{i}]" for i in (1, 2, 3)
    ]
    assert p.reidentify(out).text == text


@each_policy
def test_a_name_after_a_town_and_above_a_street(policy):
    p, text = _p(policy), "8000 Aarhus Karen O'Neill Lund\nVestergade 12, 4300 Holbæk"
    out = p.pseudonymise(text).text
    assert out.endswith("[PERSON_1]\n[ADDRESS_1]") and p.reidentify(out).text == text


@each_policy
def test_the_same_street_on_every_row_stays_hidden(policy):
    text = "Vestergade 5, 4300 Holbæk\n" * 5
    out = _p(policy).pseudonymise(text).text
    assert "Vestergade" not in out and "Holbæk" not in out


@each_policy
@pytest.mark.parametrize(
    "row",
    [
        "Kunde nr. {} ",
        "Kunde nr.: {} ",
        "Kunde #{} ",
        "Kunde-nr. {} ",
        "Kundenr.: {}\t",
    ],
)
def test_a_label_of_two_words_opens_a_row_too(policy, row):
    names = ["Mette Holm", "Bo Lund", "Karen Bech Krogh"]
    text = "\n".join(row.format(4711 + i) + name for i, name in enumerate(names))
    p = _p(policy)
    out = p.pseudonymise(text).text
    assert all(
        line.startswith(row.split()[0].split("{")[0]) for line in out.split("\n")
    )
    assert [f"[PERSON_{i}]" in line for i, line in enumerate(out.split("\n"), 1)] == [
        True
    ] * 3
    assert p.reidentify(out).text == text


@pytest.mark.parametrize("rows", ["ROOM 12 Mette Holm\nRoom 13 Bo Lund"])
def test_the_letter_case_of_a_label_does_not_matter(rows):
    p = _p()
    assert p.pseudonymise(rows).text == "ROOM 12 [PERSON_1]\nRoom 13 [PERSON_2]"


@each_policy
@pytest.mark.parametrize(
    "text",
    [
        "Vexholt 23456789 Mette\nVexholt 34567890 Peter",
        "Vexholt 010190 1234 Mette\nVexholt 020290 1234 Peter",
        "Vexholt 23 45 67 89 Mette\nVexholt 34 56 78 90 Peter",
    ],
)
def test_what_stands_before_a_phone_or_a_person_s_number_is_no_label(policy, text):
    second = _p(policy).pseudonymise(text).text
    assert second.count("Vexholt") == 0 and "34567890" not in second
    assert "020290" not in second


def test_a_surname_that_opens_every_row_is_no_label():
    out = _p().pseudonymise("Jensen 1 Mette Holm\nJensen 2 Bo Lund").text
    assert "Holm" not in out and "Lund" not in out
    assert [s.text for s in detect("Room 1 Mette Holm\nSag 2 Bo Lund")][:1] == [
        "Mette Holm\nSag"  # another word on each row: it may be his surname
    ]


@pytest.mark.parametrize(
    "text",
    [
        "4711\tHolm\t4300\tHolbæk",
        "Kundenr. 4711 Lund 2800 Kongens Lyngby",
        "2024 Lund 4300 Holbæk",
        "4711 Vexholm 8000 Aarhus C",
    ],
)
def test_a_word_between_two_postcodes_is_no_street(text):
    out = _p(Policy.strict()).pseudonymise(text).text
    assert "[POSTCODE_CITY_1]" in out and "[POSTCODE_CITY_2]" in out
    assert not any(w in out for w in ("Holm", "Lund", "Vexholm", "Holbæk", "Aarhus"))


@pytest.mark.parametrize("name", ["Jensen", "Mette Holm", "Karen O'Neill"])
@pytest.mark.parametrize("score", [0.6, 0.9, 0.99])
def test_a_policy_that_asks_for_surer_names_leaves_none_there(name, score):
    text = f"Kundenr. 4711 {name} ringede"
    for policy in (
        Policy.strict(min_score_by_type={"PERSON": score}),
        Policy(include=None, min_score_by_type={"PERSON": score}),
    ):
        p = _p(policy)
        out = p.pseudonymise(text).text
        assert not any(w in out for w in name.split())
        assert p.reidentify(out).text == text


@pytest.mark.parametrize("entity_type", ["ORG", "ID_NUMBER"])
def test_a_list_of_something_else_is_no_list_of_names(entity_type):
    firms = gazetteer_detector(["Acme"], name="firms", entity_type=entity_type)
    p = _p(detectors=[*default_detectors(), firms])
    out = p.pseudonymise("Acme Byg Holm\nAcme Invest Nord Vest betaler.").text
    assert out == f"[{entity_type}_1] [PERSON_1] betaler."


def test_a_detector_that_says_who_it_is_decides_where_the_name_ends():
    staff = gazetteer_detector(
        ["Zorb Quist"],
        name="staff",
        surname_tail=False,
        value_of_name=lambda t: " ".join(t.split()),
    )
    p = _p(detectors=[staff])
    out = p.pseudonymise("Zorb Quist kom. Så gik Zorb\nQuist Nordlys hjem.").text
    assert out == "[PERSON_1] kom. Så gik [PERSON_1] Nordlys hjem."


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Mette Holm\nZorb Bech med Tom Hill", "[PERSON_1] med [PERSON_2]"),
        ("Mette Holm\nZorb Bech Karen Dahl", "[PERSON_1] [PERSON_2]"),
        ("Mette Holm\nZorb Bech Vexholt Quist Nordlys Tramb", "[PERSON_1] [PERSON_2]"),
    ],
)
def test_where_the_last_line_of_a_name_stops(text, expected):
    assert _p().pseudonymise(text).text == expected


@each_policy
@pytest.mark.parametrize("name", ["Zorb van der Quist", "Zorb de la Tramb"])
def test_a_name_by_its_shape_after_four_digits(policy, name):
    out = _p(policy).pseudonymise(f"Kundenr. 4711 {name} ringede.").text
    assert out.endswith("[PERSON_1] ringede.") and "Zorb" not in out


@pytest.mark.parametrize("policy", POLICIES[:2], ids=lambda p: p.name)
@pytest.mark.parametrize(
    "text, words",
    [
        ("Kunde 4711 Nielsen Holm Trimbolt\nMvh Bo Lund", "Nielsen Holm Trimbolt"),
        ("Kunde 4711 Jensen Vexholt\nJeg ringer i morgen.", "Jensen Vexholt"),
        ("Født 1985 Jensen Vexholt\nDen 3. maj 2024 kom han.", "Jensen Vexholt"),
        ("4711 NIELSEN TRAMB VEXHOLT DKK 500", "NIELSEN TRAMB VEXHOLT"),
        ("Bor 5000 Jensen Aarhus N", "Jensen Aarhus"),
    ],
)
def test_a_name_after_four_digits_keeps_all_its_words(policy, text, words):
    p = _p(policy)
    out = p.pseudonymise(text).text
    assert not [w for w in words.split() if w in out], out
    assert p.reidentify(out).text == text


@pytest.mark.parametrize("policy", POLICIES[:2], ids=lambda p: p.name)
@pytest.mark.parametrize("name", ["McAllister", "O'Neill", "Vexholt", "Trimbolt"])
@pytest.mark.parametrize("after", [" ", " point, ", ". maj 2024 "])
def test_a_word_that_opens_every_row_and_is_no_known_label_is_a_name(
    policy, name, after
):
    p = _p(policy)
    text = f"{name} 3{after}Karen Holm\n{name} 4{after}Bo Lund"
    out = p.pseudonymise(text).text
    assert name not in out and "Holm" not in out and "Lund" not in out, out
    assert p.reidentify(out).text == text


@pytest.mark.parametrize("policy", POLICIES[:2], ids=lambda p: p.name)
@pytest.mark.parametrize("label", ["Kundenr.", "Room", "Lejlighed"])
@pytest.mark.parametrize("above", ["Hej", "Lejere", "Liste"])
@pytest.mark.parametrize("digits", ["12", "4711"])
def test_a_line_above_the_rows_stays_a_line_of_its_own(policy, label, above, digits):
    p = _p(policy)
    text = f"{above}\n{label} {digits} Jens Skov\n{label} {digits} Bo Lund"
    out = p.pseudonymise(text).text
    assert out.count("\n") == 2 and out.count(label) == 2, out
    assert "Skov" not in out and "Lund" not in out
    assert p.reidentify(out).text == text


@pytest.mark.parametrize("policy", POLICIES[:2], ids=lambda p: p.name)
@pytest.mark.parametrize("name", ["Mary Dahl Lund", "Karen Skov", "Mette Lindholm"])
@pytest.mark.parametrize("day", ["12. maj 2024", "3. juni", "12 May 2024", "1 maj"])
@pytest.mark.parametrize("before", ["", "Kunde 4711 "])
def test_a_name_before_a_date_is_a_person(policy, name, day, before):
    p = _p(policy)
    out = p.pseudonymise(f"{before}{name} {day}").text
    assert "PERSON" in out and "ADDRESS" not in out, out
    assert not [w for w in name.split() if w in out], out
    assert p.reidentify(out).text == f"{before}{name} {day}"


@pytest.mark.parametrize("words", ["June Holm", "Holm", "Zorb Lund"])
def test_what_stands_between_four_digits_and_a_date_is_replaced_under_strict(words):
    out = _p(Policy.strict()).pseudonymise(f"Kunde 4711 {words} 12. maj 2024").text
    assert not [w for w in words.split() if w in out], out


@pytest.mark.parametrize("street", ["Vestergade", "Peter Bangs Vej"])
def test_a_street_before_a_date_is_an_address(street):
    out = _p().pseudonymise(f"Mødet på {street} 5. maj 2024").text
    assert out == "Mødet på [ADDRESS_1]. maj 2024"


@pytest.mark.parametrize("policy", POLICIES[:2], ids=lambda p: p.name)
@pytest.mark.parametrize(
    "name", ["Page-Vexholt", "Ny-Vexholt", "By-Trimbolt", "Price", "Post", "Case"]
)
def test_a_word_of_a_row_that_may_be_a_surname_is_replaced_everywhere(policy, name):
    p = _p(policy)
    text = f"Mødet med {name}.\n{name} 3 point, Karen Holm\n{name} 4 point, Bo Lund"
    out = p.pseudonymise(text).text
    assert name.split("-")[-1] not in out, out
    assert p.reidentify(out).text == text


@each_policy
@pytest.mark.parametrize(
    "numbers",
    [("4711", "123457"), ("471100", "123457"), ("1204 12", "1205 12"), ("68 47",) * 2],
)
@pytest.mark.parametrize("label", ["Kundenr.", "Room", "Kunde"])
def test_the_number_after_a_known_label_may_be_long(policy, numbers, label):
    p = _p(policy)
    text = f"{label} {numbers[0]} Mette Holm\n{label} {numbers[1]} Bo Lund"
    out = p.pseudonymise(text).text
    assert [row.split()[0] for row in out.split("\n")] == [label] * 2, out
    assert "Holm" not in out and "Lund" not in out
    assert p.reidentify(out).text == text


@pytest.mark.parametrize("score", [0.86, 0.9])
@pytest.mark.parametrize(
    "text, names",
    [
        ("McAllister 12 Karen Holm\nMcAllister 13 Bo Lund", ["McAllister", "Holm"]),
        ("Mette\nVexholt 3 point\nVexholt 4 point", ["Mette", "Vexholt"]),
    ],
)
def test_a_name_that_opens_the_rows_counts_as_sure_as_the_name_beside_it(
    score, text, names
):
    out = _p(Policy(min_score_by_type={"PERSON": score})).pseudonymise(text).text
    assert not [n for n in names if n in out], out


@pytest.mark.parametrize("name", ["Nielsen Bakke", "Jensen Skov", "Mette Holm Skov"])
@pytest.mark.parametrize("day", ["12. marts 2024", "1. maj 2024"])
def test_a_date_on_the_line_below_a_name_stays_a_date(name, day):
    p, text = _p(Policy.strict()), f"Kunde 4711 {name}\n{day}"
    out = p.pseudonymise(text).text
    assert out == "Kunde [POSTCODE_CITY_1] [PERSON_1]\n[DATE_1]"
    assert p.reidentify(out).text == text
    out = _p(Policy.narrative()).pseudonymise(text).text
    assert day not in out and name.split()[0] not in out


def test_a_date_below_a_name_of_five_words_stays_a_date():
    text = "Mette Holm\nBo Lund Nielsen Bech Skov\n12. marts 2024"
    out = _p(Policy.strict()).pseudonymise(text).text
    assert out.endswith("\n[DATE_1]") and "Skov" not in out and "Bech" not in out


@pytest.mark.parametrize("policy", POLICIES[:2], ids=lambda p: p.name)
@pytest.mark.parametrize(
    "last", ["København", "Aarhus", "Page", "April", "Danmark", "Price"]
)
def test_the_word_after_a_listed_surname_goes_with_it(policy, last):
    out = _p(policy).pseudonymise(f"Kunde 4711 Jensen {last}").text
    assert last not in out and "Jensen" not in out, out


@pytest.mark.parametrize("after", ["DKK 500", "Direktør", "Tlf. 23456789"])
def test_what_stands_beside_a_listed_surname_is_no_part_of_it(after):
    p = _p()
    out = p.pseudonymise(f"Kunde 4711 Jensen Vexholt {after}").text
    assert out.startswith("Kunde 4711 [PERSON_1] ")
    assert [m.text for m in detect(f"4711 Jensen Vexholt {after}")][1] == (
        "Jensen Vexholt"
    )


@pytest.mark.parametrize(
    "text", ["4944 Mette Vexholt Vej 12", "4711 Mette Holm ApS betaler"]
)
@pytest.mark.parametrize(
    "policy",
    [
        Policy(include={"PERSON", "POSTCODE_CITY"}),
        Policy.strict(min_score_by_type={"ADDRESS": 0.95, "ORG": 0.99}),
    ],
    ids=["types", "scores"],
)
def test_a_postcode_keeps_its_town_where_a_longer_reading_stays(policy, text):
    out = _p(policy).pseudonymise(text).text
    assert "Mette" not in out, out


def test_a_detector_of_four_digits_finds_four_digits():
    four = Detector("four", "POSTCODE_CITY", re.compile(r"(?<!\d)\d{4}(?!\d)"), 0.9)
    p = _p(Policy.strict(), detectors=[four])
    assert p.pseudonymise("0150\nOslo").text == "[POSTCODE_CITY_1]\nOslo"


@each_policy
@pytest.mark.parametrize(
    "text",
    [
        "København, maj 2024\nKære Mette Holm",
        "Faktura 4711\nMvh Mette Holm",
        "Vi har kendt hinanden siden 2019\r\nMvh Mette Holm",
        "Mødet er på Vestergade 5. maj 2024\nHilsen Mette Holm",
    ],
)
def test_a_name_below_a_line_that_ends_in_four_digits(policy, text):
    p = _p(policy)
    out = p.pseudonymise(text).text
    assert "Mette" not in out and "Holm" not in out, out
    assert (
        out.count("\n") == 1
        and out.split("\n")[1].split()[0] == (text.split("\n")[1].split()[0])
    )


@pytest.mark.parametrize("policy", POLICIES[:2], ids=lambda p: p.name)
@pytest.mark.parametrize("sep", [" ", "\t"])
@pytest.mark.parametrize("before", ["", "Kundenr. 4711 ", "8000 Aarhus "])
@pytest.mark.parametrize("name", ["Mette Holm", "Bo Lund", "Hanne Vang"])
@pytest.mark.parametrize(
    "value, kind",
    [("1.250,00 kr", "AMOUNT"), ("500 kr", "AMOUNT"), ("3 mio. kr", "AMOUNT")]
    + [("1234 0001234567", "BANK_ACCOUNT")],
)
def test_a_value_beside_a_name_stays_a_value(policy, sep, before, name, value, kind):
    p = _p(policy)
    text = f"{before}{name}{sep}{value}"
    out = p.pseudonymise(text).text
    assert out.endswith(f"[PERSON_1]{sep}[{kind}_1]"), out
    assert p.reidentify(out).text == text


@pytest.mark.parametrize(
    "name, value",
    [
        (name, value)
        for name in ("Lund", "Holm", "Lindholm")
        for value in ("1.250,00 kr", "1234 0001234567", "0045 23456789", "12. maj 2024")
    ]
    + [("Jensen Lund", "1.250,00 kr"), ("Jensen Lund", "12. maj 2024")],
)
def test_a_surname_between_four_digits_and_a_value_is_replaced_under_strict(
    name, value
):
    text = f"Kundenr. 4711 {name} {value}"
    p = _p(Policy.strict())
    out = p.pseudonymise(text).text
    assert out.startswith("Kundenr. [POSTCODE_CITY_1] ") and "[ADDRESS" not in out
    assert not [w for w in name.split() if w in out], out
    assert p.reidentify(out).text == text


@pytest.mark.parametrize("policy", POLICIES[:2], ids=lambda p: p.name)
def test_streets_that_open_the_rows_stay_addresses(policy):
    text = "Skovlund 1. maj Karen Holm\nSkovlund 2. maj Bo Skov"
    out = _p(policy).pseudonymise(text).text
    assert out == ("[ADDRESS_1]. maj [PERSON_1]\n[ADDRESS_2]. maj [PERSON_2]")


@pytest.mark.parametrize(
    "text",
    ["Mette Holm 12, 4300 Holbæk", "Mette Holm 12 Marie", "Mette Holm 45. maj"]
    + ["Vestergade 5, 500 kr", "Karen Holms Vej 12. maj"],
)
def test_a_street_with_a_house_number_is_an_address(text):
    assert _p().pseudonymise(text).text.startswith("[ADDRESS_1]")


@pytest.mark.parametrize("policy", POLICIES[:2], ids=lambda p: p.name)
@pytest.mark.parametrize(
    "text",
    [
        "Dag 12. maj 2024 April Skov 12. maj 2024",
        "Dag 12. maj 2024\tApril Skov 500 kr",
        "Dag 12. maj 2024 April Skov\n12. maj 2024",
        "Dag 12. maj 2024 Skov 500 kr",
        "Dag 12. maj 2024\tSkov 500 kr",
        "4711 April Skov 1234 0001234567",
        "4711\tZorb Østergård 1234 0001234567",
        "4711 Zorb Jensen Skov 1234 0001234567",
        "Lund 4712\tSkov 500 kr",
        "Bor i 8000 Aarhus April Jensen Skov\n1. maj 2024",
        "8000 Aarhus Zorb Bech Skov\n12. maj 2024",
        "Kunde 4711 Skov 1234 5678 9012 3456",
    ],
)
def test_words_that_are_no_person_after_four_digits_are_an_address(policy, text):
    out = _p(policy).pseudonymise(text).text
    assert "[ADDRESS_1]" in out, out
    assert not [w for w in ("April", "Skov", "Zorb", "Østergård") if w in out], out


@pytest.mark.parametrize("name", ["Lund", "Holm", "Lindholm", "Østergård"])
@pytest.mark.parametrize("sep", [" ", "\t"])
@pytest.mark.parametrize("value", ["45 23 45 67 89", "12@example.dk", "12 34 56 78 90"])
def test_a_town_stays_with_its_postcode_where_no_address_stands(name, sep, value):
    text = f"Kunde 4711{sep}{name} {value}"
    p = _p(Policy.strict())
    out = p.pseudonymise(text).text
    assert out.startswith("Kunde [POSTCODE_CITY_1]") and name not in out, out
    assert p.reidentify(out).text == text
