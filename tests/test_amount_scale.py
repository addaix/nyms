"""Amounts scaled by a keyed factor and divided back. Every value here is invented."""

import pytest

from nyms import Policy, Pseudonymiser
from nyms.quasi import amount_factor, scale_amount_text, scale_amounts


@pytest.mark.parametrize(
    "text",
    ["12.500 kr.", "1.250,50 kr.", "DKK 1.250,50", "$3,400", "€ 99,95", "950 kr", "1 250 kr", "5000,-", "£12,345.67"],
)
@pytest.mark.parametrize("factor", ["1.25", "1.337", "1.999", "2.5"])
def test_scaling_an_amount_round_trips_in_its_own_format(text, factor):
    new = scale_amount_text(text, factor)
    assert new is not None and new != text
    assert scale_amount_text(new, factor, divide=True) == text


@pytest.mark.parametrize("text", ["2 mio. kr.", "3 million kr", "10 k kr.", "kr. 5 og 6"])
def test_an_amount_the_scaler_does_not_read_is_refused(text):
    assert scale_amount_text(text, "1.5") is None


def test_percentages_years_and_counts_are_not_scaled():
    text = "In 2023, 12 people paid 3,5 % more: 40 kr. each."
    new, n = scale_amounts(text, "2")
    assert n == 1 and new == "In 2023, 12 people paid 3,5 % more: 80 kr. each."


def test_factor_is_keyed_in_range_and_never_one():
    fs = {amount_factor(bytes([i]) * 32, "s") for i in range(40)}
    assert all(1 < f for f in fs) and len(fs) > 20


def _scaling():
    return Policy.default(actions={"AMOUNT": "scale"})


def test_scaled_amounts_come_back_through_reidentify():
    p = Pseudonymiser(store={}, key=b"k" * 32, policy=_scaling())
    r = p.pseudonymise("Rasmus Jensen skylder 12.500 kr. og 3,5 % rente; gebyr DKK 1.250,50.")
    assert "12.500" not in r.text and "1.250,50" not in r.text and "3,5 %" in r.text
    assert r.report["transformed"] == {"scale": 2}
    back = p.reidentify(r.text)
    assert back.text == "Rasmus Jensen skylder 12.500 kr. og 3,5 % rente; gebyr DKK 1.250,50."
    assert back.amounts_scaled_back == 2


def test_a_sum_the_model_computed_comes_back_within_rounding():
    p = Pseudonymiser(store={}, key=b"k" * 32, policy=_scaling())
    f = p._amount_factor()
    scaled = [scale_amount_text(t, f) for t in ("10.000 kr.", "2.500 kr.")]
    total = sum(int(t.split()[0].replace(".", "")) for t in scaled)
    back = p.reidentify(f"Samlet {total:,} kr.".replace(",", "."))
    # each term was rounded to a whole krone, so the sum is right to within a krone per term
    assert abs(int(back.text.split()[1].replace(".", "")) - 12_500) <= 2


@pytest.mark.parametrize("text", ["kr. 12 500,50", "1 250.5 kr", "DKK 1\u00a0250,50", "-500 kr"])
def test_space_grouped_amounts_keep_their_format(text):
    new = scale_amount_text(text, "1.337")
    assert new is not None and scale_amount_text(new, "1.337", divide=True) == text


@pytest.mark.parametrize("text", ["0,125 kr", "1 2 3 kr"])
def test_an_ambiguous_number_is_not_read(text):
    assert scale_amount_text(text, "1.5") is None


@pytest.mark.parametrize("text", ["Ordre nr. 2023-500 kr", "Ref ABC-1250 kr"])
def test_a_number_in_a_reference_is_not_scaled(text):
    p = Pseudonymiser(store={}, key=b"k" * 32, policy=_scaling())
    r = p.pseudonymise(text)
    assert "[AMOUNT_1]" in r.text  # replaced (fail closed), never scaled
    assert p.reidentify(text).text == text  # nor divided back


def test_changing_the_scale_range_under_an_existing_project_raises(tmp_path):
    from nyms.errors import DeidentificationError

    kw = dict(rootdir=tmp_path, key=b"k" * 32, policy=_scaling())
    Pseudonymiser("scaled", **kw).pseudonymise("Betal 100 kr.")
    with pytest.raises(DeidentificationError, match="another key or setting"):
        Pseudonymiser("scaled", amount_scale_range=(1.5, 3.0), **kw).pseudonymise("Betal 100 kr.")


def test_a_scale_word_amount_is_replaced_by_a_surrogate():
    p = Pseudonymiser(store={}, key=b"k" * 32, policy=_scaling())
    assert p.pseudonymise("Forlig på 2 mio. kr. i alt.").text == "Forlig på [AMOUNT_1] i alt."


def test_the_factor_follows_the_project_key():
    a = Pseudonymiser(store={}, key=b"a" * 32, policy=_scaling())
    b = Pseudonymiser(store={}, key=b"b" * 32, policy=_scaling())
    assert a.pseudonymise("100 kr.").text != b.pseudonymise("100 kr.").text


def test_the_scale_action_applies_to_amounts_only():
    with pytest.raises(ValueError):
        Policy.default(actions={"DATE": "scale"})
