"""Masking as a policy action and the Art. 9 flag on entity types (nyms#4). Every value is invented."""

import pytest

from nyms import Policy, Pseudonymiser
from nyms.policy import ACTIONS, IRREVERSIBLE_ACTIONS
from nyms.quasi import MASK_KEEP, mask_text
from nyms.taxonomy import ENTITY_TYPES, SENSITIVE, EntityType, is_special_category

TEXT = "Ring til Anna Hansen på +45 12 34 56 78, IBAN DK50 0040 0440 1162 43, CPR 010190-1234."


@pytest.mark.parametrize(
    "text, keep, want",
    [
        ("DK50 0040 0440 1162 43", 4, "**** **** **** **62 43"),
        ("010190-1234", 0, "******-****"),
        ("+45 12 34 56 78", 4, "+** ** ** 56 78"),
        ("a@b.dk", 0, "*@*.**"),
    ],
)
def test_mask_text_hides_letters_and_digits_and_keeps_separators(text, keep, want):
    assert mask_text(text, keep) == want


def test_a_value_with_nothing_to_mask_or_nothing_left_hidden_is_refused():
    assert mask_text("---") is None
    assert mask_text("1234", 4) is None and mask_text("112", 4) is None and mask_text("ab", 5) is None


def test_masking_is_an_action_on_identifier_types_only():
    assert "mask" in ACTIONS and "mask" in IRREVERSIBLE_ACTIONS
    Policy.default(actions={"PHONE": "mask"})
    with pytest.raises(ValueError):
        Policy.default(actions={"PERSON": "mask"})
    with pytest.raises(ValueError):
        Policy.default(actions={"CREDENTIAL": "mask"})  # credentials are always replaced


def _masking(**kw):
    return Pseudonymiser(
        store={}, key=b"k" * 32,
        policy=Policy.default(actions={"PHONE": "mask", "IBAN": "mask", "CPR": "mask"}), **kw,
    )  # fmt: skip


def test_masked_identifiers_are_written_in_place_and_reported_as_irreversible():
    r = _masking().pseudonymise(TEXT)
    assert "+** ** ** 56 78" in r.text and "**** **** **** **62 43" in r.text
    assert "******-****" in r.text and "1234" not in r.text and "0040" not in r.text
    assert "Anna" not in r.text  # the name is still replaced by a surrogate
    assert r.report["transformed"] == {"mask": 3} and r.report["irreversible"] == ["mask"]
    assert len(r.mapping) == 1  # only the name is in the mapping: masked values are not


def test_the_characters_kept_are_a_table_and_a_keyword():
    assert MASK_KEEP == {"IBAN": 4, "BANK_ACCOUNT": 4, "PHONE": 4}
    r = _masking(mask_keep={"PHONE": 0, "CPR": 2}).pseudonymise(TEXT)
    assert "+** ** ** ** **" in r.text and "******-**34" in r.text


def test_the_allow_and_deny_lists_and_the_keep_hook_act_on_masking_as_on_replacing():
    base = dict(actions={"PHONE": "mask"})
    allowed = Pseudonymiser(store={}, key=b"k" * 32, policy=Policy.default(allow=frozenset({"+45 12 34 56 78"}), **base))
    assert "+45 12 34 56 78" in allowed.pseudonymise(TEXT).text
    denied = Pseudonymiser(store={}, key=b"k" * 32, policy=Policy.default(deny=frozenset({"+45 12 34 56 78"}), **base))
    assert "+45 12 34 56 78" not in denied.pseudonymise(TEXT).text and "+**" not in denied.pseudonymise(TEXT).text
    vetoed = Pseudonymiser(store={}, key=b"k" * 32, policy=Policy.default(keep=lambda s: s.entity_type != "PHONE", **base))
    assert "+45 12 34 56 78" in vetoed.pseudonymise(TEXT).text


def test_a_masking_policy_round_trips_through_a_dict():
    p = Policy.default(actions={"PHONE": "mask"})
    assert Policy.from_dict(p.to_dict()).action_for("PHONE") == "mask"


# ---- Art. 9 -------------------------------------------------------------------------------


