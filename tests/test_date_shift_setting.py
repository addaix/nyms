"""The setting that moved the dates of a project is kept beside the key's fingerprint, and
another one raises instead of moving them back wrong. Synthetic text only."""

import hashlib
import json
import os
import threading
import warnings
from concurrent.futures import ThreadPoolExecutor

import pytest

from nyms import Pseudonymiser
from nyms.errors import DateSettingWarning, DeidentificationError
from nyms.policy import Policy

TEXT = "Mødet var den 3. marts 2023, svaret kom 20. marts 2023."
DAYS = Policy.default(actions={"DATE": "shift"})
WEEKS = Policy.default(actions={"DATE": "shift_weeks"})
ROOT_KEY = hashlib.sha256(b"an invented root key").hexdigest()


@pytest.fixture
def project(tmp_path):
    """One project on disk; each call opens it anew, as another run would."""

    def open_(policy=DAYS, key=b"k" * 32, project="t", **kwargs):
        return Pseudonymiser(
            project, rootdir=tmp_path, key=key, policy=policy, **kwargs
        )

    open_.root = tmp_path

    open_.setting = lambda: next(tmp_path.rglob("date-shift.setting.json"), None)
    open_.check = lambda: next(tmp_path.rglob("date-shift.check"), None)
    return open_


@pytest.mark.parametrize(
    "first, then",
    [
        ({"policy": DAYS}, {"policy": WEEKS}),
        ({"policy": WEEKS}, {"policy": DAYS}),
        ({"max_shift_days": 400}, {"max_shift_days": 200}),
        (
            {"policy": WEEKS, "max_shift_days": 400},
            {"policy": WEEKS, "max_shift_days": 200},
        ),
    ],
)
def test_another_setting_raises_both_ways(project, first, then):
    out = project(**first).pseudonymise(TEXT).text
    with pytest.raises(DeidentificationError, match="max_shift_days"):
        project(**then).reidentify(out)
    with pytest.raises(DeidentificationError, match="max_shift_days"):
        project(**then).pseudonymise(TEXT)
    assert project(**first).reidentify(out).text == TEXT


def test_the_message_names_both_settings(project):
    project(WEEKS, max_shift_days=400).pseudonymise(TEXT)
    with pytest.raises(DeidentificationError) as e:
        project(DAYS, max_shift_days=200).pseudonymise(TEXT)
    assert (
        "moved with the action 'shift_weeks' and max_shift_days=400, "
        "not with 'shift' and max_shift_days=200" in str(e.value)
    )


def test_one_object_whose_setting_changes_raises_too(project):
    p = project()
    p.pseudonymise(TEXT)
    p.max_shift_days = 200
    with pytest.raises(DeidentificationError, match="max_shift_days"):
        p.pseudonymise(TEXT)
    p.max_shift_days, p.policy = 400, WEEKS
    with pytest.raises(DeidentificationError, match="max_shift_days"):
        p.pseudonymise(TEXT)
    p.quasi_scope = "another"
    p.pseudonymise(TEXT)
    assert len(json.loads(project.setting().read_text("utf-8"))["scopes"]) == 2


@pytest.fixture
def old_project(project):
    """``(project, a text of it)`` as a version that kept no setting left them."""
    out = project(WEEKS).pseudonymise(TEXT).text
    project.setting().unlink()
    return project, out


def test_a_project_written_before_the_setting_was_kept_still_reads(old_project):
    project, out = old_project
    assert project(WEEKS).reidentify(out).text == TEXT
    assert project.setting() is None  # reading proves nothing about what moved them


def test_its_next_move_writes_the_setting_and_the_old_texts_still_read(old_project):
    project, out = old_project
    new = project(DAYS).pseudonymise(TEXT).text
    with pytest.raises(DeidentificationError, match="max_shift_days"):
        project(WEEKS).pseudonymise(TEXT)
    with pytest.warns(DateSettingWarning, match="max_shift_days"):
        assert project(WEEKS).reidentify(out).text == TEXT
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert project(DAYS).reidentify(new).text == TEXT


def test_an_object_that_read_an_old_project_writes_the_setting_when_it_moves(
    old_project,
):
    project, out = old_project
    p = project(WEEKS)
    p.reidentify(out)
    p.pseudonymise(TEXT)
    assert project.setting() is not None


