"""Tests for the detector seam (model detectors, named detections), the keyed-hash surrogate,
project settings and the fleet-facing text functions. No network: model backends are fakes."""

import json

import pytest

from nyms import Pseudonymiser
from nyms.detection import detection_detectors, parse_detection
from nyms.errors import DeidentificationError
from nyms.model_detect import JevDetector, ModelDetector, candidate_spans, locate
from nyms.surrogates import KeyedHash

KEY = b"\x01" * 32
TEXT = (
    "Hi team, Lena Marquardt (lena.m@example.org) asked whether Zorbex can pay. "
    "Tobi says hi. Details: https://example.org/u/tobi-ventris"
)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("NYMS_KEY", KEY.hex())
    import nyms.text

    nyms.text._cache.clear()
    yield tmp_path
    nyms.text._cache.clear()


def fake_complete(entities):
    calls = []

    def complete(system, user, schema):
        calls.append(user)
        return json.dumps({"entities": entities})

    complete.calls = calls
    return complete


# --------------------------------------------------------------------------- model detectors


def test_model_detector_locates_every_occurrence_and_ignores_inventions():
    complete = fake_complete(
        [
            {"text": "Tobi", "type": "PERSON"},
            {"text": "Ghost Person", "type": "PERSON"},  # not in the text
            {"text": "[PERSON_1]", "type": "PERSON"},  # an echoed placeholder
            {"text": "Zorbex", "type": "NOT_A_TYPE"},
        ]
    )
    spans = ModelDetector(complete)("Tobi met tobi and Tobias. [PERSON_1] too.")
    assert [(s.start, s.text) for s in spans] == [(0, "Tobi")]


def test_locate_falls_back_to_case_and_space_tolerance():
    spans = locate("Mail LENA  MARQUARDT now", [{"text": "Lena Marquardt", "type": "PERSON"}])
    assert [s.text for s in spans] == ["LENA  MARQUARDT"]


def test_model_failure_raises_and_never_quotes_the_text():
    def broken(system, user, schema):
        raise TimeoutError("boom")

    with pytest.raises(DeidentificationError) as e:
        ModelDetector(broken)(TEXT)
    assert "Lena" not in str(e.value)
    with pytest.raises(DeidentificationError):
        ModelDetector(lambda *a: "I cannot help with that")(TEXT)


def test_model_detector_alone_and_after_the_deterministic_pass():
    ents = [{"text": "Tobi", "type": "PERSON"}, {"text": "Lena Marquardt", "type": "PERSON"}]
    alone = Pseudonymiser(store={}, detectors=[ModelDetector(fake_complete(ents))])
    out = alone.pseudonymise(TEXT).text
    assert "Tobi " not in out and "Lena" not in out
    complete = fake_complete(ents)
    after = Pseudonymiser(store={}, post_detectors=[ModelDetector(complete)])
    out = after.pseudonymise(TEXT).text
    # the model saw text where the deterministic pass had already replaced the e-mail
    assert "lena.m@example.org" not in complete.calls[0]
    assert "Tobi says" not in out and "lena.m@example.org" not in out


def test_a_name_inside_a_kept_url_is_not_replaced_by_the_post_pass():
    ents = [{"text": "tobi", "type": "PERSON"}, {"text": "Tobi", "type": "PERSON"}]
    p = Pseudonymiser(store={}, post_detectors=[ModelDetector(fake_complete(ents))])
    out = p.pseudonymise(TEXT).text
    assert "https://example.org/u/tobi-ventris" in out


def test_jev_detector_judges_candidates():
    def post(payload):
        answers = {}
        for qid, q in payload["questions"].items():
            marked = q["instructions"].rsplit("⟦", 1)[1].split("⟧")[0]
            sensitive = marked in ("Lena Marquardt", "Tobi")
            answers[qid] = {
                "choice": "person" if sensitive else "none",
                "probabilities": {"person": 0.9, "none": 0.1}
                if sensitive
                else {"person": 0.1, "none": 0.9},
            }
        return {"answers": answers}

    spans = JevDetector(post=post)(TEXT)
    assert {s.text for s in spans} == {"Lena Marquardt", "Tobi"}
    assert all(s.entity_type == "PERSON" for s in spans)


def test_candidates_never_include_placeholders():
    texts = {s.text for s in candidate_spans("[PERSON_1] and ##PERSON_ab12cd34ef## met Bo")}
    assert texts == {"Bo"}


