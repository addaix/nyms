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
    return [w for w in words for out in outs if re.search(rf"\b{w}", out)]


@POLICIES
@pytest.mark.parametrize(
    "text, words",
    [
        ("Peter Smed Jensen\nVej 1\n\nKære Smed Jensen,", ["Peter", "Smed", "Jensen"]),
        (
            "Til:\nPeter Smed Jensen\nVestergade 12, 8000 Aarhus C\n\nKære Smed Jensen,",
            ["Peter", "Smed", "Jensen", "Vestergade", "Aarhus"],
        ),
        # a first name that is a month too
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
        "Mødet er på Christian Winther\nVej 3",
        "Mødet flyttes til Hans Christian\nAndersens Vej 3, 5000 Odense C",
        # a company, an association or a heading: nothing says it is a person
        "Ejerforeningen Solgården\nVestergade 12\n8000 Aarhus C",
        "Grand Hotel\nVestergade 12",
        "Peter Hansen Auto\nVestergade 12",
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
    ],
)
def test_a_name_part_right_before_its_own_full_name_is_not_doubled(texts, policy):
    assert not _clear(_run(texts, policy=policy), "Smed", "Hansen", "Vexholt")


def test_nor_is_one_with_a_particle():
    """Strict only: the default policy does not find the family's name."""
    texts = ["Familien von Quorndal kom.", "Quorndal von Quorndal kom."]
    assert not _clear(_run(texts, policy="strict"), "Quorndal")


def test_an_unknown_double_surname_that_opens_with_a_trade_is_not_cut():
    """A cut one ("Bager-[PERSON_1]") would leave its first word in clear from then on."""
    outs = _run(["Vi ringede til Bager-Lund i går.", "Price Bager-Lund kom."])
    assert not re.search(r"-\[PERSON", " ".join(outs)), outs


@pytest.mark.parametrize(
    "text",
    [
        "Mette Lund\nUdlejer\nVestergade 12\n\nPeter Holm\nLejer\nSøndergade 5\n\n"
        "§ 1. Udlejer udlejer lejligheden til Lejer.",
        "Boligforeningen Fremtiden\nVestergade 12\n\nKære Boligforeningen Fremtiden,\n\n"
        "Jeg har boet i Boligforeningen siden 2010.",
    ],
)
def test_a_role_or_an_association_above_an_address_is_nobodys_name(text):
    outs = _run([text])  # comes back exactly
    assert re.search("Udlejer udlejer|boet i Boligforeningen siden", outs[0])


@pytest.mark.parametrize("policy", ["default", "strict", "narrative"])
@pytest.mark.parametrize(
    "texts, words",
    [
        (["Mette D'Angelo kom.", "D'Angelo ringede."], "Mette|Angelo"),
        (["Vi talte med Zorb O'Brien i dag."], "Zorb|Brien"),
        (["Hr. O'Brien kom.", "O'Briens bil."], "Brien"),
        (["Fru O\u2019Brien kom.", "O'Brien\u2019s bil."], "Brien"),
        (["METTE O'BRIEN"], "METTE|BRIEN"),
        (["Mette Holm-O'Brien kom."], "Mette|Holm|Brien"),
        (["Mette d'Angelo kom."], "Mette|Angelo"),
    ],
)
def test_a_surname_with_an_elided_prefix_is_replaced(texts, words, policy):
    """nyms#91: "Mette D'Angelo" left "D'Angelo" in clear."""
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)())
    for text in texts:
        out = p.pseudonymise(text).text
        assert not re.search(words, out), out
        assert p.reidentify(out).text.endswith(text[-6:])
    assert p.reidentify(p.pseudonymise(texts[0]).text).text == texts[0]


def test_both_apostrophes_are_one_name():
    p = Pseudonymiser("t", store={}, key=b"k" * 32, names=["Mette O'Brien"])
    text = "Mette O\u2019Brien kom. Mette O'Brien gik."
    out = p.pseudonymise(text).text
    assert out == "[PERSON_1] kom. [PERSON_1] gik."
    assert p.reidentify(out).text == text
    assert p.pseudonymise("O\u2019Brien ringede.").text == "[PERSON_1] ringede."


def test_a_store_written_with_the_other_apostrophe_keeps_its_token():
    store = {}
    p = Pseudonymiser("t", store=store, key=b"k" * 32)
    token = p.mapping.add("PERSON", "Mette O\u2019Brien")
    store[token] = {**store[token], "normalised": "mette o\u2019brien"}  # as before
    q = Pseudonymiser("t", store=store, key=b"k" * 32)
    assert q.pseudonymise("Mette O'Brien kom.").text == f"{token} kom."


@pytest.mark.parametrize(
    "text",
    [
        "O'Hara Smith ringede.",
        "D'Andre Jensen kom.",
        "Deltager: D'Andre Jensen",
        "Deltagere:\nD'Andre Jensen",
        "Kontakt O'Brien Jensen i dag.",
        "Zorb O\u2019Brien Jensen kom.",
    ],
)
def test_an_elided_name_is_found_where_a_sentence_opens(text):
    p = Pseudonymiser("t", store={}, key=b"k" * 32)
    out = p.pseudonymise(text).text
    assert not re.search("Hara|Smith|Andre|Jensen|Brien", out), out
    assert p.reidentify(out).text == text


def test_a_surname_two_people_share_in_two_spellings_stands_for_itself():
    p = Pseudonymiser("t", store={}, key=b"k" * 32)
    text = "Mette O'Brien kom. Jens O\u2019Brien kom. O\u2019Brien ringede."
    out = p.pseudonymise(text).text
    assert out == "[PERSON_1] kom. [PERSON_2] kom. [PERSON_3] ringede."
    assert p.reidentify(out).text == text


