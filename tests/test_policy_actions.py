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
        ("ab", 5, "ab"),  # keeping more than there is keeps all
        ("a@b.dk", 0, "*@*.**"),
    ],
)
def test_mask_text_hides_letters_and_digits_and_keeps_separators(text, keep, want):
    assert mask_text(text, keep) == want


def test_a_value_with_nothing_to_mask_is_refused():
    assert mask_text("---") is None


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
