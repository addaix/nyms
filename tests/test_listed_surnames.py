"""A common surname that stands alone, and the initials of a known person (nyms#109, nyms#91).

The word before a listed surname never becomes part of a name: at the start of a sentence, or
after a trade, a firm or a place, nothing says it is a given name, and it would stand for that
person from then on. All text here is synthetic."""

import pytest

from nyms.core import Pseudonymiser
from nyms.detect import Detector, bundled_surnames, default_detectors
from nyms.policy import Policy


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
        ("M. Jensen ringede.", "[PERSON_1] ringede."),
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
    import re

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
