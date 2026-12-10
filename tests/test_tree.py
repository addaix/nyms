"""A folder pseudonymised and restored: consistency, names, what is left out, safety."""

import hashlib
import json

import pytest

from nyms.core import Pseudonymiser
from nyms.tree import MANIFEST_NAME, pseudonymise_tree, reidentify_tree


def _nym(*names):
    return Pseudonymiser("t", names=names, store={}, key=b"k" * 32)


def _make(root, files):
    for path, content in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(
            content if isinstance(content, bytes) else content.encode()
        )


def _read(root):
    return {
        p.relative_to(root).as_posix(): p.read_bytes().decode()
        for p in root.rglob("*")
        if p.is_file() and p.name != MANIFEST_NAME
    }


def test_round_trip_with_one_token_across_files_and_names(tmp_path):
    files = {
        "a.md": "Write to hans@example.com.\n",
        "Hans Jensen/notes.txt": "Hans Jensen, hans@example.com",
    }
    _make(tmp_path / "in", files)
    nym = _nym("Hans Jensen")
    manifest = pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=nym)
    out = _read(tmp_path / "out")
    assert out == {
        "a.md": "Write to [EMAIL_1].\n",
        "[PERSON_1]/notes.txt": "[PERSON_1], [EMAIL_1]",
    }
    for entry in manifest["files"]:
        data = (tmp_path / "out" / entry["path"]).read_bytes()
        assert entry["sha256"] == hashlib.sha256(data).hexdigest()
    written = (tmp_path / "out" / MANIFEST_NAME).read_text()
    assert "Hans" not in written and "hans@" not in written
    assert set(json.loads(written)) == {"version", "records", "files"}
    done = reidentify_tree(tmp_path / "out", tmp_path / "back", pseudonymiser=nym)
    assert _read(tmp_path / "back") == files and done["unmatched"] == []


def test_a_value_first_seen_in_the_last_file_is_replaced_in_the_first(tmp_path):
    from nyms.spans import Span

    def only_after_a_title(text):
        i = text.find("Dr Okonkwo")
        return [Span(i + 3, i + 10, "PERSON", "Okonkwo", 0.9, "t")] if i >= 0 else []

    nym = Pseudonymiser("t", detectors=[only_after_a_title], store={}, key=b"k" * 32)
    _make(tmp_path / "in", {"a.txt": "Okonkwo agreed.", "z.txt": "Dr Okonkwo"})
    pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=nym)
    assert "Okonkwo" not in "".join(_read(tmp_path / "out").values())


def test_what_is_not_utf8_text_is_left_out(tmp_path):
    _make(
        tmp_path / "in",
        {
            "ok.txt": "hello",
            "photo.jpg": b"\xff\xd8",
            "latin.txt": "J\xf8rgen".encode("latin-1"),
            ".env": "X=1",
            ".git/config.txt": "x",
        },
    )
    (tmp_path / "secret.txt").write_text("outside")
    (tmp_path / "in" / "link.txt").symlink_to(tmp_path / "secret.txt")
    result = pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=_nym())
    assert _read(tmp_path / "out") == {"ok.txt": "hello"}
    assert result["left_out"] == 5


def test_separators_in_a_file_name_do_not_hide_a_known_name(tmp_path):
    _make(tmp_path / "in", {"cv_Hans-Jensen_v2.txt": "x"})
    pseudonymise_tree(
        tmp_path / "in", tmp_path / "out", pseudonymiser=_nym("Hans Jensen")
    )
    assert list(_read(tmp_path / "out")) == ["cv_[PERSON_1]_v2.txt"]


@pytest.mark.parametrize("out", ["in", "in/sub", ".", "full"])
def test_the_output_folder_must_be_new_and_apart(tmp_path, out):
    _make(tmp_path / "in", {"a.txt": "x"})
    _make(tmp_path / "full", {"b.txt": "y"})
    with pytest.raises(ValueError):
        pseudonymise_tree(tmp_path / "in", tmp_path / out, pseudonymiser=_nym())


def test_two_files_that_would_share_a_name_write_nothing(tmp_path):
    _make(tmp_path / "in", {"Hans Jensen.txt": "a", "[PERSON_1].txt": "b"})
    with pytest.raises(ValueError, match="under one name"):
        pseudonymise_tree(
            tmp_path / "in", tmp_path / "out", pseudonymiser=_nym("Hans Jensen")
        )
    assert not (tmp_path / "out").exists()


def test_restoring_a_name_never_leaves_the_output_folder(tmp_path):
    nym = _nym()
    token = nym.mapping.resolve("PERSON", "../../escape")
    _make(tmp_path / "in", {f"{token}.txt": "x", f"{token}/y.txt": "y"})
    reidentify_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=nym)
    assert sorted(_read(tmp_path / "out")) == sorted([f"{token}.txt", f"{token}/y.txt"])
    assert not (tmp_path / "escape.txt").exists()