def test_a_store_with_both_spellings_keeps_both_tokens():
    curly, straight = "Mette O\u2019Brien", "Mette O'Brien"
    for order in ([curly, straight], [straight, curly]):
        store = {}
        p = Pseudonymiser("t", store=store, key=b"k" * 32)
        tokens = {}
        for i, name in enumerate(order, 1):  # as written before the spellings were one
            tokens[name] = f"[PERSON_{i}]"
            store[tokens[name]] = {
                **dict(surrogate=tokens[name], original=name, entity_type="PERSON"),
                **dict(normalised=name.casefold(), strategy="Counter", aliases=[]),
            }
        q = Pseudonymiser("t", store=store, key=b"k" * 32)
        for name in order:
            assert q.pseudonymise(f"{name} kom.").text == f"{tokens[name]} kom."
            assert q.pseudonymise(f"{name.upper()} kom.").text == f"{tokens[name]} kom."
            surname = name.split()[1]  # alone, it stands for the name it is spelled as
            assert q.pseudonymise(f"{surname} gik.").text == f"{tokens[name]} gik."
            assert (
                q.pseudonymise(f"{surname}s bil.").text.split()[0] == f"{tokens[name]}s"
            )


def _round(texts, *, policy="default", store=None):
    p = Pseudonymiser(
        "t",
        store={} if store is None else store,
        key=b"k" * 32,
        policy=getattr(Policy, policy)(),
    )
    outs = [p.pseudonymise(t).text for t in texts]
    assert [p.reidentify(o).text for o in outs] == list(texts)
    return outs


@pytest.mark.parametrize(
    "text",
    [
        "Kontakt Giancarlo O'Connor Holm, tlf. 23 45 67 89.",
        "Rose Giancarlo O'Connor Holm ringede.",
        "Kontakt Rose Giancarlo Zorbeth O'Connor Holm i dag.",
        "Kontakt Holm-O'Brien Smith, tlf. 23 45 67 89",
    ],
)
def test_first_names_before_an_elided_one_are_hidden_as_before_any_other(text):
    for surname in ("O'Connor", "O\u2019Connor", "O'Brien"):
        assert not re.search(
            "Giancarlo|Rose|Zorbeth|Holm|Smith", _round([text], policy="strict")[0]
        )
        assert not re.search("Holm|Smith|Connor|Brien", _round([text])[0])


def test_a_conjunction_in_capitals_ends_an_elided_name():
    (out,) = _round(
        ["ROSE O'CONNOR VEXHOLT OG EOGHAN JENSEN\n\nRose O'Connor Vexholt ringede."]
    )
    assert not re.search("(?i)connor|vexholt|eoghan|jensen", out)


@pytest.mark.parametrize("surname", ["THORSEN", "D'ANGELO", "O'BRIEN"])
@pytest.mark.parametrize("word", ["OG", "AND"])
def test_two_people_in_capitals_are_two_people(surname, word):
    (out,) = _round([f"METTE {surname} {word} PETER HOLM MØDTES"])
    assert f" {word} " in out and not re.search(f"{surname[2:]}|PETER|HOLM", out)


def test_a_known_name_with_a_small_elided_prefix_is_found_alone():
    p = Pseudonymiser("t", store={}, key=b"k" * 32)
    out = p.pseudonymise("METTE D'ANGELO OG PETER HOLM\n\nKære d'Angelo,").text
    assert "ngelo" not in out and "HOLM" not in out


@POLICIES
@pytest.mark.parametrize(
    "text",
    [
        "SKØDE FRA ANNE OG PETER BERG TIL METTE HOLM",
        "SKØDE FRA ANNE OG PETER BERG TIL SOFIE BERG",
        "ANNE OG PETER BERG MOD METTE HOLM",
        "ANNE OG PETER BERG VED METTE HOLM",
        "Letter From Anne And Peter Berg To Mette Holm",
        "Bo Og Mette Holm Flytter",
        "Dear Bo And Anne",
        "Dear Anne And Bo Berg",
        "Bo Og Peter Van Der Holm",
    ],
)
def test_words_between_names_in_capitals_leave_no_name_in_clear(text, policy):
    outs = _run([text], policy=policy)
    names = "ANNE|PETER|METTE|SOFIE|BERG|HOLM|Anne|Peter|Mette|Berg|Holm|Bo"
    assert _clear(outs, *names.split("|")) == []


@POLICIES
def test_a_short_first_name_before_an_elided_surname_is_its_own_person(policy):
    outs = _run(["Mette d'Angelo kom.", "Vi så Bo d'Angelo i går."], policy=policy)
    assert outs == ["[PERSON_1] kom.", "Vi så [PERSON_2] i går."]


def test_a_genitive_takes_the_spelling_it_is_written_in():
    store: dict = {}
    names = ["Mette O\u2019Brien", "Mette O'Brien"]
    first = Pseudonymiser("t", store=store, key=b"k" * 32, names=names)
    text = "Mette O\u2019Brien kom. Mette O'Brien kom. Mette O\u2019Briens bil."
    out = first.pseudonymise(text).text
    assert first.reidentify(out).text == text
    later = Pseudonymiser("t", store=store, key=b"k" * 32, names=names)
    out = later.pseudonymise("Mette O\u2019Briens bil.").text
    fresh = Pseudonymiser("t", store=store, key=b"k" * 32)
    assert fresh.reidentify(out).text == "Mette O\u2019Briens bil."
