"""Line ends survive the round trip, and a label whose later words are lower case stops a
name wrapped above it (nyms#87)."""

import re

import pytest

from nyms import Pseudonymiser
from nyms.policy import Policy


def _ps():
    return Pseudonymiser("t", store={}, key=b"k" * 32)


@pytest.mark.parametrize(
    "text",
    [
        "Til: Mette Holm\r\nNørregade 4\r\n1165 København K\r\n",
        "Kære Hans Jensen\r\n\r\nVi skriver om sagen.\r\nMvh\r\nAnne Holm",
        # a value written over two lines (an address) comes back over two lines
        "Mette Holm\r\nVestergade 12,\r\n8000 Aarhus C\r\nRing 23 45 67 89",
    ],
)
def test_crlf_text_round_trips_exactly(text):
    ps = _ps()
    out = ps.pseudonymise(text).text
    assert "\n" not in out.replace("\r\n", "")  # the output keeps the input's line ends
    assert "Holm" not in out and "Jensen" not in out
    assert ps.reidentify(out).text == text


def test_an_answer_with_other_line_ends_gets_values_with_its_own():
    ps = _ps()
    out = ps.pseudonymise("Adresse: Vestergade 12,\r\n8000 Aarhus C\r\n").text
    lf_answer = out.replace("\r\n", "\n")
    back = ps.reidentify(lf_answer).text
    assert "\r" not in back and "Vestergade 12,\n8000 Aarhus C" in back


def test_mixed_line_ends_come_out_as_lf():
    ps = _ps()
    out = ps.pseudonymise("Hans Jensen\r\nskrev\nigen").text
    assert "\r" not in out


@pytest.mark.parametrize(
    "text, label",
    [
        ("From: Hans\nSent from: phone", "Sent from:"),
        ("Name: Hans\nMobile phone: 12 34 56 78", "Mobile phone:"),
        ("Navn: Hans\nCpr-nr.: 010190-1234", "Cpr-nr.:"),
        ("Fra: Mette Holm\nSendt den: 3. marts 2026", "Sendt den:"),
        # nyms#110: two lower-case words, or one without a colon
        ("Name: Hans Jensen\nMobile phone number: 1", "Mobile phone number:"),
        ("Hilsen Hans\nSent from my iPhone", "Sent from my iPhone"),
        ("Hilsen Mette Holm\nNote that the meeting moved", "Note that"),
    ],
)
def test_a_label_with_lower_case_words_is_never_part_of_a_name(text, label):
    ps = _ps()
    out = ps.pseudonymise(text).text
    assert label in out, out
    assert "Hans" not in out and "Mette" not in out, out
    stored = [r.original for r in ps.mapping.records() if r.entity_type == "PERSON"]
    assert not [v for v in stored if "\n" in v], stored


@pytest.mark.parametrize("surname", ["Tel", "Fax"])
def test_a_rare_surname_that_is_also_a_label_word_joins_its_name(surname):
    # nyms#110: Tel and Fax are surnames too (NOBODYS_NAMES); "Tel:" and "Tel privat:" are
    # still labels, so the surname joins its name only where no colon follows
    out = _ps().pseudonymise(f"Vi talte med Mette\n{surname} og hendes mand").text
    assert not re.search(rf"\b{surname}\b", out), out
    out = _ps().pseudonymise(f"Hilsen Mette Holm\n{surname}: 12 34 56 78").text
    assert f"{surname}:" in out, out


def test_a_surname_wrapped_into_prose_still_joins_its_name():
    out = _ps().pseudonymise("Vi talte med Mette\nHolm sagde: ja").text
    assert not re.search(r"\bHolm\b", out), out


@pytest.mark.parametrize(
    "text",
    [
        "Hans\nNote" + "." * 500,
        "Indhold\nBilag " + "." * 500 + " 5",
        "Hr.  Bilag" + "." * 500,
    ],
)
def test_a_run_of_dots_after_a_label_word_is_read_in_linear_time(text):
    import time

    start = time.perf_counter()
    _ps().pseudonymise(text * 20)
    assert time.perf_counter() - start < 2.0


