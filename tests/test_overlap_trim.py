"""A losing PERSON span is cut back to the part outside the winner, not dropped (nyms#84)."""

import pytest

from nyms import Pseudonymiser, Span, resolve_overlaps


def _ps():
    return Pseudonymiser("t", store={}, key=b"k" * 32)


def test_name_above_address_is_pseudonymised():
    out = _ps().pseudonymise("Anne Holm\nH. C. Andersens Boulevard 12").text
    assert "Anne" not in out and "Holm" not in out
    assert "Boulevard" not in out


def test_trim_keeps_part_before_and_after():
    p = Span(0, 20, "PERSON", "abc " * 5, 0.4)
    a = Span(5, 15, "ADDRESS", "y" * 10, 1.0)
    got = resolve_overlaps([p, a])
    assert [s.entity_type for s in got] == ["PERSON", "ADDRESS", "PERSON"]
    assert got[0].end <= 5 and got[2].start >= 15
    assert all(not x.overlaps(y) for x, y in zip(got, got[1:]))


def test_non_trimmable_type_is_still_dropped():
    d = Span(0, 10, "DATE", "0123456789", 0.5)
    a = Span(5, 15, "PHONE", "0123456789", 1.0)
    assert [s.entity_type for s in resolve_overlaps([d, a])] == ["PHONE"]


def test_fully_covered_loser_is_dropped_and_blank_remainder_ignored():
    p = Span(0, 6, "PERSON", "ab \n  ", 0.4)
    a = Span(0, 3, "ADDRESS", "ab ", 1.0)
    assert [s.entity_type for s in resolve_overlaps([p, a])] == ["ADDRESS"]


def test_a_lone_initial_beside_the_winner_is_not_kept():
    p = Span(0, 12, "PERSON", "A.\nStrandvej", 0.4)
    a = Span(3, 12, "ADDRESS", "Strandvej", 1.0)
    assert [s.entity_type for s in resolve_overlaps([p, a])] == ["ADDRESS"]


def test_a_piece_competes_at_its_own_rank():
    text = "Anne Holm og Ib Ek abcdefghij xxxxx"
    p = Span(0, 30, "PERSON", text[:30], 0.4)
    a = Span(16, 25, "ADDRESS", text[16:25], 1.0)
    e = Span(26, 36, "EMAIL", text[26:36], 0.3)
    got = [(s.entity_type, s.start, s.end) for s in resolve_overlaps([p, a, e])]
    assert got == [("PERSON", 0, 15), ("ADDRESS", 16, 25), ("EMAIL", 26, 36)]


def test_a_surname_beside_a_same_type_winner_is_kept_a_lowercase_word_is_not():
    p = Span(0, 21, "PERSON", "Lena Marquardt Hansen", 0.4)
    q = Span(0, 14, "PERSON", "Lena Marquardt", 0.9)
    assert [s.text for s in resolve_overlaps([p, q])] == ["Lena Marquardt", "Hansen"]
    p2 = Span(0, 19, "PERSON", "Lena Marquardt chef", 0.4)
    assert [s.text for s in resolve_overlaps([p2, q])] == ["Lena Marquardt"]


def test_a_piece_that_loses_again_is_trimmed_again():
    text = "Acme ApS Jane Smith\nBaker Street 221"
    org = Span(0, 13, "ORG", text[:13], 0.4)
    person = Span(9, 24, "PERSON", text[9:24], 0.4)
    addr = Span(20, 37, "ADDRESS", text[20:37], 1.0)
    got = [(s.entity_type, s.text) for s in resolve_overlaps([org, person, addr])]
    assert got == [
        ("ORG", "Acme ApS Jane"),
        ("PERSON", "Smith"),
        ("ADDRESS", text[20:37]),
    ]


