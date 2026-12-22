"""Names in the link targets and the front matter of a Markdown file (nyms#99)."""

import json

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


def test_dates_in_targets_get_tokens_and_do_not_move(tmp_path):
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


@pytest.mark.parametrize("targets", [7, [7], [["x"]], [["files/[PERSON_1].md", [[0]]]]])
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
    assert _read(tmp_path / "back") == {"a.md": "[a](files/Hans%20Jensen.md)"}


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
