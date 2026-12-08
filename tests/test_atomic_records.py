"""A reader in another process must never see a half-written record."""

import os
import sys
import threading
import time

import pytest

from nyms.keys import resolve_key
from nyms.mapping import local_mapping_store


def test_a_rewritten_record_is_never_seen_half_written(tmp_path):
    store = local_mapping_store("p", rootdir=tmp_path)
    store["[PERSON_1]"] = {"original": "x" * 200_000}
    failures, done = [], threading.Event()

    def read():
        while not done.is_set():
            try:
                assert len(store["[PERSON_1]"]["original"]) == 200_000
            except Exception as e:  # a truncated file does not parse
                failures.append(type(e).__name__)
                return
            time.sleep(0.001)  # Windows cannot swap a file that is always open

    reader = threading.Thread(target=read)
    reader.start()
    for _ in range(200):
        store["[PERSON_1]"] = {"original": "y" * 200_000}
    done.set()
    reader.join()
    assert not failures and list(store) == ["[PERSON_1]"]
    if sys.platform != "win32":
        (record,) = (tmp_path / "p" / "mapping").iterdir()
        assert os.stat(record).st_mode & 0o777 == 0o600


def test_a_key_appears_whole_and_the_first_one_stays(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(8) as pool:
        keys = set(
            pool.map(
                lambda _: resolve_key("p", key_dir=tmp_path, env_var=None), range(64)
            )
        )
    assert len(keys) == 1 and len(keys.pop()) == 32
    assert [f.name for f in tmp_path.iterdir()] == ["p.key"]


@pytest.mark.parametrize("name, kw", [("p.key", {}), ("p.salt", {"passphrase": "x"})])
def test_a_damaged_key_or_salt_file_is_refused(tmp_path, name, kw):
    (tmp_path / name).write_bytes(b"")
    with pytest.raises(ValueError, match="damaged"):
        resolve_key("p", key_dir=tmp_path, env_var=None, **kw)
