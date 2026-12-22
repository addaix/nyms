"""A name whose words also stand beside it, above an address or in a hyphenated word: no part
of it stays in clear later, and each text comes back as it was (nyms#118, nyms#121)."""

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


def _clear(outs, *words):
    return [w for w in words for out in outs if re.search(rf"\\b{w}", out)]


@POLICIES
@pytest.mark.parametrize(
    "text, words",
    [
        ("Peter Smed Jensen\nVej 1\n\nKære Smed Jensen,", ["Peter", "Smed", "Jensen"]),
        (
            "Til:\nPeter Smed Jensen\nVestergade 12, 8000 Aarhus C\n\nKære Smed Jensen,",
            ["Peter", "Smed", "Jensen", "Vestergade", "Aarhus"],
        ),
        # an unlisted first name, and one that is a month too
        ("Zorbeth Quorndal\nVej 1\n\nKære Zorbeth Quorndal,", ["Zorbeth", "Quorndal"]),
        ("Til: Zorb Quorndal\nVej 1\n\nHej Zorb Quorndal!", ["Zorb", "Quorndal"]),
        ("Jan Vexholt\nVej 1\n\nKære Jan Vexholt,", ["Vexholt"]),
        (
            "Anne-Marie Vexholt\nVestergade 2\n\nAnne-Marie Vexholt ringede.",
            ["Anne", "Vexholt"],
        ),
    ],
)
def test_the_name_above_an_address_is_known_after_it(text, words, policy):
    assert not _clear(_run([text], policy=policy), *words, "Vej")


@pytest.mark.parametrize(
    "text",
    [
        "Bilag Kontrakt\nVej 1",  # a heading
        "Advokat\nVestergade 12",  # one word
        "Han flyttede til Store Kongens\nGade 4",  # a street over two lines
        "Mødet flyttes til Peter Bangs\nVej 10, 2000 Frederiksberg",
        "Christian Winthers\nVej 3",
        # a company, an association or a heading: nothing says it is a person
        "Ejerforeningen Solgården\nVestergade 12\n8000 Aarhus C",
        "Grand Hotel\nVestergade 12",
        "Main Office\nVestergade 12",
        "Ny Adresse\nVestergade 12",
        "Nørregade 4",
    ],
)
def test_an_address_with_no_name_above_it_stays_one(text):
    out = Pseudonymiser("t", store={}, key=b"k" * 32).pseudonymise(text)
    assert [s.entity_type for s in out.replaced] == ["ADDRESS"]


@POLICIES
def test_the_parts_of_a_hyphenated_name_are_not_left_in_clear(policy):
    texts = ["Peter Smed-Jensen kom.", "Smed Jensen ringede.", "Jensen ringede."]
    assert not _clear(_run(texts, policy=policy), "Peter", "Smed", "Jensen")


@POLICIES
@pytest.mark.parametrize(
    "texts",
    [
        ["Ib Smed-Jensen og Peter Smed-Jensen kom.", "Vi ringede til Smed-Jensen."],
        ["Ib Smed-Jensen og Peter Smed-Jensen kom.", "Vi så Smed-Jensens bil i går."],
    ],
)
def test_a_hyphenated_surname_stays_whole(texts, policy):
    outs = _run(texts, policy=policy)
    assert re.search(r"(?<!-)\[PERSON_\d+\]", outs[1]) and not _clear(
        outs, "Smed", "Jensen"
    )


@POLICIES
def test_the_genitive_of_one_persons_hyphenated_surname_is_that_person(policy):
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)())
    token = p.pseudonymise("Ib Smed-Jensen kom.").text.split()[0]
    out = p.pseudonymise("Vi ringede til Smed-Jensens bror i går.").text
    assert out == f"Vi ringede til {token}s bror i går."


def test_a_part_of_a_hyphenated_name_is_not_taken_for_its_person():
    outs = _run(["Anne-Marie Vexholt kom.", "Marie ringede."])
    assert outs[1].split()[0] != outs[0].split()[0]


@POLICIES
@pytest.mark.parametrize(
    "texts",
    [
        ["Vi så Hr. Smed Hansen. Senere Smed Smed Hansen."],
        ["Rasmus Vexholt kom.", "Vexholt Rasmus Vexholt kom."],
        ["Rasmus Vexholt kom.", "Rasmus  Rasmus Vexholt kom."],
        ["Familien von Quorndal kom.", "Quorndal von Quorndal kom."],
    ],
)
def test_a_name_part_right_before_its_own_full_name_is_not_doubled(texts, policy):
    assert not _clear(
        _run(texts, policy=policy), "Smed", "Hansen", "Vexholt", "Quorndal"
    )


def test_an_unknown_double_surname_that_opens_with_a_trade_is_not_cut():
    """A cut one ("Bager-[PERSON_1]") would leave its first word in clear from then on."""
    outs = _run(["Vi ringede til Bager-Lund i går.", "Price Bager-Lund kom."])
    assert not re.search(r"-\[PERSON", " ".join(outs)), outs
