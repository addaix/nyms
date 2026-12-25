"""A text comes back as it was written from a project opened again (nyms#190): the ``nyms``
command opens the project at every call. Synthetic text, invented names."""

import os
import stat
import subprocess
import sys

import pytest

from nyms import Pseudonymiser

TEXT = "Mette Holm kom. Holm ringede.\nMette\nHolm og Holms bil.\n"
OUT = "[PERSON_1] kom. [PERSON_1] ringede.\n[PERSON_1] og [PERSON_1]s bil.\n"


@pytest.fixture
def nyms(tmp_path):
    """The command, each call a process of its own; ``bytes`` in, stdout out."""
    home = tmp_path / "home"
    env = {
        **os.environ,
        "HOME": str(home),
        "USERPROFILE": str(home),
        "XDG_DATA_HOME": str(home / "data"),
        "XDG_CONFIG_HOME": str(home / "config"),
        "PYTHONPATH": os.pathsep.join(p for p in sys.path if p),
    }

    def run(*args, stdin=b""):
        done = subprocess.run(
            [sys.executable, "-m", "nyms", *map(str, args)],
            input=stdin,
            env=env,
            capture_output=True,
        )
        assert done.returncode == 0, done.stderr.decode()
        return done.stdout

    return run


@pytest.mark.parametrize("text", [TEXT, TEXT.replace("\n", "\r\n"), TEXT.rstrip()])
def test_files_come_back_as_written(nyms, tmp_path, text):
    a, b, c = (tmp_path / n for n in ("a.txt", "b.txt", "c.txt"))
    a.write_bytes(text.encode())
    nyms("pseudonymise", "--path", a, "-o", b)
    nyms("reidentify", "--path", b, "-o", c)
    assert c.read_bytes() == a.read_bytes()


@pytest.mark.parametrize("text", [TEXT, TEXT.replace("\n", "\r\n"), TEXT.rstrip()])
def test_the_text_verbs_give_the_text_and_nothing_else(nyms, text):
    hidden = nyms("pseudonymise-text", "--path", "-", stdin=text.encode())
    assert hidden.decode() == OUT[: len(OUT) - (not text.endswith("\n"))].replace(
        "\n", "\r\n" if "\r\n" in text else "\n"
    )
    assert nyms("reidentify-text", "--path", "-", stdin=hidden).decode() == text


def _open(tmp_path, **kwargs):
    return Pseudonymiser("p", rootdir=tmp_path, key=b"k" * 32, **kwargs)


@pytest.mark.parametrize("end", ["", "\n", "\n\n"])
def test_a_line_end_more_or_less_is_the_same_text(tmp_path, end):
    hidden = _open(tmp_path).pseudonymise(TEXT).text
    back = _open(tmp_path).reidentify(hidden.rstrip("\n") + end).text
    assert back == TEXT.rstrip("\n") + end


def test_another_text_gets_the_stored_original(tmp_path):
    _open(tmp_path).pseudonymise(TEXT)
    back = _open(tmp_path).reidentify("Kære [PERSON_1], [PERSON_1] ringede.").text
    assert back == "Kære Mette Holm, Mette Holm ringede."


def test_two_texts_with_one_output_get_the_stored_original(tmp_path):
    out = _open(tmp_path).pseudonymise("Mette Holm kom. Mette Holm gik.").text
    assert _open(tmp_path).pseudonymise("Mette Holm kom. Holm gik.").text == out
    assert _open(tmp_path).reidentify(out).text == "Mette Holm kom. Mette Holm gik."


def test_the_forms_are_kept_as_the_mapping_is(tmp_path):
    pytest.importorskip("cryptography")
    out = _open(tmp_path, encrypt=True).pseudonymise(TEXT).text
    files = [f for f in (tmp_path / "p" / "written").iterdir()]
    assert files and not any(b"Holm" in f.read_bytes() for f in files)
    if os.name == "posix":
        modes = {stat.S_IMODE(f.stat().st_mode) for f in files}
        assert modes == {0o600}
        assert stat.S_IMODE((tmp_path / "p" / "written").stat().st_mode) == 0o700
    assert _open(tmp_path, encrypt=True).reidentify(out).text == TEXT


def test_the_oldest_forms_go_first(tmp_path, monkeypatch):
    monkeypatch.setattr("nyms.core.FORMS_ON_DISK", 5)
    texts = [f"Mette Holm kom {'igen ' * i}og Holm gik." for i in range(12)]
    outs = [_open(tmp_path).pseudonymise(t).text for t in texts]
    assert len(list((tmp_path / "p" / "written").iterdir())) <= 5
    assert _open(tmp_path).reidentify(outs[-1]).text == texts[-1]


@pytest.mark.parametrize("damage", [b"", b"{", b"[1]", b'{"[PERSON_1]": 3}', b"\xff"])
def test_a_damaged_entry_gives_the_stored_original(tmp_path, damage):
    out = _open(tmp_path).pseudonymise("Mette Holm kom. Holm gik.").text
    for f in (tmp_path / "p" / "written").iterdir():
        f.write_bytes(damage)
    assert _open(tmp_path).reidentify(out).text == "Mette Holm kom. Mette Holm gik."
    _open(tmp_path).pseudonymise("Mette Holm kom. Holm gik.")


def test_a_dry_run_writes_nothing(tmp_path, monkeypatch):
    from nyms.text import _dry

    p = _open(tmp_path)
    p.pseudonymise("Lars Vexholt kom.")
    before = sorted(f.name for f in tmp_path.rglob("*"))
    _dry(p)[0].pseudonymise(TEXT)
    assert sorted(f.name for f in tmp_path.rglob("*")) == before


def test_restoring_makes_no_folder(tmp_path):
    _open(tmp_path).reidentify("[PERSON_1] kom.")
    assert not (tmp_path / "p" / "written").exists()


def test_a_store_of_your_own_takes_the_forms_beside_it():
    store, forms = {}, {}
    given = dict(store=store, key=b"k" * 32)
    out = Pseudonymiser(**given, forms_store=forms).pseudonymise(TEXT).text
    assert Pseudonymiser(**given, forms_store=forms).reidentify(out).text == TEXT
    assert set(store) == {"[PERSON_1]"}
