"""Leftovers of the names and dates work (nyms#177): a month that is a known surname, the other
days of a list, and names with two particles. Synthetic text only."""

import time

import pytest

from nyms import Pseudonymiser
from nyms.policy import Policy

POLICIES = pytest.mark.parametrize("policy", ["default", "strict", "narrative"])


def _run(text, policy, *names):
    """The output of *text*, which comes back as it was; a later run changes nothing."""
    p = Pseudonymiser(
        "t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)(), names=names
    )
    out = p.pseudonymise(text).text
    assert p.reidentify(out).text == text
    assert p.pseudonymise(text).text == out
    assert p.pseudonymise(out).text == out
    return out


@POLICIES
@pytest.mark.parametrize(
    "text",
    [
        "In May 2024 he came",
        "The late May 2024 meeting",
        "It lasted until May 2024",
        "Open since May 2024, nobody.",
    ],
)
def test_a_month_with_its_year_is_no_known_surname(policy, text):
    assert _run(text, policy, "Hans May") == text


def test_a_day_with_its_month_and_year_is_no_known_surname():
    assert _run("On 3 May 2024 he came", "default", "Hans May") == (
        "On 3 May 2024 he came"
    )


@POLICIES
@pytest.mark.parametrize(
    "text",
    [
        "Zorb May 2024",
        "Kontakt: May 2024",
        "In May 20123412",
        "In May. Then in May,",
        "Signed by May 2024",
        "Letter to May 2000 Frederiksberg",
        "Ring to May 2012.34.56",
        "In May 1999 kr.",
    ],
)
def test_a_known_surname_that_no_date_holds_is_still_replaced(policy, text):
    p = Pseudonymiser(
        "t",
        store={},
        key=b"k" * 32,
        policy=getattr(Policy, policy)(),
        names=["Hans May"],
    )
    assert "May" not in p.pseudonymise(text).text


@pytest.mark.parametrize("policy", ["strict", "narrative"])
@pytest.mark.parametrize(
    "days",
    [
        "3-5, 7 March",
        "3-5 March 2023",
        "3, 5 and 7 March",
        "3,5 and 7 March",
        "13,15 og 17. marts 2023",
        "March 3, 5 and 7",
        "3. marts, 5. og 7",
        "8., 11., 11. og 30. maj",
    ],
)
def test_no_day_of_a_list_stays_beside_its_replaced_date(policy, days):
    assert _run(f"Open {days} only", policy) == "Open [DATE_1] only"


@pytest.mark.parametrize(
    "text, stays",
    [
        ("Total 12.500,50 og 7. marts", "12.500,50"),
        ("Nr. 123,45 and 7 March", "123,45"),
        ("On 3 March 2024, 12 and 14 year olds came", "12 and 14 year olds"),
    ],
)
def test_a_number_beside_a_replaced_date_is_no_day(text, stays):
    policy = Policy.strict()
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=policy)
    out = p.pseudonymise(text)
    assert p.reidentify(out.text).text == text
    dates = [s.text for s in out.replaced if s.entity_type == "DATE"]
    assert dates and not any(stays in d or d in stays for d in dates)
    assert all(d[0] in "37" and len(d) < 13 for d in dates), dates


@pytest.mark.parametrize("policy", ["strict", "narrative"])
def test_a_decimal_before_a_date_is_no_day(policy):
    policy = getattr(Policy, policy)()
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=policy)
    text = "Temp. 37,5 to 08-07-2023"
    out = p.pseudonymise(text).text
    assert out.startswith("Temp. 37,5 to ") and "08-07-2023" not in out
    assert p.reidentify(out).text == text


def test_a_shorter_list_stored_before_takes_no_day_of_a_longer_one():
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=Policy.strict())
    p.pseudonymise("Open 5 and 7 March")
    out = p.pseudonymise("Open 3, 5 and 7 March")
    assert out.text == "Open [DATE_2]"
    assert p.reidentify(out.text).text == "Open 3, 5 and 7 March"


def test_a_denied_date_beside_a_list_is_still_replaced():
    policy = Policy.default(deny=["7 march 2024"])
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=policy)
    assert p.pseudonymise("Born 3 and 7 March 2024").text == "Born 3 and [DATE_1]"


@pytest.mark.parametrize("apart", [True, False])
def test_a_list_takes_no_part_of_a_known_value(apart):
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=Policy.strict())
    first, then = "Sagsnr. 1234-12.", "Se 1234-12, 7 March 2024"
    if apart:
        p.pseudonymise(first)
        out = p.pseudonymise(then).text
    else:
        out = p.pseudonymise(f"{first} {then}").text
    assert out.endswith("Se [CASE_ID_1], [DATE_1]")


def test_a_list_before_a_street_leaves_the_address_whole():
    out = _run("Rooms 3, 5 and 7 June Street 12", "strict")
    assert out == "Rooms 3, 5 and 7 [ADDRESS_1]"


def test_two_dates_never_share_a_day():
    out = _run("Open March 3, 5 and 7 April only", "strict")
    assert out == "Open [DATE_1] and [DATE_2] only"


