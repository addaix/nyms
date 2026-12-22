"""A common surname that stands alone, and the initials of a known person (nyms#109, nyms#91).

The word before a listed surname never becomes part of a name: at the start of a sentence, or
after a trade, a firm or a place, nothing says it is a given name, and it would stand for that
person from then on. All text here is synthetic."""

import re
import time

import pytest

from nyms.core import Pseudonymiser
from nyms.detect import (
    Detector,
    bundled_surnames,
    default_detectors,
    lone_surnames_last,
)
from nyms.policy import Policy
from nyms.spans import Span


def _run(*texts, names=(), policy=None, exact=True, **kwargs):
    """What *texts* become one after the other in one project, and the project. Each must come
    back exactly in another process, unless *exact* is false."""
    p = Pseudonymiser(
        "t", store={}, key=b"k" * 32, names=names, policy=policy or Policy(), **kwargs
    )
    outs = [p.pseudonymise(text).text for text in texts]
    if exact:
        store = {r.surrogate: r.to_dict() for r in p.mapping.records()}
        fresh = Pseudonymiser("t", store=store, key=b"k" * 32, names=names)
        assert [fresh.reidentify(out).text for out in outs] == list(texts)
    return outs, [r.original for r in p.mapping.records()]


@pytest.mark.parametrize(
    ("text", "out"),
    [
        ("Ifølge Pedersen kom vognen.", "Ifølge [PERSON_1] kom vognen."),
        ("Bager Jensen ringede.", "Bager [PERSON_1] ringede."),
        ("Hotel Christiansen er lukket.", "Hotel [PERSON_1] er lukket."),
        ("Yesterday Jensen called.", "Yesterday [PERSON_1] called."),
        (
            "Zerlinda Hansen ringede. Hun kom.",
            "Zerlinda [PERSON_1] ringede. Hun kom.",
        ),
        ("Pedersens bil holder her.", "[PERSON_1]s bil holder her."),
        ("JENSEN mødte op.", "[PERSON_1] mødte op."),
        ("> Jensen skrev:", "> [PERSON_1] skrev:"),
        (
            "Jensen, Hansen og Larsen kom.",
            "[PERSON_1], [PERSON_2] og [PERSON_3] kom.",
        ),
        ("M. Jensen ringede.", "M. [PERSON_1] ringede."),
    ],
)
def test_a_listed_surname_alone_is_hidden_and_the_word_before_it_stays(text, out):
    assert _run(text)[0] == [out]


@pytest.mark.parametrize(
    "text",
    [
        "Hos Jensens Bøfhus spiste vi.",
        "Se jensen i ordbogen.",
        "Jensensgade er lang.",
        "Hansen & Søn leverede varen.",
        "Skriv til @Jensen på kanalen.",
        "Holm&Hansen leverede varen.",
        "Se sager/Jensen for mere.",
        "Filen hedder Jensen.md og ligger her.",
    ],
)
def test_what_is_no_one_s_surname_stays(text):
    assert _run(text) == ([text], [])


@pytest.mark.parametrize(
    ("text", "out"),
    [
        ("Jensen & Larsen I/S", "[ORG_1]"),
        ("Jensen Consult ApS ringede.", "[ORG_1] ringede."),
        ("Jensensvej 4, 8000 Aarhus", "[ADDRESS_1]"),
        ("Lars Bager Jensen kom.", "[PERSON_1] kom."),
        ("Sagsbehandler: Quintus Larsen", "Sagsbehandler: [PERSON_1]"),
    ],
)
def test_a_longer_reading_wins(text, out):
    assert _run(text)[0] == [out]


def test_a_model_s_reading_wins_over_a_listed_surname():
    model = Detector("model", "ORG", re.compile("Galleri Nielsen"), 0.85)
    outs, kept = _run("Galleri Nielsen åbner.", post_detectors=[model])
    assert outs == ["[ORG_1] åbner."] and kept == ["Galleri Nielsen"]


def test_the_surname_of_a_person_of_the_text_is_that_person_s():
    outs, kept = _run(
        "Pedersen kom. Karen Pedersen ringede. Pedersens bil.", exact=False
    )
    assert outs == ["[PERSON_1] kom. [PERSON_1] ringede. [PERSON_1]s bil."]
    assert kept == ["Karen Pedersen"]


