"""Names read from their place, a label or the close of a letter (nyms#106, nyms#123), and
names and towns that end above a greeting or a job (nyms#159). Synthetic text only."""

import re

import pytest

from nyms import Policy, Pseudonymiser
from nyms.labelled import LabelledNames


def _ps(policy=None, records=()):
    store = {r.surrogate: r.to_dict() for r in records}
    return Pseudonymiser("t", store=store, key=b"k" * 32, policy=policy or Policy())


def _round_trip(text, *, policy=None):
    """The pseudonymised text, and what another process makes of it with the same mapping."""
    ps = _ps(policy)
    out = ps.pseudonymise(text).text
    return out, _ps(policy, ps.mapping.records()).reidentify(out).text


@pytest.mark.parametrize(
    "text",
    [
        "Navn: Zerlinda Markovitz",
        "**Name:** Zerlinda Markovitz",
        "Name: Zerlinda B. Markovitz",
        "Name: Zerlinda van der Markovitz",
        "Kontaktperson:\tZerlinda Markovitz\nTlf: 12 34 56 78",
        "- Deltager: Zerlinda Markovitz",
        "Navn: Zerlinda Markovitz (formand)",
        "Med venlig hilsen\nZerlinda Markovitz\nAdvokat",
        "Best regards,\n\nZerlinda Markovitz",
        "Mvh. Zerlinda Markovitz",
        "Thanks! Zerlinda Markovitz",
        "Hilsen\nZerlinda Markovitz\nTlf. 12 34 56 78",
        "Deltagere:\nAda Holm, formand\nZerlinda Markovitz, Quilla Brovgaard",
        "Deltagere: Ada Holm, Zerlinda Markovitz og Quilla Brovgaard",
        "Attendees:\n1. Ada Holm\n2) Zerlinda Markovitz\n\nAgenda",
        "Navn:\nZerlinda Markovitz\nAcme ApS",
    ],
)
def test_an_unknown_name_after_a_label_or_a_sign_off_is_pseudonymised(text):
    out, back = _round_trip(text)
    assert not re.search("Zerlinda|Markovitz|Quilla|Brovgaard|Ada|Holm", out), out
    assert back == text


def test_a_name_read_from_its_place_is_known_from_then_on():
    ps = _ps()
    ps.pseudonymise("Navn: Zerlinda Markovitz")
    assert "Markovitz" not in ps.pseudonymise("Vi talte med Markovitz i går.").text


@pytest.mark.parametrize(
    "text",
    [
        "Emne: Vigtig Besked\nHej",
        "Til: Kunden Service",
        "Name: Not Applicable",
        "Navn: Ikke Oplyst",
        "Navn: Ikke Udfyldt",
        "Navn: Fornavn Efternavn",
        "Name: See Attached",
        "Signed by: Managing Director",
        "Signed by: Both Parties",
        "Attendees:\nMarketing Lead\nSales Director",
        "Deltagere:\nHele Bestyrelsen",
        "Kontaktperson: Kundeservice Teamet",
        "Kontaktperson: Nordisk Fjernvarme ApS",
        "Navn: Zerlinda",
        "Thanks. Action Items",
        "Best\nPractice Guide",
        "Thanks\n\nSee Attached\nAcme ApS",
        "Med venlig hilsen\n\n\n\n\nZerlinda Markovitz",
        "Navn: Grøn Bølge\n\nEn grøn bølge er ikke en person.",
        "Navn: Zerlinda Markovitz er ikke her",
    ],
)
def test_a_form_word_a_role_or_a_firm_is_no_name(text):
    assert LabelledNames()(text) == []


