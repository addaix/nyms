"""Names in the link targets and the front matter of a Markdown file (nyms#99)."""

import json
import re

import pytest

from nyms.core import Pseudonymiser
from nyms.markdown import link_targets
from nyms.policy import Policy
from nyms.tree import MANIFEST_NAME, pseudonymise_tree, reidentify_tree

DOCUMENT = """---
title: 'Sag 12'
author: Hans Jensen
---
# Hans Jensen

[Write to Hans Jensen](mailto:hans.jensen@example.dk "Hans Jensen's mail") or see
![the scan](scans/Hans_Jensen_cpr.png) and [his page](<pages/hans jensen.html>).

- [report](files/Hans%20Jensen/HANS-JENSEN.pdf), [again](files/Hans%20Jensen/hans-jensen.pdf)
- <https://example.com/people/hans-jensen?tab=1> and https://example.com/hans.jensen, too
- [by reference][1], <img src="scans/jensen.png" alt="x">, `scans/hans_jensen.txt`

[1]: ../notes/Jensen,Hans.md 'a title'
"""


def _nym(policy=None, **kw):
    return Pseudonymiser(
        "t", names=["Hans Jensen"], store={}, key=b"k" * 32, policy=policy, **kw
    )


def _run(tmp_path, nym, files, edit=None, back=None):
    for path, content in files.items():
        (tmp_path / "in" / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "in" / path).write_bytes(content.encode())
    done = pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=nym)
    out = _read(tmp_path / "out")
    for path, content in (edit or {}).items():
        (tmp_path / "out" / path).write_text(content)
    # another process: nothing is left of what the first one remembers
    again = Pseudonymiser(
        "t",
        store={r.surrogate: r.to_dict() for r in nym.mapping.records()},
        key=b"k" * 32,
        policy=nym.policy,
        strategy=nym.mapping.strategy,
    )
    reidentify_tree(tmp_path / "out", tmp_path / "back", pseudonymiser=again)
    return out, _read(tmp_path / "back"), done


def _read(root):
    return {
        p.relative_to(root).as_posix(): p.read_bytes().decode()
        for p in root.rglob("*")
        if p.is_file() and p.name != MANIFEST_NAME
    }


@pytest.mark.parametrize("policy", [None, Policy.strict(), Policy.narrative()])
def test_no_name_is_left_and_every_link_comes_back_as_it_was(tmp_path, policy):
    out, back, _ = _run(tmp_path, _nym(policy), {"a.md": DOCUMENT})
    shared = out["a.md"].casefold() + (tmp_path / "out" / MANIFEST_NAME).read_text()
    assert "hans" not in shared.casefold() and "jensen" not in shared.casefold()
    assert back["a.md"] == DOCUMENT


def test_the_pseudonymised_text_renders_the_same_links(tmp_path):
    markdown_it = pytest.importorskip("markdown_it")

    def links(text):
        found = []
        for token in markdown_it.MarkdownIt().parse(text.split("---\n", 2)[2]):
            for t in token.children or ():
                if t.type in ("link_open", "image"):
                    found.append((t.type, bool(t.attrGet("href") or t.attrGet("src"))))
        return found

    out, _, _ = _run(tmp_path, _nym(), {"a.md": DOCUMENT})
    assert links(out["a.md"]) == links(DOCUMENT) and len(links(DOCUMENT)) == 7


def test_a_link_to_a_file_of_the_folder_still_points_at_it(tmp_path):
    files = {"a.md": "[x](notes/hans-jensen.md)", "notes/hans-jensen.md": "Text."}
    out, back, _ = _run(tmp_path, _nym(), files)
    assert out["a.md"] == "[x](notes/[PERSON_1].md)" and "notes/[PERSON_1].md" in out
    assert back == files


def test_what_a_model_writes_comes_back_as_links_too(tmp_path):
    edit = {
        "a.md": "[new](files/[PERSON_1].pdf) [old](files/[PERSON_1]_x.pdf) [PERSON_1]",
        "answer.md": "![moved](files/[PERSON_1]_x.pdf) and [unknown]([PERSON_9].md)",
    }
    files = {"a.md": "[old](files/hans_jensen_x.pdf)"}
    _, back, _ = _run(tmp_path, _nym(), files, edit)
    assert back["a.md"] == (
        "[new](files/Hans%20Jensen.pdf) [old](files/hans_jensen_x.pdf) Hans Jensen"
    )
    assert back["answer.md"] == (
        "![moved](files/hans_jensen_x.pdf) and [unknown]([PERSON_9].md)"
    )


