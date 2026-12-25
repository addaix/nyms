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
    assert shared_components(names) == {"holm"}
    assert not shared_components(["Rasmus Jensen"])


@POLICIES
@pytest.mark.parametrize(
    "texts",
    [
        [
            "Robert kom.",
            "Mette Roberts kom.",
            "Rasmus Roberts kom.",
            "Roberts ringede.",
        ],
        ["Robert, Mette Roberts og Rasmus Roberts kom. Roberts ringede."],
        [
            "William Holm kom.",
            "Mette Williams og Ea Williams kom.",
            "Williams ringede.",
        ],
        # a genitive seen first, then its base form: the genitive keeps its "s" from then on
        ["Hr. Vexholts kom.", "Hr. Vexholt kom.", "Hr. Vexholts kom igen."],
    ],
)
def test_a_shared_name_that_ends_in_s_keeps_it(texts, policy):
    _run(texts, policy=policy)


VEXHOLTS = "Mette Vexholt kom. Rasmus Vexholt kom."


def test_a_shared_surname_is_part_of_an_unknown_persons_name():
    # "Vexholt" is a value of its own by the third text, and still a shared word
    texts = [
        VEXHOLTS,
        "Vexholt ringede.",
        "Vi så Z. Vexholt i går, og Quorn de Vexholt.",
    ]
    outs = _run(texts)
    assert re.fullmatch(r"Vi så \[PERSON_\d+\] i går, og \[PERSON_\d+\]\.", outs[-1]), (
        outs
    )


class _FullNames:
    """A model that knows full names only, and remembers what it was shown."""

    name, entity_type, is_model = "fake_model", "PERSON", True

    def __init__(self):
        self.seen = []

    def __call__(self, text):
        from nyms.spans import Span

        self.seen.append(text)
        for m in re.finditer(r"Zorb (?:de )?Vexholt|Vexholt, Zorb", text):
            yield Span(m.start(), m.end(), "PERSON", m.group(), 0.9, "fake_model")


@pytest.mark.parametrize(
    "text", ["Zorb Vexholt kom.", "Zorb de Vexholt kom.", "Vexholt, Zorb kom."]
)
def test_the_model_pass_sees_an_unknown_name_with_a_shared_surname_whole(text):
    model = _FullNames()
    p = Pseudonymiser("t", store={}, key=b"k" * 32, post_detectors=[model])
    p.pseudonymise(VEXHOLTS + " Vexholt ringede.")
    out = p.pseudonymise(text).text
    assert "Zorb" not in out and "Vexholt" not in out, out
    assert p.reidentify(out).text == text


def test_what_the_model_pass_does_not_find_is_replaced_after_it():
    model = _FullNames()
    p = Pseudonymiser(
        "t",
        store={},
        key=b"k" * 32,
        post_detectors=[model],
        names=["Mette Vexholt", "Rasmus Vexholt"],
    )
    out = p.pseudonymise("Quorn Vexholt kom, og siden ringede Vexholt.").text
    assert "Vexholt" not in out
    # both are shown: a name the model could read is worth more than hiding a surname
    assert model.seen[-1].count("Vexholt") == 2


def test_a_shared_word_is_not_taken_out_of_a_date_or_an_allowed_name():
    p = Pseudonymiser("t", store={}, key=b"k" * 32, names=["Hope May", "Tom May"])
    assert p.pseudonymise("On 3 May 2024 we met.").text == "On 3 May 2024 we met."
    p = Pseudonymiser(
        "t",
        store={},
        key=b"k" * 32,
        policy=Policy.default(allow=frozenset({"mette vexholt"})),
    )
    p.pseudonymise("Ea Vexholt og Rasmus Vexholt kom.")
    assert p.pseudonymise("Mette Vexholt kom.").text == "Mette Vexholt kom."


class _Knows:
    """A model that reports the given texts, each with its type."""

    name, entity_type, is_model = "fake_model", "PERSON", True

    def __init__(self, **texts):
        self.texts = texts

    def __call__(self, text):
        from nyms.spans import Span

        for entity_type, values in self.texts.items():
            for value in values:
                for m in re.finditer(re.escape(value), text):
                    yield Span(
                        m.start(), m.end(), entity_type, value, 0.9, "fake_model"
                    )


