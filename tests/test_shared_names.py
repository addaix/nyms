"""A word several known people share ("Jensen") stands for itself: it is never left in clear
because nobody can say whose it is, and it comes back as it was (nyms#119, nyms#122)."""

import re

import pytest

from nyms import Pseudonymiser
from nyms.policy import Policy

POLICIES = pytest.mark.parametrize("policy", ["default", "strict"])


def _run(texts, *, policy="default", names=()):
    """The outputs of *texts*, in one project; each comes back exactly."""
    p = Pseudonymiser(
        "t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)(), names=names
    )
    outs = []
    for text in texts:
        out = p.pseudonymise(text).text
        assert p.reidentify(out).text == text, out
        outs.append(out)
    return outs


@POLICIES
@pytest.mark.parametrize(
    "texts, word",
    [
        (["Rasmus Jensen kom.", "Mette Jensen kom.", "Jensen ringede."], "Jensen"),
        # one person written two ways
        (
            [
                "Rasmus Ølgaard Thorsen kom.",
                "Rasmus Thorsen kom.",
                "Thorsen ringede. THORSEN skrev i Thorsens navn.",
            ],
            "Thorsen",
        ),
        # a tail that opens with a trade word is known beside the full name
        (
            [
                "Peter Smed Jensen kom.",
                "Mette Jensen kom.",
                "Smed Jensen ringede.",
                "Jensen ringede.",
            ],
            "Jensen",
        ),
        (["Rasmus Jensen og Mette Jensen kom. Jensen ringede."], "Jensen"),
    ],
)
def test_a_surname_two_known_people_share_is_replaced_alone(texts, word, policy):
    for out in _run(texts, policy=policy):
        assert not re.search(rf"(?i)\b{word}", out), out


def test_a_genitive_beside_the_capitals_form_is_replaced():
    (out,) = _run(
        ["Først Zorbeth Vexholt. Så VEXHOLT og Vexholts bil."], policy="strict"
    )
    assert "vexholt" not in out.casefold(), out


@POLICIES
def test_a_declared_party_and_a_namesake_in_the_same_text(policy):
    """Pass 1 reads "Quorndal" as the declared party; the text then names another one."""
    (out,) = _run(
        ["Først Quorndal. Dernæst Mette Quorndal."],
        policy=policy,
        names=["Rasmus Quorndal"],
    )
    assert "Quorndal" not in out


def test_a_word_only_one_known_person_has_still_stands_for_that_person():
    p = Pseudonymiser("t", store={}, key=b"k" * 32)
    token = p.pseudonymise("Rasmus Thorsen kom.").text.split()[0]
    assert p.pseudonymise("Thorsen ringede.").text == f"{token} ringede."


def test_shared_components_leaves_out_what_is_no_name():
    from nyms.detect import shared_components

    names = ["Bo Holm CEO", "Mette von Holm CEO", "Ea HOLM"]
    assert shared_components(names) == {"holm": "Holm"}
    assert shared_components(["Rasmus Jensen"]) == {}
