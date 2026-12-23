"""Tests for the detector seam (model detectors, named detections), the keyed-hash surrogate,
project settings and the text-in, text-out functions. No network: model backends are fakes."""

import json

import pytest

from nyms import Pseudonymiser
from nyms.detection import detection_detectors, parse_detection
from nyms.errors import DeidentificationError
from nyms.model_detect import (
    JevDetector,
    ModelDetector,
    candidate_spans,
    locate,
)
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


@pytest.mark.parametrize("kind", ["Full name", "JOB_TITLE", "LOCATION", "NRP", None])
@pytest.mark.parametrize("words", ["Quibb Vantor", "Vantor/K7-4411-99B", "7731-0042"])
def test_an_item_reported_under_a_type_outside_the_list_raises(kind, words):
    # a backend that only passes the schema on may answer with a type of its own, or none
    ents = [{"text": "Tobi", "type": "PERSON"}, {"text": words, "type": kind}]
    detector = ModelDetector(fake_complete(ents))
    p = Pseudonymiser(store={}, detectors=[detector])
    with pytest.raises(DeidentificationError, match="outside its list") as e:
        p.pseudonymise(f"Tobi met {words} there.")
    assert words not in str(e.value)
    # not in the text: nothing is left out
    assert len(detector("Tobi met Ann.")) == 1


def test_a_second_pass_raises_only_for_what_the_first_left():
    text = "Tobi met Quibb Vantor there, the lame flautist."
    ents = [{"text": "Quibb Vantor", "type": "Full name"}]
    p = Pseudonymiser(store={}, post_detectors=[ModelDetector(fake_complete(ents))])
    assert "Quibb" not in p.pseudonymise(text).text
    ents.append({"text": "the lame flautist", "type": "TRAIT"})
    p = Pseudonymiser(store={}, post_detectors=[ModelDetector(fake_complete(ents))])
    with pytest.raises(DeidentificationError, match="outside its list"):
        p.pseudonymise(text)


def test_words_that_listed_items_cover_do_not_raise():
    ents = [
        {"text": "Fenwick", "type": "Surname"},
        {"text": "Orla Fenwick", "type": "PERSON"},
    ]
    assert [s.text for s in locate("Orla Fenwick called.", ents)] == ["Orla Fenwick"]
    with pytest.raises(DeidentificationError):
        locate("Orla Fenwick called. Fenwick left.", ents)


def test_only_a_span_that_is_always_replaced_covers():
    text = "See https://ex.example/quibb-vantor today."
    ents = [
        {"text": "https://ex.example/quibb-vantor", "type": "URL"},
        {"text": "quibb-vantor", "type": "USERNAME"},
    ]
    with pytest.raises(DeidentificationError):
        ModelDetector(fake_complete(ents), types=("PERSON", "URL"))(text)


def test_a_type_of_the_caller_matches_itself_however_it_is_written():
    ents = [{"text": "zorbitis", "type": "health condition"}]
    spans = locate("Tobi has zorbitis", ents, types=("PERSON", "HEALTH CONDITION"))
    assert [s.entity_type for s in spans] == ["HEALTH CONDITION"]


@pytest.mark.parametrize(
    "text, ents, types",
    [
        # an alias whose place a listed type of another kind takes
        ("ask quibb.example now", [("quibb.example", "NAME"), ("quibb.example", "URL")], None),
        # only a name covers
        ("quibb77 vantor wrote", [("quibb77 vantor", "ID_NUMBER"), ("vantor", "NICK")], None),
        # a part covered is not covered
        ("Orla Fenwick Quibb called", [("Orla Fenwick", "PERSON"), ("Fenwick Quibb", "Nick")], None),
        # an alias of a type that was not asked for
        ("ask Quibb now", [("Quibb", "NAME")], ("ORG",)),
    ],
)
def test_an_item_that_names_do_not_cover_raises(text, ents, types):
    items = [{"text": t, "type": k} for t, k in ents]
    kw = {"types": iter(types)} if types else {}
    for order in (1, -1):
        with pytest.raises(DeidentificationError, match="outside its list"):
            ModelDetector(fake_complete(items[::order]), **kw)(text)
        kw = {"types": iter(types)} if types else {}


def test_an_alias_beside_its_own_type_is_one_item():
    ents = [{"text": "q@vantor.example", "type": k} for k in ("EMAIL_ADDRESS", "EMAIL")]
    spans = locate("write q@vantor.example", ents, types=iter(("EMAIL",)))
    assert [s.entity_type for s in spans] == ["EMAIL"]