def test_the_word_before_a_listed_surname_is_no_name_in_a_later_text():
    outs, kept = _run("Bager Jensen ringede.", "Vores Bager holder lukket.")
    assert outs[1] == "Vores Bager holder lukket." and kept == ["Jensen"]


@pytest.mark.parametrize("policy", [Policy(), Policy.strict(), Policy.narrative()])
def test_no_listed_surname_stays_in_clear_at_the_start_of_a_sentence(policy):
    for surname in sorted(bundled_surnames("da")):
        (out,), _ = _run(f"Zerlinda {surname.title()} ringede.", policy=policy)
        assert surname.title() not in out


def test_listed_surnames_are_danish_data():
    names = [d.name for d in default_detectors(languages=("en",))]
    assert "listed_surname" not in names


@pytest.mark.parametrize(
    ("text", "out"),
    [
        ("M. Holm ringede.", "[PERSON_1] ringede."),
        ("Kære M. Holm", "Kære [PERSON_1]"),
        ("Vi så M. K. Holm.", "Vi så [PERSON_1]."),
        ("Vi så M. P. Holm.", "Vi så M. P. [PERSON_1]."),
        ("J.-M. Holm kom.", "J.-M. [PERSON_1] kom."),
        ("Se bilag M. Holm ringede.", "Se bilag M. [PERSON_1] ringede."),
        ("K. Holm kom.", "K. [PERSON_1] kom."),  # someone else's initial, or none
        ("se bilag B. Holm ringede.", "se bilag B. [PERSON_1] ringede."),
    ],
)
def test_the_initials_of_the_one_person_with_that_surname_go_with_it(text, out):
    outs, _ = _run(text, names=["Mette Karen Holm"], exact=False)
    assert outs == [out]


@pytest.mark.parametrize("policy", [Policy.narrative(), Policy.identifiers()])
def test_a_surname_with_initials_above_a_company_is_hidden(policy):
    text = (
        "Nivi M. Brovgaard\nSenior Engineer\nHolm & Lund I/S\nSkolevej 199, 7400 Herning\n\n"
        "Nivi\nM. Brovgaard bor her. Konsulent Nivi M. Brovgaard kom."
    )
    (out,), _ = _run(text, policy=policy, exact=False)
    assert "Brovgaard" not in out


@pytest.mark.parametrize(
    "text", ["Direktør Hr kom i dag.", "Vi mødte Direktør Hr i dag."]
)
def test_two_titles_are_no_name(text):
    assert _run(text, policy=Policy.strict()) == ([text], [])


NOTHING = Detector("nothing", "ORG", re.compile("(?!x)x"), 0.85)


@pytest.mark.parametrize("second_stage", [[], [NOTHING]])
@pytest.mark.parametrize(
    "text",
    [
        "Mette Jensen kom. M. Jensen gik.",
        "Mette Jensen kom. Jensen gik. M. Jensen gik.",
        "M. Jensen skrev. Mette Jensen kom.",
    ],
)
def test_the_initial_and_surname_of_a_person_of_the_text_are_that_person(
    text, second_stage
):
    (out,), kept = _run(text, exact=False, post_detectors=second_stage)
    assert "Jensen" not in out and kept == ["Mette Jensen"]


def test_a_surname_after_the_genitive_of_a_name_is_hidden():
    (out,), _ = _run("Mette Jensens bil. Jensen gik.")
    assert "Jensen" not in out


@pytest.mark.parametrize("second_stage", [[], [NOTHING]])
@pytest.mark.parametrize(
    ("texts", "last"),
    [
        (
            ["Vi talte med M. Jensen i dag.", "Ifølge Jensen er alt klar. Jensen gik."],
            "Ifølge [PERSON_1] er alt klar. [PERSON_1] gik.",
        ),
        (
            ["Vi talte med M. Jensen i dag.", "Bager Jensen skrev. Jensen er enig."],
            "Bager [PERSON_1] skrev. [PERSON_1] er enig.",
        ),
        (
            ["M. Jensen skrev i går. Vi har svaret Fru Jensen."],
            "M. [PERSON_1] skrev i går. Vi har svaret Fru [PERSON_1].",
        ),
    ],
)
def test_one_person_is_not_cut_in_two(texts, last, second_stage):
    assert _run(*texts, exact=False, post_detectors=second_stage)[0][-1] == last