@pytest.mark.parametrize(
    "text, name",
    [
        ("Vi talte med Steve\nCase sagde: ja", "Case"),
        ("Hr.  Case skrev: noget", "Case"),
    ],
)
def test_a_surname_that_is_also_a_label_word_is_still_replaced(text, name):
    out = _ps().pseudonymise(text).text
    assert not re.search(rf"\b{name}\b", out), out


def test_batched_texts_keep_their_own_line_ends(tmp_path, monkeypatch):
    import nyms.text
    from nyms.text import pseudonymise_texts

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("NYMS_KEY", "ab" * 32)
    nyms.text._cache.clear()
    try:
        texts = ["Til: Mette Holm\r\nHej\r\n", "Til: Anne Berg\nHej\n"]
        out = pseudonymise_texts(texts, project="crlf", detection="deterministic")
    finally:
        nyms.text._cache.clear()
    assert out[0].endswith("\r\n") and "\r" not in out[1], out
    assert "Holm" not in out[0] and "Berg" not in out[1], out


def test_a_batched_text_ending_in_a_lone_cr_keeps_it(tmp_path, monkeypatch):
    # nyms#110: joined, its "\r" and the separator's line break read as one "\r\n"
    import nyms.text
    from nyms.text import pseudonymise_texts

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("NYMS_KEY", "ab" * 32)
    nyms.text._cache.clear()
    try:
        texts = ["Kære Mette Holm,\r", "x\r\n", "Kære Anne Berg,\r"]
        batched = pseudonymise_texts(texts, project="cr", detection="deterministic")
        alone = [
            pseudonymise_texts([t], project="cr", detection="deterministic")[0]
            for t in texts
        ]
    finally:
        nyms.text._cache.clear()
    assert batched == alone, (batched, alone)


def test_the_email_detector_reads_a_long_run_without_an_at_sign_once():
    # nyms#110: "Hans\nNote" + 200,000 dots took 119 s, every character a new start
    import time

    from nyms.detect import default_detectors

    (email,) = [d for d in default_detectors() if d.name == "email"]
    text = (
        "Hans\nNote"
        + "." * 100_000
        + " a.b+c@example.dk, "
        + "x" * 100_000
        + " y@z.org"
    )
    start = time.perf_counter()
    found = [s.text for s in email(text)]
    assert time.perf_counter() - start < 1.0
    assert found == ["a.b+c@example.dk", "y@z.org"]


@pytest.mark.parametrize(
    "text, addresses",
    [
        # a second address right after the first, as main found it
        ("hans@x.dk..mette@y.dk", ["hans@x.dk", "..mette@y.dk"]),
        ("a@b.dk+c@d.org", ["a@b.dk", "+c@d.org"]),
        ("mailto:anne.holm+sag@example.dk>", ["anne.holm+sag@example.dk"]),
        ("<.ø-æ@eksempel.dk>", [".ø-æ@eksempel.dk"]),
        ("@example.dk alone, a@b", []),
    ],
)
def test_every_address_of_a_run_is_found(text, addresses):
    from nyms.detect import default_detectors

    (email,) = [d for d in default_detectors() if d.name == "email"]
    assert [s.text for s in email(text)] == addresses


@pytest.mark.parametrize(
    "label",
    [
        "Tel nr.: 12 34 56 78",
        "Tel. nr.: 12 34 56 78",
        "Tel no.: +44 20 7946 0000",
        "Fax nr: 12 34 56 79",
        "Fax no.: 12 34 56 79",
        "Tel privat: 12 34 56 78",
        "Tel. direkte: 12 34 56 78",
        "Fax kontor: 12 34 56 79",
        "Tel work: +44 20 7946 0000",
    ],
)
def test_a_phone_label_with_its_number_word_stops_the_name_above_it(label):
    ps = _ps()
    text = f"Hilsen Mette Holm\n{label}\nMette Holm ringede."
    out = ps.pseudonymise(text).text
    assert out.count("[PERSON_1]") == 2 and "[PERSON_2]" not in out, out
    assert label.split()[0] in out
    assert ps.reidentify(out).text == text


@pytest.mark.xfail(
    strict=True,
    reason="nyms#87 trade-off: a lone surname above a lower-case label line",
)
def test_a_lone_surname_after_a_sign_off_above_a_label_line():
    out = _ps().pseudonymise("Venlig hilsen\nQuorndal\nNote that I am away").text
    assert "Quorndal" not in out, out


