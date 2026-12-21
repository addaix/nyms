"""Whole-address candidates for a judging model (addaix/nyms#19): the shapes, what they must not propose, and the judge end to end with a fake."""

import json
import sys
from pathlib import Path

import re

import pytest

from nyms.addresses import address_candidates, has_postcode
from nyms.core import Pseudonymiser
from nyms.model_detect import BASE_GENERATORS, JevDetector, candidate_spans

EVAL = Path(__file__).parent.parent / "misc" / "eval"


def texts(s):
    return [c.text for c in address_candidates(s)]


@pytest.mark.parametrize(
    "text, whole",
    [
        (
            "shipped to 221 Quillon Street, Apt 4B, Portland, OR 97205. Call",
            "221 Quillon Street, Apt 4B, Portland, OR 97205",
        ),
        (
            "at 1600 Pennsylvania Avenue, Washington, DC 20500 today",
            "1600 Pennsylvania Avenue, Washington, DC 20500",
        ),
        (
            "write to 10 Downing Street, London SW1A 2AA.",
            "10 Downing Street, London SW1A 2AA",
        ),
        (
            "bor på Tjørnekrogvej 7, 2. tv, 8000 Aarhus C, og",
            "Tjørnekrogvej 7, 2. tv, 8000 Aarhus C",
        ),
        (
            "kontoret i Nørregade 10, 1165 København K.",
            "Nørregade 10, 1165 København K",
        ),
        ("Adresse: Hauptstraße 5, 10115 Berlin", "Hauptstraße 5, 10115 Berlin"),
        (
            "Son adresse est 14 rue des Ormeaux-Bleus, 75011 Paris. Le",
            "14 rue des Ormeaux-Bleus, 75011 Paris",
        ),
        (
            "return to 37 Fernmoor Road, Ranelagh, Dublin 6, D06 X2P4 by Friday",
            "37 Fernmoor Road, Ranelagh, Dublin 6, D06 X2P4",
        ),
        (
            "changed to Flat 2, 18 Thistlewick Lane, Leeds LS6 3JQ.",
            "Flat 2, 18 Thistlewick Lane, Leeds LS6 3JQ",
        ),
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
    assert all(
        map(
            has_postcode,
            ["EH1 2NG", "D06 X2P4", "OR 97205", "8000 Aarhus", "75011 Paris"],
        )
    )
    assert not any(map(has_postcode, ["Mr Jones", "Dublin 6", "Apt 4B"]))


def test_candidate_spans_has_the_address_generator_by_default_and_a_seam_to_drop_it():
    text = "Ship to 9 Corvane Wynd, Edinburgh EH1 2NG now"
    assert "9 Corvane Wynd, Edinburgh EH1 2NG" in {
        s.text for s in candidate_spans(text)
    }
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


def test_on_the_comms_set_every_gold_address_is_a_candidate_and_the_base_has_few():
    sys.path.insert(0, str(EVAL))
    try:
        import candidates
    finally:
        sys.path.remove(str(EVAL))
    messages = json.loads((EVAL / "data" / "comms_synthetic.json").read_text())
    default = candidates.measure(messages, candidates.DEFAULT_GENERATORS)
    base = candidates.measure(messages, candidates.BASE_GENERATORS)
    # the base detectors read one Danish address whole ("Aarhus C": its district letter is
    # part of the town since nyms#86); "Odense C. Ring" may be an initial and a name
    assert (
        base["by_type"]["ADDRESS"] == "1/7" and default["by_type"]["ADDRESS"] == "7/7"
    )
    assert default["candidate_recall"] > base["candidate_recall"]
    assert (
        default["candidates_on_unlabelled_text"]
        == base["candidates_on_unlabelled_text"]
    )


def test_a_candidate_stops_at_the_postcode_and_does_not_chain_names():
    assert "9 Corvane Wynd, Edinburgh EH1 2NG" in texts(
        "9 Corvane Wynd, Edinburgh EH1 2NG Thanks Bob"
    )
    assert all(
        "Thanks" not in t for t in texts("9 Corvane Wynd, Edinburgh EH1 2NG Thanks Bob")
    )
    assert all("Acme" not in t for t in texts("London SW1A 2AA Acme Ltd"))
    assert all(
        "Acme" not in t
        for t in texts("12 Baker Street, Jane Doe, CEO, Acme Ltd, 8000 Aarhus")
    )


@pytest.mark.parametrize(
    "filler",
    [
        "Am " + "Ab-" * 13333,
        "Im " + "A-" * 10000,
        "A-" * 20000,
        "Ab-Cd-" * 7000,
        "ABCD1234-" * 4000,
        "Ab Cd, " * 7000,
    ],
)
def test_adversarial_input_is_fast(filler):
    import time

    t0 = time.perf_counter()
    address_candidates(filler)
    assert time.perf_counter() - t0 < 1.0


def test_generators_may_be_a_one_shot_iterator():
    judge = JevDetector(
        post=lambda p: {"answers": {}}, generators=iter(BASE_GENERATORS)
    )
    assert isinstance(judge.generators, tuple)


# ---- the held-out set and the locale table (nyms#42) ----------------------------------------

HELDOUT = json.loads(
    (EVAL / "data" / "address_heldout.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize("item", HELDOUT["positive"], ids=lambda i: i["id"])
def test_every_heldout_address_is_one_candidate(item):
    assert item["address"] in texts(item["text"])


@pytest.mark.parametrize("item", HELDOUT["negative"], ids=lambda i: i["id"])
def test_heldout_prose_proposes_nothing(item):
    assert address_candidates(item["text"]) == []


def test_the_heldout_measure_reports_recall_and_comms_precision():
    sys.path.insert(0, str(EVAL))
    try:
        import addresses as measure_addresses
    finally:
        sys.path.remove(str(EVAL))
    result = measure_addresses.measure()
    assert result["heldout_recall"] == 1.0 and result["heldout_noise_candidates"] == 0
    assert result["comms_precision"] >= 0.97


def test_a_new_locale_is_a_table_entry_not_a_regex_edit():
    import copy

    from nyms.addresses import compile_streets, load_locales

    table = load_locales()
    assert not compile_streets(table)[0].search("Merixyz 7")
    extended = copy.deepcopy(table)
    extended["locales"]["fi"] = {
        "order": "number-last",
        "suffixes": ["xyz", "kuja"],
        "postcodes": [],
    }
    assert compile_streets(extended)[0].search("Merixyz 7").group(0) == "Merixyz 7"
    assert (
        compile_streets(extended)[0].search("Satamakuja 12B").group(0)
        == "Satamakuja 12B"
    )


@pytest.mark.parametrize(
    "text, whole",
    [
        (
            "at 4 N Wacker Dr., Chicago, IL 60606 now",
            "4 N Wacker Dr., Chicago, IL 60606",
        ),
        ("Gl. Kongevej 5 er lukket", "Gl. Kongevej 5"),
        ("Unter den Linden 77 liegt in Mitte", "Unter den Linden 77"),
        ("Karl-Marx-Allee 1 ist lang", "Karl-Marx-Allee 1"),
    ],
)
def test_street_parts_without_a_postcode(text, whole):
    assert whole in texts(text)


def test_a_stop_token_ends_a_longer_locality_chain():
    assert all(
        "Acme" not in t
        for t in texts("1 Main Street, Springfield, Region, CEO, Acme Ltd, 8000 Aarhus")
    )
    assert "88 Mill Lane, Headingley, Leeds, West Yorkshire, LS6 2AB" in texts(
        "Write to 88 Mill Lane, Headingley, Leeds, West Yorkshire, LS6 2AB today"
    )


INDEPENDENT = json.loads(
    (EVAL / "data" / "address_independent.json").read_text(encoding="utf-8")
)
#: The share of the reviewer's addresses (not the author's) held whole; the old module held 0.27.
INDEPENDENT_RECALL_FLOOR = 0.7
#: Candidates on its prose lines; the old module made 12, and this must not grow.
INDEPENDENT_NOISE_CEILING = 12


def test_the_independent_set_is_held_at_its_measured_level():
    got = sum(a["address"] in texts(a["text"]) for a in INDEPENDENT["positive"])
    assert got / len(INDEPENDENT["positive"]) >= INDEPENDENT_RECALL_FLOOR
    assert (
        sum(len(address_candidates(n["text"])) for n in INDEPENDENT["negative"])
        <= INDEPENDENT_NOISE_CEILING
    )


@pytest.mark.parametrize(
    "prose",
    [
        "Agenda: 1 Budget Review, 2 Hiring Plan, 2025 Roadmap",
        "We ordered 3 Large Boxes, 1200 Labels",
        "Bestellung: 4 Große Kartons, 2500 Etiketten",
        "Windows 11, 2024 Edition",
        "Chapter 7, Section 2, 1984 Orwell",
    ],
)
def test_a_head_with_no_street_word_is_not_chained_to_a_number_first_postcode(prose):
    assert address_candidates(prose) == []


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"locales": {}},
        {"locales": {"en": {"order": "Number-Last"}}},
        {"locales": {"en": {"order": "number-first", "suffixes": [""]}}},
        {"locales": {"en": {"order": "number-first", "suffixes": "weg"}}},
        {"locales": {"en": {"order": "number-first", "postcodes": ["(\\."]}}},
    ],
)
def test_a_malformed_table_is_refused_by_name(bad):
    from nyms.addresses import compile_streets

    with pytest.raises(ValueError):
        compile_streets(bad)


# --------------------------------------------------------------------------- make_address_candidates (nyms#47)


def _table(**changes):
    import copy

    from nyms.addresses import load_locales

    table = copy.deepcopy(load_locales())
    for key, value in changes.items():
        if key == "locale":
            table["locales"].update(value)
        else:
            table[key] = value
    return table


def _texts(find, text):
    return [s.text for s in find(text)]


def test_the_packaged_function_is_the_factory_on_the_packaged_table():
    from nyms.addresses import load_locales, make_address_candidates

    find = make_address_candidates(load_locales())
    for text in (
        "sent to 9 Corvane Wynd, Edinburgh EH1 2NG today",
        "på Karl Johans gate 1, 0154 Oslo.",
    ):
        assert find(text) == address_candidates(text)


def test_a_new_locale_is_data_only_postcodes_included():
    from nyms.addresses import make_address_candidates

    text = "asuu Satamakatu 12, ZZ100 Helsinki"
    assert _texts(address_candidates, text) == [
        "Satamakatu 12"
    ]  # no such postcode in the packaged table
    fi = {
        "fi": {
            "order": "number-last",
            "suffixes": ["katu"],
            "postcodes": [r"ZZ\d{3}[ \t]+{WORD}"],
        }
    }
    found = _texts(make_address_candidates(_table(locale=fi)), text)
    assert found == ["Satamakatu 12, ZZ100 Helsinki", "Satamakatu 12"]


def test_stop_tokens_come_from_the_table():
    from nyms.addresses import make_address_candidates

    text = "9 Corvane Wynd, Acme Ltd, Edinburgh EH1 2NG"
    whole = "9 Corvane Wynd, Acme Ltd, Edinburgh EH1 2NG"
    assert whole not in _texts(address_candidates, text)  # `Ltd` ends the chain
    assert whole in _texts(make_address_candidates(_table(stop_tokens=[])), text)


def test_months_come_from_the_table():
    from nyms.addresses import make_address_candidates

    text = "3 March, Edinburgh EH1 2NG"
    assert _texts(address_candidates, text) == []  # a date, not a street
    assert _texts(make_address_candidates(_table(months=[])), text) == [text]


def test_not_a_place_words_come_from_the_table():
    from nyms.addresses import make_address_candidates

    text = "9 Corvane Wynd, 5003 Kroner"
    assert _texts(address_candidates, text) == [
        "9 Corvane Wynd"
    ]  # 5003 Kroner is a sum
    assert text in _texts(
        make_address_candidates(_table(not_a_place=[])), text
    )  # none: excludes nothing


def test_units_and_directions_are_read_from_every_number_first_locale():
    from nyms.addresses import make_address_candidates

    xx = {
        "xx": {
            "order": "number-first",
            "suffixes": [],
            "units": ["Zimmer"],
            "directions": ["Nord"],
            "postcodes": [],
        }
    }
    unit = "Zimmer 4, 12 Baker Street"
    assert not any("Zimmer 4" in t for t in _texts(address_candidates, unit))
    assert any(
        "Zimmer 4, 12 Baker Street" in t
        for t in _texts(make_address_candidates(_table(locale=xx)), unit)
    )
    lower = {"xx": {**xx["xx"], "directions": ["nord"]}}
    text = "12 nord Baker Street"  # only a direction word can stand before the name in lower case
    assert not any(t.startswith("12 nord") for t in _texts(address_candidates, text))
    assert any(
        t.startswith("12 nord")
        for t in _texts(make_address_candidates(_table(locale=lower)), text)
    )


def test_a_table_needs_no_en_locale():
    from nyms.addresses import make_address_candidates

    table = _table()
    table["locales"] = {k: v for k, v in table["locales"].items() if k != "en"}
    assert make_address_candidates(table)("på Karl Johans gate 1, 0154 Oslo.")


@pytest.mark.parametrize(
    "key,bad",
    [
        ("not_a_place", ["Kroner", ""]),
        ("not_a_place", ["("]),
        ("not_a_place", [5]),
        ("months", [["a"]]),
        ("stop_tokens", [1, None]),
    ],
)
def test_top_level_lists_are_validated_with_a_value_error(key, bad):
    from nyms.addresses import make_address_candidates

    with pytest.raises(ValueError):
        make_address_candidates(_table(**{key: bad}))


def test_a_malformed_table_is_refused_when_the_generator_is_made():
    from nyms.addresses import make_address_candidates

    with pytest.raises(ValueError):
        make_address_candidates({"locales": {"en": {"order": "sideways"}}})


def test_a_custom_locales_postcode_reaches_address_generalisation():
    from dataclasses import replace

    from nyms.addresses import load_locales
    from nyms.core import Pseudonymiser
    from nyms.policy import Policy
    from nyms.spans import Span

    table = load_locales()
    table["locales"]["fi"] = {"order": "number-last", "postcodes": [r"ZZ\d{3}\b"]}
    address = "Satamakatu 12, ZZ100 Helsinki"

    def detector(text):
        start = text.find(address)
        return [Span(start, start + len(address), "ADDRESS", address, 1.0, "t")]

    def run(**kwargs):
        policy = replace(Policy.default(), actions={"ADDRESS": "generalise"})
        return (
            Pseudonymiser(
                "t",
                detectors=[detector],
                policy=policy,
                places={"ZZ100 Helsinki": ["Uusimaa"]},
                store={},
                key=b"k" * 32,
                **kwargs,
            )
            .pseudonymise(f"at {address}.")
            .text
        )

    assert "Uusimaa" not in run()  # the packaged shapes do not know it
    out = run(address_locales=table)
    assert "Uusimaa" in out and "Satamakatu" not in out


@pytest.mark.parametrize("places", [{"ZZ100": ["Uusimaa"]}, {"Helsinki": ["Uusimaa"]}])
def test_a_custom_postcode_or_its_town_alone_is_looked_up(places):
    """#65: the place table may name the postcode or the town, whatever the postcode's shape."""
    from dataclasses import replace

    from nyms.addresses import load_locales
    from nyms.core import Pseudonymiser
    from nyms.policy import Policy
    from nyms.spans import Span

    table = load_locales()
    table["locales"]["fi"] = {"order": "number-last", "postcodes": [r"ZZ\d{3}\b"]}
    address = "Satamakatu 12, ZZ100 Helsinki"

    def detector(text):
        start = text.find(address)
        return [Span(start, start + len(address), "ADDRESS", address, 1.0, "t")]

    out = (
        Pseudonymiser(
            "t",
            detectors=[detector],
            policy=replace(Policy.default(), actions={"ADDRESS": "generalise"}),
            places=places,
            address_locales=table,
            store={},
            key=b"k" * 32,
        )
        .pseudonymise(f"at {address}.")
        .text
    )
    assert "Uusimaa" in out and "Satamakatu" not in out and "ZZ100" not in out


@pytest.mark.parametrize(
    "text, street",
    [
        ("Adresse: H.C. Andersens Boulevard 27, 1553 København V", "H.C."),
        ("Bor på H. C. Ørsteds Vej 4.", "H. C."),
        ("Hun bor på C.F. Richs Vej 12, 2000 Frederiksberg.", "C.F."),
    ],
)
def test_a_street_named_with_initials_is_replaced_whole(text, street):
    """The initials of a street named after a person were left before the replaced
    address ("H.C. [ADDRESS_1]"), which narrows it to a street or two."""
    out = Pseudonymiser(store={}, key=b"k" * 32).pseudonymise(text).text
    assert street not in out and "ADDRESS" in out


@pytest.mark.parametrize(
    "text, kept",
    [
        ("Bilag A.\nStrandvejen 4, 2100 København Ø", "Bilag A.\n"),  # not across lines
    ],
)
def test_initials_join_a_street_only_on_one_line(text, kept):
    out = Pseudonymiser(store={}, key=b"k" * 32).pseudonymise(text).text
    assert kept in out


@pytest.mark.parametrize(
    "text",
    [
        "Bor på H.C. Ørstedsvej 5.",
        "Bor på H.P. Hansensvej 12.",
        "Bor på H.C.Ørstedsvej 5.",
    ],
)
def test_initials_before_a_one_word_street_compound_stay_in_the_address(text):
    out = Pseudonymiser(store={}, key=b"k" * 32).pseudonymise(text).text
    assert out == "Bor på [ADDRESS_1]."


@pytest.mark.parametrize(
    "text, gone",
    [
        ("Kontakt A. Holm 3 gange.", "Holm"),
        ("Ask J. Holm 3 times.", "Holm"),
        ("Advokat J. Holm 3 gange tidligere.", "Holm"),
    ],
)
def test_initials_and_a_street_word_surname_are_never_left_half_hidden(text, gone):
    """'J. Holm' may be a person or a street: either way the initials go with it."""
    out = Pseudonymiser(store={}, key=b"k" * 32).pseudonymise(text).text
    assert gone not in out and " J. " not in out and " A. " not in out


@pytest.mark.parametrize(
    "text",
    [
        "Kontakt J.\xa0Holm 3 gange.",
        "Bor på H.C.\xa0Andersens Boulevard 27.",
        "Bor på H.C.\u202fØrstedsvej 5.",
        "Bor på A.\tStrandvej 4.",
    ],
)
def test_initials_join_a_street_after_a_no_break_space_or_tab(text):
    """Word and PDF text often has a no-break space after an initial."""
    out = Pseudonymiser(store={}, key=b"k" * 32).pseudonymise(text).text
    before = out.split("[ADDRESS_1]")[0]
    assert "[ADDRESS_1]" in out and "." not in before  # no initial left in front


@pytest.mark.parametrize(
    "text, gone, kept",
    [
        # nyms#105 item 1: a floor digit never takes a date's day
        ("Nørregade 4 3.4.2024", ["Nørregade 4"], ["3.4.2024"]),
        # item 3: the house number takes "14", the phone after it is still a phone
        ("Nørregade 14 23 45 67 89", ["23 45 67 89", "Nørregade 14"], []),
        # item 4: a CPR number written with a space (or a no-break space) beside a CPR word
        ("Mette Holm, CPR 010190 1234", ["010190 1234", "1234"], []),
        ("Personnummer: 010190\xa01234", ["010190\xa01234"], []),
        # ... but never a date-led voucher, invoice or order number
        ("Bilag 230101 0001 til 230101 0099", [], ["230101 0001", "230101 0099"]),
        ("Ordrenr. 120523 2024", [], ["120523 2024"]),
        # a phone read never starts inside a group, so times are never split mid-group
        # (they read as phones, as on main: "[PHONE_1] [PHONE_2] 16.30")
        ("Tider: 12.30 13.45 14.00 15.15 16.30", ["14.[", "].30"], ["16.30"]),
        # ... and a phone right after another one is still read (both, as on main)
        ("Tlf. 23 45 67 89-34 56 78 90", ["23 45 67 89", "34 56 78 90"], []),
        ("Tlf. 23456789-34567890", ["23456789", "34567890"], []),
        ("Tlf. 23 45 67 89.34 56 78 90", ["23 45 67 89", "34 56 78 90"], []),
        ("Personnr.: 010190 1234", ["010190 1234"], []),
        ("pers.nr. 010190 1234", ["010190 1234"], []),
        # a floor and door stay in the address
        ("Nørregade 4, 2.1", ["2.1"], []),
    ],
)
def test_address_phone_and_cpr_edges(text, gone, kept):
    from nyms import Pseudonymiser

    out = Pseudonymiser("t", store={}, key=b"k" * 32).pseudonymise(text).text
    assert not any(g in out for g in gone), out
    assert all(k in out for k in kept), out


def test_an_allowed_phone_with_prefix_is_not_split_by_overlapping_reads():
    from nyms import Pseudonymiser
    from nyms.policy import Policy

    p = Pseudonymiser(
        "t", store={}, key=b"k" * 32, policy=Policy(allow={"+45 12 34 56 78"})
    )
    assert "+45 12 34 56 78" in p.pseudonymise("Ring på +45 12 34 56 78.").text


@pytest.mark.parametrize(
    "text, gone, kept",
    [
        # nyms#127: a phone written with dots is a phone, not a date and two more digits
        ("Tlf. 23.45.67.89", ["23.45.67.89", "67.89"], []),
        ("Tlf. 12.03.24.56", ["12.03.24.56", "24.56"], []),
        ("Født 01.01.1990, tlf. 23.45.67.89", ["23.45.67.89"], ["01.01.1990"]),
        # nyms#130: dashes all through, and the country prefix glued or not
        ("Tlf. 12-03-24-56", ["12-03-24-56", "24-56"], []),
        ("+4512.03.24.56", ["12.03.24.56", "24.56"], []),
        ("0045.12.03.24.56", ["12.03.24.56", "24.56"], []),
        ("+45 12-03-24-56", ["12-03-24-56"], []),
        ("Tlf. 12.03.24.56-12.03.24.57", ["12.03.24.56", "24.57"], []),
        ("Tlf. 12.03.24.56-23 45 67 89", ["12.03.24.56", "67 89"], []),
        ("Tlf. 23 45 67 89-12.03.24.56", ["67 89", "24.56"], []),
        ("Tlf. 12-03-24-56.12-03-24-57", ["12-03-24-56", "24-57"], []),
        ("Fra 12-03-2024", [], ["12-03-2024"]),
        ("2024-03-12", [], ["2024-03-12"]),
        # dates, date ranges, versions and addresses stay as they were
        ("Fra 1.2.2024-3.2.2024", [], ["1.2.2024-3.2.2024"]),
        ("Den 05.03.2024.", [], ["05.03.2024"]),
        ("Version 1.2.3.4", [], ["1.2.3.4"]),
    ],
)
def test_a_phone_written_with_dots_is_not_a_date(text, gone, kept):
    from nyms import Pseudonymiser

    out = Pseudonymiser("t", store={}, key=b"k" * 32).pseudonymise(text).text
    assert not any(g in out for g in gone), out
    assert all(k in out for k in kept), out


@pytest.mark.parametrize(
    "text",
    [
        "1.2.2024.2.2.2024",
        "pkt.3.12.03.24",
        "betalt 12.03.2024.2. Sagsøgte",
        "12.03.2024.14.30",
        # nyms#130 review: a four-pair run that dk_phone does not read stays a date
        "Den 1.2.2024.12-03-24-56",
        "Den 12/03/24.12-03-24-56",
        "Tlf. 23456789+12-03-24-56",
        "Den 12/03/24-0045-12-03-24-56",
    ],
)
def test_a_date_beside_other_digits_and_dots_is_still_a_date_under_narrative(text):
    from nyms import Pseudonymiser
    from nyms.policy import Policy

    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=Policy.narrative())
    r = p.pseudonymise(text)
    # shifted (or replaced) as on main: no four-pair run is left in clear
    assert r.text != text
    assert not re.search(r"\d{2}[.-]\d{2}[.-]\d{2}[.-]\d{2}", r.text), r.text


