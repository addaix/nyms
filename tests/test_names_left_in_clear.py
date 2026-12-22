"""Names that stayed in clear beside an address, a hyphen, a label, a line break or a known
person's surname (nyms#73, nyms#114, nyms#147, nyms#148, nyms#149)."""

import re
import time

import pytest

from nyms import Pseudonymiser
from nyms.policy import Policy
from nyms.spans import Span

POLICIES = pytest.mark.parametrize("policy", ["default", "strict", "narrative"])


def _model(*names):
    """A stand-in for a model detector: it reports *names* wherever it is shown them, and
    records the texts it was shown."""
    shown = []

    def model(text):
        shown.append(text)
        return [
            Span(m.start(), m.end(), "PERSON", m[0], 0.9, "model")
            for name in names
            for m in re.finditer(re.escape(name), text)
        ]

    model.shown = shown
    return model


def _project(policy="default", **kwargs):
    kwargs = {"store": {}, "key": b"k" * 32, **kwargs}
    return Pseudonymiser("t", policy=getattr(Policy, policy)(), **kwargs)


def _run(texts, *, exact=True, **kwargs):
    """The outputs of *texts* in one project: a second run changes none of them, and with
    *exact* each comes back as it was."""
    p = _project(**kwargs)
    outs = []
    for text in texts:
        outs.append(p.pseudonymise(text).text)
        if exact:
            assert p.reidentify(outs[-1]).text == text
    for out in outs:
        assert p.pseudonymise(out).text == out
    return outs


def _clear(outs, words):
    return re.findall(rf"\b(?:{words})s?\b", "\n".join(outs))


# ------------------------------------------------------------- above an address (nyms#149)


@POLICIES
@pytest.mark.parametrize(
    "text, words, exact",
    [
        # a name alone comes back whole ("Kære Peter Jensen"), as everywhere
        (
            "Modtager\nPeter Jensen\nVestergade 12\n\nKære Jensen,",
            "Peter|Jensen",
            False,
        ),
        ("Peter Smed Jensen\nGammel Kongevej 10\n\nKære Smed Jensen,", "Jensen", True),
        ("Bager Jensen\nVestergade 12\n\nKære Jensen,", "Jensen", True),
        (
            "Zorbeth Quorndal\nVestergade 12\n\nKære Zorbeth Quorndal,",
            "Zorbeth|Quorndal",
            True,
        ),
        (
            "Modtager:\nZorbeth Quorndal\nVestergade 12\n8000 Aarhus C\n\nKære Zorbeth,",
            "Zorbeth|Quorndal",
            False,
        ),
        (
            "Zorbeth Jensen\nDirektør\nHolmevej 135\n\nDear Zorbeth Jensen!",
            "Zorbeth|Jensen|Holmevej",
            True,
        ),
        (
            "Zorbeth Quorndal\nH.C.\nAndersens Boulevard 7\n\nKære Zorbeth Quorndal",
            "Zorbeth|Quorndal|H\\.C|Andersen",
            True,
        ),
        (
            "Zorbeth von Lund Jensen\nLund Allé 3",
            "Zorbeth|Lund|Jensen",
            True,
        ),
        (
            "Venlig hilsen,\n\nRasmus Holm Jensen\nLund Allé 3",
            "Rasmus|Holm|Jensen|Lund|3",
            True,
        ),
    ],
)
def test_a_name_above_an_address_is_replaced_there_and_below(
    text, words, exact, policy
):
    outs = _run([text], policy=policy, exact=exact)
    assert not _clear(outs, words), outs


@POLICIES
def test_a_name_between_an_association_and_a_street_is_replaced(policy):
    text = "Boligforeningen Fremtiden\nOlek McQuist\nHolmevej 116A\n\nKære Olek McQuist"
    p = _project(policy)
    out = p.pseudonymise(text).text
    assert not _clear([out], "Olek|McQuist|Holmevej")
    assert p.reidentify(out).text == text