@pytest.fixture
def diagnosis():
    ENTITY_TYPES["DIAGNOSIS"] = EntityType("DIAGNOSIS", SENSITIVE, 2, "a diagnosis", special_category=True)
    ENTITY_TYPES["HOBBY"] = EntityType("HOBBY", SENSITIVE, 2, "a hobby")
    yield
    del ENTITY_TYPES["DIAGNOSIS"], ENTITY_TYPES["HOBBY"]


def test_no_builtin_type_is_flagged_and_the_flag_is_a_boolean():
    assert not any(t.special_category for t in ENTITY_TYPES.values())
    assert is_special_category("PERSON") is False and is_special_category("NOPE") is False


def test_the_presets_replace_a_special_category_type_but_keep_an_ordinary_tier_2_type(diagnosis):
    assert is_special_category("DIAGNOSIS")
    for preset in (Policy.default(), Policy.identifiers(), Policy.narrative()):
        assert "DIAGNOSIS" in preset.include and "HOBBY" not in preset.include
    from nyms.spans import Span

    assert Policy.default().accepts(Span(0, 4, "DIAGNOSIS", "asma", 0.9))
    assert not Policy.default().accepts(Span(0, 4, "HOBBY", "golf", 0.9))
    # a caller who excludes it explicitly is obeyed
    assert not Policy.default(exclude=frozenset({"DIAGNOSIS"})).accepts(Span(0, 4, "DIAGNOSIS", "asma", 0.9))


def test_the_run_report_counts_special_category_spans(diagnosis):
    from nyms.spans import Span

    def detect(text):
        i = text.index("asma")
        return [Span(i, i + 4, "DIAGNOSIS", "asma", 0.9, "fake")]

    p = Pseudonymiser(store={}, key=b"k" * 32, detectors=[detect])
    r = p.pseudonymise("Anna har asma.")
    assert r.report["special_category"] == {"DIAGNOSIS": {"replaced": 1}}
    assert "asma" not in r.text
    assert Pseudonymiser(store={}, key=b"k" * 32).pseudonymise("hej").report["special_category"] == {}


# ---- review fixes ---------------------------------------------------------------------------


def test_masked_types_inside_a_kept_url_are_replaced_not_left_in_clear():
    r = _masking().pseudonymise("Se https://example.dk/profil?email=john.doe@acme.dk&tlf=12345678 og https://example.dk/u/010190-1234/sag")
    assert "john.doe" not in r.text and "12345678" not in r.text and "010190-1234" not in r.text


def test_a_masked_type_only_the_model_found_is_replaced():
    from nyms.spans import Span

    def model(text):
        i = text.index("tolv fireogtredive")
        return [Span(i, i + 18, "PHONE", "tolv fireogtredive", 0.9, "fake")]

    p = Pseudonymiser(store={}, key=b"k" * 32, policy=Policy.default(actions={"PHONE": "mask"}), post_detectors=[model])
    assert "tolv" not in p.pseudonymise("Ring tolv fireogtredive nu.").text


def test_mask_keep_is_validated_and_the_table_is_read_only():
    for bad in ({"CPR": "2"}, {"PERSON": 1}, {"CPR": -1}):
        with pytest.raises(ValueError):
            Pseudonymiser(store={}, key=b"k" * 32, mask_keep=bad)
    with pytest.raises(TypeError):
        MASK_KEEP["CPR"] = 11
    # a keep that leaves nothing hidden replaces the value instead of printing it
    r = _masking(mask_keep={"CPR": 10}).pseudonymise("CPR 010190-1234.")
    assert "010190" not in r.text and "1234" not in r.text


def test_an_email_mask_does_not_give_away_lengths():
    p = Pseudonymiser(store={}, key=b"k" * 32, policy=Policy.default(actions={"EMAIL": "mask"}))
    assert "***@***.***" in p.pseudonymise("Mail anna.hansen@acme.dk nu").text


def test_the_flag_is_read_when_a_span_is_judged(diagnosis):
    from nyms.spans import Span

    ENTITY_TYPES["LATE"] = EntityType("LATE", SENSITIVE, 2, special_category=True)
    try:
        pol = Policy.from_dict(Policy.default().to_dict())
        assert pol.accepts(Span(0, 4, "LATE", "asma", 0.1))  # registered after, low score
        assert pol.wants("LATE")
    finally:
        del ENTITY_TYPES["LATE"]
