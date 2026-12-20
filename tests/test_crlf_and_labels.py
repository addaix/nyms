"""Line ends survive the round trip, and a label whose later words are lower case stops a
name wrapped above it (nyms#87)."""

import re

import pytest

from nyms import Pseudonymiser


def _ps():
    return Pseudonymiser("t", store={}, key=b"k" * 32)


@pytest.mark.parametrize(
    "text",
    [
        "Til: Mette Holm\r\nNørregade 4\r\n1165 København K\r\n",
        "Kære Hans Jensen\r\n\r\nVi skriver om sagen.\r\nMvh\r\nAnne Holm",
        # a value written over two lines (an address) comes back over two lines
        "Mette Holm\r\nVestergade 12,\r\n8000 Aarhus C\r\nRing 23 45 67 89",
    ],
)
def test_crlf_text_round_trips_exactly(text):
    ps = _ps()
    out = ps.pseudonymise(text).text
    assert "\n" not in out.replace("\r\n", "")  # the output keeps the input's line ends
    assert "Holm" not in out and "Jensen" not in out
    assert ps.reidentify(out).text == text


def test_an_answer_with_other_line_ends_gets_values_with_its_own():
    ps = _ps()
    out = ps.pseudonymise("Adresse: Vestergade 12,\r\n8000 Aarhus C\r\n").text
    lf_answer = out.replace("\r\n", "\n")
    back = ps.reidentify(lf_answer).text
    assert "\r" not in back and "Vestergade 12,\n8000 Aarhus C" in back


def test_mixed_line_ends_come_out_as_lf():
    ps = _ps()
    out = ps.pseudonymise("Hans Jensen\r\nskrev\nigen").text
    assert "\r" not in out


@pytest.mark.parametrize(
    "text, label",
    [
        ("From: Hans\nSent from: phone", "Sent from:"),
        ("Name: Hans\nMobile phone: 12 34 56 78", "Mobile phone:"),
        ("Navn: Hans\nCpr-nr.: 010190-1234", "Cpr-nr.:"),
        ("Fra: Mette Holm\nSendt den: 3. marts 2026", "Sendt den:"),
    ],
)
def test_a_label_with_lower_case_words_is_never_part_of_a_name(text, label):
    ps = _ps()
    out = ps.pseudonymise(text).text
    assert label in out, out
    assert "Hans" not in out and "Mette" not in out, out
    stored = [r.original for r in ps.mapping.records() if r.entity_type == "PERSON"]
    assert not [v for v in stored if "\n" in v], stored


def test_a_surname_wrapped_into_prose_still_joins_its_name():
    out = _ps().pseudonymise("Vi talte med Mette\nHolm sagde: ja").text
    assert not re.search(r"\bHolm\b", out), out