@pytest.mark.parametrize(
    ("text", "out"),
    [
        # nyms#123: the reading of another detector stands, whole
        ("Mvh.\nAnne Holm\nOlek\nBent Hansen", "Mvh.\n[PERSON_1]\n[PERSON_2]"),
        (
            "Mvh.\nAnne Holm\nTlf 12345678\nTlf igen",
            "Mvh.\n[PERSON_1]\nTlf [PHONE_1]\nTlf igen",
        ),
        ("Thanks\n\nSee Attached\nAcme ApS", "Thanks\n\n[ORG_1]"),
        # nyms#159
        (
            "Jens Brummer\nPeter Bangs Vej 41, 8800 Viborg\nKære Jens Brummer\nTak for sidst.",
            "[PERSON_1]\n[ADDRESS_1]\nKære [PERSON_1]\nTak for sidst.",
        ),
        (
            "Ole Holm Jensen Partner\nPartner ringede.",
            "[PERSON_1] Partner\nPartner ringede.",
        ),
        (
            "Jens Dahl, Anne Holm Konsulent\nVestergade 12\nKonsulent ringede.",
            "[PERSON_1], [PERSON_2] Konsulent\n[ADDRESS_1]\nKonsulent ringede.",
        ),
        (
            "4300 Rønde\nBo Holm\nTak for sidst.",
            "[POSTCODE_CITY_1]\n[PERSON_1]\nTak for sidst.",
        ),
    ],
)
def test_a_name_ends_where_the_next_line_says_something_else(text, out):
    assert _round_trip(text) == (out, text)


def test_a_known_name_over_a_line_break_is_that_person():
    # nyms#159: "Bo" and "Smith" were two
    ps = _ps()
    text = "Bo Smith\nAdvokat\n\nSagen mod Bo\nSmith er slut."
    r = ps.pseudonymise(text)
    assert r.text == "[PERSON_1]\nAdvokat\n\nSagen mod [PERSON_1] er slut."
    assert ps.reidentify(r.text).text == text


@pytest.mark.parametrize("name", ["Anne Jensen", "Peter Jensen"])
def test_a_line_that_ends_a_known_name_keeps_the_round_trip(name):
    text = f"{name} kom i går.\n\nNavn: Anne Holm\nJensen"
    out, back = _round_trip(text)
    assert back == text and "Jensen" not in out


def test_a_declared_name_that_is_a_job_stays_a_name():
    ps = Pseudonymiser("t", store={}, key=b"k" * 32, names=["Kim Konsulent"])
    assert "Konsulent" not in ps.pseudonymise("Kim Konsulent kom. Konsulent gik.").text


@pytest.mark.parametrize(
    ("name", "text", "out"),
    [
        (
            "Ottokar Trimbolt",
            "Med venlig hilsen\nOttokar Trimbolt\nCEO\nNordisk Byg A/S\n\nNordisk er lukket.",
            "Med venlig hilsen\n[PERSON_1]\nCEO\n[ORG_1]\n\nNordisk er lukket.",
        ),
        (
            "Ulla Krogh",
            "Vh\nUlla\nKrogh\nProjektleder\nAarhus Kommune\nSankt Peders Stræde 185",
            None,
        ),
        (
            "David Møller-Vejrup",
            "Store Kongensgade 9, 4300 Holbæk\nDavid Møller-Vejrup CEO\nHolmens Kanal 145, 8800 Viborg",
            None,
        ),
        (
            "Quilla Anne Holm",
            "Vestergade 5, 4300 Holbæk\nQuilla Anne Holm\nGammel Kongevej 176, 2000 Frederiksberg",
            "[ADDRESS_1]\n[PERSON_1]\n[ADDRESS_2]",
        ),
        (
            "Zerlinda Schmidt",
            "Venlig hilsen Zerlinda\nSchmidt\nPartner\nBispebjerg Bakke 104, 9000 Aalborg",
            None,
        ),
    ],
)
def test_a_declared_name_ends_with_its_line(name, text, out):
    ps = Pseudonymiser("t", store={}, key=b"k" * 32, names=[name])
    got = ps.pseudonymise(text).text
    assert ps.reidentify(got).text == text
    assert out is None or got == out
    assert not re.search(r"(?<![_\d])(?:185|145|176|104)", got), got
    assert not set(name.split()) & set(re.findall(r"[\w-]+", got)), got


def test_a_name_between_two_addresses_does_not_take_the_street_below():
    text = "Vestergade 58, 4300 Holbæk\nAnne-Marie Dahl\nNørregade 155 A\n7400 Herning"
    out, back = _round_trip(text)
    assert "155" not in out and "Dahl" not in out and back == text