def test_digits_at_the_end_of_a_piece_are_not_part_of_the_name():
    text = "Jane Smith 12.03.1990 xyz"
    p = Span(0, 25, "PERSON", text, 0.4)
    d = Span(11, 21, "DATE", text[11:21], 1.0)
    got = [(s.entity_type, s.text) for s in resolve_overlaps([p, d])]
    # "xyz" beside the date is kept: a lowercase word may be a surname a model reported
    assert got[:2] == [("PERSON", "Jane Smith"), ("DATE", "12.03.1990")]


def test_a_leftover_piece_never_displaces_a_span_that_won_on_its_own():
    # CPR beats the weak PERSON; the PERSON's leftover must not then beat the weak ORG
    text = "nd Street xx che"
    person = Span(0, 12, "PERSON", text[:12], 0.4)
    cpr = Span(0, 6, "CPR", text[:6], 0.9)
    org = Span(10, 16, "ORG", text[10:16], 0.3)
    got = [s.entity_type for s in resolve_overlaps([person, cpr, org])]
    assert got == ["CPR", "PERSON", "ORG"] or got == ["CPR", "ORG"]
    assert "ORG" in got


def test_a_name_separated_from_a_same_type_winner_is_kept():
    p = Span(0, 27, "PERSON", "Lena Marquardt og Ib Hansen", 0.4)
    q = Span(0, 14, "PERSON", "Lena Marquardt", 0.9)
    assert [s.text for s in resolve_overlaps([p, q])] == ["Lena Marquardt", "Ib Hansen"]


def test_a_two_letter_name_piece_is_kept():
    text = "Ib Ek\nBoulevard 12"
    p = Span(0, 14, "PERSON", text[:14], 0.4)
    a = Span(6, 17, "ADDRESS", text[6:17], 1.0)
    assert [(s.entity_type, s.text) for s in resolve_overlaps([p, a])] == [
        ("PERSON", "Ib Ek"),
        ("ADDRESS", "Boulevard 12"[:11]),
    ]


def test_trimming_never_loses_coverage_a_span_had_without_it():
    """Random span sets: no overlap, text matches offsets, and every non-PERSON span kept
    without trimming stays kept (a leftover piece never displaces a span that won alone)."""
    import random

    from nyms.spans import default_priority

    words = [
        "Jane",
        "Smith",
        "og",
        "Ib",
        "Ek",
        "chef",
        "Hr.",
        "12",
        "A.",
        "Baker",
        "\n",
        ",",
        "Hansen",
    ]
    types = ["PERSON", "PERSON", "ADDRESS", "ORG", "DATE", "CPR", "EMAIL"]
    rng = random.Random(7)
    for _ in range(1500):
        text = " ".join(rng.choice(words) for _ in range(rng.randint(3, 12)))
        spans = []
        for _ in range(rng.randint(1, 6)):
            a = rng.randrange(len(text))
            b = rng.randint(a + 1, min(len(text), a + 25))
            spans.append(
                Span(
                    a, b, rng.choice(types), text[a:b], rng.choice([0.3, 0.5, 0.8, 1.0])
                )
            )
        got = resolve_overlaps(spans)
        assert all(not x.overlaps(y) for x, y in zip(got, got[1:]))
        assert all(text[s.start : s.end] == s.text and s.start < s.end for s in got)
        plain = resolve_overlaps(spans, trim_types=frozenset())
        covered = {i for s in got for i in range(s.start, s.end)}
        for s in plain:
            if s.entity_type != "PERSON":
                assert all(i in covered for i in range(s.start, s.end)), (text, spans)


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("Fru John Line Brown Ek CEO", "CEO"),
        ("Dommer Lars Jensen kom.", "Dommer"),
        pytest.param(
            "anne@example.org, Advokat Jane Jensen",
            "Advokat",
            marks=pytest.mark.xfail(strict=True, reason="role words: #91"),
        ),
        pytest.param(
            "Anne Holm, Partner\nAdvokat Lars Jensen. Partner",
            "Partner",
            marks=pytest.mark.xfail(strict=True, reason="role words: #91"),
        ),
    ],
)
def test_a_label_word_left_by_the_trim_is_not_stored_as_a_person(text, word):
    # A weak span "Fru John Line Brown Ek CEO" loses to a stronger reading: the leftover is a
    # word that is never a name. A role word that may be a surname ("Advokat", "Partner") is
    # kept, as on main, until the text around a name can tell a role from a surname (#91).
    ps = _ps()
    out = ps.pseudonymise(text).text
    assert word in out, (text, out)
    later = ps.pseudonymise(f"Our {word} agreed.").text
    assert later == f"Our {word} agreed.", (text, later)


