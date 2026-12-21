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
import re
import threading
import time
from collections.abc import Mapping, Iterator, MutableMapping
from dataclasses import dataclass, asdict, field, replace
from functools import partial
from pathlib import Path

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
    return " ".join(text.casefold().split()).strip(" .,;:")


def canon(surrogate: str) -> str:
    """The loose form of a surrogate used for re-identification and collision checks.

    >>> canon('[ PERSON 1 ]'), canon('Alder  Brook'), canon('##EMAIL_3f9A##')
    ('person_1', 'alder_brook', 'email_3f9a')
    """
    s = surrogate.strip().strip("[]#").strip().casefold()
    return re.sub(r"[\s_\-]+", "_", s).strip("_")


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
    #: replaced only as the whole value, its words never on their own: a person found only
    #: by where it stands (after "Navn:"), which may be a phrase ("See Attached") whose words
    #: would otherwise stand for it in every later document (nyms#106); a detection that
    #: does not depend on context clears it
    whole: bool = False

    def to_dict(self) -> dict:
        d = asdict(self)
        d["aliases"] = list(self.aliases)
        if not self.whole:  # a table without such a record is written as before
            del d["whole"]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> Record:
        return cls(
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
            whole=bool(d.get("whole", False)),
        )


_UNSET = object()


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
            self._n_loaded = len(overlay)
            # same content, so the same derived values (compiled detectors) hold until it changes
            self._version = base._version
            self._memo = dict(base._memo)
        return self

    def _reload(self) -> None:
        self._by_value: dict[tuple[str, str], str] = {}
        self._counts: dict[str, int] = {}
        self._canons: dict[str, str] = {}
        for surrogate in list(self._store):
            self._index(Record.from_dict(self._store[surrogate]))
        self._n_loaded = len(self._store)
        self._gen_seen = self._generation_stamp()
        self._version += 1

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
            self._generation.write_text(str(time.time_ns()))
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
        self._by_value[(rec.entity_type, rec.normalised)] = rec.surrogate
        for a in rec.aliases:
            self._by_value.setdefault((rec.entity_type, a), rec.surrogate)
        self._counts[rec.entity_type] = self._counts.get(rec.entity_type, 0) + 1
        self._canons[canon(rec.surrogate)] = rec.surrogate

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
    def record(self, surrogate: str) -> Record | None:
        d = self._store.get(surrogate)
        return Record.from_dict(d) if d is not None else None

    def original(self, surrogate: str) -> str | None:
        rec = self.record(surrogate)
        return rec.original if rec else None

    def surrogate_of(self, entity_type: str, text: str) -> str | None:
        return self._by_value.get((entity_type, normalise(entity_type, text)))

    def records(self) -> Iterator[Record]:
        """Every record. Read (and, with an encrypted store, decrypted) once per table
        state, not once per call."""
        yield from self.memo(
            "records",
            lambda: [Record.from_dict(self._store[s]) for s in list(self._store)],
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
    def resolve(
        self, entity_type: str, text: str, *, whole: bool | None = None
    ) -> tuple[str, str]:
        """``(surrogate, suffix)`` for *text*, creating the surrogate if the value is new.

        *suffix* is a genitive ending found on an already known value, to be re-attached
        after the surrogate (``[PERSON_1]`` + ``s``). It is empty for a new value: nyms does
        not guess that an unknown ``...s`` is a genitive; if the base form appears later the
        record is relinked to it. *whole*: ``True`` makes a new record :attr:`Record.whole`;
        ``False`` (a detection that does not depend on context) clears it on a known one;
        ``None`` leaves it as it is.
        """
        norm = normalise(entity_type, text)
        existing = self._by_value.get((entity_type, norm))
        if existing is None:
            self._refresh_if_changed()
            existing = self._by_value.get((entity_type, norm))
        if existing is not None:
            if whole is False:
                self._confirm(existing)
            return existing, ""
        if entity_type in _NAME_TYPES:
            for suffix in _GENITIVE_SUFFIXES:
                if norm.endswith(suffix) and len(norm) > len(suffix) + 1:
                    base = self._by_value.get((entity_type, norm[: -len(suffix)]))
                    if base is not None:
                        if whole is False:
                            self._confirm(base)
                        return base, text[-len(suffix) :]
                genitive = self._by_value.get((entity_type, norm + suffix))
                if genitive is not None:
                    self._relink(genitive, entity_type, text.strip(), norm)
                    if whole is False:
                        self._confirm(genitive)
                    return genitive, ""
        return self.add(entity_type, text, whole=bool(whole)), ""

    def _confirm(self, surrogate: str) -> None:
        """Clear :attr:`Record.whole`: the value was found again without its context."""
        with self._lock:
            rec = self.record(surrogate)
            if rec is not None and rec.whole:
                self._store[surrogate] = replace(rec, whole=False).to_dict()
                self._touch()

    def _relink(
        self, surrogate: str, entity_type: str, original: str, norm: str
    ) -> None:
        """A known genitive form turned out to have a base form: the base is the original."""
        rec = self.record(surrogate)
        if rec is None:
            return
        new = Record(
            surrogate,
            original,
            entity_type,
            norm,
            rec.strategy,
            rec.created,
            tuple(sorted({*rec.aliases, rec.normalised})),
            rec.whole,
        )
        self._store[surrogate] = new.to_dict()
        self._by_value[(entity_type, norm)] = surrogate
        self._touch()

    def add(
        self,
        entity_type: str,
        text: str,
        *,
        surrogate: str | None = None,
        whole: bool = False,
    ) -> str:
        """Create a record for a new value (with a given *surrogate*, or one from the strategy;
        *whole*: see :attr:`Record.whole`)."""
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
                whole=whole,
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
                held = self._by_value.get((rec.entity_type, rec.normalised))
                if held is not None and held != surrogate:
                    return False
                if (
                    surrogate in self._store
                    and self._store[surrogate]["original"] != rec.original
                ):
                    return False
            for surrogate, d in records.items():
                if surrogate in self._store:  # keep what another writer added meanwhile
                    held, new = Record.from_dict(self._store[surrogate]), Record.from_dict(d)
                    d = replace(
                        new,
                        aliases=tuple(sorted({*held.aliases, *new.aliases})),
                        whole=held.whole and new.whole,
                    ).to_dict()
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
            rec.whole,
        )
        self._store[surrogate] = new.to_dict()
        self._by_value[(entity_type, norm)] = surrogate
        self._touch()

    def to_dict(self) -> dict[str, str]:
        """``{surrogate: original}``. This is the sensitive artefact; handle it as such."""
        return {r.surrogate: r.original for r in self.records()}


