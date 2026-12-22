"""Quasi-identifier actions: dates shifted by a keyed offset and shifted back, generalised, and
the risk counts on records. Every value here is invented."""

import datetime as dt

import pytest

from nyms import Policy, Pseudonymiser
from nyms.quasi import (
    bucket,
    date_offset,
    expected_candidates,
    generalise,
    k_anonymity,
    parse_date_text,
    shift_date_text,
    uniqueness,
)
from nyms.tools import POLICIES

KEY = b"q" * 32

FORMS = [
    "2023-03-03",
    "03.04.2023",
    "3.4.2023",
    "3/4/23",
    "12-11-2023",
    "3. marts 2023",
    "3 March 2023",
    "3rd of March, 2023",
    "March 3, 2023",
    "1 MAJ 2020",
    "Sept 30, 2021",
    "29.02.2024",
    "31.12.99",
]


@pytest.mark.parametrize("written", FORMS)
def test_a_shifted_date_shifts_back_to_the_same_day(written):
    day = parse_date_text(written)[0]
    for days in range(-400, 401, 13):
        shifted = shift_date_text(written, days)
        assert shifted is not None
        assert parse_date_text(shift_date_text(shifted, -days))[0] == day


@pytest.mark.parametrize(
    "written",
    [
        "2023-03-03",
        "03.04.2023",
        "3.4.2023",
        "3/4/23",
        "3. marts 2023",
        "3 jul 2023",
        "3 okt 2023",
        "3 March 2023",
        "3rd of March, 2023",
        "March 3, 2023",
        "1 Jan 2024",
    ],
)
def test_the_date_detector_finds_every_shifted_date_whole(written):
    """What the shift writes, re-identification must find again, as one date."""
    from nyms.quasi import date_spans

    for days in range(-400, 401, 11):
        shifted = shift_date_text(written, days)
        found = date_spans(f"On {shifted} we met.")
        assert [s.text for s in found] == [shifted], (written, days, shifted)


def test_a_shift_keeps_the_way_the_date_is_written():
    assert shift_date_text("3. marts 2023", 61) == "3. maj 2023"
    assert shift_date_text("den 3. jan 2023", 31) == "den 3. feb 2023"
    assert shift_date_text("3 jul 2023", -56) == "8 maj 2023"  # lower case: Danish
    assert shift_date_text("March 3rd, 2023", 30) == "April 2nd, 2023"
    assert shift_date_text("03.04.2023", 1) == "04.04.2023"
    assert shift_date_text("1 MAJ 2020", 40) == "10 JUNI 2020"


def test_a_date_that_is_not_a_date_is_not_read():
    assert parse_date_text("31.02.2023") is None
    assert shift_date_text("29 February", 3) is None  # no year: unknown, not moved
    assert shift_date_text("den 3. marts", 3) is None
    assert shift_date_text("31.12.9999", 3) is None  # off the calendar


def test_the_offset_is_keyed_per_scope_and_never_zero():
    offsets = {date_offset(KEY, f"m{i}") for i in range(200)}
    assert len(offsets) > 100
    assert all(100 <= abs(o) <= 400 for o in offsets)  # never a day or two
    assert any(o < 0 for o in offsets) and any(o > 0 for o in offsets)
    assert date_offset(KEY, "m1") != date_offset(b"r" * 32, "m1")
    assert all(date_offset(KEY, f"m{i}", whole_weeks=True) % 7 == 0 for i in range(50))


TEXT = (
    "Hans Jensen received the notice on 3 March 2023 and replied on 20.03.2023. "
    "The hearing is den 4. maj 2023."
)


def _narrative(**kw):
    return Pseudonymiser(
        "quasi-test",
        store={},
        key=KEY,
        policy=Policy.narrative(),
        names=["Hans Jensen"],
        **kw,
    )


