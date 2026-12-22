"""A folder pseudonymised and restored: consistency, names, what is left out, safety."""

import hashlib
import json
import os
import sys

import pytest

from nyms.core import Pseudonymiser
from nyms.errors import MappingChangedWarning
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
    assert set(json.loads(written)) == {"version", "files", "mapping"}
    done = reidentify_tree(tmp_path / "out", tmp_path / "back", pseudonymiser=nym)
    assert _read(tmp_path / "back") == files and done["unmatched"] == []
    assert done["mapping"] == "unchanged"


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


@pytest.fixture
def no_key_env(monkeypatch, tmp_path):
    """Keys only from files under a fresh config folder: none exists yet."""
    for name in ("NYMS_KEY", "NYMS_ROOT_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    return tmp_path / "cfg"


def _local(tmp_path, project="t", key=None):
    """A project with its mapping in a folder, as the CLI makes it."""
    return Pseudonymiser(project, rootdir=tmp_path / "data", key=key)


def _written(tmp_path, nym, files=None):
    _make(tmp_path / "in", files or {"a.txt": "Mail hans@example.com"})
    pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=nym)
    return json.loads((tmp_path / "out" / MANIFEST_NAME).read_text())


def _restore(tmp_path, nym, out="back"):
    return reidentify_tree(tmp_path / "out", tmp_path / out, pseudonymiser=nym)


def _no_mapping_warning(recwarn):
    return not [w for w in recwarn if issubclass(w.category, MappingChangedWarning)]


@pytest.mark.parametrize("key", [b"k" * 32, None])
def test_a_restore_says_the_mapping_changed_since_the_tree_was_written(tmp_path, no_key_env, key):
    # nyms#100: a new value added to the project after the tree was written, with a key and
    # without one (the digest is then keyed with the project's own secret)
    nym = _local(tmp_path, key=key)
    _written(tmp_path, nym)
    nym.pseudonymise("Mail ada@example.org")
    with pytest.warns(MappingChangedWarning, match="the mapping changed") as caught:
        done = _restore(tmp_path, nym)
    assert done["mapping"] == "changed"
    assert _read(tmp_path / "back") == {"a.txt": "Mail hans@example.com"}
    assert not any("example" in str(w.message) for w in caught)


@pytest.mark.parametrize("key", [b"k" * 32, None])
def test_a_value_pointed_elsewhere_is_a_change(tmp_path, no_key_env, key):
    nym = _local(tmp_path, key=key)
    _written(tmp_path, nym)
    from nyms.mapping import local_mapping_store

    store = local_mapping_store("t", rootdir=tmp_path / "data")
    (surrogate,) = list(store)
    store[surrogate] = {**store[surrogate], "original": "eve@example.com"}
    with pytest.warns(MappingChangedWarning):
        assert _restore(tmp_path, _local(tmp_path, key=key))["mapping"] == "changed"


def test_a_folder_restored_in_another_project_without_keys_says_so(tmp_path, no_key_env):
    nym = _local(tmp_path, "a")
    _written(tmp_path, nym)
    other = _local(tmp_path, "b")
    other.pseudonymise("Mail hans@example.com")  # the same token, another project
    with pytest.warns(MappingChangedWarning, match="have here"):
        assert _restore(tmp_path, other)["mapping"] == "no key"  # b has no secret yet
    other.state_secret(create=True)
    with pytest.warns(MappingChangedWarning, match="another project"):
        assert _restore(tmp_path, other, "back2")["mapping"] == "changed"


def test_an_unreadable_key_or_secret_never_stops_a_write_or_a_restore(tmp_path, no_key_env):
    (no_key_env / "nyms" / "keys" / "t.key").mkdir(parents=True)  # a folder where the key file goes
    nym = _local(tmp_path)
    assert _written(tmp_path, nym)["mapping"]["key"] is None
    assert _restore(tmp_path, nym)["mapping"] == "unchanged"
    secret = next((tmp_path / "data").rglob("state.secret"))
    secret.write_bytes(b"\x00")  # damaged: too short to be one
    with pytest.warns(MappingChangedWarning):
        assert _restore(tmp_path, _local(tmp_path), "back2")["mapping"] == "no key"
    assert _read(tmp_path / "back2") == {"a.txt": "Mail hans@example.com"}


