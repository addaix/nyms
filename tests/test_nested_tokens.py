"""A second-pass span that runs over a first-pass token must not swallow the token (#56)."""

import re

import pytest

from nyms.core import Pseudonymiser
from nyms.spans import Span


def _reports(pattern):
    def second_pass(text):
        return [
            Span(m.start(), m.end(), "PERSON", m.group(0), 0.9, "fake")
            for m in re.finditer(pattern, text)
        ]

    return second_pass


def _round_trip(text, pattern):
    nym = Pseudonymiser(
        "t",
        names=["Hans Jensen"],
        post_detectors=[_reports(pattern)],
        store={},
        key=b"k" * 32,
    )
    out = nym.pseudonymise(text).text
    return out, nym.reidentify(out).text


@pytest.mark.parametrize(
    "text, pattern, expected",
    [
        ("Dr. Hans Jensen called.", r"Dr\. \[PERSON_1\]", "Dr. [PERSON_1] called."),
        ("Ask mette Hans Jensen.", r"mette \[PERSON_1\]", "Ask [PERSON_2] [PERSON_1]."),
        (
            "Hans Jensen quist came.",
            r"\[PERSON_1\] quist",
            "[PERSON_1] [PERSON_2] came.",
        ),
        ("See Hans Jensen.", r"PERSON_1", "See [PERSON_1]."),
    ],
)
def test_the_token_stays_and_what_is_beside_it_is_replaced(text, pattern, expected):
    out, back = _round_trip(text, pattern)
    assert out == expected and back == text


def test_a_token_after_a_shifted_length_is_still_found():
    out, back = _round_trip(
        "Mail a@b.example, then mette Hans Jensen.", r"mette \[PERSON_\d\]"
    )
    assert "mette" not in out and back == "Mail a@b.example, then mette Hans Jensen."


def test_a_bracketed_label_the_author_wrote_still_has_its_name_replaced():
    out, back = _round_trip("Note [CC: Quist] about it.", r"Quist")
    assert "Quist" not in out and back == "Note [CC: Quist] about it."


@pytest.mark.parametrize(
    "text, pattern",
    [
        ("Hans Jensen og Hans Jensen.", r"\[PERSON_1\] og \[PERSON_1\]"),
        ("mr. Hans Jensen came.", r"mr\. \[PERSON_1\]"),
        ("Hans Jensen's car.", r"\[PERSON_1\]'s"),
    ],
)
def test_words_beside_a_name_are_not_stored_as_values(text, pattern):
    nym = Pseudonymiser(
        "t",
        names=["Hans Jensen"],
        post_detectors=[_reports(pattern)],
        store={},
        key=b"k" * 32,
    )
    out = nym.pseudonymise(text).text
    assert nym.reidentify(out).text == text
    assert [r.original for r in nym.mapping.records()] == ["Hans Jensen"]


def test_a_vowel_sign_at_the_end_of_a_name_is_not_left_behind():
    out, back = _round_trip("Hans Jensen सीता, bye.", r"\[PERSON_1\] [^,]+")
    assert out == "[PERSON_1] [PERSON_2], bye." and back == "Hans Jensen सीता, bye."


# -- #65: a capital possessive, and finding issued tokens in one scan ---------------------


def test_a_capital_possessive_letter_is_not_stored_as_a_name():
    out, back = _round_trip("HANS JENSEN'S car. S is a letter.", r"\[PERSON_1\]'S")
    assert out == "[PERSON_1]'S car. S is a letter."
    assert back == "HANS JENSEN'S car. S is a letter."


def test_issued_tokens_are_found_by_shape_and_an_odd_one_by_itself():
    nym = Pseudonymiser("t", names=["Hans Jensen"], store={}, key=b"k" * 32)
    out = nym.pseudonymise("Hans Jensen came.").text
    token = out.split()[0]
    assert nym._issued_positions(f"x {token} y [NOT_ISSUED_9]") == [(2, 2 + len(token))]
    nym.mapping.add("PERSON", "Odd Original", surrogate="#odd shape#")
    text = "a #odd shape# b"
    assert nym._issued_positions(text) == [(2, 13)]