@POLICIES
@pytest.mark.parametrize(
    "text, out",
    [
        ("Mette van der Quist kom", "[PERSON_1] kom"),
        ("Peter de la Cour kom", "[PERSON_1] kom"),
        ("Mette von der Lund og Peter Holm", "[PERSON_1] og [PERSON_2]"),
        ("Hilsen\nMette van der\nQuist", "Hilsen\n[PERSON_1]"),
        ("Bo van der Quist i går", "[PERSON_1] i går"),
        ("Zorb van der Vexholt", "[PERSON_1]"),
        ("Zorb Dahl van der Holm\nDet var sent", "[PERSON_1]\nDet var sent"),
        ("Zorb van der Vexholt\nMette Holm", "[PERSON_1]\n[PERSON_2]"),
    ],
)
def test_a_surname_with_two_particles_is_replaced_whole(policy, text, out):
    assert _run(text, policy) == out


@pytest.mark.parametrize(
    "text, out",
    [
        (
            "Peter de la Cour\nVan der Goes Vej 3\n2100 København Ø",
            "[PERSON_1]\nVan der [ADDRESS_1]",
        ),
        ("Mette van der Holm Lund Strandvejen 5", "[PERSON_1] van der [ADDRESS_1]"),
        ("Mette Holm\nde la Cours Vej 7", "[PERSON_1]\nde la [ADDRESS_1]"),
        ("Mette van der Holm DKK 500", "[PERSON_1] [AMOUNT_1]"),
        ("Med Zorb Dahl van der Holm DKK 500", "Med [PERSON_1] [AMOUNT_1]"),
        ("Peter Holm van der Lund & Berg A/S", "[PERSON_1] van der [ORG_1]"),
        ("12 Baker Street Nordisk van der Byg ApS", "[ADDRESS_1] [PERSON_1] van der [ORG_1]"),
        ("Van der Goes Vej 3 March 1999", "[PERSON_1] [DATE_1]"),
        ("Mette van der Holm\nMay 3, 2024", "[PERSON_1]\n[DATE_1]"),
    ],
)
def test_a_name_with_two_particles_ends_where_another_value_starts(text, out):
    assert _run(text, "strict") == out


def test_a_street_below_a_known_name_keeps_its_number_hidden():
    out = _run("Mette Holm\nde la Cours Vej 7", "strict", "Mette Holm")
    assert out == "[PERSON_1]\nde la [ADDRESS_1]"


@POLICIES
@pytest.mark.parametrize(
    "name", ["Mette von Holm", "Mette de Lund", "Mette van der Holm"]
)
@pytest.mark.parametrize(
    "rest", [" 2100 København", "\n8000 Aarhus C", " 3. marts 2024", " 20 12 34 56"]
)
def test_a_surname_that_could_be_a_street_stays_hidden(policy, name, rest):
    p = Pseudonymiser(
        "t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)()
    )
    out = p.pseudonymise(name + rest).text
    assert "Holm" not in out and "Lund" not in out
    assert p.reidentify(out).text == name + rest


def test_a_name_does_not_end_at_a_date_that_stays():
    out = _run("Mette van der Holm May 3, 2024", "default")
    assert out == "[PERSON_1] 3, 2024"


def test_many_replaced_lists_are_read_in_linear_time():
    def seconds(n):
        p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=Policy.strict())
        text = "Open 3, 5 and 7 March 2023. " * n
        began = time.process_time()
        p.pseudonymise(text)
        return time.process_time() - began

    seconds(50)
    assert seconds(800) < 8 * max(seconds(200), 0.05)


@pytest.mark.parametrize(
    "policy, names, text, out, back",
    [
        ("default", [], "Bo kom i går", None, None),
        ("strict", [], "Bo kom i går", None, None),
        (
            "strict",
            [],
            "Temp. 12,5 og 7. marts",
            "Temp. [DATE_1]",
            None,
        ),
        ("strict", [], "Open 3,5,6 and 7 March", "Open 3,5,6 and [DATE_1]", None),
        ("default", [], "Costa de la Luz er varm", "[PERSON_1] er varm", None),
        (
            "default",
            ["Mette Vexholt"],
            "Then Zorb Vexholt came",
            "Then Zorb [PERSON_1] came",
            "Then Zorb Mette Vexholt came",
        ),
        (
            "default",
            [],
            "Nordlys Tandklinik\nVestergade 12\n\nKære Nordlys Tandklinik,",
            "[PERSON_1]\n[ADDRESS_1]\n\nKære [PERSON_1],",
            None,
        ),
        (
            "narrative",
            [],
            "On 3 March, 12 and 14 year olds came",
            "On [DATE_1] year olds came",
            None,
        ),
        (
            "default",
            ["Hans May"],
            "On 12 May he came",
            "On 12 [PERSON_1] he came",
            "On 12 Hans May he came",
        ),
    ],
)
def test_the_known_limits_the_readme_gives(policy, names, text, out, back):
    """What nyms does today, not what it should do: a fix changes the README line too."""
    policy = getattr(Policy, policy)()
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=policy, names=names)
    got = p.pseudonymise(text).text
    assert got == (out or text)
    assert p.reidentify(got).text == (back or text)