def test_a_restore_under_another_key_or_none_says_so(tmp_path, no_key_env):
    store = {}
    _written(tmp_path, Pseudonymiser("t", store=store, key=b"k" * 32))
    with pytest.warns(MappingChangedWarning, match="another key"):
        assert _restore(tmp_path, Pseudonymiser("t", store=store, key=b"o" * 32))["mapping"] == "other key"
    with pytest.warns(MappingChangedWarning, match="have here"):
        assert _restore(tmp_path, Pseudonymiser("t", store=store), "back2")["mapping"] == "no key"
    assert not any(no_key_env.rglob("*.key"))  # a restore never creates a key


@pytest.mark.parametrize("key", [b"k" * 32, None])
def test_a_restore_with_the_same_mapping_says_nothing(tmp_path, no_key_env, recwarn, key):
    nym = _local(tmp_path, key=key)
    _written(tmp_path, nym)
    assert _restore(tmp_path, nym)["mapping"] == "unchanged"
    assert _no_mapping_warning(recwarn)


def test_writing_a_tree_creates_no_key_and_keeps_its_secret_out_of_the_folder(tmp_path, no_key_env):
    nym = _local(tmp_path)
    written = _written(tmp_path, nym)
    assert written["mapping"]["key"] is None and written["mapping"]["digest"]
    assert not any(no_key_env.rglob("*.key"))
    secret = nym.state_secret()
    assert secret and secret.hex() not in json.dumps(written)
    assert not any(p.name == "state.secret" for p in (tmp_path / "out").rglob("*"))


def test_a_store_the_caller_gave_without_a_key_records_no_digest(tmp_path, no_key_env, recwarn):
    nym = Pseudonymiser("t", store={})
    assert _written(tmp_path, nym)["mapping"]["digest"] is None
    nym.pseudonymise("Mail ada@example.org")
    assert _restore(tmp_path, nym)["mapping"] == "not recorded"
    assert _no_mapping_warning(recwarn)


def test_a_key_the_environment_cannot_give_never_stops_a_write_or_a_restore(tmp_path, no_key_env, monkeypatch):
    monkeypatch.setenv("NYMS_KEY", "")
    nym = _local(tmp_path)
    _written(tmp_path, nym)
    assert _restore(tmp_path, nym)["mapping"] == "unchanged"
    assert _read(tmp_path / "back") == {"a.txt": "Mail hans@example.com"}