def test_narrative_moves_every_date_and_leaks_none():
    p = _narrative()
    r = p.pseudonymise(TEXT)
    for real in ("3 March 2023", "20.03.2023", "4. maj 2023"):
        assert real not in r.text
    assert "Hans Jensen" not in r.text
    assert r.report["transformed"] == {"shift": 3}


def test_narrative_keeps_the_intervals():
    p = _narrative()
    r = p.pseudonymise("Notice on 3 March 2023, reply on 20 March 2023.")
    shifted = [parse_date_text(s)[0] for _, s in r.transformed]
    assert (shifted[1] - shifted[0]).days == 17


def test_narrative_round_trip_restores_the_text():
    p = _narrative()
    assert p.reidentify(p.pseudonymise(TEXT).text).text == TEXT


def test_a_date_the_model_computed_from_shifted_dates_shifts_back_right():
    p = _narrative()
    r = p.pseudonymise("The notice came on 3 March 2023.")
    sent = parse_date_text(r.transformed[0][1])[0]
    deadline = sent + dt.timedelta(days=30)
    answer = f"The deadline is {deadline.day} {deadline:%B %Y}."
    back = p.reidentify(answer)
    assert back.text == "The deadline is 2 April 2023."
    assert back.dates_shifted_back == 1


def test_an_unreadable_date_is_replaced_not_kept():
    p = _narrative()
    r = p.pseudonymise("Signed 31.02.2023 by both.")
    assert "31.02.2023" not in r.text


def test_dates_generalised_to_the_month():
    policy = Policy(
        name="months", include=frozenset({"DATE"}), actions={"DATE": "month"}
    )
    p = Pseudonymiser("quasi-gen", store={}, key=KEY, policy=policy)
    r = p.pseudonymise("Born 3. marts 1984 in town.")
    assert "marts 1984" in r.text and "3. marts" not in r.text


def test_the_scope_sets_the_offset():
    a = _narrative(quasi_scope="matter-a").pseudonymise("On 3 March 2023.").text
    b = _narrative(quasi_scope="matter-b").pseudonymise("On 3 March 2023.").text
    assert a != b


def test_an_action_on_the_wrong_type_is_refused():
    with pytest.raises(ValueError):
        Policy(actions={"PERSON": "shift"})


def test_actions_survive_serialisation_and_the_preset_is_listed():
    p = Policy.narrative()
    assert Policy.from_dict(p.to_dict()).actions == {"DATE": "shift"}
    assert POLICIES["narrative"]().name == "narrative"


def test_other_policies_do_not_touch_dates():
    p = Pseudonymiser("quasi-default", store={}, key=KEY)
    r = p.pseudonymise("On 3 March 2023 we met.")
    assert "3 March 2023" in r.text and r.report["transformed"] == {}
    assert p.reidentify("On 3 March 2023.").dates_shifted_back == 0


# --------------------------------------------------------------------------- risk on records

RECORDS = [
    {"age": "30-40", "town": "Aby", "job": "nurse"},
    {"age": "30-40", "town": "Aby", "job": "nurse"},
    {"age": "30-40", "town": "Aby", "job": "pilot"},
    {"age": "40-50", "town": "Bey", "job": "nurse"},
]


def test_k_anonymity_and_uniqueness():
    assert k_anonymity(RECORDS, ["age", "town"]) == 1
    assert k_anonymity(RECORDS[:3], ["age", "town"]) == 3
    assert uniqueness(RECORDS, ["age", "town", "job"]) == 0.5
    assert k_anonymity([], ["age"]) == 0


def test_bucket_and_generalise():
    assert bucket(95, [18, 65, 90]) == "90 or more"
    assert generalise("Aby", {"Aby": ["North", "Land"]}, 2) == "Land"
    with pytest.raises(KeyError):
        generalise("Zed", {"Aby": ["North"]}, 1)


def test_expected_candidates_refuses_a_share_outside_zero_one():
    assert expected_candidates([0.5, 0.5], 100) == 25
    with pytest.raises(ValueError):
        expected_candidates([2], 100)