@pytest.mark.parametrize(
    "text",
    [
        "Anne Holm, CEO\nDommer Lars Jensen. CEO",
        pytest.param(
            "Anne Holm, Partner\nAdvokat Lars Jensen. Partner",
            marks=pytest.mark.xfail(
                strict=True, reason="role words: #91 (also on main)"
            ),
        ),
    ],
)
def test_the_round_trip_stays_exact_with_label_words_beside_names(text):
    ps = _ps()
    out = ps.pseudonymise(text).text
    assert "Holm" not in out and "Jensen" not in out
    assert ps.reidentify(out).text == text


@pytest.mark.parametrize(
    ("text", "surname", "names"),
    [
        ("Med venlig hilsen\nBo Dommer\nTlf. 12 34 56 78", "Dommer", None),
        ("Med venlig hilsen\nBo\u2009Dommer\nTlf. 12 34 56 78", "Dommer", None),
        ("Vi talte med Jane Partner i dag.", "Partner", ["Jane Hansen"]),
        ("Vi talte med Jane\u2002Partner i dag.", "Partner", ["Jane Hansen"]),
        ("Vi talte med Jane\u3000Partner i dag.", "Partner", ["Jane Hansen"]),
        ("Vi talte med Anne A Lejer\nMobil 12 34 56 78", "Lejer", None),
        ("Vi talte med Bo  Dommer CEO i dag.", "Dommer", None),
        ("Att.: Lise 'Bo' Klager\nTlf. 12 34 56 78", "Klager", None),
        ("Att.: Lise (Bo) Klager\nTlf. 12 34 56 78", "Klager", None),
        ("Att.: Lise \u00abBo\u00bb Klager\nTlf. 12 34 56 78", "Klager", None),
        ("Att.: Lise \u201cBo\u201d Klager\nTlf. 12 34 56 78", "Klager", None),
    ],
)
def test_a_role_word_surname_is_never_left_in_clear(text, surname, names):
    """#91's repros: each left the surname in clear on #90's branch; main covers it."""
    ps = Pseudonymiser("t", store={}, key=b"k" * 32, names=names or ())
    out = ps.pseudonymise(text).text
    assert surname not in out, (text, out)
    if not names:  # a known name's first name comes back whole (as on main)
        assert ps.reidentify(out).text == text


def test_many_losers_leaving_the_same_piece_settle_it_once(monkeypatch):
    # 40 weak PERSON spans, each ending on one of 40 ADDRESS winners: their pieces overlap
    # (the longest leaves all 40), and each piece must be settled once, not once per loser.
    import nyms.spans as spans

    words = [f"Navn{chr(65 + i % 26)}" for i in range(80)]
    text = " ".join(words)
    starts = [sum(len(w) + 1 for w in words[:i]) for i in range(80)]
    winners = [
        Span(starts[i], starts[i] + len(words[i]), "ADDRESS", words[i], 1.0)
        for i in range(1, 80, 2)
    ]
    ends = [starts[i] + len(words[i]) for i in range(1, 80, 2)]  # each ends on a winner
    losers = [
        Span(0, e, "PERSON", text[:e], 0.4 - i / 1000) for i, e in enumerate(ends)
    ]
    calls = []
    real = spans._trim_loser
    monkeypatch.setattr(
        spans, "_trim_loser", lambda s, c, **kw: calls.append(s) or real(s, c, **kw)
    )
    got = resolve_overlaps(losers + winners)
    persons = [s for s in got if s.entity_type == "PERSON"]
    assert len({(s.start, s.end) for s in persons}) == len(persons) == 40
    assert (
        len(calls) == 40
    )  # one trim per loser; a piece left by several is settled once


