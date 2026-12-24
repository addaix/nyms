"""Names with a currency, a number, a town or another name right beside them (nyms#179).
Synthetic text, invented names."""

import pytest

from nyms import Policy, Pseudonymiser

POLICIES = {"default": Policy.default, "strict": Policy.strict}


@pytest.fixture(params=sorted(POLICIES))
def policy(request):
    return request.param


def _run(text, policy, *, before=(), names=()):
    """The pseudonymised *text*, checked to come back exactly."""
    p = Pseudonymiser(
        "t", store={}, key=b"k" * 32, policy=POLICIES[policy](), names=names
    )
    for earlier in before:
        p.pseudonymise(earlier)
    out = p.pseudonymise(text).text
    assert p.reidentify(out).text == text, out
    return out


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Mette Holm-EUR 12,50", "[PERSON_1]-[AMOUNT_1]"),
        ("Mette Holm-DKK 500", "[PERSON_1]-[AMOUNT_1]"),
        ("METTE HOLM-DKK500", "[PERSON_1]-[AMOUNT_1]"),
        ("Hr. Holm-CHF 12,50", "Hr. [PERSON_1]-[AMOUNT_1]"),
        ("Mette Holm EUR 12,50", "[PERSON_1] [AMOUNT_1]"),
        ("Mette Holm - EUR 12,50", "[PERSON_1] - [AMOUNT_1]"),
    ],
)
def test_a_name_ends_before_the_amount_beside_it(policy, text, expected):
    assert _run(text, policy) == expected


def test_a_currency_without_a_number_stays_in_the_name(policy):
    assert "Eur" not in _run("Mette Holm-Eur kom", policy)
    assert "USD" not in _run("METTE HOLM-USD KOM", policy)


def test_a_name_with_a_particle_beside_a_number_comes_back_as_it_was():
    out = _run("Bager von Lund260265-1453", "strict")
    assert out == "Bager [PERSON_1][CPR_1]"


@pytest.mark.parametrize("particle", ["von", "van der", "de la"])
def test_a_known_surname_takes_its_particles_with_it(policy, particle):
    known = [f"Mette {particle} Quorndahl kom."]
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=POLICIES[policy]())
    p.pseudonymise(known[0])
    out = p.pseudonymise(f"Vi talte med {particle} Quorndahls mor.").text
    assert out == "Vi talte med [PERSON_1]s mor."


@pytest.mark.parametrize(
    "title", ["Hr.", "Fru", "Dr.", "advokat", "Advokat", "Direktør"]
)
@pytest.mark.parametrize("name", ["van der Holm", "von Quorndahl", "de la Cour"])
def test_a_title_before_a_surname_with_particles(policy, title, name):
    assert _run(f"{title} {name} ringede.", policy) == f"{title} [PERSON_1] ringede."


def test_a_trade_is_not_kept_with_the_surname(policy):
    out = _run("Advokat van der Holm. Hr. van der Holm", policy)
    assert out == "Advokat [PERSON_1]. Hr. [PERSON_1]"


@pytest.mark.parametrize(
    "name",
    [
        "Mette Holm",
        "Mette van der Holm",
        "Mette von Trimbolt",
        "Zorb van der Vexholt",
        "Anne Marie Quorndahl",
    ],
)
def test_a_town_ends_before_the_name_after_it(name):
    assert _run(f"8000 Aarhus {name}", "default") == "8000 Aarhus [PERSON_1]"
    assert _run(f"8000 Aarhus {name}", "strict") == "[POSTCODE_CITY_1] [PERSON_1]"
    text = f"Nørregade 4, 8000 Aarhus {name} ringede."
    assert _run(text, "strict") == "[ADDRESS_1] [PERSON_1] ringede."


@pytest.mark.parametrize(
    "town", ["2800 Kongens Lyngby", "4800 Nykøbing Falster", "4060 Kirke Såby"]
)
def test_a_town_of_two_words_is_whole(town):
    assert _run(town, "strict") == "[POSTCODE_CITY_1]"
    assert _run(f"{town} Mette Holm", "strict") == "[POSTCODE_CITY_1] [PERSON_1]"


@pytest.mark.parametrize(
    "name",
    [
        "Peter Holm Jensen van der Vexholt Krone",
        "Mette Marie Holm de la Cour Quorndahl",
    ],
)
def test_the_word_after_a_long_surname_with_two_particles_is_hidden(policy, name):
    assert _run(name, policy) == "[PERSON_1]"


@pytest.mark.parametrize("gap", [" ", "\n"])
def test_a_long_surname_never_takes_the_next_name_apart(policy, gap):
    text = f"Peter Holm Jensen van der Vexholt{gap}Lone June Quorndahl kom."
    out = _run(text, policy)
    assert not any(w in out for w in ("Vexholt", "Lone", "June", "Quorndahl")), out


def test_a_surname_with_two_particles_before_a_number_is_no_street(policy):
    text = "Navn: Anne van der Lund 12"
    for given in ({}, {"before": ["Anne von Lund"]}, {"names": ["Anne von Lund"]}):
        out = _run(text, policy, **given)
        assert out.startswith("Navn: [PERSON_") and out.endswith("] 12"), out


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Anne van der Holm Lund 12, 2100 København", "ADDRESS"),
        ("Bor på Lund 12", "ADDRESS"),
        ("Anne van der Strandvejen 12", "ADDRESS"),
    ],
)
def test_a_street_beside_a_name_is_still_one(policy, text, expected):
    assert expected in _run(text, policy)
