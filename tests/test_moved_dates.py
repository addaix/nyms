"""Dates that stage 1 moved beside phones and names (nyms#133, nyms#135). Synthetic text only."""

import re

import pytest

from nyms import Pseudonymiser
from nyms.detect import default_detectors
from nyms.policy import Policy
from nyms.spans import Span


def _model(*patterns):
    """A stand-in for a model pass: reports what *patterns* ``(regex, type)`` match."""

    def model(text):
        return [
            Span(m.start(), m.end(), t, m.group(), 0.85, "model")
            for rx, t in patterns
            for m in re.finditer(rx, text)
        ]

    return model


def _p(policy=None, **kwargs):
    return Pseudonymiser("t", store={}, key=b"k" * 32, policy=policy, **kwargs)


NO_PHONE = [d for d in default_detectors() if d.entity_type != "PHONE"]


@pytest.mark.parametrize("policy", [Policy.default(), Policy.narrative()])
@pytest.mark.parametrize(
    "text", ["Tlf. 12.03.24.56 og 7+12.03.24.56", "12.03.24.56+12.03.24.56"]
)
def test_a_known_phone_is_replaced_where_a_date_reads_its_first_pairs(policy, text):
    p = _p(policy)
    out = p.pseudonymise(text).text
    assert out.count("[PHONE_1]") == 2 and "24" not in out, out
    assert p.reidentify(out).text == text


def test_a_date_the_same_length_as_a_known_phone_stays_a_date():
    p = _p(Policy.narrative())
    p.pseudonymise("Tlf. 12 03 20 24")
    text = "Mødet 12.03.2024 er aflyst."
    out = p.pseudonymise(text)
    assert "PHONE" not in out.text and out.transformed, out.text
    assert p.reidentify(out.text).text == text


@pytest.mark.parametrize("policy", [Policy.default(), Policy.narrative()])
def test_a_phone_no_detector_claims_is_not_left_in_clear(policy):
    """A helper that declares no type may find phones, so a date gives way to one; when it
    finds none, the phone is replaced all the same."""

    def helper(text):
        return []

    text = "Tlf. 12.03.24.56, mødet 12.03.2024."
    p = _p(policy, detectors=[*NO_PHONE, helper])
    out = p.pseudonymise(text).text
    assert out.startswith("Tlf. [PHONE_1], "), out
    assert p.reidentify(out).text == text


def test_a_phone_the_helper_finds_is_reported_once():
    helper = _model((r"\d\d\.\d\d\.\d\d\.\d\d", "PHONE"))
    p = _p(detectors=[*NO_PHONE, helper])
    out = p.pseudonymise("Tlf. 12.03.24.56 nu.")
    assert out.text == "Tlf. [PHONE_1] nu." and len(out.replaced) == 1


@pytest.mark.parametrize("prefilter", [False, True])
def test_a_phone_nobody_wants_is_not_read_as_a_date(prefilter):
    policy = Policy(include=frozenset({"DATE"}))
    text = "Tlf. 12.03.24.56, mødet 12.03.2024."
    out = _p(policy, prefilter=prefilter).pseudonymise(text).text
    assert out == "Tlf. 12.03.24.56, mødet [DATE_1]."


@pytest.mark.parametrize(
    "span", ["{} hos", "den {}", "Dear {}", "fra {} til", "{}"]
)
def test_a_small_word_beside_a_moved_date_does_not_hide_the_date(span):
    text = f"Vi ses {span.format('12.03.2024')} jer."
    p = _p(
        Policy.narrative(),
        post_detectors=[_model((span.format(r"\d\d\.\d\d\.\d{4}"), "DATE"))],
    )
    out = p.pseudonymise(text)
    assert "[" not in out.text and "12.03.2024" not in out.text, out.text
    assert p.reidentify(out.text).text == text


@pytest.mark.parametrize(
    "written, reported",
    [
        ("12.03.2024 xavro quentil", r"\d\d\.\d\d\.\d{4} xavro quentil"),
        ("xavro quentil 12.03.2024", r"xavro quentil \d\d\.\d\d\.\d{4}"),
        ("den 12.03.2024 hos xavro quentil", r"den [\d.]+ hos xavro quentil"),
    ],
)
def test_a_name_read_beside_a_moved_date_is_known_alone(written, reported):
    p = _p(Policy.narrative(), post_detectors=[_model((reported, "PERSON"))])
    text = f"Set {written}. Så gik xavro quentil hjem."
    out = p.pseudonymise(text).text
    assert "xavro" not in out and "quentil" not in out, out
    assert [r.original for r in p.mapping.records()] == ["xavro quentil"]
    assert p.reidentify(out).text == text


@pytest.mark.parametrize(
    "text, reported",
    [
        ("Ring 12.03.2024 xavro 56 nu.", r"[\d.]{10} xavro 56"),  # digits: hidden whole
        ("Set 12.03.2024-xavro nu.", r"[\d.]{10}-xavro"),  # glued: one value
        ("Set anbo 12.03.2024 xavro nu.", r"anbo [\d.]{10} xavro"),  # on both sides
    ],
)
def test_other_text_beside_a_moved_date_is_still_hidden_with_it(text, reported):
    p = _p(Policy.narrative(), post_detectors=[_model((reported, "PERSON"))])
    out = p.pseudonymise(text).text
    bare = re.sub(r"\[[A-Z]+_\d+\]", "", out)
    assert "xavro" not in bare and not any(c.isdigit() for c in bare), out
    assert p.reidentify(out).text == text