def test_a_compact_date_in_a_target_gets_a_token_and_any_other_moves(tmp_path):
    text = "Seen on 5 March 2024: [scan](scans/2024-03-05.png), [b](b/20240305_x.png)."
    out, back, _ = _run(tmp_path, _nym(Policy.narrative()), {"a.md": text})
    assert "2024-03-05" not in out["a.md"] and "20240305" not in out["a.md"]
    assert back["a.md"] == text


def test_a_kept_date_in_a_target_is_not_read_as_a_phone_number(tmp_path):
    text = "[scan](scans/2024-03-05/a.png)"
    assert _run(tmp_path, _nym(), {"a.md": text})[0]["a.md"] == text


@pytest.mark.parametrize(
    "top, kept",
    [
        ('author: "Hans \\u004Aensen"', False),
        ("author: 'Anne O''Hara'", False),
        ("title: 'It''s here'", True),
        ("title: ''", True),
    ],
)
def test_front_matter_with_escapes_is_left_out_as_yaml_is(tmp_path, top, kept):
    text = f"---\n{top}\n---\nC:\\u0041 in the text is no escape.\n"
    out, _, done = _run(tmp_path, _nym(), {"a.md": text, "b.md": "x"})
    assert ("a.md" in out, done["left_out"]) == (kept, 0 if kept else 1)


def test_line_ends_and_everything_outside_the_names_stay(tmp_path):
    text = "a  \r\n[x](hans_jensen.md)\r\n\r\n\t`code`  \r\n"
    out, back, _ = _run(tmp_path, _nym(), {"a.md": text})
    assert out["a.md"] == text.replace("hans_jensen", "[PERSON_1]")
    assert back["a.md"] == text


def test_two_spellings_of_one_target_each_come_back(tmp_path):
    text = "[a](x/hans-jensen.md) [b](x/Hans_Jensen.md) [c](x/hans-jensen.md)"
    out, back, _ = _run(tmp_path, _nym(), {"a.md": text, "b.md": text[::-1] + text})
    assert out["a.md"].count("(x/[PERSON_1].md)") == 3
    assert back["a.md"] == text


@pytest.mark.parametrize("targets", [7, [7], [["x"]], [[8, "files/[PERSON_1].md", [[0]]]],
    [[4, "files/[PERSON_1].md", [[6, [[0, 2, "lower", ["/../"], 0]]]]]],
    [[4, "files/[PERSON_1].md", [[6, ["/../"]], [0, ["[PERSON_7]"]]]]],
    [[4, "files/[PERSON_1].md", [[6, [[0, 2, "lower", ["_"], 1.0]]]]]]])
def test_a_changed_manifest_changes_no_more_than_the_spelling(tmp_path, targets):
    nym = _nym()
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.md").write_text("[a](files/hans_jensen.md)")
    pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=nym)
    path = tmp_path / "out" / MANIFEST_NAME
    manifest = json.loads(path.read_text())
    assert manifest["files"][0]["targets"]
    manifest["files"][0]["targets"] = targets
    path.write_text(json.dumps(manifest))
    reidentify_tree(tmp_path / "out", tmp_path / "back", pseudonymiser=nym)
    assert _read(tmp_path / "back") == {"a.md": "[a](files/Hans Jensen.md)"}


@pytest.mark.parametrize(
    "text, targets",
    [
        ("[a](b)", ["b"]),
        ("![a]( b 'c (d)' )", ["b"]),
        ("[a](b(c)d) [e](<f g>)", ["b(c)d", "f g"]),
        ("[a](b c.png)", ["b c.png"]),  # no link to a strict reader, but written
        ("[a](b\nc)", []),
        ("[a](", []),
        ("see `a/b_c.py` and `a b`", ["a/b_c.py"]),
        ("[a]: b\n  [c]: <d e> 'f'", ["b", "d e"]),
        ("[https://a.dk/b](https://a.dk/c)", ["https://a.dk/b", "https://a.dk/c"]),
        ("(see https://a.dk/[PERSON_1]/b)", ["https://a.dk/[PERSON_1]/b"]),
    ],
)
def test_where_the_targets_are(text, targets):
    assert [text[a:b] for a, b, _ in link_targets(text)] == targets


def test_a_long_text_of_openings_is_read_in_time():
    import time

    start = time.perf_counter()
    for text in ("](" * 50_000, "[a](" + "(" * 100_000, "[a]: " * 30_000, "](<" * 40_000):
        link_targets(text)
    assert time.perf_counter() - start < 5


