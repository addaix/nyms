"""A text comes back as it was written from a project opened again (nyms#190): the ``nyms``
command opens the project at every call. Synthetic text, invented names."""

import json
import os
import stat
import subprocess
import sys

import pytest

from nyms import Policy, Pseudonymiser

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


DAMAGE = [b"", b"{", b"[1]", b'{"forms": {"[PERSON_1]": 3}, "of": {}}', b"\xff", b"\0" * 40]
FULL, SHORT = "Mette Holm kom. Mette Holm gik.", "Mette Holm kom. Holm gik."


def _entries(tmp_path):
    return sorted((tmp_path / "p" / "written").iterdir())


@pytest.mark.parametrize("damage", DAMAGE)
def test_a_damaged_entry_is_as_none_and_written_again(tmp_path, damage):
    p = _open(tmp_path)
    out = p.pseudonymise(SHORT).text
    (entry,) = _entries(tmp_path)
    whole = entry.read_bytes()
    entry.write_bytes(damage)
    assert _open(tmp_path).reidentify(out).text == FULL
    assert p.reidentify(out).text == SHORT  # it knows itself
    _open(tmp_path).pseudonymise(SHORT)
    assert entry.read_bytes() == whole


@pytest.mark.parametrize("damage", DAMAGE)
def test_a_damaged_old_entry_stops_no_new_text(tmp_path, monkeypatch, damage):
    monkeypatch.setattr("nyms.core.FORMS_ON_DISK", 3)
    for i in range(9):
        p = _open(tmp_path)
        assert p.pseudonymise(f"Mette Holm kom {'igen ' * i}nu.").text
        for entry in _entries(tmp_path):
            entry.write_bytes(damage)
    assert len(_entries(tmp_path)) <= 3


class _Broken(dict):
    """A forms store whose every use fails."""

    def _fail(self, *_):
        raise RuntimeError("Mette Holm")

    __getitem__ = __setitem__ = __delitem__ = __len__ = __iter__ = _fail


def test_a_store_that_fails_stops_no_text_and_the_warning_names_none():
    p = Pseudonymiser(store={}, key=b"k" * 32, forms_store=_Broken())
    with pytest.warns(UserWarning, match="could not be kept") as said:
        out = p.pseudonymise(SHORT).text
    assert not any("Holm" in str(w.message) for w in said)
    assert p.reidentify(out).text == SHORT


@pytest.mark.parametrize("how", ["removed", "edited", "corrected"])
def test_forms_of_another_record_are_never_used(tmp_path, how):
    """A record was removed (the mapping put back from a backup), or changed by hand, all of
    it or its original only: the token stands for someone else by now."""
    mapping = tmp_path / "p" / "mapping"
    _open(tmp_path).pseudonymise("Bo Vexholt kom.")
    before = {f.name for f in mapping.iterdir()}
    out = _open(tmp_path).pseudonymise("Mette Holm ringede. Holm gik.").text
    assert out == "[PERSON_2] ringede. [PERSON_2] gik."
    (new,) = [f for f in mapping.iterdir() if f.name not in before]
    if how != "removed":
        record = new.read_text("utf-8")
        assert "Mette Holm" in record and "mette holm" in record
        record = record.replace("Mette Holm", "Lars Quorndahl")
        if how == "edited":
            record = record.replace("mette holm", "lars quorndahl")
        new.write_text(record, "utf-8")
    else:
        new.unlink()
        _open(tmp_path).pseudonymise("Lars Quorndahl er ny.")
    back = _open(tmp_path).reidentify(out).text
    assert back == "Lars Quorndahl ringede. Lars Quorndahl gik."


def test_a_name_that_lost_its_genitive_keeps_the_forms_of_earlier_texts(tmp_path):
    text = "Lars Vexholts hus. Lars\nVexholts bil."
    out = _open(tmp_path).pseudonymise(text).text
    _open(tmp_path).pseudonymise("Lars Vexholt gik.")
    assert _open(tmp_path).reidentify(out).text == text


