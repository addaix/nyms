"""A reader in another process must never see a half-written record."""

import os
import sys
import threading
import time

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
