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