# --------------------------------------------------------------------------- nyms#133


def test_no_text_outlives_the_detection_pass():
    import importlib

    from nyms import Pseudonymiser

    d = importlib.import_module("nyms.detect")  # the module: ``nyms.detect`` is also a function
    Pseudonymiser("t", store={}, key=b"k" * 32).pseudonymise("Tlf. 12.03.24.56")
    assert d._PHONE_PASS.get() is None  # the pass's spans went with it
    assert not hasattr(d._phone_starts_by_end, "cache_info")  # and nothing caches by text


def test_a_set_without_a_phone_detector_keeps_the_date_so_its_digits_go():
    from nyms import Pseudonymiser
    from nyms.detect import default_detectors
    from nyms.policy import Policy

    no_phone = [x for x in default_detectors() if x.entity_type != "PHONE"]
    p = Pseudonymiser("t", store={}, key=b"k" * 32, detectors=no_phone, policy=Policy.narrative())
    out = p.pseudonymise("Tlf. 12.03.24.56").text
    assert "12.03.24" not in out, out  # no phone detector replaces it, so the date is shifted


def test_a_phone_detector_of_ones_own_counts_as_a_phone_reader():
    import re as _re

    from nyms import Pseudonymiser
    from nyms.detect import Detector, default_detectors

    own = Detector("my_phone", "PHONE", _re.compile(r"\b\d{2}\.\d{2}\.\d{2}\.\d{2}\b"))
    dets = [x for x in default_detectors() if x.entity_type != "PHONE"] + [own]
    out = Pseudonymiser("t", store={}, key=b"k" * 32, detectors=dets).pseudonymise(
        "Tlf. 12.03.24.56"
    ).text
    assert "[PHONE_1]" in out and "24.56" not in out, out  # one phone, not a date and ".56"


