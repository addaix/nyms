"""Danish names from Statistics Denmark (nyms#5): the lists load and carry their source, the
new first names are replaced where main left them in clear, and no name that is mainly a word,
a place or a thing is bundled. The surnames ship as data; no detector reads them yet. A word
that is no given name before a surname (a trade, a place, a family: nyms#108) stays outside
the name, so it never stands for the person in a later document."""

import re
from importlib import resources

import pytest

from nyms import Pseudonymiser
from nyms.detect import bundled_first_names, bundled_surnames

NAMES = resources.files("nyms.data.names")
EVERYDAY_WORDS = {"per", "atlas", "liv", "mynte", "silke", "anker", "birk"}
EVERYDAY_WORDS |= {"vilde", "ebbe", "søs", "viola", "luna", "amaile"}
EVERYDAY_WORDS |= {"sander", "merle", "augusta", "alba", "carina", "elmer"}


#: a capitalised pair in running prose scores 0.5 on main already (nyms#108): these cases
#: are not made by the surname lists, which must not make them worse
PRE = "pre-existing on main: a capitalised pair mid-sentence is a person (nyms#108)"


def _ps():
    return Pseudonymiser("t", store={}, key=b"k" * 32)


def test_the_lists_load_with_the_hand_written_ones():
    assert {"alma", "frida", "rasmus"} <= bundled_first_names("da")
    assert {"jensen", "nielsen", "møller"} <= bundled_surnames("da")
    assert "jensen" not in bundled_first_names()


def test_every_bundled_list_names_its_source():
    notice = NAMES.joinpath("NOTICE.md").read_text("utf-8")
    for f in NAMES.iterdir():
        if f.name.endswith(".txt"):
            assert f"`{f.name}`" in notice, f.name
    assert "Source: Statistics Denmark" in notice


def test_no_everyday_word_is_bundled_as_a_name():
    assert not EVERYDAY_WORDS & (bundled_first_names() | bundled_surnames())


@pytest.mark.parametrize(
    "text, words",
    [
        # an unknown first name before a known surname, in running prose
        ("I går ringede Zerlinda Hansen igen.", ["Zerlinda", "Hansen"]),
        ("Mødet med Per Hansen er kl. 10.", ["Per", "Hansen"]),
        ("Vi skrev til Zerlinda Møller, som svarede.", ["Zerlinda", "Møller"]),
        ("Det er Zerlinda Jensens bil.", ["Zerlinda", "Jensens"]),
        ("Alma og Frida kommer.", ["Alma", "Frida"]),
    ],
)
def test_a_name_with_a_known_part_is_replaced(text, words):
    ps = _ps()
    out = ps.pseudonymise(text).text
    for w in words:
        assert not re.search(rf"(?<!\w){w}(?!\w)", out), (w, out)
    assert ps.reidentify(out).text == text


@pytest.mark.parametrize(
    "text",
    ["Per-project settings are stored.", "Liv og død.", "Atlas Copco 3"],
)
def test_an_everyday_word_is_no_person(text):
    assert "PERSON" not in _ps().pseudonymise(text).text, text


@pytest.mark.parametrize(
    "text",
    [
        "Vilde dyr lever i skoven.",
        "VILDE DYR OG TAMME",
        "Ebbe og flod.",
        "Viola and cello.",
        "Luna Park er åben hele sommeren.",
    ],
)
def test_a_new_name_that_is_also_a_word_is_left_out(text):
    assert "PERSON" not in _ps().pseudonymise(text).text, text


@pytest.mark.parametrize(
    "first, later",
    [
        # a surname pair the rule must not make: its first word would then stand for the
        # person in a later document of the project
        ("Ifølge Hansen var det forkert.", "Ifølge loven er det ulovligt."),
        ("Tak Hansen!", "Tak for i dag."),
        ("Store Møller kom forbi.", "Store dele af taget faldt."),
        ("Vi ringede til Bager Jensen i går.", "Bager i byen har lukket."),
        ("De bor på Hotel Christiansen i Vejle.", "Hotel d'Angleterre er dyrt."),
        ("Brevet kom fra Familien Jensen i Aarhus.", "Familien flyttede."),
        ("Aftalen med Møller Holding A/S er klar.", "Holding er et ord."),
        ("Smith Jensen & Co svarede.", "Smith kom ikke."),
    ],
)
def test_a_firm_place_or_common_word_before_a_surname_spreads_nowhere(first, later):
    ps = _ps()
    ps.pseudonymise(first)
    out = ps.pseudonymise(later).text
    assert "PERSON" not in out, (first, out)


@pytest.mark.parametrize(
    "first, later",
    [
        ("Dear Ms Larsen, thank you.", "Ms Larsen replied."),
        ("Advokat Hansen skrev.", "Advokat Mette Holm skrev."),
        ("Mr Hansen called.", "Hansen wrote."),
    ],
)
def test_a_title_stays_outside_the_name_in_every_document(first, later):
    ps = _ps()
    a = ps.pseudonymise(first).text
    b = ps.pseudonymise(later).text
    assert re.search(r"(Ms|Advokat|Mr) \[PERSON_1\]", a), a
    assert ps.reidentify(b).text == later, b


