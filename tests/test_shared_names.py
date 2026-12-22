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
