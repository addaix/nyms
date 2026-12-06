"""Whole-address candidates for a judging model (addaix/nyms#19): the shapes, what they must not propose, and the judge end to end with a fake."""

import json
import sys
from pathlib import Path

import pytest

from nyms.addresses import address_candidates, has_postcode
from nyms.model_detect import BASE_GENERATORS, JevDetector, candidate_spans

EVAL = Path(__file__).parent.parent / "misc" / "eval"


def texts(s):
    return [c.text for c in address_candidates(s)]


@pytest.mark.parametrize(
    "text, whole",
    [
        ("shipped to 221 Quillon Street, Apt 4B, Portland, OR 97205. Call", "221 Quillon Street, Apt 4B, Portland, OR 97205"),
        ("at 1600 Pennsylvania Avenue, Washington, DC 20500 today", "1600 Pennsylvania Avenue, Washington, DC 20500"),
        ("write to 10 Downing Street, London SW1A 2AA.", "10 Downing Street, London SW1A 2AA"),
        ("bor på Tjørnekrogvej 7, 2. tv, 8000 Aarhus C, og", "Tjørnekrogvej 7, 2. tv, 8000 Aarhus C"),
        ("kontoret i Nørregade 10, 1165 København K.", "Nørregade 10, 1165 København K"),
        ("Adresse: Hauptstraße 5, 10115 Berlin", "Hauptstraße 5, 10115 Berlin"),
        ("Son adresse est 14 rue des Ormeaux-Bleus, 75011 Paris. Le", "14 rue des Ormeaux-Bleus, 75011 Paris"),
        ("return to 37 Fernmoor Road, Ranelagh, Dublin 6, D06 X2P4 by Friday", "37 Fernmoor Road, Ranelagh, Dublin 6, D06 X2P4"),
        ("changed to Flat 2, 18 Thistlewick Lane, Leeds LS6 3JQ.", "Flat 2, 18 Thistlewick Lane, Leeds LS6 3JQ"),
    ],
)
def test_a_whole_address_is_one_candidate(text, whole):
    assert whole in texts(text)


def test_a_signature_block_over_several_lines_is_merged():
    block = "Jane Doe\n12 Baker Street\nLondon NW1 6XE\n\nbye"
    assert "12 Baker Street\nLondon NW1 6XE" in texts(block)
    assert "London NW1 6XE" in texts(block)  # the postcode line by itself


def test_the_street_part_alone_stays_a_candidate_for_an_address_without_a_postcode():
    assert texts("meet at 42 Rue de Rivoli tomorrow") == ["42 Rue de Rivoli"]
    assert texts("PO Box 1234\nSomewhere") == ["PO Box 1234"]


@pytest.mark.parametrize(
    "prose",
    [
        "Version 2 Street Fighter is on sale, 5 apples each",
        "Call me at 2 pm on Monday, or 2026 January 5 if not",
        "The meeting is on 12 March, Copenhagen, with Ada",
        "Thanks, Anna\nSent from my phone",
        "DKK 1500 Total\nEUR 2000 Bonus\nTicket 4421 Resolved\nAt 1000 Feet",
        "1500 Danish Krone",
        "",
    ],
)
def test_ordinary_prose_proposes_nothing(prose):
    assert address_candidates(prose) == []


def test_a_french_street_name_stops_at_the_end_of_the_name_not_the_sentence():
    assert texts("14 rue Victor Hugo est fermée aujourd'hui") == ["14 rue Victor Hugo"]


def test_postcode_shapes():
    assert all(map(has_postcode, ["EH1 2NG", "D06 X2P4", "OR 97205", "8000 Aarhus", "75011 Paris"]))
    assert not any(map(has_postcode, ["Mr Jones", "Dublin 6", "Apt 4B"]))


def test_candidate_spans_has_the_address_generator_by_default_and_a_seam_to_drop_it():
    text = "Ship to 9 Corvane Wynd, Edinburgh EH1 2NG now"
    assert "9 Corvane Wynd, Edinburgh EH1 2NG" in {s.text for s in candidate_spans(text)}
    base = {s.text for s in candidate_spans(text, generators=BASE_GENERATORS)}
    assert "9 Corvane Wynd, Edinburgh EH1 2NG" not in base


def test_placeholders_are_never_part_of_a_candidate():
    spans = candidate_spans("Ship to 9 Corvane Wynd, [CITY_1] EH1 2NG now")
    assert all("[CITY_1]" not in s.text for s in spans)


def test_a_judge_replaces_the_whole_address_when_it_is_proposed():
    text = "Please send it to 9 Corvane Wynd, Edinburgh EH1 2NG."

    def post(payload):
        answers = {}
        for q, spec in payload["questions"].items():
            marked = spec["instructions"].rsplit("⟦", 1)[1]
            answers[q] = (
                {"choice": "address", "probabilities": {"none": 0.0}}
                if marked.startswith("9 Corvane Wynd, Edinburgh EH1 2NG")
                else {"choice": "none", "probabilities": {"none": 1.0}}
            )
        return {"answers": answers}

    spans = JevDetector(post=post)(text)
    whole = [s for s in spans if s.entity_type == "ADDRESS"]
    assert [s.text for s in whole] == ["9 Corvane Wynd, Edinburgh EH1 2NG"]


def test_on_the_comms_set_every_gold_address_is_a_candidate_and_the_base_has_none():
    sys.path.insert(0, str(EVAL))
    try:
        import candidates
    finally:
        sys.path.remove(str(EVAL))
    messages = json.loads((EVAL / "data" / "comms_synthetic.json").read_text())
    default = candidates.measure(messages, candidates.DEFAULT_GENERATORS)
    base = candidates.measure(messages, candidates.BASE_GENERATORS)
    assert base["by_type"]["ADDRESS"] == "0/7" and default["by_type"]["ADDRESS"] == "7/7"
    assert default["candidate_recall"] > base["candidate_recall"]
    assert default["candidates_on_unlabelled_text"] == base["candidates_on_unlabelled_text"]


def test_a_candidate_stops_at_the_postcode_and_does_not_chain_names():
    assert "9 Corvane Wynd, Edinburgh EH1 2NG" in texts("9 Corvane Wynd, Edinburgh EH1 2NG Thanks Bob")
    assert all("Thanks" not in t for t in texts("9 Corvane Wynd, Edinburgh EH1 2NG Thanks Bob"))
    assert all("Acme" not in t for t in texts("London SW1A 2AA Acme Ltd"))
    assert all(
        "Acme" not in t
        for t in texts("12 Baker Street, Jane Doe, CEO, Acme Ltd, 8000 Aarhus")
    )


@pytest.mark.parametrize("filler", ["A-" * 20000, "Ab-Cd-" * 7000, "ABCD1234-" * 4000, "Ab Cd, " * 7000])
def test_adversarial_input_is_fast(filler):
    import time

    t0 = time.perf_counter()
    address_candidates(filler)
    assert time.perf_counter() - t0 < 1.0


def test_generators_may_be_a_one_shot_iterator():
    judge = JevDetector(post=lambda p: {"answers": {}}, generators=iter(BASE_GENERATORS))
    assert isinstance(judge.generators, tuple)
