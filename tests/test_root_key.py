"""NYMS_ROOT_KEY: one key per project from one secret, and NYMS_KEY left as it was."""

import pytest

from nyms.keys import derive_project_key, resolve_key

ROOT = bytes(range(32))


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    for name in ("NYMS_KEY", "NYMS_ROOT_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))


def test_projects_get_different_stable_keys_from_the_root(monkeypatch, tmp_path):
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    a, b = resolve_key("a"), resolve_key("b")
    assert a != b and a == resolve_key("a") == derive_project_key(ROOT, "a")
    assert ROOT not in (a, b)
    # a marker each, and no key
    keys = tmp_path / "cfg" / "nyms" / "keys"
    assert sorted(f.name for f in keys.iterdir()) == ["a.root", "b.root"]
    for marker in keys.iterdir():
        content = marker.read_bytes()
        assert not any(k in content or k.hex().encode() in content for k in (a, b, ROOT))


def test_the_derivation_is_fixed():
    # changing it would change every issued key: this value must never move
    assert derive_project_key(ROOT, "a").hex() == (
        "9cf0049dd9c00acd6b2ac21082d47dec92498b2aef7b8292b193b796d2611ff8"
    )


def test_two_spellings_of_a_project_are_one_key_and_a_bad_name_is_refused(monkeypatch):
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    assert resolve_key("Mail") == resolve_key("mail")
    for name in ("../x", "", "a/b"):
        with pytest.raises(ValueError, match="project name"):
            resolve_key(name)


def test_nyms_key_is_still_used_as_it_is(monkeypatch):
    monkeypatch.setenv("NYMS_KEY", ROOT.hex())
    assert resolve_key("a") == resolve_key("b") == ROOT


def test_both_variables_is_an_error(monkeypatch):
    monkeypatch.setenv("NYMS_KEY", ROOT.hex())
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    with pytest.raises(ValueError, match="both"):
        resolve_key("a")


def test_env_var_none_ignores_the_root_too(monkeypatch, tmp_path):
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    key = resolve_key("a", env_var=None, key_dir=tmp_path)
    assert key == (tmp_path / "a.key").read_bytes()


def test_a_short_root_is_refused(monkeypatch):
    monkeypatch.setenv("NYMS_ROOT_KEY", "00" * 8)
    with pytest.raises(ValueError, match="at least"):
        resolve_key("a")


def test_an_existing_key_file_wins_over_the_root(monkeypatch, tmp_path):
    old = resolve_key("old")  # made before the root
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    assert resolve_key("old") == old != derive_project_key(ROOT, "old")
    assert resolve_key("new") == derive_project_key(ROOT, "new")
    assert not (tmp_path / "cfg" / "nyms" / "keys" / "new.key").exists()


def test_the_root_refuses_a_passphrase_project(monkeypatch):
    resolve_key("p", passphrase="correct horse")
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    with pytest.raises(ValueError, match="passphrase"):
        resolve_key("p")


def test_a_passphrase_with_the_root_is_an_error(monkeypatch):
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    with pytest.raises(ValueError, match="passphrase"):
        resolve_key("a", passphrase="correct horse")


def test_an_empty_root_is_an_error_not_a_fallback(monkeypatch, tmp_path):
    monkeypatch.setenv("NYMS_ROOT_KEY", "  ")
    with pytest.raises(ValueError, match="empty"):
        resolve_key("a")
    assert not (tmp_path / "cfg").exists()


def test_derive_project_key_checks_the_name():
    with pytest.raises(ValueError, match="project name"):
        derive_project_key(ROOT, "Straße")


def test_an_empty_nyms_key_is_refused_not_replaced_by_a_random_key(monkeypatch, tmp_path):
    monkeypatch.setenv("NYMS_KEY", "  ")
    with pytest.raises(ValueError, match="NYMS_KEY is set but empty"):
        resolve_key("p")
    assert not (tmp_path / "cfg").exists()


def test_without_the_root_a_rooted_project_gets_no_random_key(monkeypatch, tmp_path):
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    key = resolve_key("p")
    monkeypatch.delenv("NYMS_ROOT_KEY")
    for kw in ({}, {"passphrase": "correct horse"}, {"env_var": None}):
        with pytest.raises(ValueError, match="NYMS_ROOT_KEY"):
            resolve_key("p", **kw)
    with pytest.raises(FileNotFoundError):  # a run that would make no key is told so
        resolve_key("p", create=False)
    keys = tmp_path / "cfg" / "nyms" / "keys"
    assert [f.name for f in keys.iterdir()] == ["p.root"]
    assert resolve_key("other") != key  # and no other project is concerned
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    assert resolve_key("p") == key


def test_a_key_file_that_appeared_after_the_root_is_refused(monkeypatch, tmp_path):
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    key = resolve_key("p")
    late = tmp_path / "cfg" / "nyms" / "keys" / "p.key"
    late.write_bytes(b"l" * 32)  # an older nyms without the root, say
    with pytest.raises(ValueError, match="appeared since"):
        resolve_key("p")
    monkeypatch.delenv("NYMS_ROOT_KEY")
    assert resolve_key("p") == b"l" * 32  # what was made under it is still readable
    late.rename(late.with_suffix(".away"))
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    assert resolve_key("p") == key


def test_a_run_that_makes_no_key_leaves_no_marker(monkeypatch, tmp_path):
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    assert resolve_key("p", create=False) == derive_project_key(ROOT, "p")
    assert not (tmp_path / "cfg").exists()


def test_a_marker_that_cannot_be_written_does_not_stop_the_root(monkeypatch, tmp_path):
    (tmp_path / "file").write_bytes(b"")  # no folder can be made below it
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    key = resolve_key("p", key_dir=tmp_path / "file" / "keys")
    assert key == derive_project_key(ROOT, "p")


def test_a_disk_without_hard_links_still_gets_a_whole_key(monkeypatch, tmp_path):
    import os
    from concurrent.futures import ThreadPoolExecutor

    def no_links(*_, **__):
        raise PermissionError("no hard links here")

    monkeypatch.setattr(os, "link", no_links)
    with ThreadPoolExecutor(8) as pool:
        keys = set(
            pool.map(
                lambda _: resolve_key("p", key_dir=tmp_path, env_var=None), range(64)
            )
        )
    assert len(keys) == 1 and len(keys.pop()) == 32
    assert not list(tmp_path.glob(".*.tmp"))


def test_a_marker_leaves_the_mode_of_the_callers_folder(monkeypatch, tmp_path):
    folder = tmp_path / "keys"
    folder.mkdir(mode=0o755)
    before = folder.stat().st_mode
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    resolve_key("p", key_dir=folder)
    assert (folder / "p.root").exists() and folder.stat().st_mode == before