def test_a_set_without_a_phone_detector_round_trips_its_shifted_date():
    from nyms import Pseudonymiser
    from nyms.detect import default_detectors
    from nyms.policy import Policy

    no_phone = [x for x in default_detectors() if x.entity_type != "PHONE"]
    p = Pseudonymiser("t", store={}, key=b"k" * 32, detectors=no_phone, policy=Policy.narrative())
    text = "Tlf. 12.03.24.56"
    out = p.pseudonymise(text).text
    assert p.reidentify(out).text == text, out  # both directions read the same date


@pytest.mark.parametrize("policy", ["default", "narrative"])
def test_a_phone_from_a_detector_that_is_not_a_regex_still_wins_over_the_date(policy):
    import re as _re

    from nyms import Pseudonymiser
    from nyms.detect import default_detectors
    from nyms.policy import Policy
    from nyms.spans import Span

    def wrapped(text):  # a model or a wrapper: no single declared type
        for m in _re.finditer(r"\b\d{2}\.\d{2}\.\d{2}\.\d{2}\b", text):
            yield Span(m.start(), m.end(), "PHONE", m.group(0), 0.9, "wrapped")

    dets = [x for x in default_detectors() if x.entity_type != "PHONE"] + [wrapped]
    pol = Policy.narrative() if policy == "narrative" else Policy()
    p = Pseudonymiser("t", store={}, key=b"k" * 32, detectors=dets, policy=pol)
    out = p.pseudonymise("Tlf. 12.03.24.56").text
    assert "[PHONE_1]" in out and not _re.search(r"\d{2}\.\d{2}", out), out
    assert p.reidentify(out).text == "Tlf. 12.03.24.56"


def test_the_date_detector_on_its_own_reads_the_phones_once_per_call(monkeypatch):
    import importlib

    d = importlib.import_module("nyms.detect")
    calls = []
    real = d._DK_PHONE.__class__.__call__

    def counted(self, text):
        calls.append(1)
        return real(self, text)

    monkeypatch.setattr(d._DK_PHONE.__class__, "__call__", counted)
    date = next(x for x in d.default_detectors() if x.name == "date")
    text = " ".join(["Tlf. 12.03.24.56"] * 50)
    assert [s.text for s in date(text)] == []  # every one a phone
    assert len(calls) == 1 and d._PHONE_PASS.get() is None