@pytest.mark.parametrize(
    "known, text, model",
    [
        (
            "Mette Jensen Holm kom. Rasmus Jensen Holm kom.",
            "Zorb Jensen Holm ringede i går.",
            {"PERSON": ["Zorb Jensen Holm"]},
        ),
        *(
            (VEXHOLTS, f"{name} ringede i går.", {kind: [name]})
            for kind, name in [
                ("ORG", "Quorn & Vexholt"),
                ("ORG", "Quorn, Zorb og Vexholt"),
                ("PERSON", "Zorb-Vexholt"),
                ("PERSON", "Vexholt (Zorb)"),
                ("PERSON", 'Zorb "Zip" Vexholt'),
                ("PERSON", "zorb Vexholt"),
            ]
        ),
    ],
)
def test_the_model_pass_reads_a_name_around_a_shared_word_whole(known, text, model):
    p = Pseudonymiser("t", store={}, key=b"k" * 32, post_detectors=[_Knows(**model)])
    p.pseudonymise(known)
    out = p.pseudonymise(text).text
    assert re.fullmatch(r"\[(?:PERSON|ORG)_\d+\] ringede i går\.", out), out
    assert p.reidentify(out).text == text


@POLICIES
def test_an_allowed_shared_word_does_not_uncover_a_longer_name(policy):
    p = Pseudonymiser(
        "t",
        store={},
        key=b"k" * 32,
        policy=getattr(Policy, policy)(allow=frozenset({"holm"})),
    )
    p.pseudonymise("Mette Holm kom. Rasmus Holm kom.")
    out = p.pseudonymise("Vi så Z. Holm i går, og Z. de Holm.").text
    assert "Holm" not in out and "Z." not in out, out


def test_an_initial_before_a_shared_word_at_a_line_end_is_replaced():
    outs = _run([VEXHOLTS, "Vi så J. Vexholt\nMette Vexholt kom."])
    assert "J." not in outs[-1] and "Vexholt" not in outs[-1], outs


def test_a_shared_word_beside_an_issued_surrogate_leaves_it_whole():
    from nyms.surrogates import KeyedWords

    p = Pseudonymiser("t", store={}, key=b"k" * 32, strategy=KeyedWords(b"k" * 32))
    p.pseudonymise(VEXHOLTS)
    p.pseudonymise("Hr. Vexholt kom. Hans Dahl kom.")
    surrogate = p.mapping.surrogate_of("PERSON", "Hans Dahl")
    assert surrogate in p.pseudonymise(f"Vi så {surrogate} Vexholt.").text


@pytest.mark.parametrize("post", [[], [_Knows()]])
@pytest.mark.parametrize(
    "text", ["On 3 May 2024 we met.", "In May 2024 we met.", "Den 3.-5. May 2024."]
)
def test_a_month_is_no_shared_name(text, post):
    names = ["Hope May", "Tom May"]
    p = Pseudonymiser("t", store={}, key=b"k" * 32, names=names, post_detectors=post)
    assert p.pseudonymise(text).text == text
    assert "May" not in p.pseudonymise("Then May called.").text


def test_with_a_model_pass_an_allowed_full_name_stays_whole():
    p = Pseudonymiser(
        "t",
        store={},
        key=b"k" * 32,
        policy=Policy.default(allow=frozenset({"mette vexholt"})),
        post_detectors=[_Knows()],
    )
    p.pseudonymise("Ea Vexholt og Rasmus Vexholt kom.")
    out = p.pseudonymise("Ea Vexholt og Mette Vexholt kom.").text
    assert out.endswith("og Mette Vexholt kom."), out


@POLICIES
def test_a_shared_word_inside_a_longer_shared_one_gives_way(policy):
    names = ["Bo Smed", "Ib Smed", "Mette Smed-Lund", "Ea Smed-Lund"]
    texts = ["Smed-Lund kom.", "Smed-Lunds bil og Smed.", "Smed ringede."]
    for out in _run(texts, policy=policy, names=names):
        assert "Smed" not in out and "Lund" not in out, out


MODEL = pytest.mark.parametrize("post", [[], [_Knows()]], ids=["", "model"])


def _project(policy="default", post=(), **kwargs):
    return Pseudonymiser(
        "t",
        store={},
        key=b"k" * 32,
        policy=getattr(Policy, policy)(),
        post_detectors=list(post),
        **kwargs,
    )


@MODEL
@POLICIES
@pytest.mark.parametrize(
    "text",
    [
        "Vexholt-Hans kom.",
        "Vexholt-Lund kom.",
        "Vexholt-Hans Dahl kom.",
        "Dahl-Vexholt kom.",
    ],
)
def test_a_shared_word_joined_to_a_known_name_is_not_left_in_clear(text, policy, post):
    p = _project(policy, post)
    p.pseudonymise("Mette Vexholt og Rasmus Vexholt kom med Hans Dahl og Ea Lund.")
    out = p.pseudonymise(text).text
    assert not re.search("Vexholt|Hans|Lund|Dahl", out), out