def test_detection_names():
    assert parse_detection("deterministic+local") == ["deterministic", "local"]
    with pytest.raises(ValueError):
        parse_detection("deterministic+gpt")
    first, post = detection_detectors("deterministic+claude")
    assert first and len(post) == 1 and post[0].name == "claude:haiku"


# --------------------------------------------------------------------------- keyed hash


def test_keyed_hash_round_trip_prefix_safety_and_plain_restore():
    p = Pseudonymiser(store={}, strategy=KeyedHash(KEY), names=["Lena Marquardt"])
    r = p.pseudonymise("Ring Lena Marquardt, lena.m@example.org, eller Lena Marquardts chef.")
    assert "Lena" not in r.text and "lena.m" not in r.text
    assert r.text.count("##PERSON_") == 2
    from nyms.text import restore

    assert restore(r.text, p.mapping.to_dict()) == (
        "Ring Lena Marquardt, lena.m@example.org, eller Lena Marquardts chef."
    )
    # what models do to the tokens: case, lost hashes, a bare TYPE_digest
    token = next(iter(p.mapping.to_dict()))
    mangled = f"{token.lower()} / {token[1:]} / {token.strip('#')}"
    assert p.reidentify(mangled).text.count(p.mapping.original(token)) == 3
    assert p.pseudonymise(r.text).text == r.text  # idempotent


def test_keyed_hash_is_deterministic_across_stores_and_typed():
    a = Pseudonymiser(store={}, strategy=KeyedHash(KEY)).pseudonymise("bo@example.org").text
    b = Pseudonymiser(store={}, strategy=KeyedHash(KEY)).pseudonymise("BO@example.org ").text
    c = Pseudonymiser(store={}, strategy=KeyedHash(b"\x02" * 32)).pseudonymise("bo@example.org").text
    assert a.strip() == b.strip() != c.strip()
    assert a.startswith("##EMAIL_")


def test_hash_tokens_from_elsewhere_are_never_re_detected():
    p = Pseudonymiser(store={})
    assert p.pseudonymise("From ##PERSON_ab12cd34ef## today").text == (
        "From ##PERSON_ab12cd34ef## today"
    )


# --------------------------------------------------------------------------- settings and text


def test_text_functions_follow_project_settings(env):
    from nyms.settings import configure, project_settings
    from nyms.text import (
        pseudonymise_text,
        pseudonymise_texts,
        reidentify_text,
        table,
        unmatched_tokens,
    )

    configure("comms", strategy="keyed-hash", policy="identifiers")
    assert project_settings("comms")["strategy"] == "keyed-hash"
    out = pseudonymise_text("Lena Marquardt wrote from lena.m@example.org", project="comms")
    assert "##EMAIL_" in out and "lena.m" not in out
    assert reidentify_text(out, project="comms") == "Lena Marquardt wrote from lena.m@example.org"
    many = pseudonymise_texts(
        ["Mail lena.m@example.org", "", "Call +45 12 34 56 78", "nothing here"], project="comms"
    )
    assert len(many) == 4 and many[1] == "" and many[3] == "nothing here"
    assert many[0] == "Mail " + out.split("from ")[1]  # same token in the batch
    assert "12 34 56 78" not in many[2]
    assert unmatched_tokens("##PERSON_0000000000## and [CPR_9]") == [
        "##PERSON_0000000000##",
        "[CPR_9]",
    ]
    assert all(v != k for k, v in table("comms").items())


def test_learn_false_writes_nothing_and_matches_a_later_learned_token(env):
    from nyms.settings import configure
    from nyms.text import pseudonymise_text, table

    configure("search", strategy="keyed-hash")
    q = pseudonymise_text("from:ada@example.org", project="search", learn=False)
    assert table("search") == {}
    stored = pseudonymise_text("Mail from ada@example.org", project="search")
    assert q.split(":", 1)[1] in stored


def test_detection_override_avoids_the_model(env):
    from nyms.settings import configure
    from nyms.text import pseudonymise_text

    configure("m", detection="deterministic+local", local_model="no-such-model",
              ollama_url="http://127.0.0.1:9")  # fmt: skip
    with pytest.raises(DeidentificationError):
        pseudonymise_text("Lena wrote", project="m")
    assert pseudonymise_text("x@example.org", project="m", detection="deterministic") != (
        "x@example.org"
    )


def test_configure_rejects_unknown_values(env):
    from nyms.settings import configure

    with pytest.raises(ValueError):
        configure("p", detection="nope")
    with pytest.raises(ValueError):
        configure("p", strategy="sha1")
    with pytest.raises(ValueError):
        configure("p", colour="blue")
