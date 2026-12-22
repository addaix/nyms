"""Dates beside what is replaced: a phone, a name that is also a month, a list (nyms#140,
nyms#144, nyms#150, nyms#151). Synthetic text only."""

import time

import pytest

from nyms import Pseudonymiser
from nyms.policy import Policy
from nyms.quasi import date_spans, range_parts

POLICIES = [Policy.default(), Policy.strict(), Policy.narrative()]
by_name = pytest.mark.parametrize("policy", POLICIES, ids=lambda p: p.name)


def _p(policy, *names):
    return Pseudonymiser("t", store={}, key=b"k" * 32, policy=policy, names=names)


@by_name
@pytest.mark.parametrize(
    "text, names",
    [
        ("Tlf. 20 12 34 56 June Berg", ["Mette Holm", "June Berg"]),
        ("Tlf. 20 12 34 12 June Berg", ["June Berg"]),
        ("Tlf. 20123412 June Berg", ["June Berg"]),
        ("Tlf. 20 12 34 56 May-Britt Berg", ["May-Britt Jensen", "May-Britt Holm"]),
    ],
)
def test_a_phone_before_a_name_that_is_a_month_is_replaced(policy, text, names):
    p = _p(policy, *names)
    out = p.pseudonymise(text).text
    assert out == "Tlf. [PHONE_1] [PERSON_1]"
    assert p.reidentify(out).text == text


@by_name
@pytest.mark.parametrize("phone", ["20 12 34 56", "20 12 34 12", "+45 20-12-34-12"])
@pytest.mark.parametrize("after", [" juni 2024 kom han.", " June 17, 2013.", " maj"])
def test_the_last_pair_of_a_phone_is_no_day(policy, phone, after):
    p = _p(policy)
    text = f"Tlf. {phone}{after}"
    out = p.pseudonymise(text).text
    assert out.startswith("Tlf. [PHONE_1] "), out
    assert p.reidentify(out).text == text


@by_name
def test_the_first_pair_of_a_phone_is_no_day(policy):
    p = _p(policy)
    text = "Ring i May 92-88-54-09 nu"
    out = p.pseudonymise(text).text
    assert out == "Ring i May [PHONE_1] nu"
    assert p.reidentify(out).text == text


@pytest.mark.parametrize(
    "text",
    [
        "2023-03-01 kom",
        "03.03.2023 kom",
        "nr. 123456 12. juni 2024",
        "20/03/2007.1974-12-26 kom",
        "Tlf. 20 12 34 56 12 juni 2024",
        "May 12 2024 kom",
    ],
)
def test_a_date_beside_digits_is_still_a_date(text):
    strict, narrative = _p(Policy.strict()), _p(Policy.narrative())
    assert "[DATE_1]" in strict.pseudonymise(text).text
    moved = narrative.pseudonymise(text)
    assert moved.transformed, moved.text
    assert narrative.reidentify(moved.text).text == text


@pytest.mark.parametrize(
    "text, name, date",
    [
        ("Kim Lund-May\n12. juni 2024", "Kim Lund-May", "12. juni 2024"),
        ("Venlig hilsen\nHans May\n12. juni 2024", "Hans May", "12. juni 2024"),
        ("Hans May\n12.06.2024", "Hans May", "12.06.2024"),
        ("Ring (+45.12.26.65.49.07-08-70)Tlf.", "Hans May", "07-08-70"),
    ],
)
def test_a_date_another_reading_ran_into_is_moved_and_comes_back(text, name, date):
    p = _p(Policy.narrative(), name)
    result = p.pseudonymise(text)
    assert date not in result.text
    assert [s.text for s, _ in result.transformed] == [date]
    assert p.reidentify(result.text).text == text
    strict = _p(Policy.strict(), name).pseudonymise(text).text
    assert date not in strict and "[DATE_1]" in strict


def test_a_date_after_a_name_is_not_read_as_a_phone_where_dates_stay():
    text = "Hans May\n12.06.2024"
    out = _p(Policy.default(), "Hans May").pseudonymise(text).text
    assert out == "[PERSON_1]\n12.06.2024"


def test_a_moved_date_the_way_back_would_misread_is_replaced():
    """Once the phone is a token, "May 10" (or the day it is moved to) reads as a date."""
    text = "Tlf. +45.90.96.71.21 May 10/05/2021, kom"
    p = _p(Policy.narrative())
    out = p.pseudonymise(text)
    assert "10/05/2021" not in out.text
    assert p.reidentify(out.text).text == text
    read = [s.text for s in date_spans(out.text)]
    assert read == [new for _, new in out.transformed]


@pytest.mark.parametrize(
    "text",
    [
        "3, 5 and 7 March",
        "8., 4. og 6. marts",
        "1., 2., 3. og 4. maj 2023",
        "3-5, 7 March 2023",
        "March 3, 5 and 7",
        "March 3-5 and 7",
    ],
)
def test_every_day_of_a_list_goes_with_its_date(text):
    p = _p(Policy.narrative())
    outs = [p.pseudonymise(f"Mødet {text} i byen").text for _ in range(3)]
    assert outs == ["Mødet [DATE_1] i byen"] * 3  # and a later run changes nothing
    assert p.reidentify(outs[0]).text == f"Mødet {text} i byen"


def test_a_count_after_a_date_is_no_day_of_a_list():
    p = _p(Policy.narrative())
    text = "On March 3, 12 people came; stk. 45, 8, 3 March 2023."
    out = p.pseudonymise(text).text
    assert ", 12 people" in out and "45" in out, out
    assert p.reidentify(out).text == text


@pytest.mark.parametrize(
    "days",
    [
        "8., 11., 11. og 30. maj",
        "2., 3., 30. og 3. december 1958",
        "13., 10., 7. og 30. september 1967",
    ],
)
def test_the_same_list_again_gives_the_same_token(days):
    """nyms#144: a widened range is a stored DATE value, which the next run reads."""
    p = _p(Policy.narrative())
    text = f"Den {days}, og 5. {days}"
    outs = [p.pseudonymise(text).text for _ in range(3)]
    assert outs == [outs[0]] * 3


def test_a_long_list_of_numbers_is_read_in_linear_time():
    text = "1, " * 20_000 + "3 March 2023" + ", 4" * 20_000
    start = text.index("3 March")
    began = time.perf_counter()
    parts = range_parts(text, start, start + 12)
    assert len(parts) == 20_000 and time.perf_counter() - began < 5