@MODEL
@POLICIES
def test_a_shared_double_surname_is_one_value(policy, post):
    p = _project(policy, post)
    p.pseudonymise("Mette Vexholt-Lund, Rasmus Vexholt-Lund og Ea Lund kom.")
    out = p.pseudonymise("Vexholt-Lund ringede.").text
    assert re.fullmatch(r"\[PERSON_\d+\] ringede\.", out), out
    assert p.reidentify(out).text == "Vexholt-Lund ringede."


@MODEL
@POLICIES
@pytest.mark.parametrize(
    "texts",
    [
        ["Hr. Thomas kom. Mette Thoma og Rasmus Thoma kom. Thoma ringede."],
        ["Mette Thoma og Rasmus Thoma kom.", "Hr. Thomas kom, og Thoma ringede."],
        ["Hr. Holms kom. Mette Holm og Rasmus Holm kom. Holm ringede."],
    ],
)
def test_a_shared_word_never_takes_the_s_of_another_name(texts, policy, post):
    p = _project(policy, post)
    for text in texts:
        assert p.reidentify(p.pseudonymise(text).text).text == text


@MODEL
def test_a_name_after_a_number_is_replaced_once_it_is_known_alone(post):
    p = _project(post=post)
    p.pseudonymise("Hr. May kom. Mette May og Rasmus May kom.")
    assert "May" not in p.pseudonymise("Room 12 May sat down.").text
    assert p.pseudonymise("On 3 May 2024 we met.").text == "On 3 May 2024 we met."


@MODEL
def test_a_part_of_a_shared_word_another_span_cuts_is_replaced(post):
    p = _project(post=post)
    p.pseudonymise("Zerlinda Quorn-Marie og William Quorn-Marie kom.")
    out = p.pseudonymise("Sag om Quorn-Marie, Z. Quorn-Marie og Hope.").text
    assert "Quorn" not in out and "Marie" not in out, out


def test_a_shared_surname_a_model_calls_a_company_stays_a_name():
    model = _Knows(ORG=["Vexholt", "Vexholt (Zorb)"])
    p = _project(post=[model])
    p.pseudonymise(VEXHOLTS)
    assert p.pseudonymise("Så ringede Vexholt.").text == "Så ringede [PERSON_3]."
    assert "Zorb" not in p.pseudonymise("Vexholt (Zorb) kom.").text


MOVED = [
    {"DATE": "shift"},
    {"DATE": "month"},
    {"DATE": "year"},
    {"EMAIL": "mask", "PHONE": "mask"},
    {"ADDRESS": "generalise", "POSTCODE_CITY": "generalise"},
]


@MODEL
@pytest.mark.parametrize("actions", MOVED, ids=lambda a: "-".join([*a, *a.values()]))
@pytest.mark.parametrize(
    "names, texts, words",
    [
        (
            ["May-Britt Jensen", "May-Britt Holm"],
            ["May-Britt ringede.", "Vi ses kl. 12 May-Britt kommer også."],
            "May|Britt",
        ),
        (
            ["Kim May-Lund", "Marie May-Lund"],
            ["Hr. May-Lund ringede.", "Kl. 12 May-Lund gik."],
            "May|Lund",
        ),
        (["Ea May", "Bo May"], ["Hr. May kom.", "Kl. 12 May gik."], "May"),
        (
            ["Ea O'Brien", "Bo O'Brien"],
            ["Write to O'Brien-Smith@example.com.", "O'Brien Allé 3, 8000 Aarhus C."],
            "O'Brien",
        ),
        (
            ["Ea Vexholt-Lund", "Bo Vexholt-Lund"],
            ["Hr. Vexholt-Lund kom.", "Vexholt-Lund-Holm Allé 3, 8000 Aarhus C."],
            "Vexholt|Lund",
        ),
    ],
)
def test_a_shared_word_across_the_edge_of_a_span_changed_in_place(
    names, texts, words, actions, post
):
    p = Pseudonymiser(
        "t",
        store={},
        key=b"k" * 32,
        names=names,
        policy=Policy.default(actions=actions),
        post_detectors=post,
        places={"8000": ["Midtjylland"]},
    )
    for text in texts:
        out = p.pseudonymise(text).text
        assert not re.search(words, out), out
        if "DATE" in actions:  # a masked or generalised value never comes back whole
            assert p.reidentify(out).text == text


