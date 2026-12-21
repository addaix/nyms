"""Tests for nyms: fixtures (Danish, English, credentials), leakage, round trip, consistency."""

import json
import re
from pathlib import Path

import pytest

from nyms import (
    Aliases,
    Counter,
    KeyedWords,
    MappingStore,
    Policy,
    Pseudonymiser,
    RandomWords,
    detect,
    normalise,
    readable,
    words_from_bytes,
)
from nyms.detect import cpr_mod11_ok, cvr_ok, iban_ok
from nyms.mapping import encrypted, local_mapping_store

FIXTURES = Path(__file__).parent / "fixtures"
EXPECTED = json.loads((FIXTURES / "expected.json").read_text("utf-8"))
KNOWN_NAMES = ["Rasmus Østergaard Jensen", "Eleanor Whitfield"]


def _compact(entity_type_hint: str, s: str) -> str:
    return normalise(entity_type_hint, s)


@pytest.mark.parametrize("fixture", sorted(EXPECTED))
def test_fixture_leakage_and_coverage(fixture):
    text = (FIXTURES / fixture).read_text("utf-8")
    p = Pseudonymiser(store={}, names=KNOWN_NAMES)
    result = p.pseudonymise(text)
    out = result.text
    for value in EXPECTED[fixture]["must_replace"]:
        assert value in text, f"fixture {fixture} lacks {value!r}"
        assert value not in out, f"{value!r} leaked in {fixture}"
        digits = re.sub(r"\D", "", value)
        if len(digits) >= 8:
            assert digits not in re.sub(r"\D", "", out), f"digits of {value!r} leaked in {fixture}"
    detected = {s.text for s in result.replaced} | {s.text for s in result.kept}
    for value in EXPECTED[fixture]["must_detect_kept"]:
        assert any(value in d or d in value for d in detected), f"{value!r} not detected in {fixture}"
        assert value in out, f"{value!r} should have been kept by the default policy"
    assert result.report["caveat"]


@pytest.mark.parametrize("fixture", sorted(EXPECTED))
def test_round_trip_restores_every_original(fixture):
    text = (FIXTURES / fixture).read_text("utf-8")
    p = Pseudonymiser(store={}, names=KNOWN_NAMES)
    result = p.pseudonymise(text)
    back = p.reidentify(result.text)
    assert back.unmatched == []
    assert back.restored == len(result.replacements)
    for span, _ in result.replacements:
        assert span.text in back.text
    assert p.check(result.text) == []
    assert p.check(text) != []


def test_strict_policy_replaces_dates_and_round_trips():
    text = (FIXTURES / "da_lejesag.md").read_text("utf-8")
    p = Pseudonymiser(store={}, policy=Policy.strict(), names=KNOWN_NAMES)
    r = p.pseudonymise(text)
    assert "15. marts 2024" not in r.text
    assert p.reidentify(r.text).text == text or p.check(r.text) == []


def test_same_person_same_surrogate_across_documents_and_genitive():
    store = {}
    p = Pseudonymiser(store=store)
    a = p.pseudonymise("Rasmus Jensen skrev.")
    b = Pseudonymiser(store=store).pseudonymise("Rasmus Jensens svar. RASMUS JENSEN igen.")
    assert a.text == "[PERSON_1] skrev."
    assert b.text == "[PERSON_1]s svar. [PERSON_1] igen."


def test_two_people_one_surname_get_two_surrogates():
    p = Pseudonymiser(store={})
    r = p.pseudonymise("Hans Jensen og Mette Jensen mødtes.")
    assert r.text == "[PERSON_1] og [PERSON_2] mødtes."


def test_tolerant_reidentification_and_prefix_safety():
    p = Pseudonymiser(store={})
    for i in range(1, 12):
        p.mapping.add("PERSON", f"Person Nummer{i}")
    assert p.mapping.surrogate_of("PERSON", "Person Nummer11") == "[PERSON_11]"
    r = p.reidentify("[PERSON_11] og [person 1] og PERSON_2 og [ PERSON-3 ]s og [PERSON_99]")
    assert r.text == "Person Nummer11 og Person Nummer1 og Person Nummer2 og Person Nummer3s og [PERSON_99]"
    assert r.unmatched == ["[PERSON_99]"]
    assert r.restored == 4


