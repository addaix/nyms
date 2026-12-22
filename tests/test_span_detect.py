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
        ("From: Hans{s}To: Mette{s}Subject: møde", "From: [PERSON_1]{s}To: [PERSON_2]{s}Subject: møde"),
        # heuristic full names: the next line's label stays out
        ("From: Anne Holm{s}To: Peter Berg{s}Subject: møde", "From: [PERSON_1]{s}To: [PERSON_2]{s}Subject: møde"),
        # labels of several words, with a dot
        ("From: Hans{s}Reply To: Mette{s}Att.: sagen", "From: [PERSON_1]{s}Reply To: [PERSON_2]{s}Att.: sagen"),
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
        ("Skrevet af Birgitte Nyborg\nChristensen i går.", "Christensen"),  # heuristic only
    ],
)
def test_a_name_wrapped_across_one_line_is_still_found(prose, leaked):
    """Hard-wrapped prose must not leak the second line of a name."""
    text, back = _pseudo(prose)
    assert leaked not in text
    assert back == prose


def test_a_blank_line_ends_a_name():
    text, _ = _pseudo("Mødet med Hans\n\nJensen blev holdt.")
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


@pytest.mark.parametrize(
    "prose, leaked",
    [
        # wrapped between the initials: caught before nyms#83
        ("Skrevet af H.\nC. Quorndal i går.", "Quorndal"),
        ("Brevet er fra A.\nB. Quorndal, som skriver", "Quorndal"),
        ("Skrevet af H.\rC. Jensen i går.", "Jensen"),
        # blanks after a title: caught before nyms#83
        ("Hr.  Quorndal kom.", "Quorndal"),
        ("Advokat  Quorndal mødte.", "Quorndal"),
        ("Hr. \nQuorndal kom.", "Quorndal"),
        ("Hr.\t Quorndal kom.", "Quorndal"),
        ("Hr.\n   Quorndal kom.", "Quorndal"),
        # a speaker line: a title, a name, a colon
        ("Dommer Quorndal: Retten finder", "Quorndal"),
        ("Hr. Quorndal: Jeg er enig.", "Quorndal"),
        ("Mr. Quixbury: I object.", "Quixbury"),
        ("Vidne Xiomara Quorndal: Ja.", "Quorndal"),
        # a role column, then a title and the person (review of nyms#89)
        ("Rolle\t\tNavn\nDommer\t\tHr. Quorndal\nAdvokat\t\tFru Xylander", "Quorndal"),
        ("Hr.  Dr. Quorndal kom.", "Quorndal"),
        ("Hr. Dr. Quorndal kom.", "Quorndal"),
        ("Dommer\n  Hr. Quorndal kom.", "Quorndal"),
        ("Dommer   Mr Quorndal Xylander Berg Holm", "Holm"),
        ("Advokat  Prof. Quorndal Xylander mødte.", "Xylander"),
        # a surname that starts with a title word (review round 2 of nyms#89)
        ("Fru Klager-Quorndal kom i dag.", "Quorndal"),
        ("Advokat Dommer-Quorndal mødte.", "Quorndal"),
        ("Hr. Dr-Quorndal kom.", "Quorndal"),
        ("Hr. Dommer kom i dag.", "Dommer kom"),
    ],
)
def test_initials_and_titles_keep_the_name_they_caught_before_83(prose, leaked):
    """Regressions of nyms#83 found by its review (nyms#88)."""
    text, back = _pseudo(prose)
    assert leaked not in text
    assert back == prose


@pytest.mark.parametrize(
    "text, kept",
    [
        ("Advokat\t\t\tSagsnr.: 12345", "Sagsnr.:"),  # an abbreviation label after blanks
        ("Hr.\nTo: Mette", "To:"),  # a label line after a title
        ("Dommer        Retten i Holbæk", "Retten"),  # a table column gap
        ("Advokat  Telefon: 12345678", "Telefon:"),  # any label after two blanks
        ("Dommer  Navn: Quorndal", "Navn:"),
        ("Advokat   CPR: 1234", "CPR:"),
        ("Dommer   Re: hello", "Re:"),
    ],
)
def test_a_title_does_not_reach_into_a_label_or_across_a_column_gap(text, kept):
    out, back = _pseudo(text)
    assert kept in out and back == text


def test_a_title_s_honorific_is_never_stored_as_a_person():
    """A stored "Hr" would replace every honorific in the document (review of nyms#89)."""
    prose = "Dommer\t\tHr. Quorndal\n\nSenere kom Hr. Xylander og Hr. Berg."
    text, back = _pseudo(prose)
    assert text.count("Hr.") == 3 and back == prose