@MODEL
@pytest.mark.parametrize("policy", ["default", "strict", "narrative"])
@pytest.mark.parametrize(
    "text",
    [
        "Sag 3. Lund-May 2024 kom.",
        "Mette og Lund-May 12 kom.",
        "Kl. 12 May-Britt og Mette gik.",
        "3.-5. May-Britt/Mette gik.",
    ],
)
@pytest.mark.parametrize("first", ["", "Hr. Lund-May ringede."])
def test_a_month_in_a_double_name_is_no_date(policy, text, first, post):
    p = Pseudonymiser(
        "t",
        store={},
        key=b"k" * 32,
        names=["Kim Lund-May", "Marie Lund-May", "Ea May-Britt", "Bo May-Britt"],
        policy=getattr(Policy, policy)(),
        post_detectors=post,
    )
    p.pseudonymise(first)
    out = p.pseudonymise(text).text
    assert not re.search("Lund|May|Britt", out), out
    assert p.reidentify(out).text == text


@MODEL
@pytest.mark.parametrize("policy", ["default", "strict", "narrative"])
@pytest.mark.parametrize(
    "names, texts, words",
    [
        # "May 12" is no date here, and "12. juni 2024" must not go out unmoved
        (
            ["Kim Lund-May", "Ea Lund-May"],
            ["Hilsen\nLund-May\n12. juni 2024"],
            "Lund|May",
        ),
        (["Kim Lund-May", "Ea Lund-May"], ["Signed: Lund-May 12, 2024"], "Lund|May"),
        (
            ["May-Li Jensen", "May-Li Holm"],
            ["Fru May-Li ringede.", "Vi ses kl. 12 May-Li kommer også."],
            "May|Li",
        ),
        (["Kim May", "Ea May"], ["May kom. Kl. 12 May gik."], "May"),
        # a new person whose first name is the shared one
        (
            ["May-Britt Jensen", "May-Britt Holm"],
            ["Kl. 12 May-Britt Berg kom.", "Kære May-Britt Berg,"],
            "May|Britt|Berg",
        ),
        # the shared name is a stored value already, in the date's way
        (
            ["Kim May", "Ea Jensen", "Bo Jensen"],
            ["Jensen-May ringede.", "Hilsen\nJensen-May\n12. juni 2024"],
            "Jensen|May",
        ),
        (
            ["May-Lis Jensen", "May-Lis Holm"],
            ["May-Lis ringede.", "Kl. 12 May-Lis bil."],
            "May|Lis",
        ),
    ],
)
def test_a_name_that_runs_into_a_date_goes_whole(names, texts, words, policy, post):
    p = Pseudonymiser(
        "t",
        store={},
        key=b"k" * 32,
        names=names,
        policy=getattr(Policy, policy)(),
        post_detectors=post,
    )
    for text in texts:
        out = p.pseudonymise(text).text
        assert not re.search(rf"\b(?:{words})\b", out), out
        assert p.reidentify(out).text == text


@pytest.mark.parametrize(
    "text", ["In mid-May 2024 he left.", "April-May 2024 was wet."]
)
def test_a_month_with_its_year_stays_a_date_after_a_hyphen(text):
    p = Pseudonymiser("t", store={}, key=b"k" * 32, names=["Kim May", "Ea May"])
    p.pseudonymise("May called.")
    assert "May 2024" in p.pseudonymise(text).text


@MODEL
@pytest.mark.parametrize("policy", ["default", "strict", "narrative"])
def test_a_new_name_after_a_number_is_known_from_then_on(policy, post):
    p = Pseudonymiser(
        "t",
        store={},
        key=b"k" * 32,
        names=["May-Britt Jensen", "May-Britt Holm"],
        policy=getattr(Policy, policy)(),
        post_detectors=post,
    )
    token = p.pseudonymise("Kl. 12 May-Britt Berg kom.").text.split()[2]
    assert p.pseudonymise("Berg ringede.").text == f"{token} ringede."


def test_the_genitive_of_one_persons_double_surname_is_kept():
    p = Pseudonymiser(
        "t", store={}, key=b"k" * 32, names=["Ole Holm", "Ea Jensen", "Bo Jensen"]
    )
    p.pseudonymise("Mette Jensen-Holm kom.")
    out = p.pseudonymise("Jensen-Holms bil holder her.").text
    assert p.reidentify(out).text == "Jensen-Holms bil holder her."
    assert p.reidentify("Svar: " + out).text == "Svar: Mette Jensen-Holms bil holder her."