@pytest.mark.parametrize(
    "text",
    [
        "Hans Jensen: Mette Holm ringer.",
        "Hans Jensen: +45 20 12 34 56",
        "Mette Holm(20 12 34 56) og Hans Jensen: Bo Dahl(5 March 2024)",
        "[^1]: Mette Holm, samtale.\n[^2]: Bo Dahl, s. 12",
        "`Hans Jensen` og `hans-jensen` og `HANS_JENSEN`",
        "[a](x/20240305.md) [b](x/2024_03_05.md) 2024.03.05",
        "[x](https://example.com/my%20files/hans-jensen/contract.pdf)",
        "[x](https://example.com/%C3%A5rsrapport%20ny.pdf?q=hans%20jensen)",
        "CPR 0101901234 og 010190-1234. [a](x/010190-1234.md)",
        "[a](x/J%c3%b8rgen%20Holm.md) J\u00f8rgen Holm [b](x/hAnS_jEnSeN.md)",
        "[[hans-jensen|Hans Jensen]] [[Hans Jensen]]\n\n    cat notes/hans_jensen/x.md\n",
        "Hans\r\nJensen kom.\r\n[a](hans-jensen.md)\r\n",
        "\ue000 [a](hans-jensen.md)",
    ],
)
@pytest.mark.parametrize("policy", [Policy(), Policy.strict(), Policy.narrative()])
def test_what_the_text_pass_does_is_undone_as_without_links(tmp_path, text, policy):
    """The targets are done after the text and undone before it: nothing that came back
    exactly from the text pass alone is lost, and nothing it hides is shown."""
    nym = _nym(policy)
    out, _, _ = _run(tmp_path, nym, {"a.md": text})
    reidentify_tree(tmp_path / "out", tmp_path / "same", pseudonymiser=nym)
    assert _read(tmp_path / "same")["a.md"] == text
    assert "jensen" not in out["a.md"].replace("hAnS_jEnSeN", "").casefold()


def test_many_links_and_names_are_read_in_time(tmp_path):
    import time

    letters = "abcdefghij"
    word = lambda n: "".join(letters[int(c)] for c in f"{n:04}")  # noqa: E731
    names = [f"Zor{word(i)} Quin{word(i)}" for i in range(1_000)]
    text = "\n".join(f"[x](f/{n.replace(' ', '-').lower()}.md)" for n in names)
    nym = Pseudonymiser("t", names=names, store={}, key=b"k" * 32)
    start = time.perf_counter()
    out, back, _ = _run(tmp_path, nym, {"a.md": text})
    assert "quin" not in out["a.md"] and back["a.md"] == text
    assert time.perf_counter() - start < 30


