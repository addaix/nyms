"""The reversible mapping store: surrogate <-> original, per project, on a ``dol`` store.

A :class:`MappingStore` holds one :class:`Record` per distinct value: entity type, original,
normalised form, surrogate, aliases (other normalised forms that stand for the same value,
such as a surname alone), strategy name and creation time. It is keyed by surrogate (so
re-identification is one lookup) and indexes every normalised form in memory so the same
value gets the same surrogate on every occurrence and in every document of the project.

The backing store is any ``MutableMapping[str, dict]``. The default,
:func:`local_mapping_store`, is ``dol.JsonFiles`` under ``~/.local/share/nyms/<project>/mapping``,
one JSON file per record (file names are a URL-safe encoding of the surrogate, so any
surrogate string is a legal file name on any platform), which a human can inspect and
delete. Encryption at rest is the ``codec`` seam: pass :func:`encrypted` (needs the optional
``cryptography`` dependency) and every value is Fernet-encrypted under the project key before
it hits disk. The project directory carries a ``meta.json`` naming the codec, so opening an
encrypted store without the codec (or the reverse) fails with a clear message.

Normalisation decides what counts as "the same value": digits only for numeric identifiers,
casefolded and whitespace-collapsed for names, lower case for e-mail. The Danish genitive is
handled in :meth:`MappingStore.resolve`: ``Rasmus Jensens`` resolves to ``Rasmus Jensen``'s
surrogate plus the suffix ``s`` when that person is already known, and the facade writes
``[PERSON_1]s``. A first-seen ``...s`` is taken literally; if the base form turns up later,
the record is relinked to it.

>>> from nyms.surrogates import Counter
>>> m = MappingStore({}, strategy=Counter())
>>> m.resolve('PERSON', 'Rasmus Jensen')
('[PERSON_1]', '')
>>> m.resolve('PERSON', 'Rasmus Jensens')
('[PERSON_1]', 's')
>>> m.resolve('CPR', '010190 1234') == m.resolve('CPR', '010190-1234')
True
>>> m.original('[PERSON_1]')
'Rasmus Jensen'
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import threading
import time
import warnings
from collections.abc import Mapping, Iterator, MutableMapping
from dataclasses import dataclass, asdict, field, replace
from functools import partial
from pathlib import Path

from nyms.errors import DamagedRecordWarning
from nyms.lexicon import fold_apostrophes
from nyms.surrogates import Counter, Strategy

_DIGIT_TYPES = frozenset({"CPR", "CVR", "PHONE", "BANK_ACCOUNT"})
_ALNUM_UPPER_TYPES = frozenset({"IBAN", "CASE_ID"})
_LOWER_TYPES = frozenset({"EMAIL", "URL"})
_GENITIVE_SUFFIXES = ("'s", "’s", "s")
_NAME_TYPES = frozenset({"PERSON", "ORG"})


class StoreError(RuntimeError):
    """A mapping store could not be opened the way it was created (codec mismatch)."""


def normalise(entity_type: str, text: str) -> str:
    """The identity of a value for the purpose of "same surrogate".

    >>> normalise('CPR', '010190-1234'), normalise('PERSON', ' Hans   JENSEN '), normalise('EMAIL', 'A@B.dk')
    ('0101901234', 'hans jensen', 'a@b.dk')
    """
    if entity_type in _DIGIT_TYPES:
        return re.sub(r"\D", "", text)
    if entity_type in _ALNUM_UPPER_TYPES:
        return re.sub(r"[^0-9A-Za-z/]", "", text).upper()
    if entity_type in _LOWER_TYPES:
        return text.strip().lower()
    # "O\u2019Brien", as word processors write it, is "O'Brien"
    return fold_apostrophes(_as_spelled(text))


def _as_spelled(text: str) -> str:
    return " ".join(text.casefold().split()).strip(" .,;:")


def canon(surrogate: str) -> str:
    """The loose form of a surrogate used for re-identification and collision checks.

    >>> canon('[ PERSON 1 ]'), canon('Alder  Brook'), canon('##EMAIL_3f9A##')
    ('person_1', 'alder_brook', 'email_3f9a')
    """
    s = surrogate.strip().strip("[]#").strip().casefold()
    return re.sub(r"[\s_\-]+", "_", s).strip("_")


def _formerly(rows) -> tuple[tuple[int, str], ...]:
    """The field as stored, or nothing where it is malformed: a value is still restored."""
    try:
        return tuple((int(n), str(was)) for n, was in rows or ())
    except (TypeError, ValueError):
        return ()


@dataclass(frozen=True)
class Record:
    """One distinct value and its surrogate."""

    surrogate: str
    original: str
    entity_type: str
    normalised: str
    strategy: str = ""
    created: float = 0.0
    aliases: tuple[str, ...] = field(default_factory=tuple)
    #: ``(number, original)`` of each original this one took the place of: the relink's place
    #: among all of the table's (:attr:`MappingStore.relinks`), and what stood here until then
    formerly: tuple[tuple[int, str], ...] = ()

    def to_dict(self) -> dict:
        d = asdict(self)
        d["aliases"] = list(self.aliases)
        d["formerly"] = [list(f) for f in self.formerly]
        if not self.formerly:
            del d["formerly"]
        return d

    def original_at(self, relinks: int) -> str:
        """The original when the table had seen *relinks* relinks."""
        return next(
            (was for n, was in sorted(self.formerly) if n >= relinks), self.original
        )

    @classmethod
    def from_dict(cls, d: dict) -> Record:
        """The record as stored, its normalised forms as :func:`normalise` writes them now
        (a store written before it folded apostrophes has "o\u2019brien")."""
        rec = cls(
            **{
                k: d.get(k, "")
                for k in (
                    "surrogate",
                    "original",
                    "entity_type",
                    "normalised",
                    "strategy",
                )
            },
            created=float(d.get("created", 0.0)),
            aliases=tuple(d.get("aliases", ())),
            formerly=_formerly(d.get("formerly")),
        )
        if "\u2019" not in rec.normalised + "".join(rec.aliases):
            return rec
        return replace(
            rec,
            normalised=fold_apostrophes(rec.normalised),
            aliases=tuple(fold_apostrophes(a) for a in rec.aliases),
        )


_UNSET = object()
#: What reading a record raises when its JSON is cut short or is not a record's (one a
#: codec cannot decode raises :class:`StoreError`).
_BROKEN_RECORD = (ValueError, KeyError, TypeError, AttributeError)


class MappingStore:
    """Records keyed by surrogate, with an in-memory index by ``(entity_type, normalised)``."""

    def __init__(
        self,
        store: MutableMapping[str, dict] | None = None,
        *,
        strategy: Strategy | None = None,
        lock=None,
        generation: str | Path | None = None,
    ):
        """*generation*: a file every write touches, so another process's change that keeps
        the record count (an alias, a relink) still shows: the cached records and compiled
        detectors are dropped when it changes. Without it, only a change of size shows."""
        self._generation = None if generation is None else Path(generation)
        self._fixed_stamp = _UNSET
        self._store: MutableMapping[str, dict] = {} if store is None else store
        self.strategy: Strategy = Counter() if strategy is None else strategy
        # held around every write: re-read what other writers added, then decide and write,
        # so two writers never issue one surrogate for two values (see :func:`file_lock`)
        self._lock = lock if lock is not None else threading.RLock()
        self._version = 0
        self._memo: dict = {}
        self._reload()

    @classmethod
    def overlay_of(cls, base: MappingStore, overlay: MutableMapping[str, dict]):
        """A store over *overlay* (which reads through to *base*'s store and writes aside),
        starting from a copy of *base*'s index and derived values instead of re-reading every
        record. *overlay* must show exactly *base*'s content when this is called."""
        with base._lock:
            base._refresh_if_changed()
            self = cls.__new__(cls)
            self._store, self.strategy, self._lock = overlay, base.strategy, base._lock
            self._generation = None
            self._fixed_stamp = base._generation_stamp()
            self._gen_seen = self._fixed_stamp
            self._by_value = dict(base._by_value)
            self._counts = dict(base._counts)
            self._canons = dict(base._canons)
            self._damaged = base._damaged
            self._relinks = base._relinks
            self._n_loaded = len(overlay)
            # same content, so the same derived values (compiled detectors) hold until it changes
            self._version = base._version
            self._memo = dict(base._memo)
        return self

    def _reload(self) -> None:
        self._by_value: dict[tuple[str, str], str] = {}
        self._counts: dict[str, int] = {}
        self._canons: dict[str, str] = {}
        self._relinks = getattr(
            self, "_relinks", 0
        )  # never falls, whatever is unreadable
        # what the table looked like before it was read: a write meanwhile is seen next time
        size, stamp = len(self._store), self._generation_stamp()
        records, failures = self._read_all()
        for rec in records:
            self._index(rec)
        damaged = frozenset(failures)
        if damaged - getattr(self, "_damaged", frozenset()):
            warnings.warn(
                f"{len(damaged)} record(s) of the mapping cannot be read and are left aside: "
                f"{', '.join(sorted(damaged))}. Text holding them is not restored; put the "
                "records back from a backup",
                DamagedRecordWarning,
                stacklevel=2,
            )
        self._damaged = damaged
        self._n_loaded, self._gen_seen = size, stamp
        self._version += 1

    def _read_all(self) -> tuple[list[Record], dict[str, Exception]]:
        """The records, and why each unreadable one could not be read. A damaged record (cut
        short by a power loss, say) stays where it is, so that its surrogate is never issued
        again and it can be repaired. When no more records are read than not, and they were
        not merely broken JSON, the key is the wrong one: that raises."""
        records: list[Record] = []
        failures: dict[str, Exception] = {}
        for surrogate in list(self._store):
            try:
                records.append(Record.from_dict(self._store[surrogate]))
            except OSError:  # the disk, not the record
                raise
            except Exception as e:
                failures[surrogate] = e
        undecoded = [e for e in failures.values() if not isinstance(e, _BROKEN_RECORD)]
        if undecoded and len(records) <= len(undecoded):
            raise undecoded[0]
        return records, failures

    def _generation_stamp(self):
        if (
            self._fixed_stamp is not _UNSET
        ):  # an overlay: the base's stamp when it was copied
            return self._fixed_stamp
        try:
            st = self._generation.stat() if self._generation is not None else None
        except OSError:
            return None
        return None if st is None else (st.st_mtime_ns, st.st_size)

    def _touch(self) -> None:
        """Tell other processes the table changed (a write that keeps its size shows only here)."""
        self._version += 1
        if self._generation is not None:
            # one byte longer each time: two writes within one tick of the clock (some 15 ms
            # on Windows) leave the same time, but never the same size
            with self._generation.open("ab") as f:
                f.write(b".")
            self._gen_seen = self._generation_stamp()

    @property
    def signature(self) -> tuple[int, int]:
        """Changes whenever the table does: its size (so a record another process wrote
        shows) and a counter of this store's own writes (an alias or a relink keeps the size)."""
        return (len(self._store), self._version, self._generation_stamp())

    def memo(self, key, factory):
        """``factory()`` computed once per table state: the value derived from the records
        (a compiled detector, say) is rebuilt only when :attr:`signature` changes."""
        sig = self.signature
        held = self._memo.get(key)
        if held is None or held[0] != sig:
            held = self._memo[key] = (sig, factory())
        return held[1]

    def _index(self, rec: Record) -> None:
        key = (rec.entity_type, rec.normalised)
        if "\u2019" in rec.original:
            # a store written before apostrophes were folded may hold both spellings, each
            # with a token of its own: this one keeps its token, and the folded form is the
            # typed spelling's if there is one (see _held)
            self._by_value[(rec.entity_type, _as_spelled(rec.original))] = rec.surrogate
            self._by_value.setdefault(key, rec.surrogate)
        else:
            self._by_value[key] = rec.surrogate
        for a in rec.aliases:
            self._by_value.setdefault((rec.entity_type, a), rec.surrogate)
        self._note_relinks(rec)
        self._counts[rec.entity_type] = self._counts.get(rec.entity_type, 0) + 1
        self._canons[canon(rec.surrogate)] = rec.surrogate

    def issued(self) -> set[str]:
        """The surrogates of this table as they were issued, those of other processes too."""
        self._refresh_if_changed()
        return set(self._canons.values())

    def _refresh_if_changed(self) -> None:
        """Another process may have written records since we loaded; pick them up on a miss."""
        if len(self._store) != self._n_loaded or (
            self._generation_stamp() != getattr(self, "_gen_seen", None)
        ):
            self._reload()

    # -- Vault protocol -------------------------------------------------------
    def __contains__(self, surrogate: object) -> bool:
        return surrogate in self._store or (
            isinstance(surrogate, str) and canon(surrogate) in self._canons
        )

    def count(self, entity_type: str) -> int:
        return self._counts.get(entity_type, 0)

    def __len__(self) -> int:
        return len(self._store)

    def __iter__(self) -> Iterator[str]:
        return iter(self._store)

    # -- lookups --------------------------------------------------------------
    def _held(self, entity_type: str, text: str) -> str | None:
        """The surrogate that stands for *text*: its own spelling's, else its value's."""
        if "\u2019" in text:
            spelled = self._by_value.get((entity_type, _as_spelled(text)))
            if spelled is not None:
                return spelled
        return self._by_value.get((entity_type, normalise(entity_type, text)))

    def record(self, surrogate: str) -> Record | None:
        if surrogate in self._damaged:
            return None
        d = self._store.get(surrogate)
        if d is None:
            return None
        rec = Record.from_dict(d)
        self._note_relinks(
            rec
        )  # another writer's, on a store that does not say it changed
        return rec

    def _note_relinks(self, rec: Record) -> None:
        seen = max((n + 1 for n, _ in rec.formerly), default=0)
        if seen > self._relinks:  # what was derived from the records is out of date too
            self._relinks = seen
            self._version += 1

    def original(self, surrogate: str) -> str | None:
        rec = self.record(surrogate)
        return rec.original if rec else None

    def surrogate_of(self, entity_type: str, text: str) -> str | None:
        return self._held(entity_type, text)

    def records(self) -> Iterator[Record]:
        """Every record. Read (and, with an encrypted store, decrypted) once per table
        state, not once per call."""
        yield from self.memo(
            "records",
            lambda: [
                Record.from_dict(self._store[s])
                for s in list(self._store)
                if s not in self._damaged
            ],
        )

    def state_digest(self, *, key: bytes, nonce: bytes) -> str:
        """An HMAC under *key* of every surrogate, type and original, salted with *nonce* (so
        two digests of one table cannot be linked): it changes when a record is added, set
        aside or pointed at another value, and without *key* nothing in it can be guessed.

        >>> m = MappingStore()
        >>> a = m.state_digest(key=b"k" * 32, nonce=b"n")
        >>> _ = m.resolve("EMAIL", "ada@example.com")
        >>> a == m.state_digest(key=b"k" * 32, nonce=b"n"), a == m.state_digest(key=b"k" * 32, nonce=b"o")
        (False, False)
        """
        mac = hmac.new(key, b"nyms mapping state\0" + nonce, hashlib.sha256)
        for row in sorted(
            (r.surrogate, r.entity_type, r.original) for r in self.records()
        ):
            mac.update(json.dumps(row).encode() + b"\n")
        return mac.hexdigest()

    # -- the one write path ---------------------------------------------------
    def resolve(self, entity_type: str, text: str) -> tuple[str, str]:
        """``(surrogate, suffix)`` for *text*, creating the surrogate if the value is new.

        *suffix* is a genitive ending found on an already known value, to be re-attached
        after the surrogate (``[PERSON_1]`` + ``s``). It is empty for a new value: nyms does
        not guess that an unknown ``...s`` is a genitive; if the base form appears later the
        record is relinked to it.
        """
        norm = normalise(entity_type, text)
        existing = self._held(entity_type, text)
        if existing is None:
            self._refresh_if_changed()
            existing = self._held(entity_type, text)
        if existing is not None:
            if entity_type in _NAME_TYPES:  # a genitive relinked to its base form
                rec = self.record(existing)
                for suffix in _GENITIVE_SUFFIXES:
                    if rec is not None and norm == rec.normalised + suffix:
                        return existing, text.strip()[-len(suffix) :]
            return existing, ""
        if entity_type in _NAME_TYPES:
            for suffix in _GENITIVE_SUFFIXES:
                if norm.endswith(suffix) and len(norm) > len(suffix) + 1:
                    base = self._held(entity_type, text.strip()[: -len(suffix)])
                    if base is not None:
                        return base, text[-len(suffix) :]
                genitive = self._by_value.get((entity_type, norm + suffix))
                if genitive is not None:
                    self._relink(genitive, entity_type, text.strip(), norm)
                    return genitive, ""
        return self.add(entity_type, text), ""

    @property
    def relinks(self) -> int:
        """How many times a record got another original: what a text is written under, to be
        given to :meth:`as_of` when its originals are put back."""

        self._refresh_if_changed()
        return self._relinks

    def as_of(self, relinks: int) -> MappingStore:
        """This table with the originals it had when it had seen *relinks* relinks (itself
        when none came after), to put back a text written then; nothing is written through."""
        if relinks >= self.relinks:
            return self

        def then():
            records = {
                r.surrogate: replace(r, original=r.original_at(relinks)).to_dict()
                for r in self.records()
            }
            return MappingStore(records, strategy=self.strategy)

        return self.memo(("as of", relinks), then)

    def _relink(
        self, surrogate: str, entity_type: str, original: str, norm: str
    ) -> None:
        """A known genitive form turned out to have a base form: the base is the original."""
        with self._lock:
            self._refresh_if_changed()  # so that no two relinks get one number
            rec = self.record(surrogate)
            if rec is None:
                return
            if rec.normalised == norm:  # another writer was first
                self._by_value[(entity_type, norm)] = surrogate
                self._version += 1
                return
            new = Record(
                surrogate,
                original,
                entity_type,
                norm,
                rec.strategy,
                rec.created,
                tuple(sorted({*rec.aliases, rec.normalised})),
                (*rec.formerly, (self._relinks, rec.original)),
            )
            self._store[surrogate] = new.to_dict()
            self._relinks += 1
            self._by_value[(entity_type, norm)] = surrogate
            self._touch()

    def add(self, entity_type: str, text: str, *, surrogate: str | None = None) -> str:
        """Create a record for a new value (with a given *surrogate*, or one from the strategy)."""
        norm = normalise(entity_type, text)
        with self._lock:
            self._refresh_if_changed()
            if (entity_type, norm) in self._by_value:
                return self._by_value[(entity_type, norm)]
            if surrogate is None:
                surrogate = self.strategy(entity_type, text.strip(), vault=self)
            if surrogate in self._store or canon(surrogate) in self._canons:
                raise ValueError(
                    f"surrogate already in use (or indistinguishable from one): {surrogate!r}"
                )
            rec = Record(
                surrogate,
                text.strip(),
                entity_type,
                norm,
                type(self.strategy).__name__,
                time.time(),
            )
            self._store[surrogate] = rec.to_dict()
            self._index(rec)
            self._n_loaded = len(self._store)
            self._touch()
        return surrogate

    def merge(self, records: Mapping[str, dict]) -> bool:
        """Write *records* (surrogate -> record dict, as an overlay collected them) if none
        conflicts with what the store holds now; ``False`` (and nothing written) otherwise."""
        with self._lock:
            self._reload()
            for surrogate, d in records.items():
                rec = Record.from_dict(d)
                held = self._held(rec.entity_type, rec.original)
                if held is not None and held != surrogate:
                    return False
                if surrogate in self._damaged or (
                    surrogate in self._store
                    and self._store[surrogate]["original"] != rec.original
                ):
                    return False
            for surrogate, d in records.items():
                self._store[surrogate] = d
            self._touch()
            self._reload()
        return True

    def alias(self, entity_type: str, text: str, surrogate: str) -> str:
        """Choose the surrogate for a value yourself (before it is first seen)."""
        return self.add(entity_type, text, surrogate=surrogate)

    def add_alias_form(self, surrogate: str, entity_type: str, text: str) -> None:
        """Make *text* (a surname alone, say) resolve to an existing record's surrogate."""
        rec = self.record(surrogate)
        norm = normalise(entity_type, text)
        if rec is None or (entity_type, norm) in self._by_value:
            return
        new = Record(
            rec.surrogate,
            rec.original,
            rec.entity_type,
            rec.normalised,
            rec.strategy,
            rec.created,
            tuple(sorted({*rec.aliases, norm})),
            rec.formerly,
        )
        self._store[surrogate] = new.to_dict()
        self._by_value[(entity_type, norm)] = surrogate
        self._touch()

    def to_dict(self) -> dict[str, str]:
        """``{surrogate: original}``. This is the sensitive artefact; handle it as such."""
        return {r.surrogate: r.original for r in self.records()}


class file_lock:
    """A lock held across processes and threads: ``flock`` on *path* (POSIX), ``msvcrt.locking``
    on its first byte (Windows), plus a re-entrant thread lock. With ``blocking=False``,
    entering it raises ``OSError`` when another process (or lock object) holds it."""

    def __init__(self, path, *, blocking: bool = True):
        self.path = Path(path)
        self.blocking = blocking
        self._thread = threading.RLock()
        self._depth = 0
        self._fh = None

    def __enter__(self):
        self._thread.acquire()
        self._depth += 1
        if self._depth == 1:
            try:
                self._fh = open(self.path, "a+b")
                self._take()
            except BaseException:
                if self._fh is not None:
                    self._fh.close()
                    self._fh = None
                self._depth -= 1
                self._thread.release()
                raise
        return self

    def _take(self):
        try:
            import fcntl

            fcntl.flock(
                self._fh, fcntl.LOCK_EX | (0 if self.blocking else fcntl.LOCK_NB)
            )
        except ImportError:  # Windows
            import msvcrt

            self._fh.seek(0)
            while True:
                try:
                    msvcrt.locking(
                        self._fh.fileno(),
                        msvcrt.LK_LOCK if self.blocking else msvcrt.LK_NBLCK,
                        1,
                    )
                    break
                except OSError:  # LK_LOCK gives up after ~10 s; keep waiting
                    if not self.blocking:
                        raise

    def __exit__(self, *exc):
        self._depth -= 1
        if self._depth == 0 and self._fh is not None:
            try:
                import fcntl

                fcntl.flock(self._fh, fcntl.LOCK_UN)
            except ImportError:
                import msvcrt

                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            self._fh.close()
            self._fh = None
        self._thread.release()


def project_dir(project: str, *, rootdir: str | Path | None = None) -> Path:
    """Where a project's data lives: ``<rootdir or ~/.local/share/nyms>/<project>``."""
    from nyms.keys import data_dir, _check_project_name

    _check_project_name(project)
    return (Path(rootdir) if rootdir else data_dir()) / project


def _safe_id(surrogate: str) -> str:
    return (
        base64.urlsafe_b64encode(surrogate.encode("utf-8")).decode("ascii").rstrip("=")
    )


def _surrogate_of_id(file_id: str) -> str:
    return base64.urlsafe_b64decode(file_id + "=" * (-len(file_id) % 4)).decode("utf-8")


def local_mapping_store(
    project: str = "default", *, rootdir: str | Path | None = None, codec=None
) -> MutableMapping[str, dict]:
    """A ``dol`` file store of records under the project dir, optionally through *codec*.

    *codec* is a pair ``(encode: bytes -> bytes, decode: bytes -> bytes)`` applied to the JSON
    bytes of each record; see :func:`encrypted`. The project's ``meta.json`` records which
    codec the store was created with; a mismatch raises :class:`StoreError`.
    """
    import dol
    from dol.atomic import DFLT_RETRY, atomic_write

    # another process may be reading while this one writes: a record appears whole or not;
    # and what was written with its surrogate is lost without it: it outlives a power loss
    write = partial(atomic_write, perms=0o600, fsync=True)
    pdir = project_dir(project, rootdir=rootdir)
    path = pdir / "mapping"
    path.mkdir(parents=True, exist_ok=True)
    for d in (pdir, path):
        try:
            d.chmod(0o700)
        except OSError:
            pass
    codec_name = "none" if codec is None else getattr(codec, "name", "custom")
    meta = pdir / "meta.json"
    if meta.exists():
        recorded = json.loads(meta.read_text("utf-8")).get("codec", "none")
        if recorded != codec_name:
            raise StoreError(
                f"project {project!r} was created with codec {recorded!r} but is being opened with {codec_name!r}; "
                + (
                    "pass encrypt=True / --encrypt"
                    if recorded == "fernet"
                    else "open it without encryption"
                )
            )
    else:
        write(meta, json.dumps({"codec": codec_name, "nyms": 1}).encode())
    # Windows refuses a read that meets the swap: read again
    files = dol.Files(
        str(path),
        write_func=write,
        read_retry=DFLT_RETRY,
        strict_key_errors=True,  # a disk or permission error is not a missing record
    )
    value_encoder, value_decoder = _json_through(codec)
    return dol.wrap_kvs(
        files,
        key_encoder=_safe_id,
        key_decoder=_surrogate_of_id,
        value_encoder=value_encoder,
        value_decoder=value_decoder,
    )


def _json_through(codec):
    """``(encode, decode)`` between an object and its JSON bytes through *codec*."""
    if codec is None:
        encode, decode = (lambda b: b), (lambda b: b)
    else:
        encode, codec_decode = codec

        def decode(data: bytes) -> bytes:
            try:
                return codec_decode(data)
            except Exception as e:  # whatever a caller's codec raises
                raise StoreError(
                    "a record cannot be decoded: this is not the key it was written under, "
                    "or the record is damaged"
                ) from e

    return (
        lambda obj: encode(json.dumps(obj, ensure_ascii=False).encode("utf-8")),
        lambda data: json.loads(decode(data).decode("utf-8")),
    )


class LocalFormsStore(MutableMapping[str, dict]):
    """How each text wrote its values (:meth:`nyms.core.Pseudonymiser.reidentify`), by the
    digest of what it became: a file each in ``written`` beside the project's ``mapping``,
    with the same permissions and *codec*. Iterates from the oldest to the newest; the folder
    is made by the first write. Not synced to the disk as a record is: a text whose forms are
    lost gets the stored originals.
    """

    def __init__(
        self, project: str = "default", *, rootdir: str | Path | None = None, codec=None
    ):
        self._dir = project_dir(project, rootdir=rootdir) / "written"
        self._encode, self._decode = _json_through(codec)
        self._made = False

    def _path(self, digest: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise KeyError(digest)
        return self._dir / f"{digest}.json"

    def __getitem__(self, digest: str) -> dict:
        try:
            data = self._path(digest).read_bytes()
        except FileNotFoundError:
            raise KeyError(digest) from None
        return self._decode(data)

    def __setitem__(self, digest: str, forms: dict) -> None:
        from dol.atomic import atomic_write

        path = self._path(digest)
        if not self._made or not self._dir.exists():
            self._dir.mkdir(parents=True, exist_ok=True)
            try:
                self._dir.chmod(0o700)
            except OSError:
                pass
            self._made = True
        atomic_write(path, self._encode(forms), perms=0o600)

    def __delitem__(self, digest: str) -> None:
        try:
            self._path(digest).unlink()
        except FileNotFoundError:
            raise KeyError(digest) from None

    def _files(self) -> list[os.DirEntry]:
        try:
            with os.scandir(self._dir) as entries:
                return [e for e in entries if e.name.endswith(".json")]
        except FileNotFoundError:
            return []

    def __iter__(self) -> Iterator[str]:
        aged = []
        for e in self._files():
            try:
                aged.append((e.stat().st_mtime_ns, e.name))
            except FileNotFoundError:  # another process dropped it
                continue
        return iter([name.removesuffix(".json") for _, name in sorted(aged)])

    def __len__(self) -> int:
        return len(self._files())


class _Codec(tuple):
    """An ``(encode, decode)`` pair with a name, for the ``meta.json`` marker."""

    name = "custom"


def encrypted(key: bytes):
    """A ``(encode, decode)`` codec: Fernet under a key derived from *key*. Needs ``cryptography``.

    Fernet (AES-128-CBC with HMAC-SHA-256) is the simplest authenticated encryption the
    ``cryptography`` package offers; AES-GCM or ``age`` are the replacements.
    """
    try:
        from cryptography.fernet import Fernet
    except ImportError as e:  # pragma: no cover
        raise ImportError(
            "encryption at rest needs the optional dependency: pip install 'nyms[crypto]'"
        ) from e
    import hashlib

    fkey = base64.urlsafe_b64encode(hashlib.sha256(b"nyms-store\x00" + key).digest())
    f = Fernet(fkey)

    class Fernet_(_Codec):
        name = "fernet"

    return Fernet_((f.encrypt, f.decrypt))
