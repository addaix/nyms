"""A folder comes back as it was written, whatever spelling of a value the project met first
or meets later (nyms#166). Each way back is a new process: a new pseudonymiser on the store."""

import json
import os
import re

import pytest

from nyms.core import Pseudonymiser
from nyms.mapping import MappingStore, Record
from nyms.spans import Span
from nyms.surrogates import KeyedHash, KeyedWords
from nyms.tree import MANIFEST_NAME, pseudonymise_tree, reidentify_tree

KEY = b"k" * 32
#: (first run, later run, words no manifest may hold)
RUNS = {
    "a link with a genitive, then the name": (
        "[a](s/Hr.%20Mette%20Holms.pdf)\n",
        "Mette Holm kom.\n",
        ("mette", "holm"),
    ),
    "capitals in a link, then not": (
        "[a](Hr.%20BENT%20LARSEN.pdf)\n",
        "Skriv til Hr. Bent Larsen\n",
        ("bent", "larsen"),
    ),
    "a number in a link, then with spaces": (
        "[a](tlf_20123456.pdf)\n",
        "Ring 20 12 34 56\n",
        ("20123456", "3456"),
    ),
    "a number with spaces, then in more ways": (
        "Ring 20 12 34 56\n",
        "Ring 20123456, 2012 3456 eller 20 12 34 56\n",
        ("20123456", "3456"),
    ),
    "a name over two lines, and its genitive": (
        "Hr. BENT LARSEN\n",
        "Hr. Bent\nLarsen og hr. Bent Larsens hus\n",
        ("bent", "larsen"),
    ),
    "line ends of Windows": (
        "Hr. BENT LARSEN\r\nHej\r\n",
        "Kære\r\nHr. Bent\r\nLarsen\r\n",
        ("bent", "larsen"),
    ),
    "a CPR number": (
        "CPR 010203-1234\n",
        "CPR 0102031234 og 010203 1234\n",
        ("010203", "1234"),
    ),
    "an address over two lines": (
        "Bor på Holmevej 12, 8000 Aarhus C\n",
        "Bor på Holmevej 12,\n8000 Aarhus C\n",
        ("holmevej", "8000", "aarhus"),
    ),
    "an e-mail address": (
        "Mail BENT@EXAMPLE.com\n",
        "Mail bent@example.com\n",
        ("bent", "example"),
    ),
    "an IBAN": (
        "IBAN DK50 0040 0440 1162 43\n",
        "IBAN DK5000400440116243\n",
        ("0040", "1162"),
    ),
    "a surname alone, and a first name": (
        "Hr. Mette Holm\n",
        "Holm kom. Hr. Holms bil. Mette gik.\n",
        ("holm", "mette"),
    ),
    "the other apostrophe": ("Hr. Bent O'Hara\n", "Hr. Bent O’Hara\n", ("hara",)),
}


def _write(folder, text, *, name="a.md"):
    folder.mkdir()
    (folder / name).write_bytes(text.encode())
    return folder


def _p(store, **kwargs):
    return Pseudonymiser("p", store=store, key=KEY, **kwargs)


@pytest.mark.parametrize("suffix", [".md", ".txt"])
@pytest.mark.parametrize("name", RUNS)
def test_every_run_comes_back_as_it_was_written(name, suffix, tmp_path):
    *texts, values = RUNS[name]
    store = {}
    for i, text in enumerate(texts):
        source = _write(tmp_path / f"in{i}", text, name="a" + suffix)
        pseudonymise_tree(source, tmp_path / f"out{i}", pseudonymiser=_p(store))
    for i, text in enumerate(texts):
        out, back = tmp_path / f"out{i}", tmp_path / f"back{i}"
        reidentify_tree(out, back, pseudonymiser=_p(store))
        assert (back / ("a" + suffix)).read_bytes() == text.encode()
        files = json.loads((out / MANIFEST_NAME).read_text())["files"]
        said = json.dumps([{**f, "sha256": ""} for f in files]).casefold()
        assert not [v for v in values if v in said]


def test_a_text_edited_since_gets_the_stored_original(tmp_path):
    store = {}
    for i, text in enumerate(("Hr. BENT LARSEN\n", "Hr. Bent Larsen\n")):
        source = _write(tmp_path / f"in{i}", text)
        pseudonymise_tree(source, tmp_path / f"out{i}", pseudonymiser=_p(store))
    with (tmp_path / "out1" / "a.md").open("a") as f:
        f.write("Hilsen [PERSON_1]\n")
    reidentify_tree(tmp_path / "out1", tmp_path / "back", pseudonymiser=_p(store))
    back = (tmp_path / "back" / "a.md").read_text()
    assert back == "Hr. BENT LARSEN\nHilsen BENT LARSEN\n"