# --------------------------------------------------------------------------- routes

from nyms.routes import check_route, load_table, route_rule  # noqa: E402


def test_routes_fail_closed():
    assert (
        route_rule(None, "contracted_cloud") == "pseudonymise"
    )  # unclassified is personal
    assert (
        route_rule("special", "contracted_cloud") == "forbid"
    )  # not listed: forbidden
    with pytest.raises(ValueError):
        route_rule("public", "a-route-nobody-declared")


def test_a_route_needs_every_control_of_its_class():
    table = load_table()
    need = table["classes"]["personal"]["controls"]
    assert not check_route("personal", "contracted_cloud", controls=need[:-1]).allowed
    d = check_route("personal", "contracted_cloud", controls=need)
    assert d.allowed and d.pseudonymise and d.missing == ()


def test_a_custom_table_replaces_the_default():
    table = {
        "routes": ["local", "cloud"],
        "unclassified_is": "all",
        "classes": {"all": {"routes": {"local": "send"}, "controls": []}},
    }
    assert route_rule("all", "cloud", table=table) == "forbid"
    assert check_route(None, "local", table=table).allowed


# --------------------------------------------------------------------------- review regressions


def _round_trip(p, text):
    r = p.pseudonymise(text)
    return r, p.reidentify(r.text).text


@pytest.mark.parametrize(
    "text",
    [
        "Betalt 3 jul 2023 og igen 3 okt 2023.",
        "Paid on Jul 3, 2023.",
        "Notice on 3 March 2023 and reply 20 March 2023.",
        "Held 3.-5. marts 2023, again 3 and 5 March 2023, and March 3-5, 2023.",
        "Valid until 31.12.9999.",
        "We met den 4. maj and on 2 June 2023.",
    ],
)
def test_narrative_round_trips_and_leaks_no_day(text):
    p = _narrative()
    r, back = _round_trip(p, text)
    assert back.replace("July", "Jul") == text
    for real in (
        "3 jul 2023",
        "3 okt 2023",
        "3 March 2023",
        "3.-5. marts",
        "5 March",
        "3-5",
        "9999",
        "4. maj",
    ):
        if real in text:
            assert real not in r.text, (real, r.text)


def test_an_allow_listed_date_comes_back_unmoved():
    p = Pseudonymiser(
        "q-allow",
        store={},
        key=KEY,
        policy=Policy.narrative(allow=frozenset({"3 march 2023"})),
    )
    text = "Notice on 3 March 2023 and reply 20 March 2023."
    r, back = _round_trip(p, text)
    assert "3 March 2023" in r.text and back == text


def test_a_deny_listed_date_is_replaced_not_moved():
    p = Pseudonymiser(
        "q-deny",
        store={},
        key=KEY,
        policy=Policy.narrative(deny=frozenset({"3 march 2023"})),
    )
    r, back = _round_trip(p, "On 3 March 2023.")
    assert r.transformed == [] and "[DATE_1]" in r.text and back == "On 3 March 2023."


def test_a_date_restored_from_a_token_is_not_moved():
    store = {}
    Pseudonymiser("q-tok", store=store, key=KEY, policy=Policy.strict()).pseudonymise(
        "On 3 March 2023."
    )
    p = Pseudonymiser("q-tok", store=store, key=KEY, policy=Policy.narrative())
    assert p.reidentify("On [DATE_1].").text == "On 3 March 2023."


def test_detectors_without_the_date_detector_still_move_dates_both_ways():
    p = Pseudonymiser(
        "q-model", store={}, key=KEY, policy=Policy.narrative(), detectors=[]
    )
    r, back = _round_trip(p, "Paid on 3 March 2023.")
    assert "3 March 2023" not in r.text and back == "Paid on 3 March 2023."


