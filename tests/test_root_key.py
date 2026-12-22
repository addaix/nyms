"""NYMS_ROOT_KEY: one key per project from one secret, and NYMS_KEY left as it was."""

import base64
import hashlib
import random
import warnings

import pytest

from nyms.errors import KeyTextError, WeakKeyWarning
from nyms.keys import (
    RANDOM_KEY_COMMAND,
    derive_project_key,
    looks_typed,
    resolve_key,
)

ROOT = hashlib.sha256(b"a root for these tests").digest()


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
    assert derive_project_key(bytes(range(32)), "a").hex() == (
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


OTHER = hashlib.sha256(b"another root").digest()


def _marker(tmp_path, project="p"):
    return tmp_path / "cfg" / "nyms" / "keys" / f"{project}.root"


def test_a_changed_root_is_refused_with_both_ways_out(monkeypatch, tmp_path):
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    key = resolve_key("p")
    monkeypatch.setenv("NYMS_ROOT_KEY", OTHER.hex())
    for create in (True, False):
        with pytest.raises(ValueError, match="another NYMS_ROOT_KEY.*p.root away") as e:
            resolve_key("p", create=create)
        assert OTHER.hex() not in str(e.value)
    assert resolve_key("new") == derive_project_key(OTHER, "new")  # not a project of ROOT
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())  # one way out: the root it was
    assert resolve_key("p") == key
    monkeypatch.setenv("NYMS_ROOT_KEY", OTHER.hex())  # the other: start again
    _marker(tmp_path).rename(tmp_path / "away")
    assert resolve_key("p") == derive_project_key(OTHER, "p")


def test_the_check_in_a_marker_says_nothing_of_the_key(monkeypatch, tmp_path):
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    a = resolve_key("a")
    first = _marker(tmp_path, "a").read_text()
    salt, digest = first.split("check: ")[1].strip().split(":")
    # neither the key, nor what the key or the root gives without the cost of scrypt
    import hashlib
    import hmac

    salt_bytes = bytes.fromhex(salt)
    cheap = {k.hex() for k in (a, ROOT)}
    for k in (a, ROOT):
        cheap |= {
            hashlib.sha256(k).hexdigest(),
            hashlib.sha256(salt_bytes + k).hexdigest(),
            hmac.new(k, salt_bytes, hashlib.sha256).hexdigest(),
        }
    assert digest not in cheap and not any(c in first for c in cheap)
    from nyms.keys import _CHECK_CONTEXT, derive_key

    assert digest == derive_key(a.hex(), salt=_CHECK_CONTEXT + salt_bytes).hex()
    # and the same key leaves another check each time, so markers cannot be compared
    _marker(tmp_path, "a").rename(tmp_path / "away")
    assert resolve_key("a") == a
    assert digest not in _marker(tmp_path, "a").read_text()


@pytest.mark.parametrize("error", [AttributeError, ValueError, MemoryError])
def test_where_scrypt_cannot_run_a_rooted_project_goes_on(error, monkeypatch, tmp_path):
    from nyms import keys

    def no_scrypt(*args, **kwargs):
        raise error("no scrypt here")

    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    checked = resolve_key("checked")
    with monkeypatch.context() as m:
        m.setattr(keys, "derive_key", no_scrypt)
        keys._key_check.cache_clear()
        assert resolve_key("checked") == checked
        key = resolve_key("p")
        assert _marker(tmp_path).read_bytes() == keys._ROOT_MARKER  # still marked
    assert resolve_key("p") == key and b"check: " in _marker(tmp_path).read_bytes()


def test_of_two_first_runs_under_two_roots_the_second_is_refused(monkeypatch, tmp_path):
    from nyms import keys

    real = keys._mark_rooted

    def late(marker, key):  # the other run marks the project first
        real(marker, derive_project_key(OTHER, "p"))
        real(marker, key)

    monkeypatch.setattr(keys, "_mark_rooted", late)
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    with pytest.raises(ValueError, match="another NYMS_ROOT_KEY"):
        resolve_key("p")


@pytest.mark.parametrize("eol", [b"\n", b"\r\n"])
def test_a_marker_of_an_earlier_version_gets_its_check(eol, monkeypatch, tmp_path):
    from nyms.keys import _ROOT_MARKER as LEFT

    _ROOT_MARKER = LEFT.replace(b"\n", eol)
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    marker = _marker(tmp_path)
    marker.parent.mkdir(parents=True)
    marker.write_bytes(_ROOT_MARKER)
    key = resolve_key("p", create=False)
    assert marker.read_bytes() == _ROOT_MARKER  # a run that makes nothing changes nothing
    assert resolve_key("p") == key
    checked = marker.read_bytes()
    assert checked.startswith(_ROOT_MARKER) and checked.count(b"check: ") == 1
    assert resolve_key("p") == key and marker.read_bytes() == checked
    monkeypatch.setenv("NYMS_ROOT_KEY", OTHER.hex())
    with pytest.raises(ValueError, match="another NYMS_ROOT_KEY"):
        resolve_key("p")