def test_an_initial_never_joins_a_name_across_a_blank_line():
    """A blank line always ends a name, after an initial too (review round 2 of nyms#89)."""
    prose = "Se Bilag A.\n\nMødet blev holdt."
    text, back = _pseudo(prose)
    assert text == prose and back == prose


@pytest.mark.parametrize(
    "prose, leaked",
    [
        ("Skrevet af H. \nQuorndal i går.", "Quorndal"),  # format=flowed mail
        ("Skrevet af H.\t\nQuorndal i går.", "Quorndal"),
        ("Skrevet af J. P. \nQuorndal i går.", "Quorndal"),
        ("Notat fra mødet med B. \nVexholt og C. \nQuorndal.", "Vexholt"),
    ],
)
def test_a_blank_before_the_line_break_after_an_initial_keeps_the_name(prose, leaked):
    """Review round 3 of nyms#89: caught on main and before nyms#83."""
    text, back = _pseudo(prose)
    assert leaked not in text and back == prose


class Labelled:
    """Reports each given ``(text, label)`` at its first occurrence."""

    def __init__(self, *answers):
        self.answers = answers

    def predict_entities(self, text, labels, *, threshold):
        out = []
        for word, label in self.answers:
            i = text.find(word)
            if i >= 0:
                out.append({"start": i, "end": i + len(word), "label": label, "score": 0.9})
        return out


def test_pronouns_and_role_nouns_are_not_people():
    # nyms#77: GLiNER's false positives on the labelled sets, and "Kunden" from the probe
    noise = ["I", "me", "everyone", "Customer", "Employees", "IT manager",
             "user's name", "Sir or Madam", "Kunden", "medarbejderne"]
    text = " | ".join(noise) + " | Ada Holm | Han | Will Brown | the Partner"
    fake = Labelled(*[(w, "person") for w in noise + ["Ada Holm", "Han", "Will Brown", "the Partner"]])
    got = [s.text for s in _detector(fake)(text)]
    # a name, and words that are also names or surnames, are kept
    assert got == ["Ada Holm", "Han", "Will Brown", "the Partner"], got


def test_a_name_beside_a_role_word_is_kept_whole():
    fake = Labelled(("IT manager Ada Holm", "person"), ("customer's", "person"))
    got = [s.text for s in _detector(fake)("Our IT manager Ada Holm wrote to the customer's office.")]
    assert got == ["IT manager Ada Holm"]


def test_stop_words_are_per_type_and_can_be_turned_off():
    fake = Labelled(("Customer", "person"), ("Support", "organization"))
    text = "Customer Support"
    assert [(s.text, s.entity_type) for s in _detector(fake)(text)] == [("Support", "ORG")]
    assert [s.text for s in _detector(fake, stop_words={})(text)] == ["Customer", "Support"]
    custom = _detector(fake, stop_words={"ORG": frozenset({"support"})})
    assert [s.text for s in custom(text)] == ["Customer"]


def test_dropped_stop_words_still_leave_the_names_pseudonymised():
    fake = Labelled(("Customer", "person"), ("Zerlinda Markovitz", "person"))
    ps = Pseudonymiser("t", store={}, key=b"k" * 32, detectors=[_detector(fake)])
    text = "Customer Zerlinda Markovitz called."
    r = ps.pseudonymise(text)
    assert "Zerlinda" not in r.text and "Markovitz" not in r.text and "Customer" in r.text
    assert ps.reidentify(r.text).text == text


def test_a_surname_beside_a_first_pass_token_is_kept():
    # review of #95: "[PERSON_1] Min" read as the words "person" and "min"
    from nyms.surrogates import KeyedHash

    for strategy in (None, KeyedHash(b"k" * 32)):
        kw = {"strategy": strategy} if strategy else {}
        fake = Labelled(("Ada", "person"))

        class Second:
            def predict_entities(self, text, labels, *, threshold):
                import re

                m = re.search(r"(?:\[PERSON_\d+\]|##PERSON_[0-9a-f]+##) (?:Min|Vi)", text)
                return [{"start": m.start(), "end": m.end(), "label": "person", "score": 0.9}] if m else []

        ps = Pseudonymiser("t", store={}, key=b"k" * 32, detectors=[_detector(fake)],
                           post_detectors=[GlinerDetector(load=lambda m: Second())], **kw)
        for text in ("Ada Min wrote.", "Ada Vi wrote."):
            r = ps.pseudonymise(text)
            assert "Min" not in r.text and " Vi " not in r.text, (strategy, r.text)
            assert ps.reidentify(r.text).text == text