def test_a_name_below_a_declared_one_is_another_person():
    ps = Pseudonymiser("t", store={}, key=b"k" * 32, names=["Ole Vexholt Brovgaard"])
    out = ps.pseudonymise("Ole Vexholt Brovgaard\nZerlinda van Quorndal").text
    assert out == "[PERSON_1]\n[PERSON_2]"


def _declared(names, *texts, policy=None):
    """What *texts* become, one after the other, with *names* declared; each must come back
    exactly in another process."""
    ps = Pseudonymiser(
        "t", store={}, key=b"k" * 32, names=names, policy=policy or Policy()
    )
    outs = [ps.pseudonymise(text).text for text in texts]
    fresh = _ps(records=ps.mapping.records())
    assert [fresh.reidentify(out).text for out in outs] == list(texts)
    return outs


@pytest.mark.parametrize(
    ("names", "text", "out"),
    [
        (
            ["Zerlinda Quist"],
            "Kære Zerlinda Quist\nZerlinda Quists Kontrakt er klar.",
            "Kære [PERSON_1]\n[PERSON_1]s [PERSON_2] er klar.",
        ),
        (
            ["Zerlinda Quist", "Trimbolt"],
            "ZERLINDA QUIST MOD TRIMBOLT",
            "[PERSON_1] MOD [PERSON_2]",
        ),
        (
            ["Zerlinda Quist", "Trimbolt"],
            "Mødet Med Zerlinda Quist Og Trimbolt I Dag",
            "Mødet Med [PERSON_1] Og [PERSON_2] I Dag",
        ),
        (
            ["Anne Holm"],
            "Vi talte med Anne Holm\nTrimbolt i dag.",
            "Vi talte med [PERSON_1]\n[PERSON_2] i dag.",
        ),
        (["Anne Holm"], "Mvh\nAnne Holm\nJensen", "Mvh\n[PERSON_1]\n[PERSON_2]"),
    ],
)
def test_names_beside_and_below_a_declared_one(names, text, out):
    assert _declared(names, text) == [out]


@pytest.mark.parametrize("one", ["Zerlinda", "Quist"])
def test_a_declared_word_of_a_declared_name_does_not_run_on_below_it(one):
    signature = "Mvh\nZerlinda Quist\nCEO\nNordisk Byg A/S"
    outs = _declared([one, "Zerlinda Quist"], signature, "Nordisk ringede. CEO kom.")
    assert outs == ["Mvh\n[PERSON_1]\nCEO\n[ORG_1]", "Nordisk ringede. CEO kom."]


@pytest.mark.parametrize(
    "below",
    [
        "Jeg skriver til dig. Jeg håber, det går.",
        "The contract is ready. The end.",
        "Kontrakten er klar. Kontrakten er lang.",
        "Tlf er lukket. Tlf er nede.",
        "CEO",
        "Danmark. I Danmark er det koldt.",
    ],
)
@pytest.mark.parametrize("opening", ["Kære ", "Dear ", "Mvh\n", "", "> ", "- "])
def test_a_word_below_the_line_of_a_declared_name_is_no_person(below, opening):
    text = f"{opening}Anne Holm\n{below}"
    assert _declared(["Anne Holm"], text) == [f"{opening}[PERSON_1]\n{below}"]


@pytest.mark.parametrize("street", ["Anne Bergs Allé", "Peter Bangs Vej"])
@pytest.mark.parametrize("capitals", [False, True])
def test_the_street_below_a_name_a_label_taught_keeps_its_number(street, capitals):
    name = "Zerlinda Møller-Vejrup Trimbolt"
    block = f"{name.upper() if capitals else name}\n{street} 143 A\n1553 København V"
    for texts in ([f"Navn: {name}", block], [f"{block}\n\nMvh\n{name}"]):
        ps = _ps()
        outs = [ps.pseudonymise(text).text for text in texts]
        assert "143" not in "".join(outs), outs