@pytest.mark.parametrize("day", ["", " den 3. marts", " 31.02.2023"])
def test_a_text_where_no_date_moves_needs_no_setting(project, day):
    """A day without a year, or one that is none, stays or is replaced; it never moves."""
    project(WEEKS).pseudonymise(f"Rasmus Jensen ringede{day}.")
    assert project.setting() is None
    project(DAYS).pseudonymise(TEXT)
    back = project(WEEKS).reidentify(f"[PERSON_1] ringede{day}.")
    assert back.text == f"Rasmus Jensen ringede{day}."


def test_reading_back_first_writes_nothing(project):
    project(WEEKS).reidentify("Et svar fra 3. marts 2023.")
    assert project.check() is None and project.setting() is None
    out = project(DAYS).pseudonymise(TEXT).text
    with pytest.raises(DeidentificationError, match="max_shift_days"):
        project(WEEKS).reidentify(out)


def test_a_warning_does_not_let_the_object_move_dates_with_that_setting(old_project):
    project, out = old_project
    project(DAYS).pseudonymise(TEXT)
    p = project(WEEKS)
    with pytest.warns(DateSettingWarning):
        p.reidentify(out)
    with pytest.raises(DeidentificationError, match="max_shift_days"):
        p.pseudonymise(TEXT)


def test_a_project_that_cannot_be_written_still_moves_as_before(project):
    out = project().pseudonymise(TEXT).text
    folder = project.setting().parent
    folder.chmod(0o500)
    try:
        if os.access(folder, os.W_OK):
            pytest.skip("this user writes anywhere")
        assert project().pseudonymise(TEXT).text == out
    finally:
        folder.chmod(0o700)


def test_a_known_setting_takes_no_lock(project):
    out = project().pseudonymise(TEXT).text
    p = project()
    p.mapping._lock = None  # entering it would raise
    assert p.reidentify(out).text == TEXT
    assert p._date_offset("shift") == project()._date_offset("shift")


def test_a_setting_that_moves_dates_by_the_same_days_is_no_other_one(project):
    out = project(WEEKS, max_shift_days=400).pseudonymise(TEXT).text
    assert project(WEEKS, max_shift_days=402).reidentify(out).text == TEXT


def test_two_first_moves_at_the_same_time_keep_one_setting(project, monkeypatch):
    from nyms import core

    both, offset = threading.Barrier(2, timeout=10), core.date_offset
    waited = threading.local()

    def at_once(*args, **kwargs):  # neither goes on before both are about to look
        if not getattr(waited, "done", False):
            waited.done = True
            both.wait()
        return offset(*args, **kwargs)

    monkeypatch.setattr(core, "date_offset", at_once)

    def move(p):
        try:
            return p.pseudonymise(TEXT).text
        except DeidentificationError:
            return None

    with ThreadPoolExecutor(2) as pool:
        outs = list(pool.map(move, [project(DAYS), project(WEEKS)]))
    assert sorted(out is None for out in outs) == [False, True]


def test_the_fingerprint_file_is_as_earlier_versions_read_it(project):
    import hmac

    project().pseudonymise(TEXT)
    mark = hmac.new(b"k" * 32, b"nyms date shift check", hashlib.sha256).hexdigest()
    assert project.check().read_text("utf-8").strip() == mark[:16]


def test_another_key_is_still_told_as_the_key(project):
    project().pseudonymise(TEXT)
    with pytest.raises(DeidentificationError, match="another key"):
        project(WEEKS, key=b"q" * 32).pseudonymise(TEXT)


def test_a_setting_that_allows_no_move_is_not_kept(project):
    with pytest.raises(ValueError):
        project(WEEKS, max_shift_days=3).pseudonymise(TEXT)
    out = project().pseudonymise(TEXT).text
    assert project().reidentify(out).text == TEXT