def test_the_left_extended_detector_refuses_what_it_does_not_read():
    from nyms.detect import LeftExtendedDetector

    with pytest.raises(ValueError, match="reads no validate"):
        LeftExtendedDetector("e", "EMAIL", re.compile("@x"), validate=lambda m: False)


def test_each_occurrence_comes_back_as_it_was_written():
    """nyms#103: one value, one token; the way back keeps each occurrence's own form."""
    p = Pseudonymiser("t", store={}, key=b"k" * 32)
    t = "Mette Holm ringede. Senere skrev Mette\nHolm igen, og METTE HOLM svarede."
    r = p.pseudonymise(t)
    assert r.text.count("[PERSON_1]") == 3 and "PERSON_2" not in r.text
    assert p.reidentify(r.text).text == t
    # any other text (a model's answer) gets the stored original
    assert p.reidentify("Svar til [PERSON_1].").text == "Svar til Mette Holm."
    # with CRLF line ends and a genitive in between, too
    t2 = "Mette Holm ringede.\r\nSenere skrev Mette Holms advokat til Mette\r\nHolm."
    r2 = p.pseudonymise(t2)
    assert p.reidentify(r2.text).text == t2
    # the stored original stays canonical
    assert p.mapping.original("[PERSON_1]") == "Mette Holm"


def test_a_text_does_not_borrow_another_documents_forms():
    p = Pseudonymiser("t", store={}, key=b"k" * 32)
    a = "Mette Holm ringede.\nMette Holm igen."
    ra = p.pseudonymise(a)
    rb = p.pseudonymise("Brev:\nMETTE\nHOLM og Mette Holm.")
    assert p.reidentify(ra.text).text == a
    assert p.reidentify(rb.text).text == "Brev:\nMETTE\nHOLM og Mette Holm."


def test_a_token_the_author_wrote_does_not_shift_the_forms():
    p = Pseudonymiser("t", store={}, key=b"k" * 32)
    t = "Skrev [person 1] her. Mette Holm ringede. Senere Mette\nHolm."
    out = p.reidentify(p.pseudonymise(t).text).text
    assert out.endswith("Mette Holm ringede. Senere Mette\nHolm.") or out.endswith(
        "Mette Holm ringede. Senere Mette Holm."
    )
    assert (
        "Mette\nHolm ringede" not in out
    )  # never a form moved onto another occurrence


def test_two_texts_with_one_output_use_the_stored_original():
    p = Pseudonymiser("t", store={}, key=b"k" * 32)
    a, c = (
        "Mette\nHolm ringede. Mette Holm igen.",
        "Mette Holm ringede. Mette Holm igen.",
    )
    ra, rc = p.pseudonymise(a), p.pseudonymise(c)
    assert ra.text == rc.text
    original = p.mapping.original("[PERSON_1]")  # stored from a, line break included
    back = p.reidentify(rc.text).text
    assert back == f"{original} ringede. {original} igen."  # neither text's own forms
    assert back != a


def test_two_texts_with_one_output_collide_in_either_order():
    a, c = (
        "Mette\nHolm ringede. Mette Holm igen.",
        "Mette Holm ringede. Mette Holm igen.",
    )
    for first, second in ((a, c), (c, a)):
        p = Pseudonymiser("t", store={}, key=b"k" * 32)
        r1, r2 = p.pseudonymise(first), p.pseudonymise(second)
        original = p.mapping.original("[PERSON_1]")
        expected = f"{original} ringede. {original} igen."
        assert p.reidentify(r1.text).text == expected == p.reidentify(r2.text).text


@pytest.mark.parametrize("keyed", [False, True])
@pytest.mark.parametrize(
    "text",
    [
        "Rapport_23 45 67 89",
        "Rapport_23.45.67.89",
        "a12.03.24.56",
        "Se fil_010190-1234",
    ],
)
def test_a_surrogate_glued_to_a_word_round_trips(text, keyed):
    """nyms#129: a bracketed or hashed surrogate right after a word character comes back
    whole, not as ``Rapport_[23 45 67 89]``."""
    from nyms import KeyedHash, Pseudonymiser

    kw = {"strategy": KeyedHash(b"k" * 32)} if keyed else {}
    p = Pseudonymiser("t", store={}, key=b"k" * 32, **kw)
    out = p.pseudonymise(text).text
    assert out != text
    assert p.reidentify(out).text == text