def test_an_action_on_a_type_the_policy_left_out_still_acts():
    p = Pseudonymiser(
        "q-def", store={}, key=KEY, policy=Policy.default(actions={"DATE": "shift"})
    )
    r, back = _round_trip(p, "Paid on 3 March 2023.")
    assert "3 March 2023" not in r.text and back == "Paid on 3 March 2023."


def test_a_date_only_the_model_found_is_replaced():
    from nyms.spans import Span

    def spring(text):
        i = text.find("the spring of 2023")
        return (
            []
            if i < 0
            else [Span(i, i + 18, "DATE", "the spring of 2023", 0.9, "model")]
        )

    p = Pseudonymiser(
        "q-post", store={}, key=KEY, policy=Policy.narrative(), post_detectors=[spring]
    )
    r, back = _round_trip(p, "It began in the spring of 2023, on 3 March 2023.")
    assert "spring of 2023" not in r.text and "3 March 2023" not in r.text
    assert back == "It began in the spring of 2023, on 3 March 2023."


def test_a_name_inside_a_date_does_not_crash():
    from nyms.spans import Span

    def june(text):
        return [
            Span(m.start(), m.end(), "PERSON", "June", 0.95, "model")
            for m in __import__("re").finditer(r"\bJune\b", text)
        ]

    june.is_model = True
    p = Pseudonymiser(
        "q-june",
        store={},
        key=KEY,
        policy=Policy.narrative(),
        detectors=[*__import__("nyms").default_detectors(), june],
    )
    r, back = _round_trip(p, "June Carter signed on 3 June 2023.")
    assert "3 June 2023" not in r.text and back == "June Carter signed on 3 June 2023."


def test_dates_under_another_key_are_refused(tmp_path):
    kw = dict(rootdir=tmp_path, policy=Policy.narrative())
    Pseudonymiser("q-key", key=KEY, **kw).pseudonymise("On 3 March 2023.")
    other = Pseudonymiser("q-key", key=b"z" * 32, **kw)
    from nyms.errors import DeidentificationError

    with pytest.raises(DeidentificationError):
        other.reidentify("On 6 January 2023.")


def test_transformed_dates_are_not_surrogates():
    r = _narrative().pseudonymise("On 3 March 2023.")
    assert r.mapping == {} and len(r.transformed) == 1


def test_a_custom_routes_table_is_checked():
    table = {
        "routes": ["local"],
        "unclassified_is": "all",
        "classes": {"all": {"routes": {"local": "Forbid"}, "controls": []}},
    }
    with pytest.raises(ValueError):
        check_route("all", "local", table=table)


@pytest.mark.parametrize(
    "text", ["On 3 March 2023 Hans Jensen came.", "In 2023 Hans Jensen came."]
)
def test_a_known_name_after_a_year_is_replaced(text):
    """A year followed by a capitalised name reads as a postcode and town ("2023 Hans
    Jensen"); the known name inside it is still replaced, and a date keeps its year."""
    for policy in (None, Policy.narrative()):
        p = Pseudonymiser(
            "q-year", store={}, key=KEY, names=["Hans Jensen"], policy=policy
        )
        out = p.pseudonymise(text).text
        assert "Hans Jensen" not in out
        if policy is not None and "March" in text:
            assert "3 March 2023" not in out


# --------------------------------------------------------------------------- places

PLACES = {
    "2200": ["Copenhagen", "Capital Region", "Denmark"],
    "8000": ["Aarhus", "Central Denmark Region", "Denmark"],
    "Odense": ["Odense", "Region of Southern Denmark", "Denmark"],
}


def _places(**kw):
    return Pseudonymiser(
        store={},
        key=b"k" * 32,
        places=PLACES,
        policy=Policy.default(actions={"POSTCODE_CITY": "generalise"}),
        **kw,
    )


