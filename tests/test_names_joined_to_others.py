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


# ------------------------------------------------------------ what a review found


def _all_policies(text, **given):
    for make in (Policy.default, Policy.strict, Policy.narrative, Policy.identifiers):
        p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=make(), **given)
        yield p, p.pseudonymise(text).text


@pytest.mark.parametrize("pair", [("Yıldız", "YILDIZ"), ("Yildiz", "Yıldız")])
def test_a_letter_the_pattern_and_casefold_read_differently(pair):
    known, written = pair
    for _, out in _all_policies(f"von {written} kom", names=[f"Kim von {known}"]):
        assert out.endswith(" kom")


@pytest.mark.parametrize("title", ["Hr.", "Dr."])
def test_the_title_of_the_next_name_is_no_part_of_a_name(title):
    text = f"{title} Peter Holm Jensen van der Vexholt {title} Quorn kom"
    for _, out in _all_policies(text):
        assert "Quorn" not in out and out.endswith(f"{title} [PERSON_2] kom"), out


@pytest.mark.parametrize("word", ["Hr", "Navn", "Kære", "Det", "Han"])
def test_a_word_that_is_never_a_name_ends_a_long_one(word):
    long = "Peter Holm Jensen van der Vexholt"
    for p, _ in _all_policies(f"{long} {word} kom"):
        assert not any(word in r.original.split() for r in p.mapping.records())


def test_the_next_name_is_not_cut_in_two():
    text = "Peter Holm Jensen van der Vexholt Mette Quorn kom"
    for p, out in _all_policies(text):
        assert "Mette Quorn" in {r.original for r in p.mapping.records()}, out


@pytest.mark.parametrize(
    "text",
    [
        "METTE NOK 010190-1234",
        "ANNA SEK 12 34 56 78",
        "ANNA SEK\n12 34 56 78",
        "METTE SEK 12.03.2024",
        "Mette Holm-NOK 010190-1234",
        "METTE NOK 500",
        "METTE NOK 8000 Aarhus",
    ],
)
def test_a_surname_that_is_also_a_currency_is_hidden(text):
    for _, out in _all_policies(text):
        assert "NOK" not in out and "SEK" not in out, out


@pytest.mark.parametrize("currency", ["SEK", "NOK", "GBP", "EUR"])
def test_a_currency_after_a_whole_name_opens_its_amount(policy, currency):
    # Nok and Sek may be the second half of her surname, which then stays hidden
    joined = "[PERSON_1]" if currency in ("NOK", "SEK") else "[PERSON_1]-[AMOUNT_1]"
    assert _run(f"METTE HOLM-{currency} 500", policy).removesuffix(" 500") == joined
    assert _run(f"Mette Holm {currency} 1.500,50", policy) == "[PERSON_1] [AMOUNT_1]"


def _never_a_person(texts, words, **given):
    for make in (Policy.default, Policy.strict, Policy.identifiers):
        p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=make(), **given)
        outs = [p.pseudonymise(t).text for t in texts]
        assert not words & {r.original for r in p.mapping.records()}, outs
        yield outs


def test_particles_alone_are_nobody():
    texts = ["Hr. von Lund 12, 2100 København"]
    list(_never_a_person(texts, {"von"}))
    for name in ("af", "da", "de", "von"):
        texts = [f"ejet {name} Quorndahl Allé 5", f"{name.title()} {name}."]
        known = [f"Mette {name} Quorndahl"]
        for outs in _never_a_person(texts, {name}, names=known):
            assert outs[1] == texts[1]


def test_a_street_named_after_a_person_is_an_address_after_a_town():
    for make in (Policy.default, Policy.strict, Policy.identifiers):
        p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=make())
        out = p.pseudonymise("Nørregade 4, 8000 Aarhus Peter Bangs Vej 73").text
        assert "PERSON" not in out and "Bangs" not in out, out


@pytest.mark.parametrize("word", ["af", "da", "de", "den"])
def test_a_word_of_the_sentence_stays_before_a_known_surname(policy, word):
    p = Pseudonymiser(
        "t",
        store={},
        key=b"k" * 32,
        policy=POLICIES[policy](),
        names=[f"Ib {word} Quorndahl"],
    )
    out = p.pseudonymise(f"skrevet {word} Quorndahl").text
    assert out == f"skrevet {word} [PERSON_1]"


def test_a_company_with_a_known_persons_surname_is_a_company():
    p = Pseudonymiser("t", store={}, key=b"k" * 32, names=["Mette von Quorndahl"])
    assert "[PERSON_1] ApS" not in p.pseudonymise("von Quorndahl ApS").text


def test_a_surname_two_people_share_stands_for_neither():
    names = ["Mette von Quorndahl", "Ib von Quorndahl"]
    p = Pseudonymiser("t", store={}, key=b"k" * 32, names=names)
    p.pseudonymise("hilsen von Quorndahl")
    assert not set(names) & {r.original for r in p.mapping.records()}


@pytest.mark.parametrize("before", ["010190-1234", "tlf. 12345678", "den 12.03.2024"])
@pytest.mark.parametrize("name", ["Zorb Dahl van der Holm", "Zorb van der Holm"])
def test_a_number_before_a_name_is_no_postcode(before, name):
    for _, out in _all_policies(f"{before} {name} kom."):
        assert "Zorb" not in out and "Holm" not in out, out


@pytest.mark.parametrize(
    "text",
    [
        "Mette Holm-NOK 3. marts 1990",
        "HR. HOLM-NOK 5, 2100 København",
        "METTE-NOK 500",
        "METTE HOLM NOK 12 år",
        "METTE HOLM NOK 2 børn",
    ],
)
def test_a_currency_that_opens_no_amount_is_a_surname(text):
    for _, out in _all_policies(text):
        assert (
            "NOK" not in out
            and "HOLM" not in out.upper()
            and "METTE" not in out.upper()
        ), out


@pytest.mark.parametrize(
    "company", ["von Lund ApS", "von Lund GmbH", "van der Holm Byg A/S"]
)
def test_a_company_with_particles_after_a_title_is_no_person(company):
    p = Pseudonymiser("t", store={}, key=b"k" * 32)
    p.pseudonymise(f"Hr. {company} ringede.")
    assert not [r for r in p.mapping.records() if r.entity_type == "PERSON"]


def test_a_company_on_two_lines_with_a_known_surname_is_a_company():
    p = Pseudonymiser("t", store={}, key=b"k" * 32, names=["Mette von Quorndahl"])
    assert "[PERSON_1]" not in p.pseudonymise("von Quorndahl\nApS").text


def test_a_first_name_between_a_town_and_a_listed_name_is_no_town(policy):
    out = _run("4300 Holbæk Zorb Mette Kim O'Brien-Berg", policy)
    assert "Mette" not in out and ("Zorb" not in out or policy == "strict"), out


@pytest.mark.parametrize("number", ["010190", "0101", "01.01"])
def test_a_number_that_opens_with_a_zero_is_no_amount(number):
    for _, out in _all_policies(f"METTE HOLM NOK {number}"):
        assert "NOK" not in out, out


def test_a_double_surname_is_not_the_known_one(policy):
    p = Pseudonymiser(
        "t",
        store={},
        key=b"k" * 32,
        policy=POLICIES[policy](),
        names=["Mette van der Holm"],
    )
    text = "van der Holm-Berg"
    assert p.reidentify(p.pseudonymise(text).text).text == text
