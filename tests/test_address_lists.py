"""A list of addresses, one on each line: every line is an address of its own."""

import itertools
import re

import pytest

from nyms import Pseudonymiser
from nyms.policy import Policy

STREETS = ("Vestergade 5", "Søndergade 7", "Nørregade 9B", "Lille Torvegade 11, 2. th", "Gammel Kongevej 11")
TOWNS = {
    "town": ("4300 Holbæk", "4300 Holbæk", "8000 Aarhus C", "4800 Nykøbing F", "4180 Sorø"),
    "digits": ("4300", "4300", "8000", "4800", "4180"),
}


def _hidden(text, policy):
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)())
    hidden = p.pseudonymise(text).text
    assert p.reidentify(hidden).text == text
    return hidden


@pytest.mark.parametrize("policy", ["default", "strict"])
@pytest.mark.parametrize("end", ["\n", "\r\n"])
@pytest.mark.parametrize("kind", list(TOWNS))
@pytest.mark.parametrize("n", [2, 3, 4])
def test_each_line_of_a_list_is_an_address(policy, end, kind, n):
    for order in itertools.permutations(range(4), n):  # Gammel Kongevej: in the mixed lists below
        lines = [f"{STREETS[i]}, {TOWNS[kind][i]}" for i in order]
        hidden = _hidden(end.join(lines), policy).split(end)
        assert len(hidden) == n, (lines, hidden)
        assert all(line.startswith("[ADDRESS_") and line.endswith("]") for line in hidden), (lines, hidden)


@pytest.mark.parametrize("policy", ["default", "strict"])
@pytest.mark.parametrize("comma", [", ", "\n"])
def test_a_list_may_mix_lines_with_and_without_a_town(policy, comma):
    for kinds in itertools.product(TOWNS, repeat=3):
        for order in itertools.permutations(range(5), 3):
            lines = [f"{STREETS[i]}{comma}{TOWNS[k][i]}" for i, k in zip(order, kinds)]
            hidden = _hidden("\n".join(lines), policy)
            assert not re.search(r"\d", re.sub(r"_\d+\]", "", hidden)), (lines, hidden)


@pytest.mark.parametrize("policy", ["default", "strict"])
def test_a_line_below_that_is_no_address_stays(policy):
    hidden = _hidden("Vestergade 5, 4300 Holbæk\nmødet begynder kl. 10", policy)
    assert hidden.endswith("\nmødet begynder kl. 10")


def test_a_district_letter_goes_with_its_town():
    assert _hidden("Bor i 4800 Nykøbing F.", "strict") == "Bor i [POSTCODE_CITY_1]."


@pytest.mark.parametrize("policy", ["default", "strict", "narrative"])
@pytest.mark.parametrize("eol", ["\n", "\r\n"])
@pytest.mark.parametrize("between", ["Mette Holm", "Lars Vexholt", "Navn", "Kontor", "Kære Mette", "Quill"])
@pytest.mark.parametrize("post", [", 4300", "\n4300", ", 4300 Holbæk", "\n4300 Holbæk", " 4300"])
def test_a_line_between_two_addresses(policy, eol, between, post):
    text = f"Vestergade 5{post}\n{between}\nSkovvej 8{post}\n".replace("\n", eol)
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)())
    hidden = p.pseudonymise(text).text
    assert p.reidentify(hidden).text == text
    assert not any(w in hidden for w in ("Vestergade", "Skovvej", " 5", " 8", "4300")), hidden


@pytest.mark.parametrize("policy", ["default", "strict", "narrative"])
@pytest.mark.parametrize("name", ["Jens Skov", "Fru Vexholt", "Lars Holm"])
def test_a_name_below_a_town_of_two_words(policy, name):
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)())
    text = f"Lindholm 184b, 7824 Kongens Lyngby\n{name}\nSkovvej 8, 5571 Aarhus C"
    hidden = p.pseudonymise(text).text
    assert hidden.endswith("[PERSON_1]\n[ADDRESS_2]"), hidden
    assert p.reidentify(hidden).text == text


@pytest.mark.parametrize("policy", ["default", "strict", "narrative"])
@pytest.mark.parametrize("post", [", 4300", "\n4300", ", 4300 Kongens Lyngby"])
def test_a_table_of_names_and_addresses(policy, post):
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)())
    names = ("Peter", "Fru Vexholt", "Lars Vexholt", "Åse Lund")
    text = "\n".join(f"{n}\t{s}{post}" for n, s in zip(names, STREETS[1:]))
    hidden = p.pseudonymise(text).text
    assert not re.search(r"\d", re.sub(r"\[[A-Z_]+_\d+\]", "", hidden)), hidden
    assert p.reidentify(hidden).text == text


@pytest.mark.parametrize("policy", ["default", "strict", "narrative"])
def test_two_addresses_on_one_line(policy):
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)())
    text = "Lille Torvegade 60, 2. th Vestergade 33B, 4600 Køge\nNørregade 85A 8000 Aarhus C"
    assert p.pseudonymise(text).text == "[ADDRESS_1] [ADDRESS_2]\n[ADDRESS_3]"


@pytest.mark.parametrize("policy", ["default", "strict", "narrative"])
@pytest.mark.parametrize("name", ["Mette Holm", "Bo Lund", "Lars Vexholt"])
def test_a_phone_in_two_halves_below_a_name_is_no_address(policy, name):
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)())
    surname = name.split()[-1]
    text = f"Kontakt: {name}\n4684 9946\n\n{surname} har ringet. {surname} betaler."
    result = p.pseudonymise(text)
    assert surname not in result.text and "9946" not in result.text, result.text
    assert p.reidentify(result.text).text == text


@pytest.mark.parametrize("policy", ["default", "strict", "narrative"])
@pytest.mark.parametrize("name", ["Quill", "Navn", "Butik"])
@pytest.mark.parametrize("street", ["Skovvej 8", "Holm 8", "Lindholm 184b"])
def test_a_long_town_takes_no_address_from_the_list(policy, name, street):
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)())
    text = f"Mette Holm\n{street}\n4493 Vexby\n{name}\nVestergade 5\n7833 Aarhus C\nLars Vexholt"
    hidden = p.pseudonymise(text).text
    assert not re.search(r"\d|Vexby|gade", re.sub(r"\[[A-Z_]+_\d+\]", "", hidden)), hidden
    assert p.reidentify(hidden).text == text


@pytest.mark.parametrize("number", ["2024", "5000 kr."])
def test_a_year_or_an_amount_after_a_street_is_no_postcode(number):
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=Policy.narrative())
    assert p.pseudonymise(f"Vestergade 5 {number}").text == f"[ADDRESS_1] {number}"
