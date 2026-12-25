"""Where a span stands before and after replacements are made (:class:`nyms.spans.Offsets`)."""

import random

import pytest

from nyms.spans import Offsets, Span, apply_replacements


def _case(seed):
    """A text, and disjoint replacements of it in no order: some empty, some deletions."""
    r = random.Random(seed)
    text = "".join(r.choice("abcdef ") for _ in range(r.randint(0, 30)))
    replacements, at = [], 0
    while True:
        start = at + r.randint(0, 4)
        end = start + r.randint(0, 4)
        if end > len(text):
            break
        new = r.choice(["", "1", "22", "33333"])
        replacements.append((Span(start, end, "X", text[start:end]), new))
        at = end + (start == end)
    r.shuffle(replacements)
    return text, replacements


@pytest.mark.parametrize("seed", range(300))
def test_each_place_is_where_the_text_stands(seed):
    text, replacements = _case(seed)
    out = apply_replacements(text, replacements)
    made = Offsets(replacements)
    assert [s for s, *_ in made.written] == sorted(
        (s for s, _ in replacements), key=lambda s: (s.start, s.end)
    )
    assert all(out[start:end] == new for _, new, start, end in made.written)

    for start in range(len(text)):
        end = start + 1
        if any(s.start < end and start < s.end for s, _ in replacements):
            continue
        a, b = made.after(start, end)
        inserted = "".join(new for s, new in replacements if s.start == s.end == end)
        assert out[a:b] == text[start:end] + inserted
        removed_there = any(x == y == a for *_, x, y in made.written)
        if not inserted and not removed_there:
            assert made.before(a, b) == (start, end)


@pytest.mark.parametrize("seed", range(300))
def test_what_touches_a_written_text_stood_nowhere(seed):
    text, replacements = _case(seed)
    out = apply_replacements(text, replacements)
    made = Offsets(replacements)
    for start in range(len(out)):
        for end in range(start + 1, len(out) + 1):
            touches = any(a < end and start < b for *_, a, b in made.written)
            cut = any(a == b and start <= a < end for *_, a, b in made.written)
            found = made.before(start, end)
            assert (found is None) == (touches or cut)
            assert found is None or text[slice(*found)] == out[start:end]


def test_nothing_replaced():
    made = Offsets([])
    assert (made.written, made.after(2, 5), made.before(2, 5)) == ([], (2, 5), (2, 5))


def test_an_empty_span_comes_before_the_one_that_starts_there():
    longer, empty = (Span(1, 3, "X", "bc"), "ZZ"), (Span(1, 1, "X", ""), "1")
    for given in ([longer, empty], [empty, longer]):
        assert Offsets(given).written == [(*empty, 1, 2), (*longer, 2, 4)]