def test_the_street_below_a_name_known_in_two_parts_keeps_its_number():
    block = "Ayodele Ida Hansen\nSkolevej 159 A, 3000 Helsingør"
    text = f"Bedste hilsner,\n\nAyodele Ida Hansen Advokat\nCEO\n\n{block}"
    out, _ = _round_trip(text)
    assert "159" not in out and "Skolevej" not in out


JOBS = ["Direktør", "CEO", "Projektleder", "HR", "Salg", "Partner"]


@pytest.mark.parametrize("number", ["010190 1234", "23456789"])
@pytest.mark.parametrize("job", JOBS)
@pytest.mark.parametrize("names", [["Anne Holm"], []])
def test_a_number_below_a_name_and_a_job_is_hidden(names, job, number):
    text = f"Mvh\nAnne Holm\n{job}\n{number}"
    ps = Pseudonymiser("t", store={}, key=b"k" * 32, names=names)
    out = ps.pseudonymise(text).text
    assert number not in out and ps.reidentify(out).text == text


@pytest.mark.parametrize(
    "text",
    [
        "Ole Holm Jensen Partner\n010190 1234",
        "Mette Jensen Partner 23456789",
        "Ole Holm Jensen Leder, 23456789",
        "Hr. Anne Holm\nArbejde 23456789",
    ],
)
def test_a_number_after_a_name_and_its_job_is_hidden(text):
    out, _ = _round_trip(text)
    assert not any(c.isdigit() for c in out.replace("_1", "")), out


@pytest.mark.parametrize("above", ["Med venlig hilsen\n", "Navn: ", "Kontaktperson:\n"])
@pytest.mark.parametrize(
    "name", ["Rasmus van der Berg", "Zerlinda van der Quist", "Ursula von der Lund"]
)
@pytest.mark.parametrize("policy", [Policy(), Policy.strict(), Policy.narrative()])
def test_the_street_below_a_name_with_particles_keeps_its_number(above, name, policy):
    ps = Pseudonymiser("t", store={}, key=b"k" * 32, policy=policy)
    out = ps.pseudonymise(f"{above}{name}\nVestergade 12").text
    assert out == f"{above}[PERSON_1]\n[ADDRESS_1]"


@pytest.mark.parametrize(
    "text",
    [
        "Navn: Zerlinda Møller-Vejrup Friis\n\nZerlinda Møller-Vejrup Friis\nCEO\nNørre Allé 14",
        "Ayodele Fatima Vexholt Lund\nFormand\nNørre Allé 144\n\nMvh\nAyodele Fatima Vexholt Lund",
        "Med venlig hilsen\nZerlinda Møller-Vejrup Friis\nCEO\nNørre Allé 14",
    ],
)
def test_a_job_between_a_name_and_its_street_leaves_no_number(text):
    out, _ = _round_trip(text)
    assert "14" not in out and "Friis" not in out and "Lund" not in out


@pytest.mark.parametrize(
    "text",
    [
        "Navn\tTelefon\nAnne Holm\nTrimbolt",
        "Mvh\nAnne Holm\nQuist",
        "Kære Anne Holm\nTrimbolt\n",
    ],
)
def test_a_word_that_is_the_line_below_a_declared_name_is_a_name(text):
    (out,) = _declared(["Anne Holm"], text)
    assert "Trimbolt" not in out and "Quist" not in out


def test_a_street_two_lines_below_a_town_keeps_its_number():
    text = "Vestergade 193, 2000 Holbæk\nSkov\nPeter Bangs Vej 128\nPeter Pedersen Juhls"
    assert "128" not in _declared(["Peter"], text)[0]


def test_a_street_named_as_a_known_surname_goes_on_keeps_its_number():
    text = "Ole Nguyen Berg\nLunds Plads 151 B, 1553 Herning"
    out = _declared(["Ole Nguyen Berg Lund"], text)[0]
    assert "151" not in out and "Berg" not in out


