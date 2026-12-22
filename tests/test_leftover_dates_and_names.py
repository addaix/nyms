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
        "from May 2023 to May 2024.",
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
    ["Zorb May 2024", "Kontakt: May 2024", "In May 20123412", "In May. Then in May,"],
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
    ],
)
def test_a_surname_with_two_particles_is_replaced_whole(policy, text, out):
    assert _run(text, policy) == out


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
        ("narrative", [], "Bo van der Quist i går", None, None),
        ("strict", [], "Bo van der Quist i går", "[PERSON_1] i går", None),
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
