"""The street right after a name with a particle is an address, and the surname stays with the name (nyms#179)."""

import re

import pytest

from nyms import Pseudonymiser
from nyms.policy import Policy

POLICIES = ["default", "strict", "narrative", "identifiers"]


def _run(text, policy, **kwargs):
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)(), **kwargs)
    hidden = p.pseudonymise(text).text
    assert p.reidentify(hidden).text == text
    return hidden, [r.original for r in p.mapping.records()]


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize("particle", ["von", "van", "de", "la", "af", "da", "van der", "de la"])
@pytest.mark.parametrize("street", ["Strandvejen 5", "Vestergade 12", "Strandvejen 5, 4300 Holbæk", "Nørre Allé 4", "Peter Bangs Vej 4"])
def test_the_street_after_a_name_with_a_particle(policy, particle, street):
    name = f"Mette {particle} Lund"
    for before, after in (("", ""), ("Kontakt: ", " i dag."), ("", "\n\nTlf. 23456789")):
        hidden, stored = _run(f"{before}{name} {street}{after}", policy)
        assert hidden.startswith(f"{before}[PERSON_1] [ADDRESS_1]"), hidden
        assert stored[:2] == [name, street], stored


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize(
    "text",
    ["Mette von Holm 2100 København", "Mette von Strandholm 5", "Bo von Lindholm 12 kom", "Mette von Lund 5 kr."],
)
def test_a_surname_that_is_a_street_as_often_stays_hidden(policy, text):
    hidden, _ = _run(text, policy)
    assert not any(w in hidden for w in ("Mette", "Holm", "holm", "Lund")), hidden


@pytest.mark.parametrize("policy", POLICIES)
def test_a_known_name_before_a_word_of_a_firm_comes_back(policy):
    _run("Hr. von Quorndahl Fonden", policy, names=["Hr. von Quorndahl"])
    _run("Hr. von Quorndahl kom. Hr. von Quorndahl Fonden gav.", policy, names=["Hr. von Quorndahl"])


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize("street", ["Strandvejen", "Gammel Kongevej", "Wrixgade"])
@pytest.mark.parametrize("after", ["2100 København", "12. maj 2024", "4 June 2024", "500 kr."])
@pytest.mark.parametrize("name", ["Mette von Lund", "Mette Lund van Lund", "Mette van Lund"])
def test_a_street_without_a_number_stays_hidden(policy, street, after, name):
    if len(name.split()) + len(street.split()) > 5:
        pytest.skip("a name is read up to four words and its particle")
    hidden, _ = _run(f"{name} {street} {after}", policy)
    assert not any(w in hidden for w in [*name.split(), *street.split()] if w[0].isupper()), hidden
    if policy == "strict":
        assert not re.search(r"\d|kr|June|København", re.sub(r"\[[A-Z_]+_\d+\]", "", hidden)), hidden


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize("name", ["Zorb Holm van der Vexholt", "Mette Holm van der Vexholt", "Mette von Vexholt"])
def test_the_street_stays_hidden_when_the_name_comes_again(policy, name):
    hidden, stored = _run(f"{name} Strandvejen 5 og {name} kom", policy)
    assert hidden == "[PERSON_1] [ADDRESS_1] og [PERSON_1] kom"
    assert stored == [name, "Strandvejen 5"]


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize("street", ["Vester Voldgade 4", "Goes Vestergade 5", "Berg Skovvej 5, 4300 Holbæk"])
@pytest.mark.parametrize("name", ["Maj Zorbel de la Quorndahl", "June Holm von der Quorndahl", "Zorb van der Quist"])
def test_no_word_is_left_between_a_name_and_its_street(policy, street, name):
    hidden, _ = _run(f"Kontakt: {name} {street}", policy)
    assert re.fullmatch(r"Kontakt: \[PERSON_1\] \[ADDRESS_1\]", hidden), hidden


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize("street", ["Wrixgade 5\n4300 Holbæk", "Nørre Allé 4, 3. tv", "Vestergade 12B"])
def test_a_longer_name_that_comes_again_leaves_the_street_hidden(policy, street):
    name = "Zorb van der Skovgaard Krogh Quorndahl"
    hidden, _ = _run(f"{name} {street} i dag\n{name} ringede.", policy)
    assert not any(w in hidden for w in (*name.split(), *re.findall(r"[^\W\d_]{3,}", street))), hidden
    assert not re.search(r"\d", re.sub(r"\[[A-Z_]+_\d+\]", "", hidden)), hidden


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize("date", ["3. maj 2024", "12. marts"])
@pytest.mark.parametrize("between", [" ", "\n", ", "])
@pytest.mark.parametrize("address", ["Strandparken 137", "Nørre Allé 12B"])
def test_the_day_of_a_date_is_no_floor(policy, date, between, address):
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)())
    hidden = p.pseudonymise(f"{address}{between}{date}")
    assert hidden.text.startswith(f"[ADDRESS_1]{between}"), hidden.text
    assert p.reidentify(hidden.text).text == f"{address}{between}{date}"
    if policy == "strict":
        assert hidden.text == f"[ADDRESS_1]{between}[DATE_1]"