def test_a_role_word_that_may_be_a_surname_is_kept_beside_another_type():
    # Beside a (junk) postcode, "Judge" or "Klager-Quorndal" is a surname, not a role
    for name in ["Judge", "Klager-Quorndal", "Judge-Holm", "Re-Jensen", "Date Hansen"]:
        text = f"CPR 010190-1234\r\nHej Advokat Jane {name}, Chef"
        out = _ps().pseudonymise(text).text
        for part in name.replace("-", " ").split():
            assert part not in out, (text, out)


def test_a_lowercase_surname_a_model_reported_stays_covered():
    import re

    from nyms.detect import default_detectors

    def model(text):
        return [
            Span(m.start(), m.end(), "PERSON", m.group(), 0.9, "fake_model")
            for m in re.finditer(r"Jane \w+", text)
        ]

    text = "CPR 010190-1234\r\nHej Advokat Jane hansen, Chef"
    ps = Pseudonymiser(
        "t", store={}, key=b"k" * 32, detectors=[*default_detectors(), model]
    )
    out = ps.pseudonymise(text).text
    assert "hansen" not in out, out


def test_a_stronger_reading_stripped_of_a_role_word_still_covers_the_name():
    # The title rule's "Line Partner H. C." loses to the address; stripped of "Partner" its
    # piece "Line" lies inside the weak "Line Partner", which must not then be dropped.
    for text, name in [
        (
            "IBAN DK50 0040 0440 1162 43, Dr. Line Partner H. C. Andersens Boulevard 12\n"
            "1553 København V",
            "Line",
        ),
        (
            "Dear Mrs. John Direktør H. C. Andersens Boulevard 12\n1553 København V",
            "John",
        ),
    ]:
        out = _ps().pseudonymise(text).text
        assert name not in out, out


def test_a_role_word_in_surname_position_stays_covered():
    # Round 2 of #90's review: a junk winner beside a name ("Tlf" read as a name after the
    # title-like "Dommer") or a winner covering only the first name must not cost the surname.
    for text in [
        "Med venlig hilsen\nBo Dommer\nTlf. 12 34 56 78",
        "Med venlig hilsen\nIb Partner\nMobil 12 34 56 78",
        "Med venlig hilsen\nBo Vidne\nAcme ApS",
        "Sagen mod Bo Klager\nVestergade 12, 8000 Aarhus C",
        "anne@example.org, Bo Dommer CEO",
    ]:
        main_out = _ps().pseudonymise(text).text
        surname = text.split("Bo ")[-1].split("Ib ")[-1].split()[0]
        assert surname not in main_out, (text, main_out)
    ps = Pseudonymiser("t", store={}, key=b"k" * 32, names=["Jane Hansen"])
    out = ps.pseudonymise("Vi talte med Jane Partner i dag.").text
    assert "Partner" not in out, out


def test_a_compound_a_winner_cuts_is_never_split():
    import re

    from nyms.detect import default_detectors

    def model(text):  # reports only the second half of the compound
        return [
            Span(m.start(), m.end(), "PERSON", m.group(), 0.9, "fake_model")
            for m in re.finditer(r"Quorndal|Holm", text)
        ]

    for text, half in [
        ("Vi talte med Lise Klager-Quorndal i dag.", "Klager"),
        ("Vi talte med Lise Partner-Holm i dag.", "Partner"),
    ]:
        ps = Pseudonymiser(
            "t", store={}, key=b"k" * 32, detectors=[*default_detectors(), model]
        )
        out = ps.pseudonymise(text).text
        assert half not in out, (text, out)


