"""A losing PERSON span is cut back to the part outside the winner, not dropped (nyms#84)."""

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


def test_same_type_winner_leaves_no_fragment():
    p = Span(0, 20, "PERSON", "Lena Marquardt chef", 0.4)
    q = Span(0, 14, "PERSON", "Lena Marquardt", 0.9)
    assert len(resolve_overlaps([p, q])) == 1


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
    assert got == [("ORG", "Acme ApS Jane"), ("PERSON", "Smith"), ("ADDRESS", text[20:37])]


def test_digits_at_the_end_of_a_piece_are_not_part_of_the_name():
    p = Span(0, 24, "PERSON", "Jane Smith 12.03.1990 xyz", 0.4)
    d = Span(11, 21, "DATE", "12.03.1990", 1.0)
    got = [(s.entity_type, s.text) for s in resolve_overlaps([p, d])]
    assert ("PERSON", "Jane Smith") in got


def test_a_name_separated_from_a_same_type_winner_is_kept():
    p = Span(0, 27, "PERSON", "Lena Marquardt og Ib Hansen", 0.4)
    q = Span(0, 14, "PERSON", "Lena Marquardt", 0.9)
    assert [s.text for s in resolve_overlaps([p, q])] == ["Lena Marquardt", "Ib Hansen"]


def test_a_two_letter_name_piece_is_kept():
    p = Span(0, 14, "PERSON", "Ib Ek\nBoulevard ", 0.4)
    a = Span(6, 14, "ADDRESS", "Boulevar", 1.0)
    assert [s.text for s in resolve_overlaps([p, a])][0] == "Ib Ek"