@pytest.mark.parametrize(
    "damaged",
    ["", "{", "[]", "{}", '["shift"]', '["shift", "400"]', '["shift", 0]', "null"],
)
def test_a_damaged_setting_file_raises(project, damaged):
    project().pseudonymise(TEXT)
    if damaged[2:3].isalpha() or damaged == "null":  # what it holds for the one scope
        damaged = (
            project.setting().read_text("utf-8").replace('["shift", 400]', damaged)
        )
    project.setting().write_text(damaged, "utf-8")
    with pytest.raises(DeidentificationError, match="date-shift.setting.json"):
        project().pseudonymise(TEXT)


def test_each_scope_has_its_own_setting(project):
    opened = {
        scope: lambda scope=scope, policy=policy: project(policy, quasi_scope=scope)
        for scope, policy in {"matter-a": DAYS, "matter-b": WEEKS}.items()
    }
    outs = {scope: open_().pseudonymise(TEXT).text for scope, open_ in opened.items()}
    for scope, open_ in opened.items():
        assert open_().reidentify(outs[scope]).text == TEXT
    with pytest.raises(DeidentificationError, match="max_shift_days"):
        project(DAYS, quasi_scope="matter-b").pseudonymise(TEXT)
    # the name of a scope may say whose case it is: it cannot be guessed without the key
    kept = project.setting().read_text("utf-8")
    assert "matter" not in kept
    elsewhere = project(key=b"q" * 32, project="other", quasi_scope="matter-a")
    elsewhere.pseudonymise(TEXT)
    files = {f for f in project.root.rglob("date-shift.setting.json")}
    scopes = [set(json.loads(f.read_text("utf-8"))["scopes"]) for f in files]
    assert len(scopes) == 2 and not set.intersection(*scopes)
    assert sorted(json.loads(kept)["scopes"].values()) == [
        ["shift", 400],
        ["shift_weeks", 400],
    ]


@pytest.mark.parametrize(
    "policy",
    [Policy.default(), Policy.strict(), Policy.default(actions={"DATE": "month"})],
)
def test_a_policy_that_moves_no_date_back_says_so(project, policy):
    out = project(WEEKS).pseudonymise(TEXT).text
    with pytest.warns(DateSettingWarning, match="'shift_weeks' and max_shift_days=400"):
        assert project(policy).reidentify(out).text == out
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # no date in the text, so nothing to say
        project(policy).reidentify("Svaret kom.")


def test_a_policy_that_moves_no_date_says_nothing_where_none_was_moved(project):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        p = project(Policy.default())
        assert p.reidentify(p.pseudonymise(TEXT).text).text == TEXT


def test_a_damaged_setting_stops_no_policy_that_moves_no_date(project):
    out = project().pseudonymise(TEXT).text
    project.setting().write_text("{", "utf-8")
    with pytest.warns(DateSettingWarning):
        assert project(Policy.default()).reidentify(out).text == out


@pytest.mark.parametrize("policy", [DAYS, Policy.default()])
def test_a_scope_that_moved_nothing_says_so(project, policy):
    out = project(quasi_scope="matter-a").pseudonymise(TEXT).text
    with pytest.warns(DateSettingWarning, match="quasi_scope") as said:
        project(policy, quasi_scope="matter-b").reidentify(out)
    assert not any("matter-a" in str(w.message) for w in said)


def test_one_object_that_goes_on_in_another_scope_keeps_its_setting(project):
    out = project(WEEKS, quasi_scope="matter-b").pseudonymise(TEXT).text
    p = project(DAYS, quasi_scope="matter-a")
    p.pseudonymise(TEXT)
    p.quasi_scope = "matter-b"
    with pytest.raises(DeidentificationError, match="max_shift_days"):
        p.pseudonymise(TEXT)
    with pytest.raises(DeidentificationError, match="max_shift_days"):
        p.reidentify(out)


@pytest.fixture
def full_disk(monkeypatch):
    """``full_disk(name)``: the file of that name cannot be written, others can."""
    from dol import atomic

    write = atomic.atomic_write

    def fill(name):
        def fails(path, *args, **kwargs):
            if str(path).endswith(name):
                raise OSError(28, "No space left on device")
            return write(path, *args, **kwargs)

        monkeypatch.setattr(atomic, "atomic_write", fails)

    fill.free = lambda: monkeypatch.setattr(atomic, "atomic_write", write)
    return fill