@pytest.mark.parametrize("floor", ["3. sal", "3. mf", "3. tv", "3."])
def test_a_floor_stays_with_its_address(floor):
    assert _run(f"Vestergade 5, {floor}", "strict")[0] == "[ADDRESS_1]"


@pytest.mark.parametrize("space", ["\u2009", "\xa0", "  "])
def test_the_space_between_a_name_and_the_rest_of_an_address_stays(space):
    name = "Zorb van der Skovgaard Krogh Quorndahl"
    _run(f"{name}{space}Nørre Allé 4\n{name} ringede.", "default")


def _hidden(text, policy="default", **kwargs):
    p = Pseudonymiser(
        "t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)(), **kwargs
    )
    hidden = p.pseudonymise(text).text
    assert p.reidentify(hidden).text == text
    return hidden


@pytest.mark.parametrize("policy", POLICIES)
def test_a_number_alone_is_no_rest_of_an_address(policy):
    text = "Peter Van Der Cour Vestergade 5 kom. Punkt 5: 5 stk."
    assert _hidden(text, policy).endswith("5 kom. Punkt 5: 5 stk.")


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize("name", ["Mette von Lund ", "Mette Lund, "])
def test_an_address_that_runs_into_the_name_below_keeps_its_street(policy, name):
    text = f"{name}Vestergade 5, 4300\nChristian von den Berg Wrixum ringede."
    hidden = _hidden(text, policy)
    assert "Vestergade" not in hidden and "4300" not in hidden, hidden
    assert "Christian" not in hidden and "Wrixum" not in hidden, hidden


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize(
    "text",
    [
        "Marie da Silva Lund Vester Voldgade 2100 København",
        "Marie af Lund Berg Vester Voldgade 12. maj 2024",
    ],
)
def test_a_street_of_two_words_without_a_house_number_stays_whole(policy, text):
    assert "Voldgade" not in _hidden(text, policy)


@pytest.mark.parametrize("policy", POLICIES)
def test_the_name_before_a_street_of_two_words_keeps_its_last_word(policy):
    name = "Maj Juni van Krogh Quorndahl"
    hidden = _hidden(f"Hr. {name} Nørre Allé 4\n{name} ringede.", policy)
    assert "Quorndahl" not in hidden and "Krogh" not in hidden, hidden


def test_the_rest_of_a_weak_address_replaces_no_stronger_find():
    from nyms.spans import Span, resolve_overlaps

    text = "Holm Vexholt, c/o Quill Zorbel, Vej 5, Zorbel & Quill ApS"
    at = text.index
    spans = [
        Span(0, 12, "PERSON", "Holm Vexholt", 1.0, "known"),
        Span(5, len(text), "ADDRESS", text[5:], 0.3, "mine"),
        Span(at("Quill"), at(", Vej"), "PERSON", "Quill Zorbel", 0.9, "sure"),
        Span(at("Zorbel &"), len(text), "ORG", "Zorbel & Quill ApS", 0.9, "sure"),
    ]
    kept = {s.text for s in resolve_overlaps(spans)}
    assert {"Holm Vexholt", "Quill Zorbel", "Zorbel & Quill ApS"} <= kept


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize("particle", ["af", "da"])
def test_a_name_over_two_lines_leaves_the_house_number_hidden(policy, particle):
    hidden = _hidden(f"May Jan\n{particle} Vexholt Vester Voldgade 117", policy)
    assert "117" not in hidden and "Voldgade" not in hidden, hidden