def test_an_alias_opening_with_a_bracketed_surrogate_still_wins_over_it():
    """nyms#129 review: an alias such as ``[ORG_1] Nord`` is longer than ``[ORG_1]`` and
    must be restored as itself, not as ``[ORG_1]`` followed by `` Nord``."""
    p = Pseudonymiser("t", store={}, key=b"k" * 32)
    p.pseudonymise("Ring til Acme A/S i dag.")
    first = next(iter(p.mapping.records())).surrogate
    p.mapping.alias("ORG", "Nordlys Holding ApS", first + " Nord")
    back = p.reidentify(f"{first} Nord betaler; {first} ringer.").text
    assert back == "Nordlys Holding ApS betaler; Acme A/S ringer."


def test_an_alias_with_a_leading_space_is_grouped_as_the_word_it_matches():
    """nyms#129 review r3: ``" Nord"`` matches ``Nord`` at a word start, so it competes
    with (and loses to) the longer alias ``Nord Holding``, as on main."""
    p = Pseudonymiser("t", store={}, key=b"k" * 32)
    p.mapping.alias("ORG", "Acme A/S", " Nord")
    p.mapping.alias("ORG", "Nordlys Holding ApS", "Nord Holding")
    assert p.reidentify("Nord Holding betaler.").text == "Nordlys Holding ApS betaler."


@pytest.mark.parametrize("policy", ["default", "strict", "narrative"])
@pytest.mark.parametrize(
    "texts",
    [
        ["Anne  Berg kom."],
        ["Anne  Berg ringede. Anne Berg kom."],  # was two people, one of them doubled
        ["Anne Berg kom.", "Anne   Berg ringede."],
        ["Anne Marie  Berg kom.", "Mette H.  Berg kom."],
        ["Anne  Berg Jensen ringede. Anne Berg Jensen kom."],
        ["Hr. Anne  von Berg kom."],
        ["ANNE  BERG", "Anne\t Bergs bil."],
    ],
)
def test_a_wide_gap_inside_a_name_does_not_split_it(texts, policy):
    """nyms#125: the surname after two spaces stayed in clear, or came back doubled."""
    ps = Pseudonymiser(
        "t", store={}, key=b"k" * 32, policy=getattr(Policy, policy)(), names=[]
    )
    for text in texts:
        out = ps.pseudonymise(text).text
        assert not re.search(r"Anne|Berg|Marie|Mette|Jensen", out, re.IGNORECASE), out
        assert ps.reidentify(out).text == text


@pytest.mark.parametrize(
    "row",
    [
        "Anne Berg  Partner",
        "Anne Berg  Mette Holm",
        "Anne  Mette",
        "Anne  Advokat",
        "Anne  Telefon: 12345678",
        "Anne  Januar",
    ],
)
def test_two_columns_of_a_table_are_not_one_name(row):
    found = {s.text for s in _ps().detect(row)}
    assert row.split(":")[0] not in found
    assert row.split("  ")[0] in found


@pytest.mark.parametrize(
    "text",
    [
        "Mette\r\nHolm ringede.",  # the only line end is inside the name
        "Mette\r\nHolm ringede. Mette Holm kom.",
        "Vestergade 12,\r\n8000 Aarhus C",
        "Mette\nHolm ringede.",
    ],
)
def test_a_line_end_inside_a_value_comes_back_as_it_was(text):
    ps = _ps()
    out = ps.pseudonymise(text).text
    assert "\n" not in out
    assert ps.reidentify(out).text == text


@pytest.mark.parametrize(
    "text, token",
    [
        ("Jens  Baggesens Vej 12", "[ADDRESS_1]"),
        ("Anne  Berg\nVestergade 12, 8000 Aarhus C", "[ADDRESS_1]"),
        ("Anne  Berg ApS skrev.", "[ORG_1]"),
    ],
)
def test_an_address_or_a_company_after_a_wide_gap_keeps_its_words(text, token):
    ps = _ps()
    out = ps.pseudonymise(text).text
    assert not re.search("12|Berg|ApS", out) and token in out
    assert ps.reidentify(out).text == text