def test_aliases_and_known_names():
    strategy = Aliases({"Vesterbro Ejendomme ApS": "the landlord"}, fallback=Counter())
    p = Pseudonymiser(store={}, strategy=strategy, names=["Vesterbro Ejendomme ApS"], policy=Policy.default().with_names("Vesterbro Ejendomme ApS"))
    r = p.pseudonymise("Vesterbro Ejendomme ApS afviste kravet.")
    assert r.text == "the landlord afviste kravet."
    assert p.reidentify("Svar til the landlord.").text == "Svar til Vesterbro Ejendomme ApS."


def test_keyed_words_deterministic_per_key_and_type():
    k1, k2 = b"a" * 32, b"b" * 32
    s1 = KeyedWords(k1)("CPR", "010190-1234", vault=MappingStore({}))
    assert s1 == KeyedWords(k1)("CPR", "010190-1234", vault=MappingStore({}))
    assert s1 != KeyedWords(k2)("CPR", "010190-1234", vault=MappingStore({}))
    assert s1 != KeyedWords(k1)("PHONE", "010190-1234", vault=MappingStore({}))
    assert re.fullmatch(r"\[CPR:[a-z]+-[a-z]+\]", s1)
    person = KeyedWords(k1)("PERSON", "Hans Jensen", vault=MappingStore({}))
    assert re.fullmatch(r"[A-Z][a-z]+ [A-Z][a-z]+", person)
    assert readable("x", key=k1) == readable("x", key=k1) and "-" in readable("x", key=k1)


def test_word_surrogates_round_trip_exact_case_only():
    p = Pseudonymiser(store={}, strategy=KeyedWords(b"k" * 32))
    r = p.pseudonymise("Rasmus Jensen (CPR 010190-1234) ringede.")
    back = p.reidentify(r.text)
    assert "Rasmus Jensen" in back.text and "010190-1234" in back.text
    # A name-shaped surrogate is matched exactly (case included) so ordinary prose is left alone;
    # a bracketed one stays tolerant.
    lowered = p.reidentify(r.text.lower())
    assert "Rasmus Jensen" not in lowered.text and "010190-1234" in lowered.text
    person_surrogate = next(sur for span, sur in r.replacements if span.entity_type == "PERSON")
    assert p.reidentify(f"the {person_surrogate.lower()} is a creek").text == f"the {person_surrogate.lower()} is a creek"


def test_random_words_unique():
    vault = MappingStore({}, strategy=RandomWords())
    seen = {vault.add("PERSON", f"P{i}") for i in range(50)}
    assert len(seen) == 50


def test_words_from_bytes_bits():
    assert words_from_bytes(bytes([0, 0, 0, 1]), n=2) == ["aardvark", "abandoned"]
    assert len(set(words_from_bytes(bytes(range(32)), n=3))) >= 2


def test_validators():
    assert cpr_mod11_ok("211062-5629") and not cpr_mod11_ok("010190-1234")
    assert cvr_ok("10150817") and not cvr_ok("12345678")
    assert iban_ok("GB29 NWBK 6016 1331 9268 19") and not iban_ok("GB29 NWBK 6016 1331 9268 18")


def test_cpr_without_mod11_is_still_detected():
    spans = detect("Personnummer 010190-1234 er ikke mod-11-gyldigt.")
    assert [(s.entity_type, s.text) for s in spans] == [("CPR", "010190-1234")]


def test_policy_identifiers_keeps_amounts():
    p = Pseudonymiser(store={}, policy=Policy.identifiers())
    r = p.pseudonymise("Beløb: 12.500 kr. til Hans Jensen.")
    assert "12.500 kr." in r.text and "[PERSON_1]" in r.text
    assert any(k.entity_type == "AMOUNT" for k in r.kept)


def test_policy_serialises():
    pol = Policy.default().with_names("Acme ApS")
    assert Policy.from_dict(pol.to_dict()) == pol