def test_an_abbreviation_never_stands_alone_for_a_known_person():
    # Found by fuzz: the heuristic stored "Jensen CEO" as one value; with the trim's "CEO"
    # left in clear elsewhere, "CEO" alone became that person and the round trip broke.
    from nyms.detect import name_components

    assert name_components(["Bo Jensen CEO"]) == {"jensen": "Bo Jensen CEO"}
    text = "Søren\nLejer\u2002Dr. og 1553 København V. CEO\u3000Bo - Jensen\u2002CEO. CPR 010190-1234"
    ps = _ps()
    assert ps.reidentify(ps.pseudonymise(text).text).text == text
    text = "Mvh\u2009Tlf. 12 34 56 78\nAnne og Brown\xa0Tlf. 12 34 56 78"
    ps = _ps()
    assert ps.reidentify(ps.pseudonymise(text).text).text == text


@pytest.mark.parametrize(
    ("names", "docs", "surname"),
    [
        (["Hugh Herr"], ["Herr, Hugh (MIT) spoke."], "Herr"),
        (
            (),
            [
                "Michael Herr wrote the book, michael@example.org",
                "Herr replied on Monday.",
            ],
            "Herr",
        ),
        (["Åse Herr", "Åse Holm"], ["Herr, Åse ringede i går."], "Herr"),
        ((), ["Anna Coo signed.", "Coo signed again."], "Coo"),
        (["Avi Tel"], ["Avi Tel signed.", "Tel signed again."], "Tel"),
        (["Hugh Herr"], ["Hugh Herr's lab", "Herr's lab"], "Herr"),
        (
            ["Ægir Ek"],
            [
                "H. C. Andersens Boulevard 12\nÆgir\xa0Ek-Fru\nTlf. 12 34 56 78,",
                "Ek kom.",
            ],
            "Ek",
        ),
    ],
)
def test_a_surname_that_is_also_a_title_or_label_stays_covered(names, docs, surname):
    """Review of #92: each was left in clear by an earlier draft; main covers them."""
    ps = Pseudonymiser("t", store={}, key=b"k" * 32, names=list(names))
    out = [ps.pseudonymise(d).text for d in docs]
    assert not any(surname in o.replace(f"{surname}-", "") for o in out[-1:]), out


@pytest.mark.parametrize(
    "text",
    [
        "Med venlig hilsen\nÅse Herr CEO Lars Jensen",
        "Kind regards\nÅse Herr CFO John Jensen",
        "Lejer, Ole: Kind regards\tÅse\xa0Herr CFO John-Tel Jensen",
    ],
)
def test_a_title_surname_before_a_stripped_label_stays_covered(text):
    """Review 2 of #92: with the label gone from a piece's end, its title-surname went too."""
    ps = _ps()
    out = ps.pseudonymise(text).text
    assert "Herr" not in out, out
    assert ps.reidentify(out).text == text


@pytest.mark.parametrize(
    "text, name",
    [
        (
            "Vi talte med Hr. Kim Kasserer CEO\nH. C. Andersens Boulevard 12\n"
            "1553 København V",
            "Kasserer",
        ),
        (
            "Fra: Prof. Michael　Chef CEO\nH. C. Andersens Boulevard 12\n"
            "1553 København V",
            "Michael",
        ),
    ],
)
def test_a_name_stripped_of_a_label_keeps_the_score_of_its_stronger_reading(text, name):
    """Review 2 of #92: stripped of CEO, the strong piece lies inside a weak reading of the
    same name, which a later score threshold drops unless the piece lends it its score."""
    out = _ps().pseudonymise(text).text
    assert name not in out, out