@pytest.mark.parametrize("second_stage", [[], [NOTHING]])
@pytest.mark.parametrize(
    "later",
    [
        "Hr. Jensens brev er modtaget.",
        "Jensens bil.",
        "Jensen ringede.",
        "Ifølge Jensen kom vognen.",
        "JENSEN MØDTE OP.",
    ],
)
def test_a_token_of_an_older_project_keeps_its_meaning(later, second_stage):
    p = Pseudonymiser("t", store={}, key=b"k" * 32, post_detectors=second_stage)
    token = p.mapping.add("PERSON", "Jensens")  # "Hr. Jensens bil", stored with its "s"
    out = p.pseudonymise(later).text
    assert "jensen" not in out.casefold()
    assert p.reidentify(f"Hr. {token} bil").text == "Hr. Jensens bil"
    assert p.reidentify(out).text == later


@pytest.mark.parametrize("names", [[], ["Mette Jensen"]])
def test_no_letter_is_stored_when_a_second_stage_follows(names):
    outs, kept = _run(
        "Mette Jensen gik. P. Jensen kom.",
        "Bilag P er vedlagt. P-plads. Punkt P.",
        names=names,
        exact=False,
        post_detectors=[NOTHING],
    )
    assert outs[1] == "Bilag P er vedlagt. P-plads. Punkt P." and "P" not in kept


@pytest.mark.parametrize(
    "texts",
    [
        ["H.C. Andersen skrev eventyr. H.C. Ørsted opdagede elektromagnetismen."],
        ["C.F. Møller tegnede. C.F. Tietgen betalte."],
        ["P.S. Hansen kom. P.S. Husk nøglen."],
        ["Karen Møller kom. A.P. Møller kom.", "A.P. Lund kom. Se A.P"],
    ],
)
def test_dotted_initials_stand_for_no_one(texts):
    outs, _ = _run(*texts, exact=False)
    assert re.search(r"(H\.C|C\.F|P\.S|A\.P)\.? \w|A\.P\Z", outs[-1])


@pytest.mark.parametrize(
    ("text", "policy"),
    [
        ("Sent by Quorndahl Vexholt\nHi all", Policy()),
        ("From: Quorndahl Vexholt\nHi all", Policy.strict()),
        ("Skrevet af Quorndahl Vexholt\nHej alle", Policy.strict()),
        ("Vi talte med Quorndahl Vexholt Hi all, how are you.", Policy()),
        ("Vi mødte Quorndahl Miss i dag.", Policy()),
    ],
)
def test_a_name_that_runs_into_a_greeting_or_a_title_is_hidden(text, policy):
    (out,), _ = _run(text, policy=policy)
    assert "Quorndahl" not in out and "Vexholt" not in out


@pytest.mark.parametrize("name", ["Zerlinda Hansen", "Kunden Jensen"])
def test_a_policy_that_reads_the_whole_name_keeps_its_surname_with_it(name):
    text = f"{name} ringede. {name.split()[1]} gik."
    (out,), _ = _run(text, policy=Policy.strict(), exact=False)
    assert out == "[PERSON_1] ringede. [PERSON_1] gik."


def test_a_surname_stored_alone_does_not_cut_a_later_full_name():
    outs, kept = _run(
        "Zerlinda Hansen ringede.",
        "Vi talte med Zerlinda Hansen i dag. Zerlinda Hansens bil. Hansen gik.",
    )
    assert outs[0] == "Zerlinda [PERSON_1] ringede."
    assert outs[1] == (
        "Vi talte med [PERSON_2] i dag. [PERSON_2]s bil. [PERSON_1] gik."
    )
    assert kept == ["Hansen", "Zerlinda Hansen"]


def test_a_company_with_a_surname_is_no_person_where_companies_stay():
    text = "Jensen ApS ringede. Hansen Holding A/S svarede."
    assert _run(text, policy=Policy.narrative()) == ([text], [])