@pytest.mark.parametrize(
    "mapping",
    ["absent", "not json", "deep", "link", pytest.param("pipe", marks=pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX")), [1, 2], "x", {"nonce": "zz", "key": None, "digest": "d"},
     {"nonce": "00", "key": None}, {"nonce": "00", "key": None, "digest": None},
     {"nonce": "00", "key": None, "digest": "\u00e6\x1b[2J"}, {"nonce": "00", "key": [1], "digest": "d"}],
)
@pytest.mark.parametrize("local", [False, True])
def test_a_folder_without_a_readable_mapping_is_restored_as_before(tmp_path, no_key_env, mapping, local, recwarn):
    nym = _local(tmp_path) if local else _nym()
    written = _written(tmp_path, nym)
    nym.pseudonymise("Mail ada@example.org")  # a change that would otherwise be reported
    path = tmp_path / "out" / MANIFEST_NAME
    if mapping == "absent":
        path.unlink()
    elif mapping == "not json":
        path.write_text("not json")
    elif mapping == "deep":
        path.write_text('{"mapping": ' + "[" * 200_000 + "]" * 200_000 + "}")
    elif mapping == "link":
        (tmp_path / "elsewhere.json").write_text(json.dumps(written))
        path.unlink()
        path.symlink_to(tmp_path / "elsewhere.json")
    elif mapping == "pipe":
        path.unlink()
        os.mkfifo(path)  # read, it would block the restore for ever
    else:
        path.write_text(json.dumps({**written, "mapping": mapping}))
    done = _restore(tmp_path, nym)
    assert _read(tmp_path / "back") == {"a.txt": "Mail hans@example.com"}
    if isinstance(mapping, dict) and mapping.get("digest") and mapping["nonce"] == "00":
        assert done["mapping"] in ("changed", "other key", "no key")  # forged: only a mismatch
    else:
        assert done["mapping"] == "not recorded"
        assert _no_mapping_warning(recwarn)


@pytest.mark.parametrize("key", [b"k" * 32, None])
def test_the_recorded_mapping_holds_no_value_no_count_and_links_nothing(tmp_path, no_key_env, key):
    nym = _local(tmp_path, key=key)
    written = _written(tmp_path, nym)
    text = json.dumps(written)
    assert "hans" not in text and (b"k" * 32).hex() not in text
    assert set(written["mapping"]) == {"nonce", "key", "digest"}  # no record count
    # salted: a second folder of the same project and mapping shares no field with the first
    again = pseudonymise_tree(tmp_path / "in", tmp_path / "out2", pseudonymiser=nym)["mapping"]
    assert all(again[k] != written["mapping"][k] for k in ("nonce", "digest"))
    # keyed with the project's key, or else its secret, which stays beside the mapping
    nonce = bytes.fromhex(written["mapping"]["nonce"])
    secret = key if key is not None else nym.state_secret()
    assert nym.mapping.state_digest(key=secret, nonce=nonce) == written["mapping"]["digest"]
    assert secret.hex() not in text and not any((tmp_path / "out").rglob("state.secret"))


def _there_and_back(tmp_path, nym, files):
    _make(tmp_path / "in", files)
    pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=nym)
    reidentify_tree(tmp_path / "out", tmp_path / "back", pseudonymiser=nym)
    return _read(tmp_path / "out"), _read(tmp_path / "back")


@pytest.mark.parametrize(
    "name",
    [
        "Jensen, Hans.md",
        "hans_jensen.md",
        "HANS-JENSEN notes.md",
        "minutes hans.jensen/jensen.txt",
        "Hans Jensens sag.md",
        "Hans Jensen.md",
    ],
)
def test_a_name_comes_back_as_it_was_written(tmp_path, name):
    files = {name: "Hans Jensen called."}
    out, back = _there_and_back(tmp_path, _nym("Hans Jensen"), files)
    assert back == files
    assert "jensen" not in " ".join(out).casefold()
    manifest = (tmp_path / "out" / MANIFEST_NAME).read_text().casefold()
    assert "hans" not in manifest and "jensen" not in manifest


@pytest.mark.parametrize(
    "spelling",
    [
        [[0, 0, 5, 1, "lower", []]],  # a word the value does not have
        [[0, 0, 0, 2, "lower", ["/../"]]],
        [[0, 0, 0, 2, "lower", []]],
        [[0, 0, -1, 1, "lower", []]],
        [[0, 0, 0, 1, "no such case", []]],
        [["x"]],
        "x",
        7,
    ],
)
def test_a_changed_spelling_in_the_manifest_is_ignored(tmp_path, spelling):
    nym = _nym("Hans Jensen")
    _make(tmp_path / "in", {"hans_jensen.md": "x"})
    pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=nym)
    path = tmp_path / "out" / MANIFEST_NAME
    manifest = json.loads(path.read_text())
    manifest["files"][0]["spelling"] = spelling
    path.write_text(json.dumps(manifest))
    reidentify_tree(tmp_path / "out", tmp_path / "back", pseudonymiser=nym)
    assert list(_read(tmp_path / "back")) == ["Hans Jensen.md"]


@pytest.mark.parametrize(
    "date",
    [
        "20240305",
        "2024_03_05",
        "2024.03.05",
        "2024_3_5",
        "5_3_2024",
        "05032024",
        "240305",
        "scan20240305101112",
        "20240305T1011",
    ],
)
def test_a_date_in_a_name_does_not_give_the_offset_away(tmp_path, date):
    from nyms.policy import Policy

    nym = Pseudonymiser("t", policy=Policy.narrative(), store={}, key=b"k" * 32)
    files = {f"{date} minutes.md": "Seen on 5 March 2024."}
    out, back = _there_and_back(tmp_path, nym, files)
    assert list(back) == list(files)
    assert not any(d in " ".join(out) for d in ("2024", "0305", "0503", "3_5", "5_3"))