def test_a_detector_reads_its_types_at_every_call():
    ents = [{"text": "Tobi", "type": "person "}]
    detector = ModelDetector(fake_complete(ents), types=iter(["PERSON"]))
    for _ in range(2):
        assert [s.entity_type for s in detector("Tobi left")] == ["PERSON"]


@pytest.mark.parametrize(
    "reported, kept",
    [("NAME", "PERSON"), ("person name", "PERSON"), ("PASSWORD", "CREDENTIAL")],
)
def test_an_alias_of_a_listed_type_is_that_type(reported, kept):
    spans = locate("ask Quibb", [{"text": "Quibb", "type": reported}])
    assert [s.entity_type for s in spans] == [kept]


@pytest.mark.parametrize("order", [1, -1])
def test_a_listed_type_wins_over_an_alias(order):
    ents = [{"text": "Quibb", "type": "PASSWORD"}, {"text": "Quibb", "type": "PERSON"}]
    spans = locate("ask Quibb", ents[::order])
    assert [s.entity_type for s in spans] == ["PERSON"]


def test_a_number_a_model_reports_unquoted_is_located_or_raises():
    detector = ModelDetector(
        lambda *a: '{"entities": [{"text": 90417265, "type": "PHONE"}]}'
    )
    spans = detector("Call 90417265.")
    assert [(s.text, s.entity_type) for s in spans] == [("90417265", "PHONE")]
    with pytest.raises(DeidentificationError):
        detector("Call 90 41 72 65.")


@pytest.mark.parametrize(
    "entry",
    ["Quibb", {"name": "Quibb", "type": "PERSON"}, {"text": ["Quibb"]}, {"text": True}]
    + [["Quibb", "PERSON"], {"text": None, "name": "Quibb"}, {"text": "", "name": "Quibb"}, {"text": None, "value": 90417265}, {"quibb": 0.9}],
)
@pytest.mark.parametrize("wrap", [True, False])
def test_an_entry_that_cannot_be_read_raises(entry, wrap):
    entries = [{"text": "Tobi", "type": "PERSON"}, entry]
    reply = json.dumps({"entities": entries} if wrap else entries)
    with pytest.raises(DeidentificationError) as e:
        ModelDetector(lambda *a: reply)("Tobi and Quibb")
    assert "Quibb" not in str(e.value)


@pytest.mark.parametrize("entry", [None, {}, {"text": None, "type": "PERSON"}, {"text": "", "score": 0.9}]
)
def test_an_entry_that_names_nothing_is_no_item(entry):
    assert ModelDetector(fake_complete([entry]))("Tobi, None") == []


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


def test_a_name_a_model_flags_inside_a_kept_url_is_replaced_in_both_slots():
    # the URL is kept, but the model was asked about exactly that name: privacy over the link
    ents = [{"text": "tobi", "type": "PERSON"}, {"text": "Tobi", "type": "PERSON"}]
    for slot in ("detectors", "post_detectors"):
        p = Pseudonymiser(store={}, **{slot: [ModelDetector(fake_complete(ents))]})
        out = p.pseudonymise(TEXT).text
        assert "tobi" not in out.lower(), slot
        # (re-identified, the URL's "tobi" comes back as the first-seen form, "Tobi")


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
              ollama_url="http://127.0.0.1:9")  # fmt: skip (nothing listens on port 9)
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


def test_local_detector_refuses_a_server_elsewhere():
    from nyms.model_detect import local_detector

    with pytest.raises(DeidentificationError, match="not on this machine"):
        local_detector(url="http://10.1.2.3:11434")("Ada Lovelace wrote.")
    # building one never fails (re-identification builds the project's detectors)
    assert local_detector(url="http://10.1.2.3:11434").name.startswith("local:")


# --------------------------------------------------------------------------- review regressions


