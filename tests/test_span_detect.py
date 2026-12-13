"""GlinerDetector with a fake model: no weights are downloaded, nothing is imported from gliner."""

import sys

import pytest

from nyms.core import Pseudonymiser
from nyms.detect import default_detectors
from nyms.detection import detection_detectors
from nyms.errors import DeidentificationError
from nyms.span_detect import GlinerDetector, word_windows


class Fake:
    """Flags every occurrence of the given words; reads only ``limit`` words, like a model."""

    def __init__(self, *words, limit=200):
        self.words, self.limit, self.calls = words, limit, []

    def predict_entities(self, text, labels, *, threshold):
        self.calls.append(text)
        read = " ".join(text.split(" ")[: self.limit])
        out = []
        for word in self.words:
            i = read.find(word)
            while i >= 0:
                out.append(
                    {"start": i, "end": i + len(word), "label": "person", "score": 0.9}
                )
                i = read.find(word, i + 1)
        return out


def _detector(fake, **kw):
    return GlinerDetector(load=lambda model: fake, **kw)


def test_a_name_far_down_a_long_text_is_still_found_once():
    text = "x " * 1000 + "Ada " + "y " * 100
    fake = Fake("Ada")
    assert [(s.start, s.text) for s in _detector(fake)(text)] == [(2000, "Ada")]
    assert len(fake.calls) > 1 and all(len(c.split()) <= 200 for c in fake.calls)


def test_every_word_falls_in_some_window():
    text = " ".join(str(i) for i in range(1001))
    seen = set()
    for offset, piece in word_windows(text, max_words=50, overlap=10):
        assert text[offset : offset + len(piece)] == piece
        seen.update(piece.split())
    assert seen == set(text.split())
    assert list(word_windows("  ", max_words=5, overlap=1)) == []
    with pytest.raises(ValueError):
        list(word_windows("a", max_words=5, overlap=5))


def test_building_loads_nothing_and_the_model_is_loaded_once():
    loads = []

    def load(model):
        loads.append(model)
        return Fake()

    detector = GlinerDetector(model="m", load=load)
    (built,), _ = detection_detectors("gliner", gliner_model="other")
    assert built.model == "other" and loads == [] and "gliner" not in sys.modules
    detector("one")
    detector("two")
    assert loads == ["m"]


def test_failures_raise_without_quoting_the_text():
    class Broken:
        def predict_entities(self, text, labels, *, threshold):
            raise RuntimeError(text)

    with pytest.raises(DeidentificationError) as caught:
        _detector(Broken())("Ada Byron secret")
    assert "Ada" not in str(caught.value) and caught.value.__context__ is None


@pytest.mark.parametrize(
    "answer",
    [
        {"start": 0, "end": 99, "label": "person", "score": 1},
        {"start": 0, "end": 1, "label": "unasked", "score": 1},
        {"start": 0},
    ],
)
def test_an_answer_that_does_not_fit_is_a_failure_not_a_skip(answer):
    class Odd:
        def predict_entities(self, text, labels, *, threshold):
            return [answer]

    with pytest.raises(DeidentificationError):
        _detector(Odd())("short")


def test_as_a_second_pass_it_leaves_the_first_pass_tokens_alone():
    fake = Fake("Ada", "PERSON_1", "[PERSON_1]")
    nym = Pseudonymiser(
        "t",
        detectors=default_detectors(names=["Hans Jensen"]),
        post_detectors=[_detector(fake)],
        store={},
        key=b"k" * 32,
    )
    result = nym.pseudonymise("Hans Jensen wrote to Ada.")
    assert result.text == "[PERSON_1] wrote to [PERSON_2]."
    assert nym.reidentify(result.text).text == "Hans Jensen wrote to Ada."


def test_a_name_cut_by_a_window_edge_is_replaced_whole():
    whole, cut = "Anna Maria Berg", "Anna Maria"

    class Cut:
        def predict_entities(self, text, labels, *, threshold):
            for needle, score in ((whole, 0.55), (cut, 0.9)):
                i = text.find(needle)
                if i >= 0:
                    span = {"start": i, "end": i + len(needle)}
                    return [{**span, "label": "person", "score": score}]
            return []

    (found,) = _detector(Cut())("x " * 198 + whole + " wrote.")
    assert found.text == whole and found.score == 0.9


def test_the_real_loader_keeps_the_model_for_the_process(monkeypatch):
    import types

    from nyms.span_detect import load_gliner

    loads = []
    module = types.ModuleType("gliner")
    module.GLiNER = types.SimpleNamespace(
        from_pretrained=lambda name: loads.append(name) or Fake()
    )
    monkeypatch.setitem(sys.modules, "gliner", module)
    load_gliner.cache_clear()
    GlinerDetector(model="m")("one")
    GlinerDetector(model="m")("two")
    load_gliner.cache_clear()
    assert loads == ["m"]


# -- #65: windows sized by the model's subwords, and the type of a joined span -----------


