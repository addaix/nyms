"""A folder comes back as it was written, whatever spelling of a value the project met first
or meets later (nyms#166). Each way back is a new process: a new pseudonymiser on the store."""

import json

import pytest

from nyms.core import Pseudonymiser
from nyms.mapping import MappingStore, Record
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
