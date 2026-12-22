"""A reader in another process must never see a half-written record."""

import os
import sys
import threading
import time

import pytest

from nyms.errors import DamagedRecordWarning
from nyms.keys import resolve_key
from nyms.mapping import MappingStore, _safe_id, local_mapping_store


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


def _damaged_store(tmp_path, codec=None):
    store = local_mapping_store("p", rootdir=tmp_path, codec=codec)
    m = MappingStore(store)
    for name in ("Hans Jensen", "Anne Holm", "Bo Dahl"):
        m.resolve("PERSON", name)
    (path,) = [
        f
        for f in (tmp_path / "p" / "mapping").iterdir()
        if f.name == _safe_id("[PERSON_2]")
    ]
    path.write_bytes(path.read_bytes()[:20])
    return path


def test_one_damaged_record_does_not_stop_the_project(tmp_path):
    path = _damaged_store(tmp_path)
    with pytest.warns(DamagedRecordWarning, match=r"\[PERSON_2\]") as caught:
        m = MappingStore(local_mapping_store("p", rootdir=tmp_path))
    assert not any("Holm" in str(w.message) for w in caught)
    assert m.original("[PERSON_1]") == "Hans Jensen" and m.original("[PERSON_2]") is None
    assert sorted(r.surrogate for r in m.records()) == ["[PERSON_1]", "[PERSON_3]"]
    # its surrogate is never given to somebody else, and the file is still there to repair
    assert m.resolve("PERSON", "Else Lund") == ("[PERSON_4]", "")
    assert path.stat().st_size == 20


@pytest.mark.parametrize("wrong_key", [False, True])
def test_a_damaged_encrypted_record_is_not_a_wrong_key(tmp_path, wrong_key):
    pytest.importorskip("cryptography")
    from nyms.mapping import encrypted

    _damaged_store(tmp_path, encrypted(b"k" * 32))
    key = b"x" * 32 if wrong_key else b"k" * 32
    store = local_mapping_store("p", rootdir=tmp_path, codec=encrypted(key))
    if wrong_key:
        with pytest.raises(Exception):
            MappingStore(store)
    else:
        with pytest.warns(DamagedRecordWarning):
            assert MappingStore(store).original("[PERSON_3]") == "Bo Dahl"


def test_a_project_with_a_damaged_record_still_pseudonymises(tmp_path):
    from nyms.core import Pseudonymiser

    _damaged_store(tmp_path)
    with pytest.warns(DamagedRecordWarning):
        p = Pseudonymiser("p", store=local_mapping_store("p", rootdir=tmp_path), key=b"k" * 32)
    text = "Hans Jensen skrev til Bo Dahl."
    assert p.pseudonymise(text).text == "[PERSON_1] skrev til [PERSON_3]."
    assert p.reidentify("[PERSON_1], [PERSON_2]").text == "Hans Jensen, [PERSON_2]"


def test_a_wrong_key_is_never_taken_for_damage_whatever_the_codec_raises(tmp_path):
    from nyms.mapping import StoreError

    def codec(key):
        def decode(data):
            if data[0] != key:
                raise ValueError("MAC check failed")
            return data[1:]

        return (lambda data: bytes([key]) + data), decode

    MappingStore(local_mapping_store("p", rootdir=tmp_path, codec=codec(1))).resolve(
        "PERSON", "Hans Jensen"
    )
    with pytest.raises(StoreError, match="not the key"):
        MappingStore(local_mapping_store("p", rootdir=tmp_path, codec=codec(2)))