def test_a_manifest_of_the_users_own_is_counted_as_left_out(tmp_path):
    _make(tmp_path / "in", {MANIFEST_NAME: "{}", "a.md": "x"})
    done = pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=_nym())
    assert done["left_out"] == 1
    back = reidentify_tree(tmp_path / "out", tmp_path / "back", pseudonymiser=_nym())
    assert back["left_out"] == 0


def test_two_files_restored_to_one_name_are_named_by_their_tokens(tmp_path):
    nym = _nym("Hans Jensen")
    token = nym.mapping.resolve("PERSON", "Hans Jensen")[0]
    _make(tmp_path / "in", {f"{token}.md": "a", "Hans Jensen.md": "b"})
    with pytest.raises(ValueError, match="under one name") as e:
        reidentify_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=nym)
    assert f"{token}.md" in str(e.value)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_what_is_restored_is_readable_by_its_owner_only(tmp_path):
    nym = _nym("Hans Jensen")
    _there_and_back(tmp_path, nym, {"d/a.md": "Hans Jensen"})
    modes = {p.stat().st_mode & 0o777 for p in (tmp_path / "back").rglob("*") if p.is_file()}
    folders = [tmp_path / "back", tmp_path / "back" / "d"]
    assert modes == {0o600} and {f.stat().st_mode & 0o777 for f in folders} == {0o700}


def test_what_a_killed_run_left_is_removed_and_nothing_else(tmp_path):
    from nyms.mapping import file_lock

    def partial(digit, locked=True):
        folder = tmp_path / f".nyms-partial-{digit * 32}"
        _make(folder, {"Hans Jensen.md": "x"})
        if locked:
            (tmp_path / f"{folder.name}.lock").write_bytes(b"")
        return folder

    dead, running, unlocked = partial("a"), partial("b"), partial("c", locked=False)
    _make(tmp_path / "in", {"a.md": "x"})
    with file_lock(tmp_path / f"{running.name}.lock"):
        pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=_nym())
    assert not dead.exists() and running.exists() and unlocked.exists()
    left = {p.name for p in tmp_path.glob("*.lock")} | {
        p.name for p in tmp_path.glob(".nyms-partial-*.lock")
    }
    assert left == {f"{running.name}.lock"}


def test_two_sources_under_one_name_are_told_apart_by_their_place(tmp_path):
    _make(tmp_path / "in", {"Hans Jensen.md": "a", "Jensen.md": "b", "a.md": "c"})
    with pytest.raises(ValueError, match="file 1 of the 3.*file 2 of the 3") as e:
        pseudonymise_tree(
            tmp_path / "in", tmp_path / "out", pseudonymiser=_nym("Hans Jensen")
        )
    assert "Jensen" not in str(e.value)


def test_a_disk_without_locks_is_written_all_the_same(tmp_path, monkeypatch):
    import nyms.tree

    class NoLocks:
        def __init__(self, *_, **__):
            pass

        def __enter__(self):
            raise OSError(37, "No locks available")

    monkeypatch.setattr(nyms.tree, "file_lock", NoLocks)
    files = {"a.md": "Hans Jensen"}
    assert _there_and_back(tmp_path, _nym("Hans Jensen"), files)[1] == files
    assert not list(tmp_path.glob(".nyms-partial-*"))


def test_a_folder_that_cannot_be_written_is_reported_without_its_path(tmp_path, monkeypatch):
    from pathlib import Path

    real = Path.mkdir

    def mkdir(self, *args, **kw):
        if self.name.startswith(".nyms-partial-"):
            raise OSError(30, "Read-only file system", str(self))
        return real(self, *args, **kw)

    _make(tmp_path / "in", {"a.md": "x"})
    monkeypatch.setattr(Path, "mkdir", mkdir)
    with pytest.raises(OSError, match="errno 30") as e:
        pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=_nym())
    assert str(tmp_path) not in str(e.value)
    assert not list(tmp_path.glob(".nyms-partial-*"))