def test_a_first_move_that_cannot_be_kept_leaves_nothing(project, full_disk):
    p = project()
    full_disk("date-shift.setting.json")
    with pytest.raises(
        DeidentificationError, match="date-shift.setting.json.*No space"
    ):
        p.pseudonymise(TEXT)
    assert project.check() is None and project.setting() is None
    full_disk.free()
    out = p.pseudonymise(TEXT).text
    assert project.check() is not None
    with pytest.raises(DeidentificationError, match="max_shift_days"):
        project(WEEKS).reidentify(out)


def test_a_project_of_an_earlier_version_that_cannot_be_written(old_project, full_disk):
    project, out = old_project
    full_disk("date-shift.setting.json")
    with pytest.raises(DeidentificationError, match="date-shift.setting.json"):
        project(WEEKS).pseudonymise(TEXT)
    assert project.check() is not None  # it was there before
    assert project(WEEKS).reidentify(out).text == TEXT


def test_an_unreadable_fingerprint_is_told_as_itself(project):
    out = project().pseudonymise(TEXT).text
    project.check().write_bytes(b"\xff\xfe\x00")
    for use in (
        lambda: project().pseudonymise(TEXT),
        lambda: project().reidentify(out),
    ):
        with pytest.raises(DeidentificationError, match="date-shift.check") as e:
            use()
        assert "setting.json" not in str(e.value)


def test_a_first_move_whose_fingerprint_cannot_be_written_is_made_later(
    project, full_disk
):
    full_disk("date-shift.check")
    with pytest.raises(DeidentificationError, match="date-shift.check.*No space"):
        project().pseudonymise(TEXT)
    full_disk.free()
    out = project().pseudonymise(TEXT).text
    assert project.check() is not None
    with pytest.raises(DeidentificationError, match="another key"):
        project(key=b"q" * 32).reidentify(out)
    with pytest.raises(
        DeidentificationError, match="max_shift_days"
    ):  # none moved before
        project(WEEKS).reidentify(out)


def test_no_fingerprint_is_seen_before_its_setting(project, monkeypatch):
    """One that read the fingerprint alone would keep trusting it, whatever came next."""
    from dol import atomic

    write, order = atomic.atomic_write, []

    def seen(path, *args, **kwargs):
        order.append((str(path).rsplit("-", 1)[-1], project.check() is not None))
        return write(path, *args, **kwargs)

    monkeypatch.setattr(atomic, "atomic_write", seen)
    project().pseudonymise(TEXT)
    dates = [o for o in order if o[0].startswith("shift")]
    assert dates == [("shift.setting.json", False), ("shift.check", False)]


def test_a_fingerprint_that_cannot_be_opened_is_told_as_itself(project, monkeypatch):
    from pathlib import Path

    out = project().pseudonymise(TEXT).text
    read = Path.read_text

    def refuses(path, *args, **kwargs):
        if path.name == "date-shift.check":
            raise PermissionError(13, "Permission denied")
        return read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", refuses)
    with pytest.raises(DeidentificationError, match="date-shift.check.*fingerprint"):
        project().reidentify(out)


def test_a_warning_points_at_the_line_that_asked(old_project):
    project, out = old_project
    project(DAYS).pseudonymise(TEXT)
    for policy, scope in ((Policy.default(), None), (WEEKS, None), (DAYS, "b")):
        kwargs = {} if scope is None else {"quasi_scope": scope}
        with warnings.catch_warnings(record=True) as said:
            warnings.simplefilter("always")
            project(policy, **kwargs).reidentify(out)
        assert [w.filename for w in said] == [__file__] * len(said)
        assert len(said) == (
            scope is None
        )  # moved before the file was made: not known where


@pytest.mark.parametrize("damaged", ["[]", '{"scopes": 3}', '{"scopes": {}}', "null"])
def test_any_damaged_setting_stops_no_policy_that_moves_no_date(project, damaged):
    out = project().pseudonymise(TEXT).text
    project.setting().write_text(damaged, "utf-8")
    with pytest.warns(DateSettingWarning):
        assert project(Policy.default()).reidentify(out).text == out


def test_the_warning_about_another_scope_points_there_too(project):
    out = project(quasi_scope="a").pseudonymise(TEXT).text
    with pytest.warns(DateSettingWarning, match="quasi_scope and key") as said:
        project(quasi_scope="b").reidentify(out)
    assert [w.filename for w in said] == [__file__]