@pytest.mark.parametrize("second_stage", [[], [NOTHING]])
@pytest.mark.parametrize(
    "texts",
    [
        ["M. Jensen ringede.", "P. Jensen kom."],
        ["M. Hansen ringede.", "Vi så Zerlinda Hansen i dag."],
        ["P. Hansen ringede.", "Per Hansen ringede. Vi så Per Hansen."],
        ["Vi har modtaget Hr. Hansens klage. Hansen bor i Aarhus."],
        ["Hr. Jensens bil holder her.", "Jensen kom."],
        ["Vi har set M. Jensens bil i dag.", "M. Jensen kom."],
        ["Fru A.B. Jensens klage.", "A.B. Jensen har klaget."],
        ["Vi så Hansen Møller i går. M. Hansen Møller gik."],
    ],
)
def test_no_one_gets_the_surname_or_the_genitive_of_another(texts, second_stage):
    _run(*texts, post_detectors=second_stage)


def test_a_surname_read_after_an_initial_does_not_cut_a_later_full_name():
    outs, kept = _run("K. Hansen kom. Hansen gik.", "Vi så Zerlinda Hansen i dag.")
    assert re.fullmatch(r"Vi så \[PERSON_\d\] i dag\.", outs[1])
    assert "Zerlinda Hansen" in kept


def test_initials_and_a_surname_keep_their_genitive():
    text = "Vi så H. Thomsens hus. Karen Thomsen kom. Fru H. Thomsen gik."
    _run(text, names=["Hans Thomsen"])
    _run("Fru A.B. Jensens klage.", "A.B. Jensen har klaget.", policy=Policy.strict())


def test_a_known_surname_stays_hidden_where_no_other_reading_is_accepted():
    (out,), _ = _run(
        "P. Jensen kom.",
        names=["Mette Jensen"],
        exact=False,
        policy=Policy(min_score=0.8),
    )
    assert "Jensen" not in out


def test_the_time_for_a_long_transcript_grows_with_its_length():
    names, lone = (
        [Span(i, i + len(t), "PERSON", t, 0.5, d) for i in range(0, 400_000, 20)]
        for t, d in (("Mette Jensen", "heuristic_name"), ("Hansen", "listed_surname"))
    )
    start = time.perf_counter()
    assert lone_surnames_last(names + lone) == names + lone
    assert time.perf_counter() - start < 2


@pytest.mark.parametrize("policy", [Policy.narrative(), Policy.identifiers()])
@pytest.mark.parametrize(
    "texts",
    [
        ["Hr. Hansen ringede. Vi talte med Karen Hansen ApS i dag."],
        ["Hr. Hansen ringede.", "Fakturaen er fra Karen Hansen A/S, Nørregade 12."],
        ["Hr. Hansen ringede.", "Navn: Karen Hansen ApS\nKontakt: Hansen"],
    ],
)
def test_a_stored_surname_is_hidden_in_a_company_that_stays(texts, policy):
    outs, _ = _run(*texts, policy=policy)
    assert "Hansen" not in outs[-1]


@pytest.mark.parametrize(
    ("policy", "texts"),
    [
        (policy, texts)
        for policy in (Policy(), Policy.strict())
        for texts in (
            ["Vi har talt med Lejeren Jensen i dag.", "Lejeren har betalt."],
            ["Kunden Jensen klagede over varen.", "Kunden har betalt."],
            ["Ifølge Jensen er alt klar.", "Ifølge Hansen er alt klar."],
        )
    ],
)
def test_the_word_before_a_stored_surname_is_not_that_person(policy, texts):
    _run("Hr. Jensen ringede.", *texts, policy=policy)


KAREN = Detector("model", "PERSON", re.compile("Karen(?! \\[)"), 0.85)


@pytest.mark.parametrize("second_stage", [[], [KAREN]])
@pytest.mark.parametrize("policy", [Policy.narrative(), Policy.identifiers()])
@pytest.mark.parametrize(
    ("text", "out"),
    [
        ("Vi talte med Karen Hansen ApS i dag.", "Vi talte med [PERSON_2] ApS i dag."),
        (
            "Vi talte med O'Hara Hansen ApS i dag.",
            "Vi talte med [PERSON_2] ApS i dag.",
        ),
        (  # only a guess: the word before the surname would be replaced everywhere
            "Vi talte med Nordisk Hansen ApS i dag.",
            "Vi talte med Nordisk [PERSON_1] ApS i dag.",
        ),
    ],
)
def test_the_whole_name_in_a_company_that_stays_is_hidden(
    text, out, policy, second_stage
):
    outs, _ = _run(
        "Med venlig hilsen\nHansen", text, policy=policy, post_detectors=second_stage
    )
    assert outs[1] == out