def test_words_that_are_also_names_are_never_stop_words():
    names = ["Min", "An", "Sin", "Mine", "Vi", "Hun", "De", "Den", "Sig", "Din", "Dine", "Han",
             "Sine", "My", "Du", "Or", "He", "She", "Her", "You", "Sit", "Person", "Dear",
             "Sender", "A. Min", "Patient Min", "Customer An", "Customer He", "Kunde", "Leder",
             "Chef", "Herr", "Ham"]
    fake = Labelled(*[(n, "person") for n in names])
    text = " | ".join(names)
    got = {s.text for s in _detector(fake)(text)}
    for n in names:
        assert n in got, (n, got)


def test_a_callers_stop_words_are_matched_regardless_of_case():
    fake = Labelled(("Customer", "person"))
    assert _detector(fake, stop_words={"PERSON": frozenset({"Customer"})})("Customer") == []


def test_pronouns_that_are_also_names_are_dropped_only_in_lower_case():
    # nyms#98: "you" and "he" in running text are pronouns; "You" and "He" may be surnames
    words = ["you", "he", "her", "du", "hun", "the customer he", "You", "He", "Her", "Du",
             "YOU", "you and Ada", "Customer He"]
    fake = Labelled(*[(w, "person") for w in words])
    got = [s.text for s in _detector(fake)(" | ".join(words))]
    assert got == ["You", "He", "Her", "Du", "YOU", "you and Ada", "Customer He"], got


def test_the_lower_case_set_shares_no_word_with_the_stop_words():
    from nyms.lexicon import PERSON_LOWER_CASE_STOP_WORDS, PERSON_STOP_WORDS

    assert PERSON_LOWER_CASE_STOP_WORDS.isdisjoint(PERSON_STOP_WORDS)


def test_lower_case_names_of_chat_are_never_dropped():
    # the reviews of nyms#79 and nyms#98: lower-case chat names people with these ("hej hans",
    # "hi min", "hej sine")
    names = ["hans", "han", "vi", "man", "min", "an", "sine", "dine", "my", "mine", "sig", "den"]
    for name in names:
        got = [s.text for s in _detector(Labelled((name, "person")))(f"hej {name}!")]
        assert got == [name], (name, got)


def test_lower_case_stop_words_can_be_turned_off_or_replaced():
    fake = Labelled(("you", "person"), ("zed", "person"))
    text = "you | zed"
    assert [s.text for s in _detector(fake, lower_case_stop_words={})(text)] == ["you", "zed"]
    custom = _detector(fake, lower_case_stop_words={"PERSON": frozenset({"Zed"})})
    assert [s.text for s in custom(text)] == ["you"]
    # stop_words={} alone still drops a lower-case pronoun: the two sets are separate seams
    assert [s.text for s in _detector(fake, stop_words={})(text)] == ["zed"]
    # both off keeps every span the model reports
    off = _detector(Labelled(("Customer", "person"), ("you", "person")), stop_words={},
                    lower_case_stop_words={})
    assert [s.text for s in off("Customer you")] == ["Customer", "you"]


def test_contained_by_agrees_with_a_scan_of_every_span():
    """nyms#91: the bisection index of ``_decide`` says what ``any(a.contains(k))`` says."""
    import random

    from nyms.core import _contained_by
    from nyms.spans import Span

    rng = random.Random(91)
    for _ in range(300):
        spans = [
            Span(a, a + rng.randint(0, 12), "X", "")
            for a in (rng.randint(0, 40) for _ in range(rng.randint(0, 8)))
        ]
        inside = _contained_by(spans)
        for a in range(0, 45):
            for b in range(a, min(a + 15, 50)):
                k = Span(a, b, "X", "")
                assert inside(k) == any(s.contains(k) for s in spans), (spans, k)


def test_a_date_far_from_any_phone_shape_is_read_without_scanning_the_rest():
    """nyms#91: the phone-shape search beside a date stops near it, so many dates in a long
    text cost linear time; the result is the same as a search to the end."""
    import time

    from nyms.detect import default_detectors, detect_raw

    text = "Mødet 12.03.2024 blev holdt. " * 4000 + "Tlf. 12.03.24.56"
    t0 = time.perf_counter()
    spans = detect_raw(text, default_detectors())
    assert time.perf_counter() - t0 < 30
    assert sum(s.entity_type == "DATE" for s in spans) == 4000
    assert any(s.entity_type == "PHONE" and s.text.endswith("12.03.24.56") for s in spans)
