"""A surname before its initials ("Holm, M."), and a declared name that is also a label word
at every place overlaps are resolved (nyms#91). Synthetic text, invented names."""

import inspect
import re

import pytest

from nyms import Policy, Pseudonymiser
from nyms.spans import Span


def _run(*texts, names=("Mette Karen Holm",), policy=Policy.default, **kwargs):
    p = Pseudonymiser(
        "t", store={}, key=b"k" * 32, names=list(names), policy=policy(), **kwargs
    )
    return [p.pseudonymise(text).text for text in texts]


@pytest.mark.parametrize("policy", [Policy.default, Policy.strict])
@pytest.mark.parametrize(
    ("text", "out"),
    [
        ("Holm, M. ringede.", "[PERSON_1] ringede."),
        ("jf. Holm, M. K. (2020).", "jf. [PERSON_1] (2020)."),
        ("jf. Holm, M.K., side 4.", "jf. [PERSON_1], side 4."),
        ("jf. Holm, K.", "jf. [PERSON_1], K."),  # someone else's initial, or none
        ("jf. Holm, M. P. nu.", "jf. [PERSON_1], M. P. nu."),
        ("Holm, MK. og flere", "[PERSON_1], MK. og flere"),
        ("Holm, m. kaffe", "[PERSON_1], m. kaffe"),  # "med"
        ("Holm,\nM. K.", "[PERSON_1],\nM. K."),
    ],
)
def test_the_initials_after_a_known_surname_go_with_it(policy, text, out):
    assert _run(text, policy=policy) == [out]


@pytest.mark.parametrize(
    "text",
    [
        "Holm, M. Quorndahl og Lund",
        "Holm, M. von Quorndahl og Lund",
        "Holm, M. d'Angelo og Lund",
        "Holm, M. d\u2019Angelo og Lund",
    ],
)
def test_the_initial_of_the_next_name_of_a_list_is_that_ones(text):
    assert _run(text) == ["[PERSON_1], [PERSON_2] og Lund"]


@pytest.mark.parametrize("policy", [Policy.default, Policy.strict])
@pytest.mark.parametrize("name", ["Bo Holm", "Ea Holm", "Hr. Bo Holm", "Peter Holm"])
@pytest.mark.parametrize("initials", ["M.", "M. K."])
def test_the_surname_of_somebody_else_is_not_cut_off(policy, name, initials):
    text = f"Mødet: {name}, {initials} ringede."
    p = Pseudonymiser(
        "t", store={}, key=b"k" * 32, names=["Mette Karen Holm"], policy=policy()
    )
    out = p.pseudonymise(text).text
    assert out.endswith(f"[PERSON_1], {initials} ringede."), out
    assert p.reidentify(out).text == text


def test_a_postcode_before_the_surname_stays_hidden():
    (out,) = _run("2100 Holm, M. K. ringede.", policy=Policy.strict)
    assert "2100" not in out and "Holm" not in out


@pytest.mark.parametrize("text", ["Holm, M. ringede.", "M. Holm ringede."])
def test_the_initials_of_a_person_of_an_earlier_text(text):
    _, out = _run("Mette Holm kom.", text, names=())
    assert out == "[PERSON_1] ringede."


@pytest.mark.parametrize("second_stage", [False, True])
def test_a_declared_surname_that_is_a_label_word_is_never_stripped(second_stage):
    """What a stronger reading leaves of a declared name is a name, whatever the lists say
    of its words; of any other name it is a label, in clear."""

    def sure(text):
        return [Span(0, 13, "ADDRESS", "Nyvej ved Kim", 1.0, "sure")]

    def model(text):
        return [Span(10, 17, "PERSON", "Kim Ceo", 0.9, "model")]

    text = "Nyvej ved Kim Ceo ringede."
    given = {"detectors": [sure, model]}
    if second_stage:
        given = {"detectors": [], "post_detectors": [sure, model]}
    for names, hidden in (
        (["Lone Ceo"], True),
        (["Lone Ceo", "Bo Ceo"], True),
        ([], False),
    ):
        p = Pseudonymiser("t", store={}, key=b"k" * 32, names=names, **given)
        out = p.pseudonymise(text).text
        assert ("Ceo" not in out) == hidden, (names, out)
        if not second_stage:
            assert ("Ceo" in {s.text for s in p.detect(text)}) == hidden


def test_every_overlap_is_resolved_with_the_declared_words(monkeypatch):
    """A declared name is no label word wherever spans are resolved: in ``detect``, in both
    passes, for what a rejected span held, and for what the second stage found."""
    import sys

    from nyms import core

    resolve, called_from = core.resolve_overlaps, {}

    def spy(spans, **words):
        line = sys._getframe(1).f_lineno
        called_from[line] = words
        return resolve(spans, **words)

    def model(text):
        return [
            Span(m.start(), m.end(), "DATE", m[0], 0.9, "model")
            for m in re.finditer("foråret", text)
        ]

    monkeypatch.setattr(core, "resolve_overlaps", spy)
    p = Pseudonymiser(
        "t",
        store={},
        key=b"k" * 32,
        names=["Lone Ceo"],
        policy=Policy.narrative(),
        post_detectors=[model],
    )
    text = "Mette Holm, 2100 Lone Ceo kom i foråret. Firmaet Anne Bager ApS."
    p.detect(text)
    p.pseudonymise(text)
    source = inspect.getsource(core).splitlines()
    calls = [n for n, line in enumerate(source, 1) if "resolve_overlaps(" in line]
    assert len(called_from) == len(calls), (sorted(called_from), calls)
    for line, words in called_from.items():
        assert words and "ceo" not in words["not_names"] | words["nobodys"], line
