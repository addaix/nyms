"""The town part of a street ADDRESS generalised while only the street is replaced (nyms#38). Invented values."""

import pytest

from nyms import Policy, Pseudonymiser
from nyms.quasi import generalise_address_text, split_address_tail

PLACES = {"1165": ["Copenhagen", "Capital Region", "Denmark"]}


def _p(**kw):
    return Pseudonymiser(
        store={}, key=b"k" * 32, places=PLACES,
        policy=Policy.default(actions={"ADDRESS": "generalise"}), **kw,
    )  # fmt: skip


def test_the_street_is_replaced_and_the_town_coarsened():
    r = _p().pseudonymise("Hun bor på Nørregade 10, 1165 København K nu.")
    assert r.text == "Hun bor på [ADDRESS_1], Copenhagen nu."
    assert r.report["transformed"] == {"generalise": 1} and r.report["irreversible"] == ["generalise"]
    assert "Nørregade" not in r.text and "1165" not in r.text


def test_the_street_comes_back_the_town_does_not():
    p = _p()
    r = p.pseudonymise("Nørregade 10, 1165 København K")
    assert p.reidentify(r.text).text == "Nørregade 10, Copenhagen"


def test_a_level_above_one_goes_up_the_hierarchy():
    assert "Capital Region" in _p(place_level=2).pseudonymise("Nørregade 10, 1165 København K").text


def test_an_unknown_place_or_no_town_replaces_the_whole_address():
    r = _p().pseudonymise("Strandvejen 5, 9999 Ukendt og Vestergade 7.")
    assert "Strandvejen" not in r.text and "9999" not in r.text
    assert r.report["transformed"] == {} or "generalise" not in r.report["transformed"]


def test_the_action_needs_a_hierarchy():
    with pytest.raises(ValueError):
        Pseudonymiser(store={}, key=b"k" * 32, policy=Policy.default(actions={"ADDRESS": "generalise"}))


def test_split_and_generalise_helpers():
    assert split_address_tail("Nørregade 10, 1165 København K") == ("Nørregade 10", ", ", "1165 København K")
    assert split_address_tail("Nørregade 10") is None and split_address_tail("1165 København K") is None
    assert generalise_address_text("Nørregade 10\n1165 København K", PLACES) == ("Nørregade 10", "\n", "Copenhagen")
