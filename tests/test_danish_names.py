"""The Danish surname gazetteer and lone-surname detector (addaix/nyms#5)."""

import pytest
from nyms.detect import (
    _bundled_names,
    bundled_first_names,
    bundled_surnames,
    detect,
    surname_detector,
)


def _people(text):
    return [(s.text, s.score) for s in detect(text) if s.entity_type == "PERSON"]


def test_the_common_sen_surnames_are_bundled():
    assert {"jensen", "nielsen", "hansen", "pedersen", "sørensen"} <= bundled_surnames(
        "da"
    )


def test_wikidata_given_names_extend_the_danish_first_names():
    hand_written = _bundled_names("first_names_da.txt")
    assert len(bundled_first_names("da")) > len(hand_written) + 100
    assert "rasmus" in bundled_first_names("da")


def test_a_lone_surname_mid_sentence_is_a_person():
    assert ("Hansen", 0.75) in _people("Kontakt Hansen på tlf. i morgen.")


def test_a_surname_at_a_sentence_start_stays_below_the_threshold():
    # "Toft" and "Hvid" are surnames, but here they are an English and a Danish word
    assert _people("Toft and croft are old words.") == [("Toft", 0.4)]
    assert _people("Hvid maling er bedst.") == [("Hvid", 0.4)]


def test_lower_case_danish_titles_announce_a_name():
    assert ("Nielsen", 0.9) in _people("Mødet med fru Nielsen er flyttet.")
    assert ("Jensen", 0.9) in _people("Kontakt hr. Jensen.")


def test_the_middle_name_tradition_stays_one_name():
    assert _people("Hun hedder Mette Holm Jensen.") == [("Mette Holm Jensen", 0.9)]


def test_lower_case_words_and_hyphens_are_not_surnames():
    d = surname_detector(["Skov", "Møller"])
    assert [s.text for s in d("en tur i skov og Møller-Christensen kom.")] == []


#: Words and lines a review found the first version replaced (addaix/nyms#74).
NOT_NAMES = [
    "24 hr Service",
    "a 2 hr Meeting",
    "Union Dues",
    "Trade Winds",
    "West Ham Hammers",
    "the Brinks truck",
    "- Hvid maling",
    "• Hvid",
    "\t- Skov og strand",
    "> Frost i nat",
    "a) Frost",
    "1) Frost",
    "(1) Hvid",
    "— Frost kom",
    "the Due date",
    "The Frost report",
    "Bring the Hammer",
    "Bang & Olufsen",
    "Captain Kirk",
    "the Kraft paper",
    "CEO Frost",
    "PAYMENT DUE DATE: Friday",
    "THE FROST REPORT",
    "Kiss me now.",
    "Ide om projektet",
]


@pytest.mark.parametrize("text", NOT_NAMES)
def test_words_are_not_replaced_as_surnames_or_titled_names(text):
    mine = {"surnames", "title_name", "first_names"}
    assert [
        s.text
        for s in detect(text)
        if s.detector in mine and s.score >= 0.5 and s.entity_type == "PERSON"
    ] == []


@pytest.mark.parametrize(
    "text, name",
    [
        ("Det var jf. Jensen, der sagde det.", "Jensen"),
        ("Det er Jensens bil.", "Jensen"),
        ("Spørg dr. Holm om det.", "Holm"),
    ],
)
def test_surnames_after_abbreviations_genitives_and_titles(text, name):
    assert name in [s.text for s in detect(text) if s.score >= 0.5]


def test_a_surname_met_alone_keeps_its_surrogate_after_the_full_name():
    from nyms import Pseudonymiser

    p = Pseudonymiser("t", store={}, key=b"k" * 32)
    first = p.pseudonymise("Kontakt Jensen igen.").text
    p.pseudonymise("Rasmus Jensen kom.")
    again = p.pseudonymise("Jensen sagde nej.").text
    assert first.split()[1] == again.split()[0]


def test_a_language_without_a_surname_list_fails_loudly():
    with pytest.raises(LookupError):
        bundled_surnames("en")


def test_a_long_run_of_dashes_does_not_stall_detection():
    import time

    started = time.perf_counter()
    detect("-" * 60 + "Referat: mødet med Jensen og Hansen.")
    assert time.perf_counter() - started < 2


@pytest.mark.parametrize(
    "text, name",
    [
        ("Sagsøger: Nielsen", "Nielsen"),
        ("Navn: Jensen", "Jensen"),
        ("Til stede: Jensen; Hansen; Møller.", "Møller"),
        ("Østergaards hus er solgt.", "Østergaard"),
        ("Jensen sagde nej.", "Jensen"),
    ],
)
def test_a_distinctive_surname_is_a_person_wherever_it_stands(text, name):
    assert name in [s.text for s in detect(text) if s.score >= 0.5]


@pytest.mark.parametrize(
    "text",
    [
        "Open 24 hr. Service included.",
        "We met for 2 hr. Lunch was served.",
        "Ring til Falck i morgen.",
        "Vi bor i Lund i Sverige.",
        "Grøn Strøm Til Alle",
        "Payment via Strøm app",
    ],
)
def test_places_brands_and_hours_are_not_people(text):
    assert [
        s.text for s in detect(text) if s.score >= 0.5 and s.entity_type == "PERSON"
    ] == []


def test_a_language_without_a_first_name_list_fails_loudly():
    with pytest.raises(LookupError):
        bundled_first_names("de")


@pytest.mark.parametrize(
    "text, name",
    [
        ("Vi talte med Ahmed Jensen om sagen.", "Ahmed Jensen"),
        ("HC Andersen skrev.", "HC Andersen"),
        ("Underskrevet: A. Jensen", "A. Jensen"),
        ("H.C. Andersen og Anne-Marie Nielsen mødtes.", "H.C. Andersen"),
    ],
)
def test_a_first_name_no_list_knows_is_taken_with_the_surname(text, name):
    assert name in [s.text for s in detect(text) if s.score >= 0.5]


def test_a_full_name_and_its_surname_in_one_text_share_one_token():
    from nyms import Pseudonymiser

    p = Pseudonymiser("t", store={}, key=b"k" * 32)
    out = p.pseudonymise("Rasmus Jensen kom i går. Senere sagde Jensen nej.").text
    assert out == "[PERSON_1] kom i går. Senere sagde [PERSON_1] nej."
    assert p.pseudonymise("Mødet med Ahmed Jensen.").text == "Mødet med [PERSON_2]."
    assert p.pseudonymise("Ahmed kom ikke.").text == "[PERSON_2] kom ikke."


@pytest.mark.parametrize(
    "text",
    [
        "$50/hr. Minimum two hours.",
        "Billed per hr. Travel extra.",
        "Nissen kom med gaver.",
    ],
)
def test_hours_and_the_christmas_elf_are_not_people(text):
    assert [
        s.text for s in detect(text) if s.score >= 0.5 and s.entity_type == "PERSON"
    ] == []


def test_a_list_of_names_resolves_in_linear_time():
    import time

    text = "Jensen, Hansen, Holm, Lund; " * 4000
    started = time.perf_counter()
    detect(text)
    assert time.perf_counter() - started < 5