@pytest.mark.parametrize(
    "spelled",
    [
        [[0, 2, "title", [" Anna Smith "], [4]]],
        [[0, -1, "as is", ["2Anna"], [4]]],
        [[0, -1, "as is", ["99 "], [4]]],
        [[0, -1, "as is", ["4 ", "2 "], [4]]],
        [[0, -1, "reversed", [], [4]]],
        [[0, 2, "title", [" "], ["4"]]],
        [[0, 2, "title", [" "]]],
        "text",
        7,
        [None],
    ],
)
def test_a_manifest_somebody_changed_brings_in_nothing(spelled, tmp_path):
    store = {}
    source = _write(tmp_path / "in", "Hr. BENT LARSEN\n")
    pseudonymise_tree(source, tmp_path / "out", pseudonymiser=_p(store))
    path = tmp_path / "out" / MANIFEST_NAME
    manifest = json.loads(path.read_text())
    manifest["files"][0] |= {"spelled": spelled, "relinks": ["x", -4]}
    path.write_text(json.dumps(manifest))
    reidentify_tree(tmp_path / "out", tmp_path / "back", pseudonymiser=_p(store))
    assert (tmp_path / "back" / "a.md").read_text() == "Hr. BENT LARSEN\n"


def test_a_manifest_of_version_3_is_read_as_before(tmp_path):
    store = {}
    source = _write(tmp_path / "in", "Hr. BENT LARSEN\n[a](Bent%20Larsen.pdf)\n")
    pseudonymise_tree(source, tmp_path / "out", pseudonymiser=_p(store))
    path = tmp_path / "out" / MANIFEST_NAME
    manifest = json.loads(path.read_text())
    manifest["version"] = 3
    manifest["files"][0].pop("spelled", None)
    manifest["files"][0]["written"] = [[0, 0, 2, "title", [" "]]]  # by its number
    path.write_text(json.dumps(manifest))
    reidentify_tree(tmp_path / "out", tmp_path / "back", pseudonymiser=_p(store))
    assert (tmp_path / "back" / "a.md").read_text().startswith("Hr. Bent Larsen\n")


def test_a_table_says_what_its_originals_were():
    m = MappingStore()
    sur, _ = m.resolve("PERSON", "Mette Holms")
    other, _ = m.resolve("PERSON", "Bent Skovs")
    assert m.relinks == 0 and "formerly" not in m.record(sur).to_dict()
    m.resolve("PERSON", "Mette Holm")
    m.resolve("PERSON", "Bent Skov")
    assert m.relinks == 2
    was = [(m.as_of(n).original(sur), m.as_of(n).original(other)) for n in range(3)]
    assert was == [
        ("Mette Holms", "Bent Skovs"),
        ("Mette Holm", "Bent Skovs"),
        ("Mette Holm", "Bent Skov"),
    ]
    assert m.as_of(2) is m and m.original(sur) == "Mette Holm"
    rec = m.record(sur)
    assert Record.from_dict(json.loads(json.dumps(rec.to_dict()))) == rec
    m.add_alias_form(sur, "PERSON", "Holm")
    assert m.relinks == 2 and m.as_of(0).original(sur) == "Mette Holms"
    reopened = MappingStore(m._store)
    assert reopened.relinks == 2 and reopened.as_of(1).original(other) == "Bent Skovs"


@pytest.mark.parametrize("formerly", [None, 7, "x", [1], [["a", "b"]]])
def test_a_record_with_a_malformed_history_is_still_read(formerly):
    m = MappingStore()
    sur, _ = m.resolve("PERSON", "Mette Holm")
    m._store[sur] = {**m._store[sur], "formerly": formerly}
    again = MappingStore(m._store)
    assert again.original(sur) == "Mette Holm" and again.relinks == 0


def test_a_relink_reads_the_table_no_more_than_once(monkeypatch):
    m = MappingStore()
    for i in range(30):
        m.resolve("PERSON", f"Mette K{i}ors")
    reads = []
    real = Record.from_dict
    monkeypatch.setattr(
        Record, "from_dict", classmethod(lambda cls, d: reads.append(1) or real(d))
    )
    for i in range(30):
        m.resolve("PERSON", f"Mette K{i}or")
    assert m.relinks == 30 and len(reads) < 100  # not 30 for each