@pytest.mark.parametrize("first", ["dry", "kept"])
def test_a_collision_seen_in_memory_only_counts(tmp_path, first):
    from nyms.text import _dry

    p = _open(tmp_path)
    p.pseudonymise("Mette Holm.")
    runs = [(_dry(p)[0], FULL), (p, SHORT)]
    for q, text in runs if first == "dry" else runs[::-1]:
        out = q.pseudonymise(text).text
    assert p.reidentify(out).text == FULL


@pytest.mark.parametrize("end", ["", "\r\n"])
def test_a_value_over_two_lines_gets_one_line_end(tmp_path, end):
    out = _open(tmp_path).pseudonymise("Mette\r\nHolm kom. Holm gik.").text
    assert _open(tmp_path).reidentify(out + end).text == f"Mette\r\nHolm kom. Holm gik.{end}"


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A project of :mod:`nyms.text`, and what opens it as another process would."""
    from nyms import text

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(text, "_cache", {})
    return lambda: text._cache.clear()


def test_the_texts_of_a_batch_come_back_as_written(project):
    from nyms.text import pseudonymise_texts, reidentify_text

    texts = [SHORT, "Hej.", "Lars Vexholt\r\nog Mette\r\nHolm.\r\nVexholt gik.\r\n", FULL + " Tak."]
    outs = pseudonymise_texts(texts, project="b")
    project()
    assert [reidentify_text(o, project="b") for o in outs] == texts


def test_two_texts_of_a_batch_and_one_alone_with_one_output(project):
    from nyms.text import pseudonymise_text, pseudonymise_texts, reidentify_text

    (one, _) = pseudonymise_texts([FULL, "Tak."], project="b")
    project()
    assert pseudonymise_text(SHORT, project="b") == one
    project()
    assert reidentify_text(one, project="b") == FULL


def test_a_batch_with_a_token_in_a_text(project):
    from nyms.text import pseudonymise_texts, reidentify_text

    texts = [SHORT, "[PERSON_1] skrev.", SHORT + " Tak."]
    outs = pseudonymise_texts(texts, project="b")
    project()
    back = [reidentify_text(o, project="b") for o in outs]
    assert back == [SHORT, "Mette Holm skrev.", SHORT + " Tak."]


@pytest.mark.parametrize("text", ["Mette\nHolm\n", "METTE HOLM"])
def test_a_token_alone_is_the_stored_original(project, text):
    from nyms.text import pseudonymise_text, pseudonymise_texts, reidentify_text

    (cell,) = pseudonymise_texts(["Mette Holm"], project="b", as_type="PERSON")
    assert pseudonymise_text(text, project="b").strip() == cell
    project()
    assert reidentify_text(cell, project="b") == "Mette Holm"


def test_a_dry_batch_writes_nothing(project, tmp_path):
    from nyms.text import pseudonymise_text, pseudonymise_texts

    pseudonymise_text("Mette Holm kom.", project="b")
    before = {f: f.stat().st_mtime_ns for f in tmp_path.rglob("*") if f.is_file()}
    pseudonymise_texts([SHORT, FULL + " Tak."], project="b", learn=False)
    assert {f: f.stat().st_mtime_ns for f in tmp_path.rglob("*") if f.is_file()} == before


def test_a_batch_takes_time_in_step_with_its_texts(project):
    """Each text looks at its own values only, not at those of the whole batch."""
    p = Pseudonymiser(store={}, key=b"k" * 32)
    seen = []
    spelled = p._surface_forms
    p._surface_forms = lambda values, **kw: seen.append(len(values)) or spelled(values, **kw)
    texts = [f"{SHORT} {i} gange." for i in range(50)]
    result = p.pseudonymise("\n~\n".join(texts), parts_at="\n~\n")
    p.keep_forms_of_parts(result, texts, result.text.split("\n~\n"))
    assert seen == [2] * 50


def test_an_entry_with_no_forms_belongs_to_its_records_too(tmp_path):
    out = _open(tmp_path).pseudonymise(FULL).text
    for record in (tmp_path / "p" / "mapping").iterdir():
        record.unlink()
    text = "Lars Quorndahl kom. Quorndahl gik."
    assert _open(tmp_path).pseudonymise(text).text == out
    assert _open(tmp_path).reidentify(out).text == text


def test_a_live_object_uses_no_forms_of_another_record():
    store = {}
    p = Pseudonymiser(store=store, key=b"k" * 32)
    out = p.pseudonymise(SHORT).text
    (record,) = store.values()
    store.clear()
    p.pseudonymise("Lars Quorndahl er ny.")
    assert record and p.reidentify(out).text == "Lars Quorndahl kom. Lars Quorndahl gik."


def test_a_text_that_comes_again_is_new_again(tmp_path):
    p = _open(tmp_path)
    p.pseudonymise(SHORT)
    (first,) = _entries(tmp_path)
    os.utime(first, ns=(1, 1))
    p.pseudonymise(SHORT)
    assert first.stat().st_mtime_ns > 1


@pytest.mark.parametrize(
    "text",
    [
        "Lars Vexholts hus er stort.",
        "Mette Vexholt kom.\r\r\nMette\r\nVexholt gik.\r\r\n",
    ],
)
def test_a_text_comes_back_after_a_later_one(tmp_path, text):
    out = _open(tmp_path).pseudonymise(text).text
    _open(tmp_path).pseudonymise("Lars Vexholt gik.")
    assert _open(tmp_path).reidentify(out).text == text


def test_the_file_names_of_an_encrypted_project_say_nothing(tmp_path):
    pytest.importorskip("cryptography")
    from hashlib import sha256

    out = _open(tmp_path, encrypt=True).pseudonymise(SHORT).text
    (entry,) = _entries(tmp_path)
    assert entry.stem != sha256(out.encode()).hexdigest()


def test_the_result_shows_no_forms():
    result = Pseudonymiser(store={}, key=b"k" * 32).pseudonymise(SHORT)
    assert result.spelled and "spelled" not in repr(result)


def test_a_folder_that_was_open_to_others_is_closed(tmp_path):
    if os.name != "posix":
        pytest.skip("modes are POSIX's")
    folder = tmp_path / "p" / "written"
    folder.mkdir(parents=True)
    folder.chmod(0o777)
    _open(tmp_path).pseudonymise(TEXT)
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700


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


def test_a_live_object_whose_mapping_was_replaced_keeps_the_new_texts_forms():
    store = {}
    p = Pseudonymiser(store=store, key=b"k" * 32)
    out = p.pseudonymise(SHORT).text
    store.clear()
    text = "Lars Quorndahl kom. Quorndahl gik."
    assert p.pseudonymise(text).text == out
    assert p.reidentify(out).text == text


def test_parts_that_do_not_line_up_are_not_noted():
    p = Pseudonymiser(store={}, key=b"k" * 32)
    result = p.pseudonymise(f"{SHORT}|{SHORT} Tak.", parts_at="|")
    first, second = result.text.split("|")
    p.keep_forms_of_parts(result, [SHORT + " Tak."], [second])
    assert p.reidentify(second).text == FULL + " Tak."


def test_a_record_corrected_after_it_lost_its_genitive(tmp_path):
    out = _open(tmp_path).pseudonymise("Hr. Lars Vexholts bil. LARS VEXHOLTS hus.").text
    _open(tmp_path).pseudonymise("Lars Vexholt kom.")
    (record,) = [
        f for f in (tmp_path / "p" / "mapping").iterdir() if "Lars Vexholt" in f.read_text("utf-8")
    ]
    kept = json.loads(record.read_text("utf-8"))
    assert kept["original"] == "Lars Vexholt" and kept["formerly"]
    kept.update(original="Zed Quorndahl", normalised="zed quorndahl")
    record.write_text(json.dumps(kept), "utf-8")
    assert "exholt" not in _open(tmp_path).reidentify(out).text.casefold()


def test_a_text_that_comes_again_is_the_newest_in_a_dict_too():
    forms = {}
    p = Pseudonymiser(store={}, forms_store=forms, key=b"k" * 32)
    for text in (SHORT, FULL + " Tak.", SHORT):
        p.pseudonymise(text)
    assert len(forms) == 2 and list(forms.values())[-1]["forms"]


def test_a_forms_store_of_your_own_is_not_silently_plain(tmp_path):
    pytest.importorskip("cryptography")
    with pytest.raises(ValueError, match="forms_store"):
        Pseudonymiser("p", rootdir=tmp_path, encrypt=True, forms_store={}, key=b"k" * 32)


KNOWN = "Mette Holm skrev til Jonas Bach."


@pytest.mark.parametrize("policy", ["default", "strict", "narrative"])
@pytest.mark.parametrize(
    "text",
    ["Holm ringede. Bach svarede.", "Hr. Holms brev.\nBACH svarede.", "Kære Mette, hils Jonas."],
)
def test_a_text_with_a_surname_alone_comes_back_as_it_was(tmp_path, policy, text):
    policy = getattr(Policy, policy)()
    _open(tmp_path, policy=policy).pseudonymise(KNOWN)
    p = _open(tmp_path, policy=policy)
    out = p.pseudonymise(text).text
    assert p.reidentify(out).text == text
    assert _open(tmp_path, policy=policy).reidentify(out).text == text


@pytest.mark.parametrize("texts", [("Mette Holm kom.", "Holm kom."), ("Holm kom.", "Mette Holm kom.")])
def test_two_texts_with_one_output_both_get_the_stored_original(tmp_path, texts):
    _open(tmp_path).pseudonymise(KNOWN)
    first, second = (_open(tmp_path).pseudonymise(t).text for t in texts)
    assert first == second
    assert _open(tmp_path).reidentify(first).text == "Mette Holm kom."


def test_an_answer_with_a_surname_that_stood_alone_gets_the_full_name(tmp_path):
    p = _open(tmp_path)
    p.pseudonymise(KNOWN)
    out = p.pseudonymise("Holm ringede.").text
    assert p.reidentify("Svar: " + out).text == "Svar: Mette Holm ringede."


def test_a_batch_of_texts_with_surnames_alone(project):
    from nyms.text import pseudonymise_texts, reidentify_text

    texts = [KNOWN, "Holm ringede.", "Bach svarede Holm."]
    outs = pseudonymise_texts(texts, project="b")
    project()
    assert [reidentify_text(o, project="b") for o in outs] == texts


def test_a_text_dropped_from_the_project_still_counts_as_a_clash(tmp_path, monkeypatch):
    monkeypatch.setattr("nyms.core.FORMS_ON_DISK", 5)
    out = _open(tmp_path).pseudonymise("Mette Holm kom.").text
    p = _open(tmp_path)
    for i in range(30):
        p.pseudonymise(f"Jonas Bach nr. {i} kom.")
    assert len(_entries(tmp_path)) <= 6
    assert _open(tmp_path).pseudonymise("Holm kom.").text == out
    assert _open(tmp_path).reidentify(out).text == "Mette Holm kom."
    text = "Holm gik."  # one that no other text gave
    assert _open(tmp_path).reidentify(_open(tmp_path).pseudonymise(text).text).text == text


@pytest.mark.parametrize("damage", ["{", "stale"])
def test_an_entry_that_cannot_be_read_counts_as_a_clash(tmp_path, damage):
    out = _open(tmp_path).pseudonymise("Mette Holm kom.").text
    (entry,) = _entries(tmp_path)
    if damage == "stale":
        kept = json.loads(entry.read_text("utf-8"))
        kept["of"] = {sur: "0" * 16 for sur in kept["of"]}
        damage = json.dumps(kept)
    entry.write_text(damage, "utf-8")
    _open(tmp_path).pseudonymise("Holm kom.")
    assert _open(tmp_path).reidentify(out).text == "Mette Holm kom."


class _Failing(dict):
    """A forms store that fails to read or to write."""

    def __init__(self, fails):
        super().__init__()
        self.fails = fails

    def __getitem__(self, key):
        if self.fails == "read":
            raise OSError("no")
        return super().__getitem__(key)

    def __setitem__(self, key, value):
        if self.fails == "write":
            raise OSError("no")
        super().__setitem__(key, value)


@pytest.mark.filterwarnings("ignore:how this text")
@pytest.mark.parametrize("fails", ["read", "write"])
def test_with_a_store_that_fails_a_surname_alone_gets_the_full_name(fails):
    p = Pseudonymiser(store={}, forms_store=_Failing(fails), key=b"k" * 32)
    p.pseudonymise(KNOWN)
    out = p.pseudonymise("Holm ringede.").text
    assert p.reidentify(out).text == "Mette Holm ringede."


@pytest.mark.parametrize("text", ["Holm.", "Holm", "- Holm!"])
def test_an_answer_of_a_token_and_marks_gets_the_full_name(tmp_path, text):
    p = _open(tmp_path)
    p.pseudonymise(KNOWN)
    out = p.pseudonymise(text).text
    assert p.reidentify(out).text == text.replace("Holm", "Mette Holm")
    assert _open(tmp_path).reidentify(out).text == text.replace("Holm", "Mette Holm")


def test_a_folder_comes_back_by_its_manifest(tmp_path):
    from shutil import move

    from nyms.tree import pseudonymise_tree, reidentify_tree

    source, out, back = tmp_path / "in", tmp_path / "out", tmp_path / "back"
    source.mkdir()
    (source / "a.txt").write_text("Mette Holm kom.\n", "utf-8")
    (source / "b.txt").write_text("Holm gik.\n", "utf-8")
    pseudonymise_tree(source, out, pseudonymiser=_open(tmp_path))
    move(tmp_path / "p" / "written", tmp_path / "gone")
    _open(tmp_path).pseudonymise("Holm kom.\n")
    reidentify_tree(out, back, pseudonymiser=_open(tmp_path))
    assert (back / "a.txt").read_text("utf-8") == "Mette Holm kom.\n"
    assert (back / "b.txt").read_text("utf-8") == "Holm gik.\n"


@pytest.mark.parametrize("live", [True, False])
@pytest.mark.parametrize(
    "texts",
    [
        ("Mette Holm kom. Holm ringede til Jonas Bach.", "Mette Holm kom. Holm ringede til Bach."),
        ("METTE HOLM kom til Jonas Bach.", "METTE HOLM kom til Bach."),
    ],
)
@pytest.mark.parametrize("turn", [1, -1])
def test_a_clash_over_one_name_leaves_the_others_as_written(tmp_path, texts, turn, live):
    p = _open(tmp_path)
    p.pseudonymise(KNOWN)
    outs = {(p if live else _open(tmp_path)).pseudonymise(t).text for t in texts[::turn]}
    (out,) = outs
    for each in (p, _open(tmp_path)):
        assert each.reidentify(out).text == texts[0]


def test_an_entry_without_a_name_alone_is_as_it_was(tmp_path):
    """The release before can read it."""
    _open(tmp_path).pseudonymise(SHORT)
    (entry,) = _entries(tmp_path)
    assert json.loads(entry.read_text("utf-8")).keys() == {"forms", "of"}


@pytest.mark.parametrize("text", ["Holms", "Holms.", "HOLM'S"])
def test_a_genitive_alone_is_a_token_and_marks_too(tmp_path, text):
    p = _open(tmp_path)
    p.pseudonymise(KNOWN)
    assert p.reidentify(p.pseudonymise(text).text).text.startswith("Mette Holm")


def _dropped_file(tmp_path):
    (found,) = [f for f in _entries(tmp_path) if "dropped" in json.loads(f.read_text("utf-8"))]
    return found


def test_the_list_of_dropped_texts_stays_and_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr("nyms.core.FORMS_ON_DISK", 4)
    monkeypatch.setattr("nyms.core.FORMS_DROPPED", 10)
    p = _open(tmp_path)
    for i in range(24):
        p.pseudonymise(f"Jonas Bach nr. {i} kom.")
        for f in _entries(tmp_path):
            if "dropped" in json.loads(f.read_text("utf-8")):
                os.utime(f, ns=(1, 1))  # as old as can be, and still not dropped itself
    assert len(_entries(tmp_path)) <= 4
    dropped = json.loads(_dropped_file(tmp_path).read_text("utf-8"))["dropped"]
    assert len(dropped) == len(set(dropped)) == 10


@pytest.mark.parametrize("damage", ["{", "{}", "null", '{"dropped": 7}'])
@pytest.mark.parametrize("which", ["entry", "dropped"])
def test_what_is_damaged_counts_as_a_clash(tmp_path, monkeypatch, damage, which):
    monkeypatch.setattr("nyms.core.FORMS_ON_DISK", 4)
    p = _open(tmp_path)
    p.pseudonymise("Mette Holm kom.")
    if which == "entry":
        (found,) = _entries(tmp_path)
    else:
        for i in range(6):
            p.pseudonymise(f"Jonas Bach nr. {i} kom.")
        found = _dropped_file(tmp_path)
    found.write_text(damage, "utf-8")
    out = _open(tmp_path).pseudonymise("Holm kom.").text
    assert _open(tmp_path).reidentify(out).text == "Mette Holm kom."


def test_a_surname_alone_twice_is_still_one_that_stood_alone(tmp_path):
    """So a text the project does not know of gets no short form, once the entry is gone."""
    p = _open(tmp_path)
    p.pseudonymise(KNOWN)
    before = set(_entries(tmp_path))
    out = [p.pseudonymise("Holm ringede.").text for _ in range(2)][0]
    (entry,) = set(_entries(tmp_path)) - before
    assert json.loads(entry.read_text("utf-8"))["alone"]
    assert p.reidentify(out).text == "Holm ringede."
    entry.rename(tmp_path / "gone.json")
    assert p.reidentify(out).text == "Mette Holm ringede."


@pytest.mark.filterwarnings("ignore:how this text")
def test_a_failed_write_forgets_no_clash(tmp_path, monkeypatch):
    from nyms.mapping import LocalFormsStore

    out = _open(tmp_path).pseudonymise("Mette Holm kom.").text

    def full_disk(self, key, value):
        raise OSError("no space")

    with monkeypatch.context() as m:
        m.setattr(LocalFormsStore, "__setitem__", full_disk)
        _open(tmp_path).pseudonymise("Mette Holm kom.")
    _open(tmp_path).pseudonymise("Holm kom.")
    assert _open(tmp_path).reidentify(out).text == "Mette Holm kom."


@pytest.mark.filterwarnings("ignore:how this text")
@pytest.mark.parametrize("how", ["damaged", "unreadable once"])
def test_a_lost_list_of_dropped_texts_is_still_lost_after_the_next(
    tmp_path, monkeypatch, how
):
    monkeypatch.setattr("nyms.core.FORMS_ON_DISK", 4)
    p = _open(tmp_path)
    out = p.pseudonymise("Mette Holm kom.").text
    for i in range(6):
        p.pseudonymise(f"Jonas Bach nr. {i} kom.")
    if how == "damaged":
        _dropped_file(tmp_path).write_text("{", "utf-8")
    else:
        read = Pseudonymiser._dropped

        def fails(self):
            raise OSError("no")

        monkeypatch.setattr(Pseudonymiser, "_dropped", fails)
        p.pseudonymise("Jonas Bach gik.")
        monkeypatch.setattr(Pseudonymiser, "_dropped", read)
    for i in range(6):
        p.pseudonymise(f"Jonas Bach gik {i} gange.")
    assert len(_entries(tmp_path)) <= 4
    _open(tmp_path).pseudonymise("Holm kom.")
    assert _open(tmp_path).reidentify(out).text == "Mette Holm kom."