@pytest.mark.parametrize("content", [b"", b"check: \n", b"check: zz:zz\n", b"\xff\x00"])
def test_a_damaged_marker_refuses_no_one_and_is_left_alone(
    content, monkeypatch, tmp_path
):
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    marker = _marker(tmp_path)
    marker.parent.mkdir(parents=True)
    marker.write_bytes(content)
    assert resolve_key("p") == derive_project_key(ROOT, "p")
    assert marker.read_bytes() == content


def test_the_check_costs_one_scrypt_per_project_and_process(monkeypatch):
    from nyms import keys

    calls = []
    real = keys.derive_key
    monkeypatch.setattr(
        keys, "derive_key", lambda *a, **k: calls.append(1) or real(*a, **k)
    )
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    for _ in range(5):
        resolve_key("cached")
    assert len(calls) == 1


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


def test_a_folder_written_under_another_root_says_so_on_the_way_back(
    monkeypatch, tmp_path
):
    from nyms.core import Pseudonymiser
    from nyms.errors import MappingChangedWarning
    from nyms.tree import pseudonymise_tree, reidentify_tree

    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT.hex())
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.txt").write_text("Skriv til mette@example.com\n")
    store = {}
    p = Pseudonymiser("p", store=store)
    assert p.key  # used, so the folder is written under it
    pseudonymise_tree(tmp_path / "in", tmp_path / "out", pseudonymiser=p)
    monkeypatch.setenv("NYMS_ROOT_KEY", OTHER.hex())
    q = Pseudonymiser("p", store=store)
    with pytest.warns(MappingChangedWarning, match="another key"):
        back = reidentify_tree(tmp_path / "out", tmp_path / "back", pseudonymiser=q)
    assert back["mapping"] == "other key"
    assert "mette@example.com" in (tmp_path / "back" / "a.txt").read_text()


TYPED = [
    "00112233445566778899aabbccddeeff",
    bytes(range(32)).hex(),
    "0123456789abcdeffedcba9876543210",
    b"Tr0ub4dor3Xy2026".hex(),
    base64.b64encode(b"correct horse\tbattery\r\nstaple\n").decode(),
    "a" * 32,
    "0123456789abcdef" * 2,
    "deadbeef" * 8,
    "passwordpasswordpassword",
    "CorrectHorseBatteryStaple123",
    "correcthorsebatterystaplecorrect",
    "mycompanyrootkeyproduction2026==",
    b"correct horse battery".hex(),
    base64.b64encode(b"correct horse battery").decode(),
    base64.b64encode(b"correcthorsebattery1").decode(),
    base64.b64encode("rødgrød med fløde på".encode()).decode(),
]


@pytest.mark.parametrize("text", TYPED)
@pytest.mark.parametrize("name", ["NYMS_ROOT_KEY", "NYMS_KEY"])
def test_a_typed_key_warns_and_names_the_command(monkeypatch, name, text):
    monkeypatch.setenv(name, text)
    with pytest.warns(WeakKeyWarning) as caught:
        key = resolve_key("p")
    assert caught[0].filename == __file__  # it points at the caller
    message = str(caught[0].message)
    assert name in message and RANDOM_KEY_COMMAND in message
    assert text not in message
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert resolve_key("p") == key  # it warns, and changes nothing


def test_a_passphrase_as_a_root_is_refused_with_the_command(monkeypatch):
    monkeypatch.setenv("NYMS_ROOT_KEY", "correct horse battery")
    with pytest.raises(KeyTextError, match="NYMS_ROOT_KEY") as e:
        resolve_key("p")
    assert RANDOM_KEY_COMMAND in str(e.value) and "horse" not in str(e.value)
    # a model that calls the server is not told how to make a key
    from nyms.mcp_server import _guarded

    with pytest.raises(ValueError) as told:
        _guarded(resolve_key)("p")
    assert str(told.value) == "the project's key cannot be read"


def test_a_random_key_never_warns():
    drawn = random.Random(172)
    for _ in range(2000):
        key = drawn.randbytes(32)
        in_hex = key.hex()
        in_base64 = base64.b64encode(key).decode()
        again = base64.b64encode(in_hex.encode()).decode()
        for text in (in_hex, in_hex.upper(), in_base64, again, f" {in_hex}\n"):
            assert not looks_typed(text), text


def test_a_random_root_gives_no_warning(monkeypatch):
    monkeypatch.setenv("NYMS_ROOT_KEY", random.Random(1).randbytes(32).hex())
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        resolve_key("p")