def test_a_month_that_was_read_as_a_first_name_comes_back_as_it_was():
    _run(
        "Med venlig hilsen\nHansen",
        "Vi talte med May Hansen i dag.",
        "May 2024 was cold.",
    )


@pytest.mark.parametrize("policy", [Policy.narrative(), Policy.identifiers()])
@pytest.mark.parametrize("word", ["Holding", "Invest", "Transport"])
def test_the_word_of_a_company_is_no_part_of_the_name_in_it(word, policy):
    outs, kept = _run(
        "Med venlig hilsen\nHansen",
        f"Vi talte med Karen Hansen {word} ApS i dag.",
        f"Nordisk {word} ApS betalte. {word} er solgt.",
        policy=policy,
    )
    assert outs[1] == f"Vi talte med [PERSON_2] {word} ApS i dag."
    assert kept == ["Hansen", "Karen Hansen"]


@pytest.mark.parametrize("policy", [Policy(), Policy.strict(), Policy.narrative()])
@pytest.mark.parametrize("names", [[], ["Zerlinda Lund Quist"]])
@pytest.mark.parametrize(
    "text",
    [
        "Kære Zerlinda Quist",
        "Vi så Zerlinda Quist i går.",
        "Zerlinda Quist ringede.",
        "Vi så Zerlinda Quists bil.",
    ],
)
def test_a_name_without_its_middle_name_is_one_token(text, names, policy):
    outs, _ = _run("Navn: Zerlinda Lund Quist", text, names=names, policy=policy)
    assert len(re.findall(r"\[PERSON_\d\]", outs[1])) == 1
    assert "Zerlinda" not in outs[1] and "Quist" not in outs[1]


def test_two_people_whose_short_names_are_the_same_keep_their_tokens():
    outs, _ = _run(
        "Navn: Zerlinda Lund Quist\n\nNavn: Zerlinda Bech Quist",
        "Kære Zerlinda Quist",
        "Zerlinda Bech Quist kom.",
    )
    assert "Zerlinda" not in outs[1] and "Quist" not in outs[1]
    assert not {"[PERSON_1]", "[PERSON_2]"} & set(re.findall(r"\[\w+\]", outs[1]))
    assert outs[2] == "[PERSON_2] kom."


@pytest.mark.parametrize("policy", [Policy(), Policy.strict(), Policy.narrative()])
@pytest.mark.parametrize(
    "name", ["Abdirizak Warsame Holm", "Tarik Abdirizak Warsame", "Zerlinda Quist Holm"]
)
def test_a_short_form_does_not_cut_the_longer_name_of_someone_else(name, policy):
    known = ["Abdirizak Mohamed Warsame", "Abdirizak Farah", "Hodan Warsame"]
    known += ["Zerlinda Lund Quist", "Zerlinda Bech Quist"]
    (out,), _ = _run(f"Vi talte med {name} i dag.", names=known, policy=policy)
    assert re.fullmatch(r"Vi talte med \[PERSON_\d\] i dag\.", out)


@pytest.mark.parametrize("policy", [Policy(), Policy.strict(), Policy.narrative()])
def test_a_second_stage_still_sees_a_longer_name_of_shared_words(policy):
    name = "Abdirizak Warsame Holm"
    model = Detector("model", "PERSON", re.compile(name), 0.85)
    known = ["Abdirizak Mohamed Warsame", "Abdirizak Farah", "Hodan Warsame"]
    (out,), _ = _run(f"Kære {name}", names=known, policy=policy, post_detectors=[model])
    assert out == "Kære [PERSON_1]"


def test_a_company_word_between_two_surnames_is_no_part_of_a_name():
    outs, _ = _run(
        "Med venlig hilsen\nHansen",
        "Vi talte med Karen Hansen Holding Jensen ApS i dag.",
        "Nordisk Holding ApS betalte.",
        policy=Policy.narrative(),
    )
    assert outs[2] == "Nordisk Holding ApS betalte."