class Subwords(Fake):
    """A fake whose tokenizer cuts at ``max_tokens`` subwords, as GLiNER's does: one subword
    per 3 characters of a word, the label prompt first."""

    def __init__(self, *words, max_tokens=512):
        super().__init__(*words, limit=10**9)
        self.max_tokens = max_tokens
        tokenizer = type("Tok", (), {"tokenize": staticmethod(self.tokenize)})()
        self.data_processor = type("Proc", (), {"transformer_tokenizer": tokenizer})()

    @staticmethod
    def tokenize(word):
        return ["t"] * max(1, -(-len(word) // 3))

    def predict_entities(self, text, labels, *, threshold):
        used = (
            sum(
                1 + sum(len(self.tokenize(w)) for w in label.split())
                for label in labels
            )
            + 3
        )
        kept = []
        for word in text.split(" "):
            used += len(self.tokenize(word))
            if used > self.max_tokens:
                break
            kept.append(word)
        return super().predict_entities(" ".join(kept), labels, threshold=threshold)


DENSE = " ".join(f"DK{n:02d}12345678901234" for n in range(150))  # 6 subwords each


def test_a_name_after_dense_identifiers_is_read_within_the_subword_limit():
    text = DENSE + " Ada came."
    assert [s.text for s in _detector(Subwords("Ada"))(text)] == ["Ada"]
    # counted in words only (as before #65), the tokenizer cuts the name off
    assert _detector(Subwords("Ada"), max_tokens=None)(text) == []


def test_every_window_fits_the_subword_budget():
    fake = Subwords("Ada")
    detector = _detector(fake)
    detector(DENSE + " Ada")
    cost, budget = detector._budget()
    assert len(fake.calls) > 1
    for piece in fake.calls:
        assert sum(cost(w) for w in piece.split(" ")) <= budget


def test_a_model_without_a_tokenizer_is_windowed_in_words():
    fake = Fake("Ada")
    detector = _detector(fake)
    detector("Ada " * 10)
    assert detector._budget() == (None, None)


def test_labels_that_fill_the_limit_are_refused():
    with pytest.raises(DeidentificationError, match="no room"):
        _detector(Subwords("Ada"), max_tokens=20)("Ada")


def test_a_person_joined_with_an_organisation_stays_a_person():
    class TwoWindows:
        def predict_entities(self, text, labels, *, threshold):
            out = []
            if "Hans Jensen" in text:
                i = text.index("Hans Jensen")
                out.append({"start": i, "end": i + 11, "label": "person", "score": 0.9})
            if "Jensen Consulting ApS" in text:
                i = text.index("Jensen Consulting ApS")
                out.append(
                    {"start": i, "end": i + 21, "label": "organization", "score": 0.8}
                )
            return out

    spans = _detector(TwoWindows())("Hans Jensen Consulting ApS")
    assert [(s.text, s.entity_type) for s in spans] == [
        ("Hans Jensen Consulting ApS", "PERSON")
    ]


def test_short_windows_do_not_crawl_one_word_at_a_time():
    hashes = " ".join("%064x" % n for n in range(1000))  # 22 subwords each here
    fake = Subwords()
    _detector(fake)(hashes)
    assert len(fake.calls) < 100  # about 1000 / (window // 2), not one call per word


def test_a_tokenizer_stating_a_lower_limit_lowers_the_budget():
    fake = Subwords("Ada", max_tokens=200)
    fake.data_processor.transformer_tokenizer.model_max_length = 200
    assert [s.text for s in _detector(fake)(DENSE + " Ada came.")] == ["Ada"]
    huge = Subwords("Ada")
    huge.data_processor.transformer_tokenizer.model_max_length = int(1e30)
    detector = _detector(huge)
    detector("Ada")
    assert detector._limit is None


def test_an_empty_text_loads_no_model():
    def refuse(model):
        raise AssertionError("loaded")

    assert GlinerDetector(load=refuse)("   ") == []


def _pseudo(text):
    from nyms import Pseudonymiser

    p = Pseudonymiser("t", store={}, key=b"k" * 32)
    r = p.pseudonymise(text)
    return r.text, p.reidentify(r.text).text


@pytest.mark.parametrize("sep", ["\n", "\u2028"])
@pytest.mark.parametrize(
    "header, expected",
    [
        # first-names gazetteer (nyms#80)
        (
            "From: Hans{s}To: Mette{s}Subject: møde",
            "From: [PERSON_1]{s}To: [PERSON_2]{s}Subject: møde",
        ),
        # heuristic full names: the next line's label stays out
        (
            "From: Anne Holm{s}To: Peter Berg{s}Subject: møde",
            "From: [PERSON_1]{s}To: [PERSON_2]{s}Subject: møde",
        ),
        # labels of several words, with a dot
        (
            "From: Hans{s}Reply To: Mette{s}Att.: sagen",
            "From: [PERSON_1]{s}Reply To: [PERSON_2]{s}Att.: sagen",
        ),
    ],
)
def test_name_span_never_swallows_the_next_label(header, expected, sep):
    """A mail header keeps its labels, and the way back is exact (nyms#80)."""
    text, back = _pseudo(header.format(s=sep))
    assert text == expected.format(s=sep)
    assert back == header.format(s=sep)


@pytest.mark.parametrize(
    "prose, leaked",
    [
        ("Mødet med Hans\nJensen blev holdt.", "Jensen"),  # gazetteer tail
        ("Vi skrev til fru Mette\nHolm i går.", "Holm"),  # title pattern
        ("Dear Mr.\nSmith, thank you.", "Smith"),  # title, line break after the dot
        ("Skrevet af H. C.\nAndersen i går.", "Andersen"),  # initials
        ("Mødet med Anne\nHolm Berg blev holdt.", "Berg"),  # heuristic full name
        ("Mødet med Hans\rJensen blev holdt.", "Jensen"),  # a lone carriage return
        (
            "Skrevet af Birgitte Nyborg\nChristensen i går.",
            "Christensen",
        ),  # heuristic only
        # wrapped between the initials (review of nyms#83)
        ("Skrevet af H.\nC. Quorndal i går.", "Quorndal"),
        ("Brevet er fra A.\nB. Quorndal, som skriver", "Quorndal"),
        ("Skrevet af H.\rC. Jensen i går.", "Jensen"),
        # the other single line breaks join a name like \n does
        ("Mødet med Birgitte\vNyborg blev holdt.", "Nyborg"),
        ("Mødet med Birgitte\fNyborg blev holdt.", "Nyborg"),
        ("Mødet med Birgitte\x85Nyborg blev holdt.", "Nyborg"),
        ("Mødet med Birgitte\u2028Nyborg blev holdt.", "Nyborg"),
        ("Mødet med Birgitte\u2029Nyborg blev holdt.", "Nyborg"),
        ("Dear Mr.\vQuixbury, thank you.", "Quixbury"),
        # blanks after a title (review of nyms#88): caught before nyms#83
        ("Hr.  Quorndal kom.", "Quorndal"),
        ("Advokat  Quorndal mødte.", "Quorndal"),
        ("Hr. \nQuorndal kom.", "Quorndal"),
        ("Hr.\t Quorndal kom.", "Quorndal"),
        ("Hr.\n    Quorndal kom.", "Quorndal"),  # an indented line
        ("Dommer\n   Quorndal", "Quorndal"),
    ],
)
def test_a_name_wrapped_across_one_line_is_still_found(prose, leaked):
    """Hard-wrapped prose must not leak the second line of a name."""
    text, back = _pseudo(prose)
    assert leaked not in text
    assert back == prose


@pytest.mark.parametrize("blank", ["\n\n", "\r\n\r\n", "\f\f", "\u2029\u2029"])
def test_a_blank_line_ends_a_name(blank):
    text, _ = _pseudo(f"Mødet med Hans{blank}Jensen blev holdt.")
    assert "Jensen" in text


@pytest.mark.parametrize("first", ["Anne Holm", "Hans Jensen", "Att. Hans Jensen"])
def test_a_name_line_above_an_address_does_not_leak(first):
    text, back = _pseudo(f"{first}\nNørregade 12\n2100 København Ø")
    assert first.split()[-1] not in text
    assert back.count("Nørregade 12") == 1


@pytest.mark.parametrize(
    "block",
    [
        "Anne Holm \nNørregade 12, 2100 København Ø",
        "Anne Holm  Nørregade 12, 2100 København Ø",
        "Hans Jensen\t\tVestergade 3, 8000 Aarhus C",
        "Anne Holm\n  Nørregade 12, 2100 København Ø",
    ],
)
def test_blanks_around_a_name_do_not_stretch_it_into_the_address(block):
    text, back = _pseudo(block)
    assert block.split()[1] not in text
    assert back == block


@pytest.mark.parametrize("sep", ["\n", "\v", "\u2028"])
@pytest.mark.parametrize(
    "text, leaked",
    [
        ("Kopi til:\nHr. Jens Quorndal{s}Fru Mette Quixbury", "Quixbury"),
        ("Hr. Quorndal{s}Hr. Quixbury", "Quixbury"),
        ("Hr.  Quorndal{s}Hr. Quixbury", "Quixbury"),
    ],
)
def test_a_name_s_tail_stops_before_the_next_person_s_title(text, leaked, sep):
    """A title on the next line opens another name (review of nyms#88)."""
    out, back = _pseudo(text.format(s=sep))
    assert leaked not in out and "Quorndal" not in out
    assert back == text.format(s=sep)


@pytest.mark.parametrize(
    "text, kept",
    [
        (
            "Dommer        Retten i Holbæk\n\nRetten finder",
            "Retten finder",
        ),  # a table gap
        ("Dommer          Sagsøger         Sagsøgte", "Sagsøger"),
        ("Advokat\t\t\tSagsnr.: 12345", "Sagsnr.:"),  # a label after blanks
    ],
)
def test_a_title_does_not_reach_across_a_column_gap_or_into_a_label(text, kept):
    out, back = _pseudo(text)
    assert kept in out and back == text


def test_records_of_an_export_stay_apart():
    out, back = _pseudo("Birgitte Nyborg\x1fOdense\x1eMette Holm\x1fAarhus")
    assert "Holm" not in out and "Nyborg" not in out and back.count("\x1e") == 1