def test_local_store_persists_and_encrypts(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    pytest.importorskip("cryptography")
    key = b"z" * 32
    store = local_mapping_store("proj", rootdir=tmp_path, codec=encrypted(key))
    p = Pseudonymiser("proj", store=store, key=key)
    p.pseudonymise("Hans Jensen, 12 34 56 78")
    raw = b"".join(f.read_bytes() for f in (tmp_path / "proj" / "mapping").iterdir())
    assert b"Jensen" not in raw
    again = Pseudonymiser("proj", store=local_mapping_store("proj", rootdir=tmp_path, codec=encrypted(key)), key=key)
    assert again.reidentify("[PERSON_1]").text == "Hans Jensen"


def test_cli_smoke(tmp_path, monkeypatch, capsys):
    import io
    import cw
    from nyms.tools import _dispatch_funcs

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    src = tmp_path / "in.txt"
    src.write_text("Hans Jensen, tlf. 12 34 56 78", "utf-8")
    out = io.StringIO()
    assert cw.dispatch(_dispatch_funcs, convention=cw.Convention(naming=cw.BY_NAME_IF_KWONLY), argv=["pseudonymise", "--path", str(src), "--project", "t1", "--out", str(tmp_path / "o.txt")], out=out) == 0
    assert (tmp_path / "o.txt").read_text("utf-8") == "[PERSON_1], tlf. [PHONE_1]"
    out = io.StringIO()
    assert cw.dispatch(_dispatch_funcs, convention=cw.Convention(naming=cw.BY_NAME_IF_KWONLY), argv=["reidentify", "--path", str(tmp_path / "o.txt"), "--project", "t1"], out=out) == 0
    assert "Hans Jensen" in out.getvalue()
    out = io.StringIO()
    assert cw.dispatch(_dispatch_funcs, convention=cw.Convention(naming=cw.BY_NAME_IF_KWONLY), argv=["check", "Hans Jensen igen", "--project", "t1"], out=out) == 0
    assert "Hans Jensen" in out.getvalue()
    out = io.StringIO()
    assert cw.dispatch(_dispatch_funcs, convention=cw.Convention(naming=cw.BY_NAME_IF_KWONLY), argv=["readable", "010190-1234", "--project", "t1"], out=out) == 0
    assert re.fullmatch(r"([a-z]+|yo-yo)-([a-z]+|yo-yo)\n", out.getvalue())  # the list has "yo-yo"


# --------------------------------------------------------------------------- review regressions


def test_identifier_inside_a_kept_url_is_still_replaced():
    p = Pseudonymiser(store={})
    r = p.pseudonymise("Link: https://x.dk/cpr/010190-1234 og https://x.dk/?mail=rasmus.jensen@example.dk")
    assert "010190-1234" not in r.text and "rasmus.jensen@example.dk" not in r.text
    assert any(k.entity_type == "URL" for k in r.kept)


def test_all_caps_names_are_whole():
    p = Pseudonymiser(store={})
    r = p.pseudonymise("SAGSØGTE: METTE HOLM. Senere skrev Mette Holm igen.")
    assert r.text == "SAGSØGTE: [PERSON_1]. Senere skrev [PERSON_1] igen."


def test_surname_ending_in_s_is_not_mutilated():
    p = Pseudonymiser(store={})
    r = p.pseudonymise("Niels Thomas kom.")
    assert r.text == "[PERSON_1] kom." and p.mapping.original("[PERSON_1]") == "Niels Thomas"


def test_genitive_seen_first_relinks_to_base_form():
    p = Pseudonymiser(store={})
    a = p.pseudonymise("Rasmus Jensens bil.")
    b = p.pseudonymise("Rasmus Jensen kom.")
    assert a.text == "[PERSON_1] bil." and b.text == "[PERSON_1] kom."
    assert p.mapping.original("[PERSON_1]") == "Rasmus Jensen"


def test_unicode_nfd_and_non_danish_letters():
    import unicodedata

    p = Pseudonymiser(store={})
    nfd = unicodedata.normalize("NFD", "Søren Østergård Jensen bor på Nørrebrogade 12, 2200 København N.")
    r = p.pseudonymise(nfd)
    assert r.text == "[PERSON_1] bor på [ADDRESS_1]."
    r2 = Pseudonymiser(store={}).pseudonymise("Her mødtes Łukasz Nowak og Ayşe Çelik og José Núñez.")
    assert r2.text == "Her mødtes [PERSON_1] og [PERSON_2] og [PERSON_3]."


def test_scaled_amounts():
    p = Pseudonymiser(store={})
    r = p.pseudonymise("Kravet er 1,2 mio. kr. og 2 mio. kr. i alt, samt kr. 1.200,50.")
    assert r.text == "Kravet er [AMOUNT_1] og [AMOUNT_2] i alt, samt [AMOUNT_3]."


def test_report_attributes_spans_to_the_detector_that_found_them():
    p = Pseudonymiser(store={})
    r = p.pseudonymise("Rasmus Jensen, CPR 010190-1234, 12 34 56 78, Vesterbro Ejendomme ApS")
    by = r.report["replaced_by_detector"]
    assert "known_values" not in by and by["cpr"] == 1 and by["dk_phone"] == 1 and by["org_name"] == 1
    assert "known_values" in r.report["detectors_run"]


def test_name_components_resolve_to_the_known_person():
    p = Pseudonymiser(store={}, names=["Rasmus Jensen"])
    r = p.pseudonymise("Rasmus Jensen kom. Rasmus gik. Jensen blev. Jensens bil.")
    assert r.text == "[PERSON_1] kom. [PERSON_1] gik. [PERSON_1] blev. [PERSON_1]s bil."
    r2 = Pseudonymiser(store={}).pseudonymise("Anne-Marie Nielsen og H.C. Andersen mødtes.")
    assert r2.text == "[PERSON_1] og [PERSON_2] mødtes."


def test_surrogate_canon_collision_is_rejected_and_output_is_idempotent():
    strategy = Aliases({"Mette Holm": "Person 1"}, fallback=Counter())
    p = Pseudonymiser(store={}, strategy=strategy, names=["Mette Holm", "Hans Jensen"])
    p.pseudonymise("Hans Jensen kom.")
    with pytest.raises(ValueError):
        p.pseudonymise("Mette Holm kom.")
    q = Pseudonymiser(store={}, strategy=KeyedWords(b"k" * 32))
    once = q.pseudonymise("Hans Jensen mødte Mette Holm.")
    twice = q.pseudonymise(once.text)
    assert twice.text == once.text and len(q.mapping) == 2


def test_two_instances_on_one_store_stay_consistent(tmp_path):
    store = lambda: local_mapping_store("q", rootdir=tmp_path)  # noqa: E731
    a = Pseudonymiser("q", store=store(), key=b"k" * 32)
    b = Pseudonymiser("q", store=store(), key=b"k" * 32)
    a.pseudonymise("Hans Jensen")
    assert b.pseudonymise("Hans Jensen og Mette Holm").text == "[PERSON_1] og [PERSON_2]"


def test_codec_mismatch_is_a_clear_error(tmp_path):
    pytest.importorskip("cryptography")
    from nyms.mapping import StoreError

    local_mapping_store("enc", rootdir=tmp_path, codec=encrypted(b"k" * 32))
    with pytest.raises(StoreError):
        local_mapping_store("enc", rootdir=tmp_path)


def test_bare_eight_digit_number_needs_context_to_be_a_cvr():
    p = Pseudonymiser(store={})
    assert p.pseudonymise("Faktura nr. 10150817 betalt.").text == "Faktura nr. 10150817 betalt."
    assert p.pseudonymise("CVR 10150817 betalt.").text == "CVR [CVR_1] betalt."


def test_labelled_case_id_keeps_label_and_month_abbreviation_is_not_a_name():
    p = Pseudonymiser(store={})
    assert p.pseudonymise("sagsnr. ABC-1234. Den 1. jan. 2024.").text == "sagsnr. [CASE_ID_1]. Den 1. jan. 2024."


def test_reidentify_keeps_whitespace_and_handles_unbracketed_tokens():
    p = Pseudonymiser(store={})
    p.mapping.add("PERSON", "Hans Jensen")
    assert p.reidentify("Hej, PERSON_1 og (PERSON_1)").text == "Hej, Hans Jensen og (Hans Jensen)"


def test_project_names_are_file_system_safe():
    from nyms.keys import _check_project_name

    for bad in (".hidden", "a:b", "a/b", "", "a b"):
        with pytest.raises(ValueError):
            _check_project_name(bad)


def test_allow_list_does_not_exempt_credentials():
    pol = Policy.default()
    pol.allow = frozenset({"sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789"})
    r = Pseudonymiser(store={}, policy=pol).pseudonymise("key sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789")
    assert "sk-ant" not in r.text


def test_post_detectors_seam_runs_on_pseudonymised_text():
    from nyms import Span

    def fake_model_pass(text):
        # a "model" that spots an unlisted name the deterministic pass missed, and (wrongly)
        # also flags an existing surrogate, which must be protected
        for word in ("Zorblax", "[PERSON_1]"):
            i = text.find(word)
            if i >= 0:
                yield Span(i, i + len(word), "PERSON", word, 0.9, "fake_model")

    p = Pseudonymiser(store={}, post_detectors=[fake_model_pass])
    r = p.pseudonymise("Hans Jensen mødte Zorblax.")
    assert r.text == "[PERSON_1] mødte [PERSON_2]."
    assert r.report["replaced_by_detector"] == {"first_names": 1, "fake_model": 1}
    assert p.reidentify(r.text).text == "Hans Jensen mødte Zorblax."


def test_tools_do_not_guess_paths(tmp_path):
    from nyms import tools

    f = tmp_path / "secret.txt"
    f.write_text("Hans Jensen", "utf-8")
    spans = tools.detect(str(f))
    assert all(s["text"] != "Hans Jensen" for s in spans)
    assert tools.detect(path=str(f))[0]["text"] == "Hans Jensen"
    with pytest.raises(ValueError):
        tools.detect("x", path=str(f))


def _keyed_project(*names):
    p = Pseudonymiser(store={}, strategy=KeyedWords(b"k" * 32), names=list(names))
    r = p.pseudonymise(" och ".join(names) + " ringede.")
    surrogates = [sur for span, sur in r.replacements if span.entity_type == "PERSON"]
    return p, surrogates


def test_reidentify_restores_a_name_part_the_model_kept_after_a_title():
    p, (sur,) = _keyed_project("Rasmus Jensen")
    given, family = sur.split()
    back = p.reidentify(f"Dear Mr {family}, and Ms {given}: hello {family}.")
    assert back.text == "Dear Mr Jensen, and Ms Rasmus: hello Jensen."
    assert back.ambiguous == []
    assert p.reidentify(f"Dear Mr {family}").restored == 1


def test_reidentify_leaves_and_reports_an_ambiguous_name_part():
    fixed = {"Rasmus Jensen": "Zodiac Quill", "Hans Berg": "Zodiac Brook"}
    p = Pseudonymiser(
        store={},
        strategy=lambda entity_type, value, *, vault: fixed[value],
        names=list(fixed),
    )
    p.pseudonymise("Rasmus Jensen og Hans Berg ringede.")
    back = p.reidentify("Mr Zodiac called, then Ms Quill; Zodiac Quill agreed.")
    assert back.text == "Mr Zodiac called, then Ms Jensen; Rasmus Jensen agreed."
    assert back.ambiguous == ["Mr Zodiac"]


def test_reidentify_prefers_the_full_name_after_a_title():
    p, (sur,) = _keyed_project("Rasmus Jensen")
    assert p.reidentify(f"Mr {sur}").text == "Mr Rasmus Jensen"


@pytest.mark.parametrize("path", ["2023-03-01", "03.03.2023"])
def test_date_inside_a_kept_url_is_not_a_phone_number(path):
    p = Pseudonymiser(store={}, key=b"k" * 32)
    text = f"see https://example.org/{path}/a"
    assert p.pseudonymise(text).text == text


@pytest.mark.parametrize(
    "text",
    [
        "Quarterly Review Summary\nTotals follow.",
        "Medical Record Number: 4411",
        "Customer Onboarding Form\n",
        "Notes\nEmployment Contract\nSigned.",
    ],
)
def test_title_case_headings_and_labels_are_not_names(text):
    assert Pseudonymiser(store={}, key=b"k" * 32).pseudonymise(text).text == text


@pytest.mark.parametrize(
    "text",
    [
        "Thanks,\nFionnuala Deasy",
        "Regards,\nChidera Mbeki",
        "Best,\nNkechi Adeyemi Okonkwo",
    ],
)
def test_names_alone_on_a_line_are_still_replaced(text):
    r = Pseudonymiser(store={}, key=b"k" * 32).pseudonymise(text)
    assert r.text != text and "PERSON" in r.text


@pytest.mark.parametrize(
    "text, name",
    [
        ("We wrote to Tom Parent about it.", "Tom Parent"),
        ("We wrote to Bo Reading about it.", "Bo Reading"),
        ("We met Kit Price there.", "Kit Price"),
    ],
)
def test_a_surname_that_is_also_a_heading_word_is_still_a_name(text, name):
    """A heading word at the end of two words in running text is a surname (Parent,
    Reading, Price): such a name was left in clear."""
    out = Pseudonymiser(store={}, key=b"k" * 32).pseudonymise(text).text
    assert name not in out and "PERSON" in out


@pytest.mark.parametrize(
    "text",
    [
        "I confirm that Tom Parent attended.",
        "We know that Kit Price signed it.",
        "Ask our Tom Parent about it.",
    ],
)
def test_a_name_with_a_heading_surname_is_redacted_after_any_word(text):
    """A person after "that", "our" or "den" stays a person: a determiner rule for
    "the Quarterly Report" let these names through, and a leaked name costs more than
    a phrase replaced by mistake."""
    out = Pseudonymiser(store={}, key=b"k" * 32).pseudonymise(text).text
    assert "[PERSON_" in out and "Parent" not in out and "Price" not in out


# --------------------------------------------------------------------------- one token shape


def test_custom_hash_template_is_shielded_listed_and_restored():
    from nyms.surrogates import KeyedHash

    p = Pseudonymiser(store={}, strategy=KeyedHash(b"k" * 32, template="##{digest}##"))
    first = p.pseudonymise("Rasmus Jensen ringede, tlf 20 12 34 56.")
    assert "Rasmus" not in first.text and "20 12 34 56" not in first.text
    # a second document: the issued tokens are not re-detected as phone or CPR numbers
    assert p.pseudonymise(first.text).text == first.text
    # re-identification restores them, and a token never issued is listed
    stranger = "##0123456789##"
    back = p.reidentify(first.text + " " + stranger)
    assert "Rasmus Jensen" in back.text and back.unmatched == [stranger]


def test_all_digit_digest_is_not_redetected():
    from nyms.surrogates import KeyedHash

    p = Pseudonymiser(store={}, strategy=KeyedHash(b"k" * 32, template="<{digest}>"))
    token = "<2012345678>"  # ten digits: a phone-shaped digest
    assert p.pseudonymise(f"see {token}").text == f"see {token}"


def test_token_shape_of_each_strategy():
    from nyms.surrogates import Counter, KeyedHash, token_shape

    assert Counter().token_re.fullmatch("[PERSON_3]")
    assert KeyedHash(b"k" * 32).token_re.fullmatch("##EMAIL_3f9a1c2b7d##")
    assert token_shape("({type}-{n})").fullmatch("(PERSON-4)")


def test_model_detector_learns_the_strategy_shape():
    from nyms.model_detect import JevDetector
    from nyms.surrogates import KeyedHash

    d = JevDetector(post=lambda payload: {})
    p = Pseudonymiser(store={}, strategy=KeyedHash(b"k" * 32, template="<{digest}>"), post_detectors=[d])
    assert p.post_detectors[0].token_re.fullmatch("<3f9a1c2b7d>")
    assert d.token_re is None  # the caller's detector is not mutated


def test_default_keyed_hash_shape_stays_shielded_under_other_strategies():
    p = Pseudonymiser(store={})
    token = "##PHONE_2012345678##"  # issued elsewhere, under the default template
    assert p.pseudonymise(f"see {token}").text == f"see {token}"


@pytest.mark.parametrize("template", ["{digest}", "{type}{n}", "{n}"])
def test_a_template_without_delimiters_is_refused(template):
    from nyms.surrogates import token_shape

    with pytest.raises(ValueError, match="literal text"):
        token_shape(template)


def test_unmatched_tokens_knows_the_projects_template(tmp_path):
    from nyms import core as nt
    from nyms.surrogates import KeyedHash

    p = Pseudonymiser(store={}, strategy=KeyedHash(b"k" * 32, template="<{digest}>"))
    assert nt._leftover_tokens("x <3f9a1c2b7d> y", p.token_re) == ["<3f9a1c2b7d>"]


# --------------------------------------------------------------------------- caches


def test_known_value_detectors_are_reused_until_the_table_changes():
    p = Pseudonymiser(store={}, key=b"k" * 32)
    p.pseudonymise("Rasmus Jensen skrev.")
    first = p._known()
    assert p._known() is first
    p.pseudonymise("Mette Holm skrev også.")  # a new record: rebuilt, and the new name is known
    assert p._known() is not first
    assert p.pseudonymise("Mette Holm igen.").text == "[PERSON_2] igen."


def test_alias_form_invalidates_the_cache_without_changing_the_size():
    from nyms.mapping import MappingStore

    m = MappingStore({})
    s = m.add("PERSON", "Rasmus Jensen")
    before = m.signature
    m.add_alias_form(s, "PERSON", "Jensen")
    assert m.signature != before and len(m) == 1


def test_overlay_reads_the_base_index_without_changing_it():
    from nyms.mapping import MappingStore

    base = MappingStore({})
    base.add("PERSON", "Rasmus Jensen")
    over = MappingStore.overlay_of(base, dict(base._store))
    assert over.surrogate_of("PERSON", "Rasmus Jensen") == "[PERSON_1]"
    over.add("PERSON", "Mette Holm")
    assert base.surrogate_of("PERSON", "Mette Holm") is None


def test_another_process_relinking_a_record_is_seen(tmp_path):
    """A write that keeps the record count (a relink) still invalidates the other process's cache."""
    kw = dict(rootdir=tmp_path, key=b"k" * 32)
    a = Pseudonymiser("shared", **kw)
    b = Pseudonymiser("shared", **kw)
    a.mapping.add("PERSON", "Hollands")
    assert [r.original for r in a.mapping.records()] == ["Hollands"]  # cached in a
    known = a._known()
    b.mapping.resolve("PERSON", "Holland")  # b relinks the genitive record to its base form
    assert [r.original for r in a.mapping.records()] == ["Holland"]
    assert a._known() is not known


def test_dry_overlay_reuses_the_base_detectors(tmp_path):
    from nyms.text import _dry

    p = Pseudonymiser("dry", rootdir=tmp_path, key=b"k" * 32)  # a file store with a generation
    p.pseudonymise("Rasmus Jensen ringede.")
    base_known = p._known(p.names)
    q, _ = _dry(p)
    assert q._known(q.names) is base_known
    q.pseudonymise("Mette Holm ringede.")  # a new record on the overlay only
    assert p.mapping.surrogate_of("PERSON", "Mette Holm") is None
    assert p._known(p.names) is base_known


def test_cli_a_crlf_file_round_trips_through_path_and_out(tmp_path, monkeypatch):
    # nyms#110
    import io
    import cw
    from nyms.tools import _dispatch_funcs

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    original = "Kære Hans Jensen,\r\nRing på 12 34 56 78.\r\n\r\nMvh\r\n".encode("utf-8")
    (tmp_path / "in.txt").write_bytes(original)
    run = lambda *argv: cw.dispatch(_dispatch_funcs, convention=cw.Convention(naming=cw.BY_NAME_IF_KWONLY), argv=[*argv, "--project", "t1"], out=io.StringIO())  # noqa: E731
    assert run("pseudonymise", "--path", str(tmp_path / "in.txt"), "--out", str(tmp_path / "o.txt")) == 0
    middle = (tmp_path / "o.txt").read_bytes()
    assert b"Jensen" not in middle and middle.count(b"\r\n") == original.count(b"\r\n")
    assert run("reidentify", "--path", str(tmp_path / "o.txt"), "--out", str(tmp_path / "back.txt")) == 0
    assert (tmp_path / "back.txt").read_bytes() == original


def test_text_that_is_not_utf8_is_refused_with_the_encoding_named(tmp_path, monkeypatch):
    import io
    import sys
    from nyms.tools import _read

    latin1 = "Hans Jensen, Århus".encode("latin-1")
    monkeypatch.setattr(sys, "stdin", type("Stdin", (), {"buffer": io.BytesIO(latin1)})())
    with pytest.raises(ValueError, match="stdin is not UTF-8 text") as e:
        _read("", "-")
    assert "Jensen" not in str(e.value) and "\\xc5" not in str(e.value)
    (tmp_path / "l1.txt").write_bytes(latin1)
    with pytest.raises(ValueError, match="UTF-8"):
        _read("", str(tmp_path / "l1.txt"))
    # UTF-16 without a byte-order mark would decode as letters and NULs: refused too
    (tmp_path / "u16.txt").write_bytes("Hans Jensen".encode("utf-16-le"))
    with pytest.raises(ValueError, match="NUL bytes.*iconv -f utf-16"):
        _read("", str(tmp_path / "u16.txt"))
    (tmp_path / "bom.txt").write_bytes("Hans Jensen".encode("utf-16"))
    with pytest.raises(ValueError, match="iconv -f utf-16"):
        _read("", str(tmp_path / "bom.txt"))
