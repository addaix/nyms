"""``Pseudonymiser(prefilter=True)`` accepts a detector that is a plain function (nyms#45)."""

import re

from nyms import Pseudonymiser
from nyms.policy import Policy
from nyms.spans import Span


def find_codenames(text):
    """A function detector: no ``entity_type`` attribute."""
    return [
        Span(m.start(), m.end(), "ORG", m.group(), 0.9, "codenames")
        for m in re.finditer(r"Zorbex", text)
    ]


def test_detector_filter_keeps_a_function_detector():
    assert Policy.default().detector_filter([find_codenames]) == [find_codenames]


def test_prefilter_true_runs_a_function_detector_without_raising():
    p = Pseudonymiser(detectors=[find_codenames], prefilter=True, key=b"\x01" * 32)
    out = p.pseudonymise("Zorbex pays.")
    assert "Zorbex" not in str(getattr(out, "text", out))


def test_detector_filter_still_drops_a_declared_type_the_policy_ignores():
    class Dated:
        entity_type = "DATE"

        def __call__(self, text):
            return []

    policy = Policy.identifiers()
    assert not policy.wants("DATE")
    assert policy.detector_filter([Dated(), find_codenames]) == [find_codenames]