@pytest.mark.parametrize(
    "text",
    [
        "Mrs. Coo-Tel, Ib, Tlf\nMobil Mette Judge\nMobil 23 45 67 89",
        "Mrs. Coo-Tel, Ib, Tlf\nTelefon Mette\u2002Judge\nTelefon 23 45 67 89",
    ],
)
def test_mobil_and_telefon_never_stand_for_a_person(text):
    ps = _ps()
    out = ps.pseudonymise(text).text
    assert ps.reidentify(out).text == text, out


@pytest.mark.parametrize(
    "names, docs, surname",
    [
        (
            ["Anne Mobil"],
            ["Kære Anne Mobil\nH. C. Andersens Boulevard 12\n1553 København V"],
            "Mobil",
        ),
        (
            ["Bo Mobil"],
            ["Sir Bo Mobil\tH. C. Andersens Boulevard 12\n1553 København V"],
            "Mobil",
        ),
        (["Anne Mobil"], ["Anne Mobil skrev.", "Mobil kom i går."], "Mobil"),
        (["Bo Telefon"], ["Bo Telefon skrev.", "Telefon har bekræftet."], "Telefon"),
        (
            ["Kim Ceo"],
            ["Kære Kim Ceo\nH. C. Andersens Boulevard 12\n1553 København V"],
            "Ceo",
        ),
    ],
)
def test_a_declared_name_outranks_the_word_lists(names, docs, surname):
    """Review 3 of #92: a surname someone declared in ``names=`` that is also a label word
    was stripped, or never a component, and left in clear; main covers it."""
    ps = Pseudonymiser("t", store={}, key=b"k" * 32, names=names)
    for doc in docs:
        out = ps.pseudonymise(doc).text
        assert surname not in out, (doc, out)


def test_detect_reports_a_declared_label_word_surname_as_pseudonymise_covers_it():
    """Fix review of #92: ``detect`` (what ``nyms detect`` shows) missed the exemption."""
    ps = Pseudonymiser("t", store={}, key=b"k" * 32, names=["Anne Mobil"])
    doc = "Kære Anne Mobil\nH. C. Andersens Boulevard 12\n1553 København V"
    persons = [s.text for s in ps.detect(doc) if s.entity_type == "PERSON"]
    assert any("Mobil" in p for p in persons), persons


def test_two_declared_people_sharing_a_label_word_surname_keep_it_covered():
    """Fix review of #92: the shared surname is no component, so only the trim keeps it."""
    ps = Pseudonymiser("t", store={}, key=b"k" * 32, names=["Anne Mobil", "Bo Mobil"])
    out = ps.pseudonymise(
        "Kære Anne Mobil\nH. C. Andersens Boulevard 12\n1553 København V"
    ).text
    assert "Mobil" not in out, out


def test_the_winner_index_finds_exactly_the_overlapping_winners():
    """nyms#91: the overlap query over the winners (sorted, disjoint) against a full scan."""
    import random

    from nyms.spans import _Disjoint

    rng = random.Random(91)
    for _ in range(300):
        index, held, position = _Disjoint(), [], 0
        while position < 200:
            position += rng.randint(0, 6)
            end = position + rng.randint(1, 8)
            span = Span(position, end, "X", "x" * (end - position))
            index.add(span)
            held.append(span)
            position = end
        for _ in range(20):
            a = rng.randint(0, 210)
            q = Span(a, a + rng.randint(1, 30), "Q", "")
            assert index.overlapping(q) == [s for s in held if s.overlaps(q)]
        gone = rng.choice(held)
        index.remove(gone)
        assert list(index) == [s for s in held if s != gone]


def test_a_span_of_no_characters_replaces_nothing():
    # on main the empty span won first and split the weaker name around it:
    # [Jane, (empty), Doe]
    empty = Span(4, 4, "CPR", "", 1.0)
    name = Span(0, 8, "PERSON", "Jane Doe", 0.5)
    assert resolve_overlaps([empty, name]) == [name]