def test_a_postcode_and_town_is_generalised_to_its_municipality_and_reported_irreversible():
    r = _places().pseudonymise("Bor i 2200 København N og 8000 Aarhus C.")
    assert "2200" not in r.text and "8000" not in r.text
    assert r.text.count("Copenhagen") == 1 and r.text.count("Aarhus") >= 1
    assert r.report["transformed"] == {"generalise": 2}
    assert r.report["irreversible"] == ["generalise"]


def test_the_level_goes_up_the_hierarchy():
    r = _places(place_level=2).pseudonymise("Kontor: 2200 København N.")
    assert "Capital Region" in r.text and "2200" not in r.text


def test_a_town_key_works_and_an_unknown_place_is_replaced_by_a_surrogate():
    r = _places().pseudonymise("Lager: 5000 Odense C. Ukendt: 7777 Ingenstedsby.")
    assert "Odense" in r.text and "5000" not in r.text
    assert "7777" not in r.text and "Ingenstedsby" not in r.text


def test_generalise_needs_a_hierarchy():
    with pytest.raises(ValueError, match="places="):
        Pseudonymiser(
            store={}, policy=Policy.default(actions={"POSTCODE_CITY": "generalise"})
        )


def test_generalise_applies_to_places_only():
    with pytest.raises(ValueError):
        Policy.default(actions={"DATE": "generalise"})


# --------------------------------------------------------------------------- nyms#135


@pytest.mark.parametrize(
    "text, reads",
    [
        (
            "Mødet 12.03.2024",
            r"\d{2}\.\d{2}\.\d{2,4}",
        ),  # a model reads the moved date alone
        ("Tlf. 12.03.24.56", r"\d{2}\.\d{2}\.\d{2,4}"),
        ("Tlf. 12.03.24.56", r"\d{2}\.\d{2}\.\d{2}\.\d{2}"),  # the whole phone, past it
        ("Tlf. 12.03.24.56 og 56 deltagere", r"\d{2}\.\d{2}\.\d{2}\.\d{2}"),
    ],
)
def test_a_shifted_date_a_stage_2_detector_reads_as_a_phone_round_trips(text, reads):
    import re as _re

    from nyms import Pseudonymiser
    from nyms.detect import default_detectors
    from nyms.policy import Policy
    from nyms.spans import Span

    def model(t):  # a stub stage-2 detector that takes dotted numbers for phones
        for m in _re.finditer(reads, t):
            yield Span(m.start(), m.end(), "PHONE", m.group(0), 0.9, "stub")

    no_phone = [d for d in default_detectors() if d.entity_type != "PHONE"]
    p = Pseudonymiser(
        "t", store={}, key=b"k" * 32, policy=Policy.narrative(),
        detectors=no_phone, post_detectors=[model],
    )  # fmt: skip
    out = p.pseudonymise(text).text
    assert "12.03.2" not in out, out  # moved, or hidden
    assert p.reidentify(out).text == text, out
    stored = [r.original for r in p.mapping.records()]
    assert all(len(v) >= 8 for v in stored), stored  # never a fragment ("56")
    if reads.count("d{2}") == 4:  # the model's whole phone is hidden, not left shifted
        assert not _re.search(r"\d{2}\.\d{2}", out), out
        assert "56 deltagere" in out or "deltagere" not in text  # a later "56" stays


def _stub_post(*pairs):
    import re as _re

    from nyms.spans import Span

    def model(t):
        for pattern, etype in pairs:
            for m in _re.finditer(pattern, t):
                yield Span(m.start(), m.end(), etype, m.group(0), 0.9, "stub")

    return model


def test_a_model_span_past_a_masked_value_is_replaced_not_kept():
    from nyms import Pseudonymiser
    from nyms.policy import Policy

    p = Pseudonymiser(
        "t", store={}, key=b"k" * 32,
        policy=Policy.default(actions={"PHONE": "mask"}),
        post_detectors=[_stub_post((r"56 78 99", "PHONE"))],
    )  # fmt: skip
    out = p.pseudonymise("Ring 12 34 56 78 99 nu.").text
    assert "99" not in out and "56" not in out, out
    # a masked value is never undone: the token stands for its masked form
    assert all("12 34" not in r.original for r in p.mapping.records())


