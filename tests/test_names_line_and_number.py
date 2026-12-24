"""A name that opens a line is a person of its own, whatever stands above it and whatever goes
on after it; and a name after four digits is a name (nyms#187)."""

import time

import pytest

from nyms import Pseudonymiser
from nyms.detect import detect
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