@pytest.mark.parametrize(
    "name, expected",
    [
        ("hans_jensen.md", "[PERSON_1].md"),
        ("2026 HANS.JENSEN notes.txt", "2026 [PERSON_1] notes.txt"),
        ("hansjensen.txt", "hansjensen.txt"),  # the stated limit
    ],
)
def test_a_known_name_in_any_case_is_replaced_in_a_file_name(tmp_path, name, expected):
    _make(tmp_path / "in", {name: "x"})
    pseudonymise_tree(
        tmp_path / "in", tmp_path / "out", pseudonymiser=_nym("Hans Jensen")
    )
    assert list(_read(tmp_path / "out")) == [expected]


def test_dates_in_names_get_tokens_once_and_come_back_exactly(tmp_path):
    from nyms.policy import Policy

    nym = Pseudonymiser("t", policy=Policy.narrative(), store={}, key=b"k" * 32)
    files = {"05.03.2024.md": "x", "11 February 1985/a.md": "y"}
    _make(tmp_path / "in", files)
    pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=nym)
    names = " ".join(_read(tmp_path / "out"))
    assert "2024" not in names and "1985" not in names and "PHONE" not in names
    reidentify_tree(tmp_path / "out", tmp_path / "back", pseudonymiser=nym)
    assert _read(tmp_path / "back") == files


def test_a_kept_date_in_a_name_is_not_read_as_a_phone_number(tmp_path):
    nym = _nym()
    _make(tmp_path / "in", {"2024-03-05.md": "x"})
    pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=nym)
    assert list(_read(tmp_path / "out")) == ["2024-03-05.md"]
    assert not list(nym.mapping.records())


def test_an_address_in_a_name_goes_whole_and_so_does_a_surname(tmp_path):
    _make(
        tmp_path / "in",
        {"from hans.jensen@jensenbyg.dk/a.md": "x", "mr_jensen.md": "y"},
    )
    pseudonymise_tree(
        tmp_path / "in", tmp_path / "out", pseudonymiser=_nym("Hans Jensen")
    )
    names = " ".join(_read(tmp_path / "out")).lower()
    assert "jensen" not in names and "hans" not in names


def test_encoded_text_is_left_out(tmp_path):
    _make(
        tmp_path / "in",
        {
            "a.json": '{"n": "J\\u00f8rgen"}',
            "m.eml": "x",
            "p.html": "x",
            "ok.json": "{}",
        },
    )
    result = pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=_nym())
    assert list(_read(tmp_path / "out")) == ["ok.json"] and result["left_out"] == 3


def test_a_pipe_does_not_hang_the_run(tmp_path):
    import os

    if not hasattr(os, "mkfifo"):
        pytest.skip("no pipes here")
    _make(tmp_path / "in", {"ok.txt": "x"})
    os.mkfifo(tmp_path / "in" / "pipe.txt")
    result = pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=_nym())
    assert result["left_out"] == 1


def test_a_restore_that_cannot_finish_writes_nothing(tmp_path):
    nym = _nym()
    long = "n" * 300
    token, _ = nym.mapping.resolve("PERSON", long)
    _make(tmp_path / "in", {"a.txt": "x", f"{token}.txt": "y"})
    with pytest.raises(ValueError, match="too long") as caught:
        reidentify_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=nym)
    assert long not in str(caught.value) and not (tmp_path / "out").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in"]


def test_a_file_and_a_folder_under_one_name_write_nothing(tmp_path):
    from nyms.tree import _check_targets

    for targets in (["a.md", "A.md/z.txt"], ["Jos\u00e9.md", "Jose\u0301.md"]):
        with pytest.raises(ValueError, match="under one name"):
            _check_targets(targets)


def test_one_person_has_one_token_in_names_and_text(tmp_path):
    nym = _nym("Hans Jensen")
    _make(
        tmp_path / "in",
        {
            "HANS-JENSEN.md": "Hans Jensen wrote.",
            "sub/jensen_cv.md": "Jensen",
            "jensens_kontrakt.md": "x",
        },
    )
    pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=nym)
    assert _read(tmp_path / "out") == {
        "[PERSON_1].md": "[PERSON_1] wrote.",
        "sub/[PERSON_1]_cv.md": "[PERSON_1]",
        "[PERSON_1]s_kontrakt.md": "x",
    }
    assert [r.original for r in nym.mapping.records()] == ["Hans Jensen"]


def test_the_output_cannot_hide_inside_the_source_by_letter_case(tmp_path):
    _make(tmp_path / "data", {"a.txt": "x"})
    if not (tmp_path / "DATA").exists():
        pytest.skip("a case-sensitive disk: the two spellings are two folders")
    with pytest.raises(ValueError, match="outside"):
        pseudonymise_tree(tmp_path / "data", tmp_path / "DATA" / "shared", pseudonymiser=_nym())
    assert not (tmp_path / "data" / "shared").exists()