class file_lock:
    """A lock held across processes and threads: ``flock`` on *path* (POSIX), ``msvcrt.locking``
    on its first byte (Windows), plus a re-entrant thread lock."""

    def __init__(self, path):
        self.path = Path(path)
        self._thread = threading.RLock()
        self._depth = 0
        self._fh = None

    def __enter__(self):
        self._thread.acquire()
        self._depth += 1
        if self._depth == 1:
            self._fh = open(self.path, "a+b")
            try:
                import fcntl

                fcntl.flock(self._fh, fcntl.LOCK_EX)
            except ImportError:  # Windows
                import msvcrt

                self._fh.seek(0)
                while True:
                    try:
                        msvcrt.locking(self._fh.fileno(), msvcrt.LK_LOCK, 1)
                        break
                    except OSError:  # LK_LOCK gives up after ~10 s; keep waiting
                        continue
        return self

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

    # another process may be reading while this one writes: a record appears whole or not
    write = partial(atomic_write, perms=0o600)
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
    if codec is None:
        encode, decode = (lambda b: b), (lambda b: b)
    else:
        encode, decode = codec
    return dol.wrap_kvs(
        files,
        key_encoder=_safe_id,
        key_decoder=_surrogate_of_id,
        value_encoder=lambda obj: encode(
            json.dumps(obj, ensure_ascii=False).encode("utf-8")
        ),
        value_decoder=lambda data: json.loads(decode(data).decode("utf-8")),
    )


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