def test_a_word_that_is_no_given_name_stays_outside_the_name():
    out = (
        _ps().pseudonymise("Hun talte med Overlæge Nielsen; en overlæge ved det.").text
    )
    assert "Overlæge" in out, out


@pytest.mark.parametrize(
    "text, name",
    [
        ("Hjalte kommer i morgen.", "Hjalte"),
        ("Vi har talt med Vigga.", "Vigga"),
        ("Villum ringede.", "Villum"),
        ("Mohamed skrev igen.", "Mohamed"),
        ("Svar til Kaja om sagen.", "Kaja"),
        ("Hilsen Laurits", "Laurits"),
    ],
)
def test_a_first_name_main_left_in_clear_is_replaced(text, name):
    ps = _ps()
    out = ps.pseudonymise(text).text
    assert name not in out, out
    assert ps.reidentify(out).text == text


@pytest.mark.parametrize(
    "text",
    [
        "we flew to Augusta",
        "the constellation Carina",
        "Sander the boards",
        "Merle is a coat pattern",
        "Elmer's glue",
        "the Duke of Alba",
    ],
)
def test_a_name_that_is_mainly_a_place_or_a_thing_is_left_out(text):
    assert "PERSON" not in _ps().pseudonymise(text).text, text


@pytest.mark.parametrize(
    "text, kept, replaced",
    [
        ("Vi ringede til Bager Jensen i går.", "Bager", "Jensen"),
        ("Brevet kom fra Familien Jensen i Aarhus.", "Familien", "Jensen"),
        ("We wrote to Uncle Quorndal yesterday.", "Uncle", "Quorndal"),
        ("Hun talte med Overlæge Ada Nielsen.", "Overlæge", "Ada Nielsen"),
        ("Brevet kom fra Familien de Quorndahl i Aarhus.", "Familien", "Quorndahl"),
        ("Brevet kom fra Familien af Quorndahl i Aarhus.", "Familien", "Quorndahl"),
        ("We wrote to Doctor De Souza yesterday.", "Doctor", "Souza"),
        ("Brevet kom fra Familien De Neergaard i Aarhus.", "Familien", "Neergaard"),
        ("We wrote to Nurse Du Bois yesterday.", "Nurse", "Bois"),
    ],
)
def test_only_the_surname_after_such_a_word_is_replaced(text, kept, replaced):
    ps = _ps()
    out = ps.pseudonymise(text).text
    assert kept in out and not any(w in out for w in replaced.split()), out
    assert ps.reidentify(out).text == text


def test_no_word_kept_before_a_surname_is_a_given_name():
    from nyms.detect import bundled_first_names
    from nyms.lexicon import NOT_GIVEN_NAMES

    assert not NOT_GIVEN_NAMES & bundled_first_names()


def test_a_list_word_that_is_also_the_surname_stays_in_the_name():
    ps = _ps()
    text = "Vi ringede til Smed Smed Hansen i går."
    out = ps.pseudonymise(text).text
    assert "Smed" not in out and "Hansen" not in out, out
    assert ps.reidentify(out).text == text


@pytest.mark.parametrize(
    "text", ["Vi ringede til Bager Og Quorndahl i går.", "We wrote to Uncle The Quorndahl today."]
)
def test_where_the_word_cannot_be_kept_out_the_run_is_replaced_as_on_main(text):
    out = _ps().pseudonymise(text).text
    assert "Quorndahl" not in out, out



@pytest.mark.parametrize(
    "text",
    [
        "Brev til Familien Jensen. Anne Jensen ringede senere.",
        "We wrote to Adjunkt Smith and to Mary Smith.",
        "Hr. Holm sagde ja. Anne Holm kommer i morgen.",  # nyms#120
        "Vi talte med Mette og Mette Holm kom.",
        "Vi ringede til Bager Quorndahl-Bager i går.",
    ],
)
def test_a_surname_kept_apart_round_trips_beside_a_full_name(text):
    ps = _ps()
    out = ps.pseudonymise(text).text
    assert "Quorndahl" not in out and "Jensen" not in out and "Holm" not in out, out
    assert ps.reidentify(out).text == text



def test_a_word_kept_apart_is_no_component_of_a_longer_name():
    from nyms.policy import Policy

    ps = Pseudonymiser("t", store={}, key=b"k" * 32, policy=Policy.strict())
    text = "Hej Familien Jensen. Vi har talt med Familien Jensen om sagen."
    out = ps.pseudonymise(text).text
    assert ps.reidentify(out).text == text, out