@pytest.mark.parametrize(
    "text, kept",
    [
        (
            "Boligforeningen Fremtiden\nVestergade 12\n\nKære Boligforeningen Fremtiden,\n\n"
            "Boligforeningen er stor.",
            "Boligforeningen er stor.",
        ),
        (
            "Grundejerlauget Solbakken\nVestergade 12\n\nKære Grundejerlauget Solbakken,\n\n"
            "Solbakken er smuk.",
            "Solbakken er smuk.",
        ),
        (
            "Foreningen af Danske Lejere\nVestergade 3\n\nLejere betaler husleje.",
            "Lejere betaler husleje.",
        ),
        (
            "Modtager\nPeter Jensen\nVestergade 12\n\nModtager betaler.",
            "Modtager betaler.",
        ),
        (
            "Grøn Energi\nVestergade 12\n\nKære Grøn Energi,\n\nEnergi er dyrt.",
            "Energi er dyrt.",
        ),
        ("Kære Nykredit,\n\nLån Nykredit\nNr. 1234", "Lån Nykredit"),
        ("Find den Rette\nStrandvej 12\n\nFind den.", "Find den."),
    ],
)
def test_what_is_no_person_above_an_address_spreads_no_word(text, kept):
    assert kept in _run([text])[0]


def test_a_trade_word_left_before_a_token_stays_as_it_is():
    """ "Smed [PERSON_2]" became "[PERSON_1] [PERSON_2]" when it was run again."""
    outs = _run(["Peter Smed Vexholt kom.", "Vi ringede til Smed Jensen i går."])
    assert outs[1] == "Vi ringede til Smed [PERSON_2] i går."


# --------------------------------------------------- a trade joined by a hyphen (nyms#147)


@POLICIES
@pytest.mark.parametrize(
    "name", ["Nurse-Holm", "Smed-Holm", "Advokat-Jensen", "Nurse-Vexholt", "SMED-HOLM"]
)
def test_a_trade_joined_to_a_surname_is_replaced_whole(name, policy):
    outs = _run([f"Vi ringede til {name} i går.", f"{name}s bil."], policy=policy)
    assert outs == ["Vi ringede til [PERSON_1] i går.", "[PERSON_1]s bil."]


@pytest.mark.parametrize(
    "text",
    [
        "En Nurse-Led Clinic i byen.",
        "Vi lavede en Hotel-Booking i går.",
        "Der er et Direktør-Møde i morgen.",
        "Senior-Holdet vandt.",
        "Kode MRS-REK her.",
        "Se Advokat-Sagen og Direktør-Kontrakten.",
        "En Nurse-Practitioner kom.",
        "Se Advokat-Kontoret i dag.",
    ],
)
def test_a_trade_joined_to_a_thing_is_no_name(text):
    assert _run([text]) == [text]


def test_a_model_still_reads_the_name_a_joined_surname_ends():
    model = _model("Price Bager-Lund")
    outs = _run(["Prisen Price Bager-Lund gav."], post_detectors=[model])
    assert outs == ["Prisen [PERSON_1] gav."]
    assert "Price Bager-Lund" in model.shown[0]
    outs = _run(["Vi ringede til Nurse-Holm i går."], post_detectors=[_model("nobody")])
    assert outs == ["Vi ringede til [PERSON_1] i går."]


def test_a_joined_surname_known_alone_does_not_cut_a_longer_name():
    outs = _run(["Vi ringede til Bager-Lund i går.", "I dag kom Peter Bager-Lund ind."])
    assert outs[1] == "I dag kom [PERSON_2] ind."


@POLICIES
@pytest.mark.parametrize("title", ["Doktor", "Dr", "Fru", "Advokat", "Nurse"])
def test_a_joined_surname_does_not_hide_the_surname_alone(title, policy):
    text = f"Kære {title}-Jensen,\n\nTak for sidst, Jensen."
    outs = _run([text, "I går talte Jensen med os."], policy=policy)
    assert not _clear(outs, "Jensen"), outs


