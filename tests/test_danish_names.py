"""The Danish surname gazetteer and lone-surname detector (addaix/nyms#5)."""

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
    # "Due" and "Hvid" are surnames, but here they are an English and a Danish word
    assert _people("Due to the delay, nothing happened.") == [("Due", 0.4)]
    assert _people("Hvid maling er bedst.") == [("Hvid", 0.4)]


def test_lower_case_danish_titles_announce_a_name():
    assert ("Nielsen", 0.9) in _people("Mødet med fru Nielsen er flyttet.")
    assert ("Jensen", 0.9) in _people("Kontakt hr. Jensen.")


def test_the_middle_name_tradition_stays_one_name():
    assert _people("Hun hedder Mette Holm Jensen.") == [("Mette Holm Jensen", 0.9)]


def test_lower_case_words_and_hyphens_are_not_surnames():
    d = surname_detector(["Skov", "Møller"])
    assert [s.text for s in d("en tur i skov og Møller-Christensen kom.")] == []
