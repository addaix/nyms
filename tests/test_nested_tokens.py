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
