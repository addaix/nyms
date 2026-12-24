"""Particles in capitals, titles in small letters, and two surnames joined by "&" (nyms#187)."""

import pytest

from nyms import Pseudonymiser
from nyms.policy import Policy

each_policy = pytest.mark.parametrize(
    "policy", [Policy.default(), Policy.strict()], ids=lambda p: p.name
)


def _round_trip(text, policy=None):
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=policy)
    out = p.pseudonymise(text).text
    assert p.reidentify(out).text == text
    return out


@each_policy
@pytest.mark.parametrize(
    "name",
    [
        "HANNE MARIE VAN DER ZEE",
        "ANNA MARIA VON DER HEIDE",
        "SOFIE MARIE DE LA COUR",
        "Mary Ann De La Cruz",
        "Hanne Marie Van Der Zee",
    ],
)
@pytest.mark.parametrize("after", ["", " kom.", ", formand", "\nKAREN DAHL"])
def test_two_particles_in_capitals_are_part_of_the_surname(policy, name, after):
    out = _round_trip(name + after, policy)
    assert out == "[PERSON_1]" + after.replace("KAREN DAHL", "[PERSON_2]")


@each_policy
@pytest.mark.parametrize("title", ["fru", "hr.", "hr", "frk.", "dr.", "prof."])
@pytest.mark.parametrize("name", ["Bech", "Zorb Vexholt", "von Lund"])
def test_a_title_in_small_letters_is_a_title(policy, title, name):
    assert _round_trip(f"Jeg talte med {title} {name}.", policy) == (
        f"Jeg talte med {title} [PERSON_1]."
    )


@each_policy
@pytest.mark.parametrize(
    "text",
    [
        "Mødet varer 3 hr. Det er langt.",
        "Han er dr. phil. og bor her.",
        "Det var hans fru. Hun kom.",
    ],
)
def test_a_small_word_that_is_no_title_names_no_one(policy, text):
    assert _round_trip(text, policy) == text


@each_policy
def test_two_surnames_joined_by_an_ampersand_are_treated_alike(policy):
    out = _round_trip("Hansen & Jensen har skrevet.", policy)
    assert out == "[PERSON_1] & [PERSON_2] har skrevet."
    assert (
        _round_trip("Hansen & Søn har skrevet.", policy) == "Hansen & Søn har skrevet."
    )
    out = _round_trip("Hansen & Jensen A/S har skrevet.", policy)
    assert out == "[ORG_1] har skrevet."