def test_model_spans_on_both_sides_of_a_moved_value_become_one():
    import re as _re

    from nyms import Pseudonymiser
    from nyms.detect import default_detectors
    from nyms.policy import Policy

    text = "Ring xavro 12.03.24.56 nu."
    no_phone = [d for d in default_detectors() if d.entity_type != "PHONE"]
    p = Pseudonymiser(
        "t", store={}, key=b"k" * 32, detectors=no_phone, policy=Policy.narrative(),
        post_detectors=[_stub_post((r"xavro \d\d", "PERSON"), (r"\d\d\.\d\d$|\d\d\.56", "PHONE"))],
    )  # fmt: skip
    out = p.pseudonymise(text).text
    bare = _re.sub(r"\[[A-Z]+_\d+\]", "", out)
    assert "xavro" not in bare and not any(c.isdigit() for c in bare), out
    assert p.reidentify(out).text == text


def test_a_model_span_past_a_generalised_address_never_stores_its_token():
    from nyms import Pseudonymiser
    from nyms.policy import Policy

    p = Pseudonymiser(
        "t", store={}, key=b"k" * 32,
        places={"1165": ["Copenhagen", "Capital Region", "Denmark"]},
        policy=Policy.default(actions={"ADDRESS": "generalise"}),
        post_detectors=[_stub_post((r"hagen xavro quentil", "PERSON"))],
    )  # fmt: skip
    out = p.pseudonymise(
        "Hun bor på Nørregade 10, 1165 København K xavro quentil nu."
    ).text
    assert "xavro" not in out, out
    stored = [r.original for r in p.mapping.records()]
    assert not any("[" in v for v in stored), stored  # no token inside a value
    assert not any("1165" in v for v in stored), stored  # generalised: never undone


def test_a_widened_span_takes_in_a_span_of_another_type_it_overlaps():
    from nyms import Pseudonymiser
    from nyms.policy import Policy

    text = "Beløb 1.000 kr xavro quentil betalte."
    p = Pseudonymiser(
        "t", store={}, key=b"k" * 32,
        policy=Policy.default(actions={"AMOUNT": "scale"}),
        post_detectors=[
            _stub_post((r"kr xavro", "PERSON"), (r"xavro quentil", "ORG"))
        ],
    )  # fmt: skip
    out = p.pseudonymise(text).text
    assert "xavro" not in out and "quentil" not in out, out
    assert p.reidentify(out).text == text, out


def test_two_dates_widened_into_the_same_range_part_never_overlap():
    """nyms#139: "...-13-29, 1 March 2021": both dates widen over "29"; the second keeps its
    own extent (still replaced), so the replacements never overlap."""
    from nyms import Pseudonymiser
    from nyms.policy import Policy

    text = "Mødet 2001-09-13-29, 1 March 2021 slut."
    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=Policy.narrative())
    out = p.pseudonymise(text).text
    assert "2001" not in out and "March 2021" not in out and "29," not in out, out
    assert p.reidentify(out).text == text, out


@pytest.mark.parametrize(
    "text, parts",
    [
        ("3.-5. marts 2024 og 7. april 2024", ["3.-", "marts 2024"]),
        ("Fra 2013-05-27-17 til January 11-21, 2019.", ["2013", "-17", "-21"]),
        ("x 2007-01-01-27, 5. juni 1997-16 y", ["2007", "1997", "-16"]),
    ],
)
def test_a_range_part_another_span_holds_never_leaves_the_others_in_clear(text, parts):
    """nyms#142: the widening takes the free parts of a range, not all or none of them."""
    from nyms import Pseudonymiser
    from nyms.policy import Policy

    p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=Policy.narrative())
    out = p.pseudonymise(text).text
    assert not any(part in out for part in parts), out
    assert p.reidentify(out).text == text, out