def test_the_same_document_gives_the_same_output_again():
    ps = _ps()
    text = "Hr. Holm sagde ja. Anne Holm kommer i morgen."
    first = ps.pseudonymise(text).text
    again = ps.pseudonymise(text).text
    assert first == again and ps.reidentify(again).text == text, (first, again)


@pytest.mark.parametrize(
    ("first", "later", "word"),
    [
        ("Peter Smed Jensen kom.", "Smed ringede.", "Smed"),
        ("Hans Bager Quorndahl kom.", "Bager ringede.", "Bager"),
        ("John Captain Smith came.", "Later Captain replied.", "Captain"),
    ],
)
def test_a_word_inside_a_full_name_is_still_its_component(first, later, word):
    ps = _ps()
    ps.pseudonymise(first)
    assert word not in ps.pseudonymise(later).text


@pytest.mark.parametrize(
    "text",
    [
        "Hans Fisker kom. Vi talte med Fisker Jensen om båden.",
        "Anne Hotel kom. Brev fra Hotel Quorndahl.",
    ],
)
def test_a_word_kept_apart_before_another_surname_is_no_component(text):
    ps = _ps()
    out = ps.pseudonymise(text).text
    assert ps.reidentify(out).text == text, out


def test_a_known_lone_value_keeps_the_component_score():
    from nyms.policy import Policy

    ps = Pseudonymiser(
        "t", store={}, key=b"k" * 32,
        policy=Policy.default(min_score_by_type={"PERSON": 0.9}),
    )  # fmt: skip
    ps.pseudonymise("Hr. Holm ringede.")
    out = ps.pseudonymise("Anne Holm kom. Senere ringede Holm. Holms bil.").text
    assert "Holm" not in out, out


@pytest.mark.parametrize(
    ("first", "later"),
    [
        ("Peter Smed Jensen kom.", "Senere ringede Smed Jensen."),
        ("Peter Smed Jensen kom.", "Senere ringede SMED JENSEN."),
        ("John Captain Smith came.", "Later I told Captain I would come."),
        ("John Captain Smith came.", "We met Captain Monday."),
        ("Peter Smed Jensen kom.", "Spørg Smed Mandag."),
    ],
)
def test_a_word_of_a_known_name_is_replaced_unless_it_describes_another(first, later):
    ps = _ps()
    ps.pseudonymise(first)
    out = ps.pseudonymise(later).text
    assert not re.search(r"Smed|SMED|Captain|Jensen|JENSEN", out), out


def test_a_word_before_a_particle_and_another_surname_describes_it():
    ps = _ps()
    text = "Anne Bager Holm kom. Senere kom Bager von Quorndahl."
    out = ps.pseudonymise(text).text
    assert ps.reidentify(out).text == text, out


@pytest.mark.parametrize(
    "text",
    [
        "Peter Smed Jensen kom. Vi ringede til Smed Jensen.",
        "Peter Smed Jensen kom. Vi så Smed Jensens bil.",
        "Anne Bager Holm kom. Senere kom Bager Holm igen.",
    ],
)
@pytest.mark.parametrize("strict", [False, True])
def test_the_tail_of_a_name_in_the_same_document_is_replaced_whole(text, strict):
    from nyms.policy import Policy

    policy = Policy.strict() if strict else Policy.default()
    ps = Pseudonymiser("t", store={}, key=b"k" * 32, policy=policy)
    out = ps.pseudonymise(text).text
    assert not re.search(r"Smed|Bager|Jensen|Holm", out), out
    assert ps.reidentify(out).text == text, out


@pytest.mark.parametrize("strict", [False, True])
def test_a_tail_seen_once_leaves_the_surname_a_component(strict):
    from nyms.policy import Policy

    policy = Policy.strict() if strict else Policy.default()
    ps = Pseudonymiser("t", store={}, key=b"k" * 32, policy=policy)
    ps.pseudonymise("Peter Smed Quorndahl kom.")
    ps.pseudonymise("Vi ringede til Smed Quorndahl.")
    assert "Quorndahl" not in ps.pseudonymise("Quorndahl ringede i dag.").text


def test_a_list_word_before_another_persons_surname_is_no_component():
    ps = _ps()
    text = "Brev fra Hotel Quorndahl til HOTEL The Zorbeth Quorndahl i går."
    out = ps.pseudonymise(text).text
    assert ps.reidentify(out).text == text, out


def test_a_name_that_is_the_tail_of_another_without_a_list_word_is_its_own_person():
    ps = _ps()
    for text in ("Anne Marie Holm kom.", "Marie Holm ringede.", "Marie kom."):
        out = ps.pseudonymise(text).text
        assert ps.reidentify(out).text == text, out


def test_a_name_under_a_sign_off_after_much_white_space_is_replaced():
    ps = _ps()
    out = ps.pseudonymise("Best regards," + " " * 300 + "\nZorbeth Quorndahl Jensen").text
    assert "Quorndahl" not in out, out
