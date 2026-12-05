"""The re-identification probe: kept quasi-identifiers, and a fake model's guesses. No model runs."""

import json

import pytest

from nyms import DeidentificationError, Pseudonymiser, qi_report
from nyms.probe import PROBE_SCHEMA, local_probe, parse_guesses

TEXT = (
    "Rasmus Jensen, born 3 March 1980, is a surgeon in Aarhus.\n\n"
    "Mette Holm moved on 1 June 2022. Invoice due 2 July 2022."
)


def _result():
    return Pseudonymiser(store={}, key=b"k" * 32).pseudonymise(TEXT)


def test_kept_quasi_identifiers_are_listed_by_type_and_by_person():
    r = _result()
    rep = qi_report(r)
    assert "3 March 1980" in rep.kept_by_type["DATE"] and "1 June 2022" in rep.kept_by_type["DATE"]
    persons = {s for sp, s in r.replacements if sp.entity_type == "PERSON"}
    assert len(persons) == 2
    first, second = sorted(persons, key=r.text.index)
    assert ("DATE", "3 March 1980") in rep.per_person[first]
    assert ("DATE", "1 June 2022") in rep.per_person[second]
    assert ("DATE", "1 June 2022") not in rep.per_person[first]
    assert rep.guesses == [] and rep.probe is None


def test_the_probe_sees_the_pseudonymised_text_only_and_its_guesses_are_reported():
    r = _result()
    seen = []

    def fake(system, user, schema):
        seen.append(user)
        assert schema is PROBE_SCHEMA
        return json.dumps({"guesses": [{"about": "[PERSON_1]", "guess": "a surgeon in Aarhus", "basis": "surgeon in Aarhus", "confidence": 0.7}]})

    rep = qi_report(r, probe=fake, name="fake")
    assert "Rasmus" not in seen[0] and "Mette" not in seen[0] and "[PERSON_1]" in seen[0]
    assert rep.probe == "fake" and rep.guesses[0].guess == "a surgeon in Aarhus"
    assert rep.to_dict()["guesses"][0]["confidence"] == 0.7


def test_a_failing_probe_raises_without_the_text():
    def boom(system, user, schema):
        raise RuntimeError(user)  # a backend error that quotes the text

    with pytest.raises(DeidentificationError) as e:
        qi_report(_result(), probe=boom, name="fake")
    assert "surgeon" not in str(e.value) and e.value.__cause__ is None and e.value.__context__ is None


@pytest.mark.parametrize("reply", ["", "not json", "[]", '{"guesses": "x"}', '{"guesses": [{"about": "a"}]}'])
def test_a_malformed_reply_gives_no_guesses(reply):
    assert parse_guesses(reply) == []


def test_the_local_probe_refuses_a_remote_server():
    probe = local_probe(url="http://example.org:11434")
    with pytest.raises(DeidentificationError, match="not on this machine"):
        probe("s", "u", {})
