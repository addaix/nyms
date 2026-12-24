"""Dates come back right or not at all: the setting that moved them is kept beside the key's
fingerprint, and another one raises. Synthetic text only."""

import json

import pytest

from nyms import Pseudonymiser
from nyms.errors import DeidentificationError
from nyms.policy import Policy

TEXT = "Mødet var den 3. marts 2023, svaret kom 20. marts 2023."
DAYS = Policy.default(actions={"DATE": "shift"})
WEEKS = Policy.default(actions={"DATE": "shift_weeks"})


@pytest.fixture
def project(tmp_path):
    """One project on disk; each call opens it anew, as another run would."""

    def open_(policy=DAYS, key=b"k" * 32, **kwargs):
        return Pseudonymiser("t", rootdir=tmp_path, key=key, policy=policy, **kwargs)

    open_.setting = lambda: next(tmp_path.rglob("date-shift.setting.json"), None)
    open_.check = lambda: next(tmp_path.rglob("date-shift.check"))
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
    said = str(e.value)
    assert "'shift_weeks'" in said and "400" in said
    assert "'shift'" in said and "200" in said


def test_one_object_whose_setting_changes_raises_too(project):
    p = project()
    p.pseudonymise(TEXT)
    p.max_shift_days = 200
    with pytest.raises(DeidentificationError, match="max_shift_days"):
        p.pseudonymise(TEXT)


def test_a_project_written_before_the_setting_was_kept_still_reads(project):
    out = project().pseudonymise(TEXT).text
    project.setting().unlink()  # as the versions before left it: the fingerprint alone
    assert project().reidentify(out).text == TEXT
    assert project.setting() is None  # reading proves nothing about what moved them
    project().pseudonymise(TEXT)  # the next move writes it down
    with pytest.raises(DeidentificationError, match="max_shift_days"):
        project(WEEKS).reidentify(out)


def test_the_fingerprint_file_is_as_earlier_versions_read_it(project):
    import hashlib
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


@pytest.mark.parametrize("damaged", ["", "{", "[]", '{"action": "shift"}'])
def test_a_damaged_setting_file_raises(project, damaged):
    project().pseudonymise(TEXT)
    project.setting().write_text(damaged, "utf-8")
    with pytest.raises(DeidentificationError, match="date-shift.setting.json"):
        project().pseudonymise(TEXT)


def test_scopes_of_one_project_share_the_setting(project):
    a = project(quasi_scope="a").pseudonymise(TEXT).text
    b = project(quasi_scope="b").pseudonymise(TEXT).text
    assert project(quasi_scope="a").reidentify(a).text == TEXT
    assert project(quasi_scope="b").reidentify(b).text == TEXT
    assert json.loads(project.setting().read_text("utf-8")) == {
        "action": "shift",
        "max_shift_days": 400,
    }