@pytest.mark.parametrize(
    "text, digits",
    [
        ("Anne Marie  DK 10150817", "1015"),
        ("Kunde: Anne  Berg DK 10150817.", "1015"),
        ("Vi talte med Anne  da Vestergade 12 blev solgt.", "12|Vestergade"),
        ("Jens  von Hattens Str\u00e6de 12", "12"),
        ("12 Elm Way, James  Worthington called.", "12|Elm"),
        ("5 Mill Lane, Anne  Thompson-Jones", "5|Mill"),
        ("Anne Marie  Holm & Lund A/S", "Holm|Lund"),
    ],
)
def test_a_wide_gap_never_takes_a_name_from_what_is_no_person(text, digits):
    p = Pseudonymiser("t", store={}, key=b"k" * 32)
    out = p.pseudonymise(text).text
    assert not re.search(digits, re.sub(r"\[\w+\]", "", out)), out
    assert p.reidentify(out).text == text


@pytest.mark.parametrize("status", ["Nej", "Ja", "Betalt", "Syg", "Paid", "Yes"])
def test_a_status_in_the_next_column_is_no_surname(status):
    p = Pseudonymiser("t", store={}, key=b"k" * 32)
    text = f"Anne  {status}\nPeter  Ja\n\n{status}, det er rigtigt."
    assert p.reidentify(p.pseudonymise(text).text).text == text
    assert f"Anne  {status}" not in [r.original for r in p.mapping.records()]


def test_texts_that_differ_only_by_line_end_or_gap_come_back():
    lf, crlf = "Mette\nHolm ringede.", "Mette\r\nHolm ringede."
    for order in ([lf, crlf], [crlf, lf]):
        p = Pseudonymiser("t", store={}, key=b"k" * 32)
        p.pseudonymise("Mette Holm kom.")
        out = [p.pseudonymise(t).text for t in order][0]
        assert p.reidentify(out).text == lf
    q = Pseudonymiser("t", store={}, key=b"k" * 32)
    wide = q.pseudonymise("Anne  Berg kom.").text
    assert q.reidentify(wide).text == "Anne  Berg kom."
    narrow = q.pseudonymise("Anne Berg kom.").text
    assert q.reidentify(narrow).text == "Anne Berg kom."


def _finds(value, entity_type):
    """A stage-2 detector (a stand-in for a model) that reports *value* wherever it stands."""
    from nyms.detect import Detector

    return Detector("fake_model", entity_type, re.compile(re.escape(value)), 0.9)


@pytest.mark.parametrize("policy", ["default", "strict", "narrative", "identifiers"])
@pytest.mark.parametrize("gap", ["  ", "\xa0\xa0"])
@pytest.mark.parametrize(
    "text, value, entity_type",
    [
        ("Vi skrev til Anne{}Holm & Lund i går.", "Holm & Lund", "ORG"),
        ("Anne{}Berg, 14 kom.", "Berg, 14", "ADDRESS"),
        ("Anne{}Berg #A77 kom.", "Berg #A77", "ID"),
        ("Anne{}Vexholt Smith Brown Zorb kom.", "Vexholt Smith Brown Zorb", "PERSON"),
        ("Anne{}Berg kom.", "Berg", "PERSON"),
        ("Anne{}Berg kom.", "nothing", "PERSON"),  # the model missed it
    ],
)
def test_a_wide_gap_name_waits_for_the_model_pass(
    text, value, entity_type, gap, policy
):
    text = text.format(gap)
    make = getattr(Policy, policy) if policy != "default" else Policy.default
    p = Pseudonymiser(
        "t",
        store={},
        key=b"k" * 32,
        policy=make(),
        post_detectors=[_finds(value, entity_type)],
    )
    out = p.pseudonymise(text).text
    clear = re.sub(r"\[\w+\]", "", out)
    if p.policy.action_for(entity_type) == "replace" and p.policy.accepts(
        _span(entity_type, value)
    ):
        assert not re.search("Lund|Holm|14|A77|Zorb|Berg|Anne", clear), out
    else:
        assert "Anne" not in clear, out
    assert p.reidentify(out).text == text


def _span(entity_type, value):
    from nyms.spans import Span

    return Span(0, len(value), entity_type, value, 0.9, "fake_model")