def _folder(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
    return root


def _written(root):
    return {
        p.relative_to(root).as_posix(): p.read_bytes().decode()
        for p in root.rglob("*")
        if p.is_file() and p.name != MANIFEST_NAME
    }


def _renumbered(text):
    """*text* with its tokens numbered in the order they stand there."""
    seen = {}
    return re.sub(
        r"\[([A-Z_]+)_\d+\]", lambda m: seen.setdefault(m[0], f"[{m[1]}_{len(seen)}]"), text
    )


@pytest.mark.parametrize(
    "policy",
    [Policy(), Policy.strict(), Policy.narrative()],
    ids=["default", "strict", "narrative"],
)
@pytest.mark.parametrize(
    ("target", "prose"),
    [
        ("sager/Hr.%20Bent%20Larsen.pdf", "se Bent%20Larsen.pdf og bent%20larsen"),
        ("scan/240305.pdf", "Tlf. 24 03 05 12, tlf. 240305 12."),
        ("scan/010190_1234.pdf", "Ordre 0101901234, sag 010190 1234."),
        ("scan/20240305.pdf", "Ordre 20240305, build 20240305"),
        ("sager/Mette%20Holm.pdf", "Mette Holms sag. Se Mette Holms brev."),
        ("sager/mette_holm.pdf", "Mette Holms sag, Holms sag, Mettes sag"),
        ("sager/Acme%20ApS.pdf", "Acme ApSs sag og Acme ApS' sag"),
    ],
)
def test_a_link_changes_nothing_in_the_text_of_any_file(tmp_path, policy, target, prose):
    texts = []
    for i, link in enumerate((f"[x]({target})", "x")):
        files = {"a.md": link, "b.md": prose, "c.txt": prose}
        p = Pseudonymiser("t", store={}, key=b"k" * 32, policy=policy)
        out = tmp_path / f"out{i}"
        pseudonymise_tree(_folder(tmp_path / f"in{i}", files), out, pseudonymiser=p)
        texts.append(_written(out))
        fresh = Pseudonymiser(
            "t",
            store={r.surrogate: r.to_dict() for r in p.mapping.records()},
            key=b"k" * 32,
            policy=policy,
        )
        reidentify_tree(out, tmp_path / f"back{i}", pseudonymiser=fresh)
        texts.append(_written(tmp_path / f"back{i}"))
    with_link, back, without, back_without = texts
    for name in ("b.md", "c.txt"):
        assert _renumbered(with_link[name]) == _renumbered(without[name])
        assert back[name] == back_without[name]


@pytest.mark.parametrize(
    "parts",
    [
        ["[PERSON_1]"],
        [[0, 1, "as is", [], 0, "[PERSON_1]"]],
        [[0, 2, "as is", [" "], 0], "_", [0, 1, "as is", [], 0, "[PERSON_1]"]],
        [[0, 0, "as is", [], 0]] * 5,
        [[0, 1, "as is", [], 0], "_", [0, 1, "as is", [], 0]],
        [""],
        ["_"],
        ["..", "."],
        [[0, 10**30, "as is", [], 0]],
        [[-1, 1, "as is", [], 0]],
        [[0, 1, "as is", [], 0, ["[PERSON_1]"]]],
        [[0, 1, "as is", [], 0, "[PERSON_9]"]],
        [
            [0, 1, "as is", [], 0, "[PERSON_2]"],
            "_",
            [1, 1, "as is", [], 0, "[PERSON_2]"],
        ],
        [[0, 1, "as is", [], 0, "[PERSON_2]"], [1, 1, "as is", [], 0, "[PERSON_2]"]],
        [[0, 1, "as is", [], 0, "[PERSON_2]"], "_", [1, 1, "as is", [], 0]],
    ],
)
@pytest.mark.parametrize("place", ["link", "text"])
def test_a_changed_manifest_brings_in_no_other_name(tmp_path, parts, place):
    files = {"a.md": "Mette Holm said so: [a](files/hans_jensen.md)"}
    p = Pseudonymiser("t", store={}, key=b"k" * 32, names=["Mette Holm", "Hans Jensen"])
    out = tmp_path / "out"
    pseudonymise_tree(_folder(tmp_path / "in", files), out, pseudonymiser=p)
    text = (out / "a.md").read_text()
    path = "files/[PERSON_2].md"
    assert text == f"[PERSON_1] said so: [a]({path})"
    manifest = json.loads((out / MANIFEST_NAME).read_text())
    manifest["files"][0]["targets"] = [
        [text.index(path), path, [[6, parts]]]
        if place == "link"
        else [0, "[PERSON_1]", [[0, [[0, 1, "as is", [], 0, "[PERSON_2]"]]]]]
    ]
    (out / MANIFEST_NAME).write_text(json.dumps(manifest))
    for name, changed in (("same", text), ("edited", text + "\nPS")):
        (out / "a.md").write_text(changed)
        reidentify_tree(out, tmp_path / name, pseudonymiser=p)
        back = (tmp_path / name / "a.md").read_text()
        assert back.startswith("Mette ") and back.count("Holm") <= 1
        assert "Mette" not in back[6:] and "Hans" in back
        assert back.count("Hans") == 1 and back.count("Jensen") <= 1


@pytest.mark.parametrize(
    "target",
    [
        "files/Hans_Jensen.pdf",
        "files/Hans%20Jensen/HANS_JENSEN.pdf",
        "files/hans-jensen.pdf",
        "x/HANS JENSEN/a.pdf",
    ],
)
def test_a_link_in_an_edited_or_new_file_comes_back_as_it_was(tmp_path, target):
    files = {"b.md": f"[t]({target}) end\n"}
    p = Pseudonymiser("t", store={}, key=b"k" * 32, names=["Hans Jensen"])
    out = tmp_path / "out"
    pseudonymise_tree(_folder(tmp_path / "in", files), out, pseudonymiser=p)
    text = (out / "b.md").read_text()
    assert "ensen" not in text.casefold()
    (out / "b.md").write_bytes(text.replace("\n", "\r\n").encode())
    (out / "answer.md").write_text("See " + text + "PS\n")
    reidentify_tree(out, tmp_path / "back", pseudonymiser=p)
    assert (tmp_path / "back/b.md").read_bytes().decode() == f"[t]({target}) end\r\n"
    assert (tmp_path / "back/answer.md").read_text() == f"See [t]({target}) end\nPS\n"


def test_a_loose_token_before_the_links_moves_no_spelling(tmp_path):
    """"PERSON_1" without its brackets is read on the way back, but it is no occurrence the
    manifest counted."""
    text = "PERSON_1 [a](<x/Hans Jensen/a.pdf>) [b](<x/HANS JENSEN/a.pdf>)"
    p = Pseudonymiser("t", store={}, key=b"k" * 32, names=["Hans Jensen"])
    out = tmp_path / "out"
    pseudonymise_tree(_folder(tmp_path / "in", {"a.md": text}), out, pseudonymiser=p)
    fresh = Pseudonymiser(
        "t", store={r.surrogate: r.to_dict() for r in p.mapping.records()}, key=b"k" * 32
    )
    reidentify_tree(out, tmp_path / "back", pseudonymiser=fresh)
    back = (tmp_path / "back" / "a.md").read_text()
    assert back.endswith("[a](<x/Hans Jensen/a.pdf>) [b](<x/HANS JENSEN/a.pdf>)")


def _keyed(store):
    from nyms.surrogates import KeyedHash

    return Pseudonymiser(
        "t",
        store=store,
        key=b"k" * 32,
        names=["Hans Jensen", "Mette Holm"],
        strategy=KeyedHash(b"k" * 32),
    )


@pytest.mark.parametrize(
    "text",
    [
        "#Hans Jensen [a](<x/HANS JENSEN/a.pdf>) Hans Jensen",
        "[a](p.md#Jensen,Hans) [b](x/Jensen,Hans/a.pdf)",
        "#Mette Holm\n\n[a](x/Mette_Holm.pdf) [b](x/Holm,Mette.pdf)",
        "[a](p.md#Hans_Jensen)",
    ],
)
def test_a_hash_before_a_keyed_token_stays_and_moves_no_spelling(tmp_path, text):
    p, out = _keyed({}), tmp_path / "out"
    pseudonymise_tree(_folder(tmp_path / "in", {"a.md": text}), out, pseudonymiser=p)
    assert "ensen" not in (out / "a.md").read_text()
    fresh = _keyed({r.surrogate: r.to_dict() for r in p.mapping.records()})
    for name, way in (("same", p), ("fresh", fresh)):
        reidentify_tree(out, tmp_path / name, pseudonymiser=way)
        assert (tmp_path / name / "a.md").read_text() == text


def test_a_changed_manifest_writes_no_name_twice_after_a_hash(tmp_path):
    p, out = _keyed({}), tmp_path / "out"
    folder = _folder(tmp_path / "in", {"a.md": "[a](p.md#Hans_Jensen)"})
    pseudonymise_tree(folder, out, pseudonymiser=p)
    token = p.mapping.surrogate_of("PERSON", "Hans Jensen")
    manifest = json.loads((out / MANIFEST_NAME).read_text())
    parts = [[0, 1, "as is", [], 0, token], "_", [1, 1, "as is", [], 0, token]]
    manifest["files"][0]["targets"] = [[4, f"p.md#{token}", [[5, parts]]]]
    (out / MANIFEST_NAME).write_text(json.dumps(manifest))
    reidentify_tree(out, tmp_path / "back", pseudonymiser=p)
    assert (tmp_path / "back" / "a.md").read_text() == "[a](p.md#Hans_Jensen)"


@pytest.mark.parametrize("strategy", ["counter", "keyed"])
@pytest.mark.parametrize(
    "text", ["#Hans Jensen kom", "a.md#Hans Jensen", "### Hans Jensen", "##Hans Jensen##"]
)
def test_a_hash_before_a_name_comes_back(text, strategy):
    p = (
        _keyed({})
        if strategy == "keyed"
        else Pseudonymiser("t", store={}, key=b"k" * 32, names=["Hans Jensen"])
    )
    out = p.pseudonymise(text).text
    assert "Jensen" not in out and p.reidentify(out).text == text


def test_an_embedded_image_is_no_target():
    data = "data:image/png;base64," + "A" * 5000
    assert link_targets(f'<img src="{data}"> <img src="a/b.png">') == [
        (len(data) + 23, len(data) + 30, True)
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Se https://example.com/hans-jensen/sag?state=" + "a1" * 2500,
        "scans/side_0/kopi.png," * 220 + "files/hans-jensen.pdf",
    ],
)
def test_a_name_in_a_very_long_target_is_hidden(tmp_path, text):
    p, out = _keyed({}), tmp_path / "out"
    pseudonymise_tree(_folder(tmp_path / "in", {"a.md": text}), out, pseudonymiser=p)
    assert "jensen" not in (out / "a.md").read_text()
    reidentify_tree(out, tmp_path / "back", pseudonymiser=p)
    assert (tmp_path / "back" / "a.md").read_text() == text
