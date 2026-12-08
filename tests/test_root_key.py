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
    assert not (tmp_path / "cfg").exists()  # nothing written


def test_the_derivation_is_fixed():
    # changing it would change every issued key: this value must never move
    assert derive_project_key(ROOT, "a").hex() == (
        __import__("hmac")
        .new(
            __import__("hmac").new(bytes(32), ROOT, "sha256").digest(),
            b"nyms project key v1:a\x01",
            "sha256",
        )
        .hexdigest()
    )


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