def test_learn_false_calls_never_lose_a_learning_call_s_records(env):
    import threading

    from nyms.settings import configure
    from nyms.text import pseudonymise_text, reidentify_text, table, unmatched_tokens

    configure("race", strategy="keyed-hash")
    outs, errors = [], []

    def learner(i):
        try:
            for j in range(15):
                outs.append(pseudonymise_text(f"Mail p{i}x{j}@example.org", project="race"))
        except Exception as e:  # pragma: no cover - the assertion reports it
            errors.append(e)

    def searcher():
        for j in range(30):
            pseudonymise_text(f"Mail q{j}@example.org", project="race", learn=False)

    ts = [threading.Thread(target=learner, args=(i,)) for i in range(3)]
    ts += [threading.Thread(target=searcher) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not errors
    issued = set(table("race"))
    for o in outs:  # every token a learning call issued is in the table and restores
        assert not unmatched_tokens(reidentify_text(o, project="race"))
    assert len(issued) == 45


def _writer(args):
    root, n, i = args
    from nyms import Pseudonymiser

    p = Pseudonymiser("xp", rootdir=root)
    return [(f"w{i}n{j}@example.org", p.pseudonymise(f"to w{i}n{j}@example.org").text) for j in range(n)]


def test_two_processes_writing_one_counter_project_never_share_a_surrogate(tmp_path):
    from concurrent.futures import ProcessPoolExecutor

    from nyms import Pseudonymiser

    with ProcessPoolExecutor(3) as ex:
        results = [r for rs in ex.map(_writer, [(str(tmp_path), 20, i) for i in range(3)]) for r in rs]
    p = Pseudonymiser("xp", rootdir=str(tmp_path))
    for value, out in results:
        assert p.reidentify(out).text == f"to {value}"


def test_jev_error_body_is_a_failure_not_a_miss():
    for body in ({}, {"error": "rate limited"}, {"answers": {"q0": {"choice": "person"}}}):
        with pytest.raises(DeidentificationError):
            JevDetector(post=lambda payload, b=body: b)(TEXT)


def test_a_value_the_post_pass_reported_once_is_replaced_everywhere():
    seen = []

    def complete(system, user, schema):  # reports the name only on its first call
        seen.append(1)
        ents = [{"text": "Zorblat Quux", "type": "PERSON"}] if len(seen) == 1 else []
        return json.dumps({"entities": ents})

    text = "Zorblat Quux wrote.\n\n" + "filler " * 1200 + "\n\nRegards, Zorblat Quux"
    p = Pseudonymiser(store={}, post_detectors=[ModelDetector(complete, max_chars=2000)])
    assert "Zorblat" not in p.pseudonymise(text).text


def test_a_name_across_a_chunk_cut_is_seen_whole():
    text = "x" * 5990 + " Zorblat Quux met us " + "y" * 100

    def complete(system, user, schema):
        ents = [{"text": "Zorblat Quux", "type": "PERSON"}] if "Zorblat Quux" in user else []
        return json.dumps({"entities": ents})

    spans = ModelDetector(complete)(text)
    assert [text[s.start : s.end] for s in spans] == ["Zorblat Quux"]


def test_stage_one_model_detectors_run_once_per_chunk():
    complete = fake_complete([{"text": "Tobi", "type": "PERSON"}])
    Pseudonymiser(store={}, detectors=[ModelDetector(complete)]).pseudonymise(TEXT)
    assert len(complete.calls) == 1


def test_a_batch_text_holding_the_separator_keeps_its_place(env):
    from nyms.text import BATCH_SEPARATOR, pseudonymise_texts

    texts = ["a", "b", f"Hello{BATCH_SEPARATOR}later"]
    out = pseudonymise_texts(texts, project="sep", detection="deterministic")
    assert out[:2] == ["a", "b"] and out[2].startswith("Hello")


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_a_batch_text_holding_part_of_the_separator_keeps_its_place(env, newline):
    """Every split point: a prefix ends the first text, the rest opens the second (nyms#117)."""
    from nyms.text import BATCH_SEPARATOR, pseudonymise_texts

    def separator_at(i):
        head, tail = BATCH_SEPARATOR[:i], BATCH_SEPARATOR[i:]
        return (part.replace("\n", newline) for part in (head, tail))

    for i in range(len(BATCH_SEPARATOR) + 1):
        head, tail = separator_at(i)
        for texts in (["x" + head, "y"], ["x", tail + "y"], ["x" + head, tail + "y"]):
            out = pseudonymise_texts(texts, project="sep", detection="deterministic")
            assert out == texts, i


def test_configure_refuses_a_string_for_encrypt(env):
    from nyms.settings import configure

    with pytest.raises(ValueError):
        configure("typed", encrypt="False")


def test_the_version_tag_follows_the_source_checkout():
    import re
    from pathlib import Path

    import nyms.text

    pyproject = Path(nyms.text.__file__).resolve().parents[1] / "pyproject.toml"
    if not pyproject.exists():
        pytest.skip("installed from a wheel")
    want = re.search(r'^version\s*=\s*"([^"]+)"', pyproject.read_text(), re.M).group(1)
    assert nyms.text.pseudonymise_texts.version == f"nyms {want}"


# ------------------------------------------------------------------------------- as_type


def _typed_project(env, name):
    from nyms.settings import configure

    configure(name, strategy="keyed-hash", detection="deterministic")


def test_a_value_known_to_be_a_person_is_replaced_alone_and_later_in_text(env):
    from nyms.text import pseudonymise_text, reidentify_text, table

    _typed_project(env, "typed")
    bare = pseudonymise_text("Marta Lindqvist", project="typed", as_type="PERSON")
    assert "Marta" not in bare and bare.startswith("##PERSON_")
    inside = pseudonymise_text("Reply from Marta Lindqvist: done", project="typed")
    assert bare in inside and "Marta" not in inside
    handle = pseudonymise_text("nodefan", project="typed", as_type="PERSON")
    assert handle.startswith("##PERSON_")
    sentence = pseudonymise_text("thanks nodefan, merged. Nodefan?", project="typed")
    assert sentence.count(handle) == 2 and "odefan" not in sentence
    assert reidentify_text(sentence, project="typed").startswith("thanks nodefan, merged.")
    assert "nodefan" in table("typed").values()


def test_without_the_hint_a_bare_lowercase_handle_stays(env):
    from nyms.text import pseudonymise_text

    _typed_project(env, "untyped")
    assert pseudonymise_text("nodefan", project="untyped") == "nodefan"


def test_a_short_common_word_is_replaced_as_the_value_but_not_inside_other_text(env):
    from nyms.text import pseudonymise_text

    _typed_project(env, "common")
    assert pseudonymise_text("will", project="common", as_type="PERSON") != "will"
    assert pseudonymise_text("I will go on 1. jan. 2024", project="common") == (
        "I will go on 1. jan. 2024"
    )


def test_a_decomposed_unicode_value_is_replaced_like_its_composed_form(env):
    from nyms.text import pseudonymise_text

    _typed_project(env, "nfd")
    decomposed = "jörgfan"
    out = pseudonymise_text(decomposed, project="nfd", as_type="PERSON")
    assert out.startswith("##PERSON_")
    assert pseudonymise_text("hi jörgfan", project="nfd") == f"hi {out}"


def test_the_hint_with_learn_false_writes_nothing_and_matches_the_learned_token(env):
    from nyms.text import pseudonymise_text, table

    _typed_project(env, "probe")
    query = pseudonymise_text("nodefan", project="probe", learn=False, as_type="PERSON")
    assert table("probe") == {}
    assert query == pseudonymise_text("nodefan", project="probe", as_type="PERSON")


def test_the_hint_covers_a_batch_and_leaves_a_token_alone(env):
    from nyms.text import pseudonymise_text, pseudonymise_texts, table

    _typed_project(env, "batch")
    first = pseudonymise_text("Ada Lovelace", project="batch", as_type="PERSON")
    out = pseudonymise_texts(
        [first, "nodefan", "", "Ada Lovelace"], project="batch", as_type="PERSON"
    )
    assert out[0] == first and out[3] == first and out[2] == ""
    assert out[1].startswith("##PERSON_")
    assert set(table("batch").values()) == {"Ada Lovelace", "nodefan"}


def test_a_value_with_a_token_among_other_text_is_refused_and_nothing_is_stored(env):
    from nyms.errors import DeidentificationError
    from nyms.text import pseudonymise_text, table

    _typed_project(env, "poison")
    token = pseudonymise_text("Ada Lovelace", project="poison", as_type="PERSON")
    before = table("poison")
    with pytest.raises(DeidentificationError, match="token"):
        pseudonymise_text(f"{token} fan", project="poison", as_type="PERSON")
    assert table("poison") == before


def test_the_hint_is_checked_before_anything_runs(env):
    from nyms.text import pseudonymise_text, pseudonymise_texts, table

    _typed_project(env, "strict")
    with pytest.raises(ValueError, match="entity type"):
        pseudonymise_text("x", project="strict", as_type="PERSN")
    with pytest.raises(ValueError, match="one short line"):
        pseudonymise_text("a\nb", project="strict", as_type="PERSON")
    with pytest.raises(ValueError, match="one short line"):
        pseudonymise_texts(["ok", "x" * 500], project="strict", as_type="PERSON")
    assert table("strict") == {}


def test_a_known_lowercase_organisation_is_still_matched_whatever_its_case(env):
    from nyms.text import pseudonymise_text

    _typed_project(env, "orgs")
    token = pseudonymise_text("nodefan", project="orgs", as_type="ORG")
    assert pseudonymise_text("NODEFAN and Nodefan", project="orgs") == f"{token} and {token}"