@POLICIES
@pytest.mark.parametrize("trade", ["Advokat", "Smed", "Doctor"])
@pytest.mark.parametrize("post", [(), ("nobody",)])
def test_a_trade_joined_to_a_known_surname_is_no_person(trade, post, policy):
    kwargs = {"post_detectors": [_model(*post)]} if post else {}
    texts = ["Peter Holm kom.", f"Vi så {trade}-Holm i går.", f"Han er {trade} nu."]
    p = _project(policy, **kwargs)
    outs = [p.pseudonymise(t).text for t in texts]
    assert outs[1:] == [f"Vi så {trade}-[PERSON_1] i går.", texts[2]]


@POLICIES
def test_a_known_trade_surname_beside_another_person_is_replaced_with_a_model(policy):
    p = _project(
        policy, names=["Jan Bager", "Zorbo Quist"], post_detectors=[_model("nobody")]
    )
    assert "Bager" not in p.pseudonymise("Vi så Bager Zorbo i går.").text


# ------------------------- an unknown first name beside a known surname, with a model (nyms#148)


@POLICIES
def test_a_model_reads_a_first_name_beside_a_known_surname(policy):
    p = _project(policy, post_detectors=[_model("Zorb Vexholt")])
    known = p.pseudonymise("Mette Vexholt kom.").text.split()[0]
    text = "Zorb Vexholt ringede."
    out = p.pseudonymise(text).text
    assert not _clear([out], "Zorb|Vexholt")
    assert p.pseudonymise(out).text == out
    if policy == "default":  # the others guess a name of two parts before the model
        assert known not in out and p.reidentify(out).text == text


@pytest.mark.parametrize(
    "text, out",
    [
        ("Vexholt ringede.", "[PERSON_1] ringede."),
        ("Kære Vexholt, vi ses.", "Kære [PERSON_1], vi ses."),
        ("Vi så Direktør Vexholt.", "Vi så Direktør [PERSON_1]."),
        ("Så kom Yndig Vexholt ind i salen.", None),
    ],
)
def test_the_model_pass_replaces_a_known_surname_it_was_shown(text, out):
    model = _model("nobody")
    p = _project(post_detectors=[model])
    p.pseudonymise("Mette Vexholt kom.")
    got = p.pseudonymise(text).text
    assert "Vexholt" not in got
    if out:
        assert got == out
        assert "Vexholt" not in model.shown[-1]  # it is shown only beside a word


# ------------------------------------------------- initials apart from their street (nyms#73)


@POLICIES
@pytest.mark.parametrize(
    "text, words",
    [
        ("H.C.\nAndersens Boulevard 27", r"H\.C|Andersen|27"),
        ("Vi bor på H.C.\nAndersens Boulevard 27 nu", r"H\.C|Andersen|27"),
        ("Vi bor på H.C.\r\nAndersens Boulevard 27 nu", r"H\.C|Andersen|27"),
        ("Kontakt J.\nHolm 3", "J|Holm|3"),
        ("Han bor hos J.\nHolm 3", "J|Holm|3"),
        ("Bor A.  Strandvej 12", "A|Strandvej"),
        ("Bor A.\tStrandvej 12", "A|Strandvej"),
        ("Bor A.\u200bStrandvej 12", "A|Strandvej"),
    ],
)
def test_initials_apart_from_their_street_go_with_it(text, words, policy):
    outs = _run([text], policy=policy)
    assert not _clear(outs, words), outs


@pytest.mark.parametrize(
    "text, kept",
    [
        ("Bilag A.\nStrandvejen 4, 2100 København Ø", "Bilag A.\n["),
        ("A.\nStrandvejen 4", "A.\n["),
        ("- A.  Strandvejen 4", "- A.  ["),
        ("Vi bor i Aarhus C.\nStrandvejen 4", "Vi bor i Aarhus C.\n["),
        ("Plan B.\nStrandvejen 4", "Plan B.\n["),
        ("Vi er i afdeling B.\nStrandvejen 4", "Vi er i afdeling B.\n["),
        ("Se afsnit B.\nStrandvejen 4", "Se afsnit B.\n["),
    ],
)
def test_a_letter_that_numbers_something_stays_above_the_street(text, kept):
    assert _run([text])[0].startswith(kept)