def test_reading_a_setting_without_a_fingerprint_leaves_the_fingerprint_to_the_next_move(
    project, full_disk
):
    full_disk("date-shift.check")
    with pytest.raises(DeidentificationError):
        project().pseudonymise(TEXT)
    full_disk.free()
    p = project()
    p.reidentify("Fristen er 3. marts 2023.")
    out = p.pseudonymise(TEXT).text
    assert project.check() is not None
    with pytest.raises(DeidentificationError, match="another key"):
        project(key=b"q" * 32).pseudonymise(TEXT)
    assert project().reidentify(out).text == TEXT


def test_a_wrong_key_writes_no_setting(old_project):
    project, _ = old_project
    with pytest.raises(DeidentificationError, match="another key"):
        project(key=b"q" * 32).pseudonymise(TEXT)
    assert project.setting() is None


def test_both_files_are_written_under_the_lock(project, monkeypatch):
    from dol import atomic

    p, held, write = project(), [], atomic.atomic_write
    lock, inside = p.mapping._lock, []

    class Lock:
        def __enter__(self):
            lock.__enter__()
            inside.append(True)

        def __exit__(self, *error):
            inside.pop()
            return lock.__exit__(*error)

    def seen(path, *args, **kwargs):
        if "date-shift" in str(path):
            held.append(bool(inside))
        return write(path, *args, **kwargs)

    monkeypatch.setattr(p.mapping, "_lock", Lock())
    monkeypatch.setattr(atomic, "atomic_write", seen)
    p._date_offset("shift")
    assert held == [True, True]


@pytest.fixture
def root_key(monkeypatch, tmp_path):
    """The keys of the command line: from the environment, or files under a scratch folder."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("NYMS_ROOT_KEY", ROOT_KEY)
    monkeypatch.delenv("NYMS_KEY", raising=False)
    return monkeypatch


@pytest.mark.parametrize(
    "setting, command",
    [
        ({"policy": DAYS}, True),
        ({"policy": WEEKS}, False),
        ({"policy": DAYS, "max_shift_days": 200}, False),
        ({"policy": DAYS, "quasi_scope": "b"}, False),
        ({"policy": DAYS, "key": b"k" * 32}, False),
    ],
)
def test_the_command_that_brings_them_back_is_named_where_there_is_one(
    project, root_key, setting, command
):
    out = project(**{"key": None, "project": "case", **setting}).pseudonymise(TEXT).text
    same = {k: v for k, v in setting.items() if k in ("quasi_scope", "key")}
    opened = {"key": None, "project": "case", **same}
    with pytest.warns(DateSettingWarning) as said:
        project(Policy.default(), **opened).reidentify(out)
    told = "nyms configure --project case --policy narrative" in str(said[0].message)
    assert told == command
    if command:
        assert project(Policy.narrative(), **opened).reidentify(out).text == TEXT


def test_reading_with_a_policy_that_moves_no_date_makes_no_key(project, root_key):
    out = project(key=None).pseudonymise(TEXT).text
    root_key.delenv("NYMS_ROOT_KEY")
    root_key.setenv("XDG_CONFIG_HOME", str(project.root / "another-machine"))
    before = {p for p in project.root.rglob("*") if p.is_file()}
    with pytest.warns(DateSettingWarning):
        project(Policy.default(), key=None).reidentify(out)
    project(Policy.default(), key=None).reidentify("Svaret kom.")
    assert {p for p in project.root.rglob("*") if p.is_file()} == before
    root_key.setenv("NYMS_ROOT_KEY", ROOT_KEY)
    assert project(key=None).reidentify(out).text == TEXT


def test_a_setting_that_cannot_be_opened_is_told_as_itself(project, monkeypatch):
    from pathlib import Path

    out = project().pseudonymise(TEXT).text
    read = Path.read_text

    def refuses(path, *args, **kwargs):
        if path.name == "date-shift.setting.json":
            raise PermissionError(13, "Permission denied")
        return read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", refuses)
    with pytest.raises(DeidentificationError, match="date-shift.setting.json"):
        project().reidentify(out)