def test_surrogates_that_are_words_keep_each_spelling_in_its_place(tmp_path):
    # one with an "s" right after it is no surrogate standing alone, so it is not counted
    text = "Hr. Lars Skov og Lars Skovs hus. LARS SKOV, Lars Skov, Lars Skov.\n"
    strategy, store = KeyedWords(KEY), {}
    source = _write(tmp_path / "in", text, name="a.txt")
    make = lambda: _p(store, strategy=strategy)  # noqa: E731
    pseudonymise_tree(source, tmp_path / "out", pseudonymiser=make())
    reidentify_tree(tmp_path / "out", tmp_path / "back", pseudonymiser=make())
    back = (tmp_path / "back" / "a.txt").read_text()
    assert back.endswith(" hus. LARS SKOV, Lars Skov, Lars Skov.\n")


def _second_stage(text):
    found = re.finditer("(?i)bent +yıldız|yıldız", text)
    return [Span(m.start(), m.end(), "PERSON", m[0], 0.9, "model") for m in found]


TWO_STAGES = (
    "[se METTE THOMAS](../Bent%20Yıldız/x.md)\n"
    "a bent yıldız b Bent Yıldız’s\nSkriv til Bent Yıldız, tak.\n"
)


def test_a_second_stage_keeps_each_spelling_in_its_place(tmp_path):
    store = {}

    def make():
        return _p(store, strategy=KeyedHash(KEY), post_detectors=[_second_stage])

    source = _write(tmp_path / "in", TWO_STAGES, name="a.txt")
    pseudonymise_tree(source, tmp_path / "out", pseudonymiser=make())
    reidentify_tree(tmp_path / "out", tmp_path / "back", pseudonymiser=make())
    assert (tmp_path / "back" / "a.txt").read_text() == TWO_STAGES
    p = make()  # and in one process, without a folder (a surname alone comes back whole)
    back = p.reidentify(p.pseudonymise(TWO_STAGES).text).text
    assert back.split("\n")[1:] == TWO_STAGES.split("\n")[1:]


def test_two_live_pseudonymisers_on_one_store_agree_on_what_came_after(tmp_path):
    store = {}
    a, b = _p(store), _p(store)
    a.pseudonymise("Hr. Thomas Holms kom.")
    b.pseudonymise("Hr. Thomas Holms kom.")
    a.pseudonymise("Hr. Thomas Holm kom.")  # the table is no larger, so b is not told
    text = "Hr. Thomas Holms kom. Skriv til Ada Berg.\n"
    pseudonymise_tree(_write(tmp_path / "in", text), tmp_path / "out", pseudonymiser=b)
    for i, p in enumerate((a, b, _p(store))):
        reidentify_tree(tmp_path / "out", tmp_path / f"back{i}", pseudonymiser=p)
        assert (tmp_path / f"back{i}" / "a.md").read_text() == text


@pytest.mark.parametrize("coarse_clock", [False, True])
def test_two_writers_never_give_two_relinks_one_number(coarse_clock, tmp_path):
    store, stamp = {}, tmp_path / "generation"
    a, b = (MappingStore(store, generation=stamp) for _ in range(2))

    def resolve(m, name):
        m.resolve("PERSON", name)
        if coarse_clock:  # as on Windows, where writes within some 15 ms share a time
            os.utime(stamp, (1, 1))
            m._gen_seen = m._generation_stamp()

    for name in ("Thomas Holms", "Mette Skovs", "Bent Bergs"):
        resolve(a, name)
    resolve(b, "Mette Skovs")
    resolve(a, "Thomas Holm")
    resolve(b, "Mette Skov")
    resolve(a, "Mette Skov")
    resolve(a, "Bent Berg")
    numbers = [n for r in MappingStore(store).records() for n, _ in r.formerly]
    assert sorted(numbers) == [0, 1, 2]


def test_a_writer_that_finds_the_relink_done_restores_with_it():
    store = {}
    a, b = _p(store), _p(store)
    a.pseudonymise("Hr. Thomas Holms kom.")
    assert b.reidentify(b.pseudonymise("Hr. Thomas Holms bil.").text).restored == 1
    a.pseudonymise("Hr. Thomas Holm kom.")
    b.pseudonymise("Hr. Thomas Holm gik.")
    assert b.reidentify("Til [PERSON_1].").text == "Til Thomas Holm."