# ------------------------------------------------------------------ after a label (nyms#114)


@POLICIES
@pytest.mark.parametrize(
    "text",
    [
        "Navn: Zerlinda Markovitz\tTlf: 20 12 34 56",
        "Navn: Zerlinda Markovitz  Adresse: Vestergade 12",
        "Navn: Zerlinda Markovitz Tlf.: 20 12 34 56",
        "Dato: i dag  Navn: Zerlinda Markovitz",
        "Tlf: 20 12 34 56\tNavn: Zerlinda Markovitz\tBy: Aarhus",
        "Deltagere: Zerlinda Markovitz, Olek Markovitz og Tove Brask",
        "Navn: Zerlinda McMarkovitz",
        "Navn: Zerlinda O'Markovitz",
    ],
)
def test_a_labelled_name_ends_at_the_next_field(text, policy):
    outs = _run([text], policy=policy)
    assert not re.search("Zerlinda|Markovitz|Olek|Tove|Brask", outs[0]), outs


@POLICIES
@pytest.mark.parametrize("name", ["McQuorndal", "MacQuorndal", "McQUORNDAL"])
def test_a_scottish_surname_is_one_word(name, policy):
    texts = [f"Vi ringede til Zerlinda {name} i går.", f"Vi ringede til Anne {name}."]
    outs = _run(texts, policy=policy)
    assert not re.search("(?i)Zerlinda|Anne|quorndal", " ".join(outs)), outs


@pytest.mark.parametrize("text", ["Min nye MacBook er her.", "Vi har MacBook Air her."])
def test_a_macbook_is_nobody(text):
    assert _run([text]) == [text]


def test_a_phrase_below_a_name_spreads_no_word():
    later = "Vores Budget er lagt."
    for text in (
        "Deltagere:\nHans Holm\nBudget Godkendt",
        "Vi fik Budget Godkendt i går.",
    ):
        assert _run([text, later])[1] == later


@POLICIES
@pytest.mark.parametrize(
    "name", ["Jan Price", "May Garden", "Jan Kors", "Garden Price"]
)
def test_a_declared_name_of_everyday_words_covers_its_surname(name, policy):
    p = _project(policy, names=[name])
    assert p.pseudonymise(f"{name.split()[1]} ringede.").text == "[PERSON_1] ringede."


@POLICIES
def test_a_found_name_of_everyday_words_covers_its_surname(policy):
    p = _project(policy)
    p.pseudonymise("Jan Price kom.")
    assert p.pseudonymise("Price ringede.").text == "[PERSON_1] ringede."


def test_a_greeting_before_many_blanks_is_read_in_linear_time():
    began = time.process_time()
    _project().pseudonymise("Kære Peter" + " " * 40_000 + "x")
    assert time.process_time() - began < 5


@POLICIES
@pytest.mark.parametrize("name", ["McQuist", "MacQuist"])
def test_a_mc_name_above_a_street_is_shown_to_the_model(name, policy):
    p = _project(policy, post_detectors=[_model(f"Zorb {name}")])
    texts = [f"Zorb {name}\nVestergade 12\n\n{name} ringede.", f"Kære {name}, tak."]
    outs = [p.pseudonymise(t).text for t in texts]
    assert outs[0] == "[PERSON_1]\n[ADDRESS_1]\n\n[PERSON_1] ringede."
    assert outs[1] == "Kære [PERSON_1], tak."


@POLICIES
@pytest.mark.parametrize(
    "name",
    ["Nurse-Allen", "Advokat-Cohen", "Smed-Dalen", "Mrs-Hayden", "Fru-Skovhuset"],
)
def test_a_joined_surname_that_ends_like_a_definite_noun_is_replaced(name, policy):
    assert _project(policy).pseudonymise(f"Vi så {name} i går.").text == (
        "Vi så [PERSON_1] i går."
    )
