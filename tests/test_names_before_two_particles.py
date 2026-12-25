"""A name whose surname has two particles is read from its own first word (nyms#179)."""

import pytest

from nyms import Pseudonymiser
from nyms.policy import Policy

POLICIES = pytest.mark.parametrize("policy", ["default", "strict", "narrative", "identifiers"])


def _hidden(text, policy):
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)())
    hidden = p.pseudonymise(text).text
    assert p.reidentify(hidden).text == text
    return hidden


@POLICIES
@pytest.mark.parametrize("name", ["Zorb van der Vexholt", "Zorb Holm de la Vexholt", "June Berg van der Vexholt", "Zerlinda H. van der Vexholt", "June H. van der Vexholt"])
@pytest.mark.parametrize("before", ["Kære ", "Hilsen ", "The ", "Monday ", "Faktura til ", "Bilag. "])
def test_a_word_that_opens_no_name_stays_and_the_name_goes(policy, name, before):
    assert _hidden(f"{before}{name} kom.", policy) == f"{before}[PERSON_1] kom."


@POLICIES
@pytest.mark.parametrize("first", ["April", "June", "Maj"])
def test_a_first_name_that_is_a_month_too(policy, first):
    assert _hidden(f"{first} van der Vexholt", policy) == "[PERSON_1]"
    assert _hidden(f"{first} Holm van der Vexholt kom", policy) == "[PERSON_1] kom"
    out = _hidden(f"Zorb van der Vexholt Zorb van der Vexholt {first} Berg Sofie de la Cour Jensen", policy)
    assert not any(w in out for w in (first, "Berg", "Sofie", "Jensen", "Vexholt")), out


@pytest.mark.parametrize("day", ["12. ", "12 ", "den 3. "])
def test_the_month_of_a_date_stays_with_the_date(day):
    out = _hidden(f"{day}April Zorb van der Vexholt kom", "default")
    assert out == f"{day}April [PERSON_1] kom"


@POLICIES
@pytest.mark.parametrize("name", ["Maj-Britt van der Vexholt", "Maj-Britt Holm van der Vexholt", "June-Marie van der Vexholt", "Bank-Zorb van der Vexholt", "I.H. van der Vexholt"])
@pytest.mark.parametrize("after", [" DKK 500", " Det gik", " Bilag 3", " kom"])
def test_a_first_name_with_a_hyphen_or_initials(policy, name, after):
    out = _hidden(name + after, policy)
    assert out.startswith("[PERSON_1]") and not any(w in out for w in name.split()), out


@POLICIES
@pytest.mark.parametrize("first", ["April", "June", "Maj", "Maj-Britt"])
@pytest.mark.parametrize("between", ["\n", ". ", ".\n", "\r\n", " og "])
def test_a_name_twice_with_a_street_between(policy, first, between):
    name = f"{first} Holm van der Vexholt"
    out = _hidden(f"{name} Strandvejen 5{between}{name} kom", policy)
    assert not any(w in out for w in ("Holm", "Vexholt", "Strandvejen", "5")), out


@pytest.mark.parametrize("before", ["In April ", "since June ", "Until April ", "12.April ", "12.  April ", "den 3.\tApril "])
def test_a_month_of_a_sentence_is_no_first_name(before):
    text = f"{before}Zorb Holm van der Vexholt came. Zorb Holm van der Vexholt left."
    assert _hidden(text, "default") == f"{before}[PERSON_1] came. [PERSON_1] left."


@POLICIES
@pytest.mark.parametrize("first", ["April", "June", "Maj"])
@pytest.mark.parametrize(
    "rest",
    ["Sofie van den Bech", "Sofie Holm van der Bech kom", "Karl-Emil von der Nielsen\tLille Torv 5, 8000 Aarhus C"],
)
def test_a_month_before_a_name_is_the_month_in_a_later_text(policy, first, rest):
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)())
    p.pseudonymise(f"Kontakt: {first} {rest}")
    assert first not in [r.original for r in p.mapping.records()]
    later = f"In {first} 2024. {first} was cold."
    assert p.pseudonymise(later).text == later