MONTH_NAMES = ["April", "June", "Maj"]


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize("first", MONTH_NAMES)
@pytest.mark.parametrize("surname", ["Hansen", "Berg", "Vexholt"])
@pytest.mark.parametrize("street", ["Vestergade 5", "Strandvejen 21\n4300 Holbæk"])
def test_a_first_name_that_is_a_month_above_its_street(policy, first, surname, street):
    name = f"{first} van der {surname}"
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)())
    hidden = p.pseudonymise(f"{name}\n{street}\n\n{surname} ringede.").text
    assert hidden.startswith("[PERSON_1]\n[ADDRESS_1]"), hidden
    assert hidden.endswith("[PERSON_1] ringede."), hidden
    later = f"The meeting in {first} 2024 was moved."
    assert p.pseudonymise(later).text == later


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize("first", MONTH_NAMES)
def test_a_month_before_a_firm_is_not_stored_as_a_person(policy, first):
    _, stored = _run(f"{first} van der Quist ApS", policy)
    assert first not in stored


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize("name", ["Hanne da Silva", "Hanne af Lund"])
@pytest.mark.parametrize("street", ["Nørre Allé", "Park Allé", "Bredgade", "Peter Bangs Vej"])
@pytest.mark.parametrize("after", ["2200 København N", "8000 Aarhus C", "12. maj 2024", "500 kr."])
def test_a_street_after_da_or_af_without_a_house_number(policy, name, street, after):
    hidden, stored = _run(f"{name} {street} {after}", policy)
    assert hidden.startswith("[PERSON_1] [ADDRESS_1] "), hidden
    assert stored[:2] == [name, street], stored
    alone, _ = _run(f"Sted: {after}", policy)
    # the number and what follows it are read as they are without the street
    assert re.sub(r"\d", "0", hidden[23:]) == re.sub(r"\d", "0", alone[6:]), hidden


@pytest.mark.parametrize("policy", POLICIES)
def test_the_street_after_a_name_that_comes_again_ends_at_the_postcode(policy):
    name = "June Nielsen van den Lund"
    hidden, _ = _run(f"{name} Gammel Kongevej 2200 København N og {name} kom.", policy)
    assert "Kongevej" not in hidden and "Lund" not in hidden, hidden


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize(
    "text",
    [
        "- Zorbine Jonas van der Skov\nLyngby Hovedgade 4, 8000 Aarhus C",
        "Dronning Olgas Vej 21 4300 Holbæk Karen van den Jensen\nDronning Olgas Vej 21 4300 Holbæk",
    ],
)
def test_a_word_before_a_listed_name_leaves_the_name_whole_above_its_street(policy, text):
    hidden, _ = _run(text, policy)
    assert not re.search(r"van|Skov|Jensen", hidden), hidden
    assert re.search(r"\]\n\[ADDRESS_\d\]", hidden), hidden


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize("name", ["Mette van der Lund", "Mette von Lund", "Maj van der Nielsen", "J. van den Silva"])
@pytest.mark.parametrize("street", ["Dalgas Boulevard", "Strandvejen", "Sankt Peders Stræde"])
@pytest.mark.parametrize("after", ["2000 Frederiksberg", "12. maj 2024", "500 kr."])
def test_a_surname_before_a_street_without_a_house_number(policy, name, street, after):
    surname = name.split()[-1]
    hidden, stored = _run(f"{name}\t{street} {after}\n\n{surname} ringede i går.", policy)
    assert hidden.startswith("[PERSON_1]\t[ADDRESS_1] "), hidden
    assert stored[:2] == [name, street], stored
    assert surname not in hidden, hidden


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize("street", ["Ny Vestergade", "Nørre Allé", "Strandvejen"])
@pytest.mark.parametrize("after", ["500 kr.", "2100 København", "12. maj 2024"])
def test_a_street_without_a_number_after_a_name_that_comes_again(policy, street, after):
    name = "Zorb de la Wrixum Berg"
    hidden, _ = _run(f"Kontakt: {name}\t{street} {after} og {name} kom.", policy)
    assert not any(w in hidden for w in [*street.split(), "Wrixum", "Berg"]), hidden