def test_a_known_name_in_capitals_is_not_cut_by_the_address_below_it():
    name = "Yusuf Zerlinda van der Friis"
    text = f"{name.upper()}\nCEO\nGammel Kongevej 150, 8800 Viborg"
    ps = Pseudonymiser("t", store={}, key=b"k" * 32, names=[name])
    assert ps.pseudonymise(text).text == "[PERSON_1]\n[ADDRESS_1]"


@pytest.mark.parametrize(
    ("below", "out"),
    [
        ("Trimbolt 23456789", "[PERSON_2] [PHONE_1]"),
        ("Arbejde 23456789", "Arbejde [PHONE_1]"),
        ("Direkte 23456789", "Direkte [PHONE_1]"),
        ("Trimbolt.", "[PERSON_2]."),
        ("Trimbolt, 23456789", "[PERSON_2], [PHONE_1]"),
        ("Trimbolt tlf. 23456789", "[PERSON_2] tlf. [PHONE_1]"),
    ],
)
def test_a_word_and_a_number_below_a_declared_name(below, out):
    assert _declared(["Anne Holm"], f"Anne Holm\n{below}") == [f"[PERSON_1]\n{out}"]


@pytest.mark.parametrize("line_end", ["\n", "\r\n"])
@pytest.mark.parametrize("policy", [Policy(), Policy.strict(), Policy.narrative()])
@pytest.mark.parametrize(
    "above",
    [
        "Telefon: 9946 4684",
        "Tel. +44 20 7946 0958",
        "Kontonr. 1234 5678",
        "IBAN DK50 0040 0440 1162 4300",
        "Kortnr. 4111 1111 1111 1111",
        "Sag 4711",
        "Journalnr. 2024-1234",
    ],
)
def test_four_digits_that_end_a_line_take_no_name_below_as_their_town(
    above, policy, line_end
):
    text = f"{above}{line_end}Kære Jens Holm"
    ps = Pseudonymiser("t", store={}, key=b"k" * 32, policy=policy)
    out = ps.pseudonymise(text).text
    assert "Jens" not in out and "Holm" not in out
    if above.startswith("Tel"):
        assert "[PHONE_1]" in out and "4684" not in out and "0958" not in out
    assert ps.reidentify(out).text == text


def test_a_declared_name_first_seen_over_a_line_break_is_stored_on_one_line():
    ps = Pseudonymiser("t", store={}, key=b"k" * 32, names=["Bo Smith"])
    ps.pseudonymise("Sagen mod Bo\nSmith er slut.")
    out = ps.pseudonymise("Bo Smith ringede.").text
    assert _ps(records=ps.mapping.records()).reidentify(out).text == "Bo Smith ringede."


def test_a_name_in_a_text_on_two_lines_and_on_one_is_stored_on_one():
    ps = _ps()
    out = ps.pseudonymise("Cheers\nFreja\nKrogh\nThanks,\n\nFreja Krogh kom.").text
    fresh = _ps(records=ps.mapping.records()).reidentify(out).text
    assert fresh.endswith("Freja Krogh kom.")


def test_a_name_that_is_also_a_letter_word_is_kept():
    out, back = _round_trip("Deltagere:\nBo Holm\nTak Nguyen\nAnne Berg")
    assert "Tak" not in out and back == "Deltagere:\nBo Holm\nTak Nguyen\nAnne Berg"


@pytest.mark.parametrize(
    "unit",
    ["Vestergade 5, 4300 Holbæk\n", "Vestergade 5, 4300 Holbæk\nKære Bo Holm\n"],
)
def test_a_long_list_of_addresses_is_read_in_time(unit):
    import time

    start = time.perf_counter()
    out = _ps().pseudonymise(unit * 2_000).text
    assert time.perf_counter() - start < 10
    assert "Vestergade" not in out and "Holbæk" not in out


def test_a_long_list_and_many_labels_are_read_in_time():
    import time

    text = "Navn: Zerlinda Markovitz\n" * 5_000 + "Deltagere: " + "Ada Holm, " * 5_000
    start = time.perf_counter()
    LabelledNames()(text + "\n" + "Mvh\n" * 20_000 + "a: " * 20_000)
    assert time.perf_counter() - start < 3
