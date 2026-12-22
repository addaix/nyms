"""A folder in, a pseudonymised sibling folder and a manifest out, and the way back.

Text files (:data:`TEXT_SUFFIXES`, UTF-8) are rewritten under one project, so a person gets
one token in every file. **Everything else is left out of the output**, never copied: another
suffix (e-mail and HTML files included, since they hide text in encodings the detectors do
not read), JSON or YAML with ``\\u`` escapes for the same reason, a file that is not UTF-8
or not readable, hidden files, links. The output appears only when all of it was written,
with a manifest (:data:`MANIFEST_NAME`) of each file's path, hash and span count, and of the
state of the mapping it was written under (:func:`mapping_state`: salted, keyed digests, never
a value, the key or the project's size). On the way back, a manifest at the top of the folder is compared with the mapping
as it is then: when records were added or set aside since, or another key is in use, the
result says so (:data:`MAPPING_CHECKS`) and a :class:`~nyms.errors.MappingChangedWarning` is
issued.

A Word document, or a PDF with the ``pdf`` extra, is read as text (:mod:`nyms.documents`) and written as ``<name>.docx.txt`` or ``<name>.pdf.txt``;
the document itself is never copied.

File and folder names get tokens only (a date in a name is not shifted but replaced), from
the first-pass detectors and from what the project knows, in any letter case, the parts of a
person's name included; ``_``, ``-`` and ``.`` are also read as spaces, and ``20240305`` as a
date. **Check names before sharing**: a new value no detector sees there stays
(``HansJensen.txt``). A name comes back as it was written ("Jensen, Hans", "hans_jensen"): the
manifest says which words of the value each token stood for, in what letter case and with
which separators, never a value (:func:`_spelling`). For a file moved or renamed since, or
without the manifest, a known value comes back spelt as the mapping knows it. Encodings inside an accepted file (HTML
entities, percent escapes) are not decoded, so what they hide is not seen. Text already shaped like a token in the source
is taken for one, and is filled in on the way back.

Unicode form is normalised, as for any text, and so are mixed line ends; a file written with "\\r\\n" throughout keeps them. The tree is read twice, so
that a value first seen in the last file is also replaced in the first: a model detector is
called twice per file.

>>> from tempfile import TemporaryDirectory
>>> from nyms.core import Pseudonymiser
>>> p = Pseudonymiser("demo", names=["Hans Jensen"], store={}, key=b"k" * 32)
>>> with TemporaryDirectory() as tmp:
...     _ = (Path(tmp) / "in").mkdir()
...     _ = (Path(tmp) / "in" / "hans_jensen.md").write_text("Hans Jensen called.")
...     _ = pseudonymise_tree(Path(tmp) / "in", Path(tmp) / "out", pseudonymiser=p)
...     [(f.name, f.read_text()) for f in (Path(tmp) / "out").glob("*.md")]
[('[PERSON_1].md', '[PERSON_1] called.')]
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import shutil
import unicodedata
import uuid
import warnings
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import contextmanager, suppress
from pathlib import Path
from types import MappingProxyType

from nyms.core import NAME_TITLES, Pseudonymiser
from nyms.documents import EXTRACTORS
from nyms.errors import MappingChangedWarning
from nyms.mapping import file_lock
from nyms.spans import Span

TEXT_SUFFIXES = frozenset(
    {".txt", ".md", ".markdown", ".rst", ".csv", ".tsv", ".json", ".jsonl"}
    | {".yaml", ".yml", ".log"}
)
#: suffixes whose strings may be written as escapes, which the detectors cannot read
_ESCAPING_SUFFIXES = frozenset({".json", ".jsonl", ".yaml", ".yml"})
_ESCAPE = re.compile(r"\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8}|\\x[0-9a-fA-F]{2}")
#: a shorter part of a person's name is not looked for in file names
_MIN_NAME_PART = 3
_MAX_NAME_BYTES = 255
_GENITIVE = r"(?:['’]?s)?"
MANIFEST_NAME = "nyms-manifest.json"
#: 2 adds ``mapping`` (:func:`mapping_state`); a manifest without it (version 1) restores
#: as before, reported as ``"not recorded"``; 3 adds a file's ``spelling``, where a name was
#: written otherwise than the mapping spells it (:func:`_spelling`)
MANIFEST_VERSION = 3
_NAME_SEPARATORS = re.compile(r"[_\-.]")
#: a date as file names write it, which text seldom does: ``20240305`` (a time may follow:
#: ``20240305101112``), ``05032024``, ``240305``, ``2024_3_5``, ``5_3_2024``
_MONTH2, _DAY2 = r"(?:0[1-9]|1[0-2])", r"(?:0[1-9]|[12]\d|3[01])"
_MONTH, _DAY = r"(?:0?[1-9]|1[0-2])", r"(?:0?[1-9]|[12]\d|3[01])"
_YEAR = r"(?:19|20)\d\d"
_NAME_DATE = re.compile(
    rf"(?<!\d)(?:{_YEAR}{_MONTH2}{_DAY2}(?=(?:\d\d){{0,3}}(?!\d))"
    rf"|(?:{_DAY2}{_MONTH2}{_YEAR}|\d\d{_MONTH2}{_DAY2}|{_DAY2}{_MONTH2}\d\d"
    rf"|{_YEAR}(?P<a>[-_. ]){_MONTH}(?P=a){_DAY}|{_DAY}(?P<b>[-_. ]){_MONTH}(?P=b){_YEAR})(?!\d))"
)
#: how the words of a value in a name are cased (:func:`_spelling`)
_CASES = MappingProxyType(
    {"as is": str, "lower": str.lower, "upper": str.upper, "title": str.title}
)
_SEPARATORS = re.compile(r"[ _\-.,'’@]{0,3}")
_BRACKET_TOKEN = re.compile(r"\[[A-Z][A-Z_]*_\d+\]")


def _read_text(
    path: Path, suffixes: Collection[str], extractors: Mapping
) -> str | None:
    suffix = path.suffix.lower()
    if (
        path.name.startswith(".")
        or (suffix not in suffixes and suffix not in extractors)
        or path.is_symlink()
        or not path.is_file()  # a pipe would block for ever
    ):
        return None
    if suffix in extractors:
        try:
            return extractors[suffix](path)
        except (OSError, ValueError):
            return None
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    if suffix in _ESCAPING_SUFFIXES and _ESCAPE.search(text):
        return None
    return text


def _text_files(
    root: Path,
    suffixes: Collection[str],
    extractors: Mapping = MappingProxyType({}),
    *,
    written_by_nyms: bool = False,
) -> tuple[list[tuple[Path, str]], int]:
    """``([(relative path, text), ...], number of entries left out)``, in a stable order. The
    manifest at the top counts as left out unless the folder is one *written_by_nyms*."""
    found, left_out = [], 0

    def unreadable_folder(error):
        raise OSError(error.errno, "a folder of the source cannot be read")

    for folder, dirs, files in os.walk(root, onerror=unreadable_folder):
        keep = [
            d
            for d in dirs
            if not d.startswith(".") and not Path(folder, d).is_symlink()
        ]
        left_out += len(dirs) - len(keep)
        dirs[:] = sorted(keep)
        for name in sorted(files):
            path = Path(folder, name)
            if name == MANIFEST_NAME and path.parent == root:
                left_out += not written_by_nyms  # its place is nyms' own in the output
                continue
            text = _read_text(path, suffixes, extractors)
            if text is None:
                left_out += 1
            else:
                found.append((path.relative_to(root), text))
    return found, left_out


def _parts(relative: Path) -> Iterator[tuple[str, str]]:
    """``(stem, suffix)`` of each component; only the file's own name has a suffix."""
    *folders, name = relative.parts
    yield from ((folder, "") for folder in folders)
    yield Path(name).stem, Path(name).suffix


def _spaced(stem: str) -> str:
    """*stem* with separators read as spaces; the length is unchanged."""
    return _NAME_SEPARATORS.sub(" ", stem)


def _known_values(p: Pseudonymiser) -> list[tuple[str, str, str]]:
    """``(what to look for, type, value it stands for)`` from what the project knows. A part
    of a person's name stands for the whole name when only one person has it, as in text."""
    known = [(r.original, r.entity_type) for r in p.mapping.records()]
    known += [(name, "PERSON") for name in p.names]
    people: dict[str, set[str]] = {}
    for value, entity_type in known:
        if entity_type == "PERSON":
            for part in re.split(r"[\s\-]+", value):
                if len(part) >= _MIN_NAME_PART and part not in NAME_TITLES:
                    people.setdefault(part.casefold(), set()).add(value)
    parts = [
        (part, "PERSON", next(iter(whole)) if len(whole) == 1 else part)
        for part, whole in people.items()
    ]
    return [(value, entity_type, value) for value, entity_type in known] + parts


def _name_findings(stem: str, p: Pseudonymiser) -> list[tuple[int, int, str, str]]:
    """``(start, end, type, value)`` of everything in a name that must not be shared, what
    the project already knows first."""

    def sensitive(spans):
        accepted, rejected = p.policy.split(spans)
        # what the policy would move (a date, an amount) is replaced here instead
        return accepted + [k for k in rejected if p.policy.transforms(k)]

    spaced = _spaced(stem)
    as_written = p.detect(stem)
    dates = [s for s in as_written if s.entity_type == "DATE"]
    # one that stays would give away how far the dates of the text were moved
    as_written += [
        Span(m.start(), m.end(), "DATE", m[0], 1.0, "name_date")
        for m in _NAME_DATE.finditer(stem)
        if not any(d.start <= m.start() and m.end() <= d.end for d in dates)
    ]
    spans = sensitive(as_written) + sensitive(
        s for s in p.detect(spaced) if not any(s.overlaps(d) for d in dates)
    )
    found = []
    for sought, entity_type, value in _known_values(p):
        # a genitive ending on a name stays outside what is replaced
        ending = _GENITIVE if entity_type in ("PERSON", "ORG") else ""
        pattern = rf"(?<![^\W_]){re.escape(_spaced(sought))}(?={ending}(?![^\W_]))"
        found += [
            (m.start(), m.end(), entity_type, value)
            for m in re.finditer(pattern, spaced, re.IGNORECASE)
        ]
    covered = [(start, end) for start, end, *_ in found]
    for span in spans:  # a detector adds what is not known, or reaches further
        if not any(a <= span.start and span.end <= b + 1 for a, b in covered):
            found.append(
                (span.start, span.end, span.entity_type, stem[span.start : span.end])
            )
    return found


#: how one token in a name was written: ``(offset of the token in the new name, first word of
#: the value, number of words, letter case, separators between them)``
Spelling = tuple[int, int, int, str, list[str]]


def _spelling(written: str, value: str) -> tuple[int, int, str, list[str]] | None:
    """How *written* spells some words of *value*, saying nothing of what they are, or
    ``None`` when it does not spell it otherwise (or in no way this can say).

    >>> _spelling("jensen", "Hans Jensen"), _spelling("HANS_JENSEN", "Hans Jensen")
    ((1, 1, 'lower', []), (0, 2, 'upper', ['_']))
    >>> _spelling("Hans Jensen", "Hans Jensen") is None
    True
    """
    if written == value:
        return None
    words = [w.casefold() for w in _WORD.findall(value)]
    mine = [m for m in _WORD.finditer(written)]
    here = [m[0].casefold() for m in mine]
    gaps = [written[a.end() : b.start()] for a, b in zip(mine, mine[1:])]
    for first in range(len(words) - len(here) + 1) if here else ():
        if words[first : first + len(here)] == here:
            for case in _CASES:
                how = (first, len(here), case, gaps)
                if _spelled(value, *how) == written:
                    return how
    return None


#: a word of a value: a run of letters and digits
_WORD = re.compile(r"[^\W_]+")


def _spelled(
    value: str, first: int, count: int, case: str, gaps: list[str]
) -> str | None:
    """The words of *value* that a :func:`_spelling` says, or ``None`` when it does not fit
    (a manifest is only a file in a folder: anyone may have changed it)."""
    words = _WORD.findall(value)
    if (
        not (0 <= first and 1 <= count and first + count <= len(words))
        or len(gaps) != count - 1
        or not all(_SEPARATORS.fullmatch(g) for g in gaps)
    ):
        return None
    chosen = [_CASES[case](w) for w in words[first : first + count]]
    return chosen[0] + "".join(g + w for g, w in zip(gaps, chosen[1:]))


def _pseudonymise_name(stem: str, p: Pseudonymiser) -> tuple[str, list[Spelling], int]:
    """*stem* with tokens for what is sensitive in it, how those were written where the
    mapping spells them otherwise, and how many were put in."""
    stem = unicodedata.normalize("NFC", stem)
    tokens = [
        m.span()
        for pattern in (_BRACKET_TOKEN, p.token_re)
        for m in pattern.finditer(stem)
    ]
    runs: list[list] = []  # [start, end, length of the longest finding, type, value]
    for start, end, entity_type, value in sorted(
        _name_findings(stem, p), key=lambda f: (f[0], -f[1])
    ):
        if any(start < b and a < end for a, b in tokens):
            continue
        if runs and start < runs[-1][1]:  # overlapping findings: replace all they cover
            run = runs[-1]
            if end > run[1]:
                run[1], run[4] = end, stem[run[0] : end]
            continue
        runs.append([start, end, end - start, entity_type, value])
    out, done, spellings = "", 0, []
    for start, end, _, entity_type, value in runs:
        surrogate, suffix = p.mapping.resolve(entity_type, value)
        out += stem[done:start]
        written = stem[start:end].removesuffix(suffix)
        how = _spelling(written, p.mapping.original(surrogate) or written)
        if how is not None:
            spellings.append((len(out), *how))
        out += surrogate + suffix
        done = end
    return out + stem[done:], spellings, len(runs)


def _restore_name(
    stem: str, p: Pseudonymiser, spellings: Mapping[int, tuple] = {}
) -> str:
    """Tokens back to their values, as *spellings* (by the token's offset) says they were
    written; nothing else in a name is touched (no date moves)."""
    originals = {r.surrogate: r.original for r in p.mapping.records()}
    if not originals:
        return stem

    def original(m: re.Match) -> str:
        value = originals[m[0]]
        how = spellings.get(m.start())
        return (_spelled(value, *how) if how else None) or value

    longest_first = sorted(originals, key=len, reverse=True)
    return re.sub("|".join(map(re.escape, longest_first)), original, stem)


def _recorded_spellings(
    manifest: dict | None,
) -> dict[tuple[str, int], dict[int, tuple]]:
    """``{(path, component): {offset: spelling}}`` from a manifest; what is malformed in it is
    left out."""
    found: dict[tuple[str, int], dict[int, tuple]] = {}
    files = manifest.get("files") if manifest else None
    for entry in files if isinstance(files, list) else ():
        try:
            path = unicodedata.normalize("NFC", entry["path"])
            for component, offset, first, count, case, gaps in entry.get(
                "spelling", ()
            ):
                numbers = (component, offset, first, count)
                if (
                    all(type(n) is int for n in numbers)
                    and case in _CASES
                    and isinstance(gaps, list)
                    and all(isinstance(g, str) for g in gaps)
                ):
                    how = found.setdefault((path, component), {})
                    how[offset] = (first, count, case, gaps)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return found


def mapping_state(p: Pseudonymiser, *, nonce: bytes | None = None) -> dict:
    """``{"nonce": hex, "key": id or None, "digest": hex or None}``: which key and which state
    of the mapping a tree is written under. Salted with a fresh *nonce*, so two folders cannot
    be linked to each other or to a project; the digest
    (:meth:`~nyms.mapping.MappingStore.state_digest`) is keyed with the project's key when it
    has one (never creating one; one that cannot be read counts as none), else with the
    project's :meth:`~nyms.core.Pseudonymiser.state_secret`, so nothing in it can be guessed.
    With neither (a store the caller gave, and no key) the digest is ``None``.

    >>> p = Pseudonymiser("demo", store={}, key=b"k" * 32)
    >>> before = mapping_state(p, nonce=b"n")
    >>> _ = p.pseudonymise("Mail ada@example.com")
    >>> after = mapping_state(p, nonce=b"n")
    >>> sorted(before), before["key"] == after["key"], before["digest"] == after["digest"]
    (['digest', 'key', 'nonce'], True, False)
    """
    nonce = os.urandom(16) if nonce is None else nonce
    key = _key_or_none(p)
    secret = key if key is not None else p.state_secret(create=True)
    return {
        "nonce": nonce.hex(),
        "key": None if key is None else _key_id(key, nonce),
        "digest": None
        if secret is None
        else p.mapping.state_digest(key=secret, nonce=nonce),
    }


def _key_or_none(p: Pseudonymiser) -> bytes | None:
    try:
        return p.existing_key()
    except (ValueError, OSError):  # a key named or kept somewhere that cannot be read
        return None


def _key_id(key: bytes, nonce: bytes) -> str:
    return hmac.new(key, b"nyms key id\0" + nonce, hashlib.sha256).hexdigest()[:16]


#: the largest manifest read on the way back; a larger one is "not recorded"
MAX_MANIFEST_BYTES = 64 * 1024 * 1024
#: what :func:`reidentify_tree` reports under ``mapping``, and the warning for each change
MAPPING_CHECKS = MappingProxyType(
    {
        "unchanged": None,
        "changed": "the mapping changed since this folder was written, or it was written "
        "in another project: check what came back",
        "other key": "this folder was written under another key of the project: "
        "check what came back",
        "no key": "this folder was written under a key or a mapping this project does not "
        "have here (or cannot read): check what came back",
        "not recorded": None,
    }
)


def _read_manifest(source: Path) -> dict | None:
    """The manifest at the top of *source*; ``None`` when there is none that can be read."""
    path = source / MANIFEST_NAME
    try:
        if path.is_symlink() or not path.is_file():  # a pipe would block for ever
            return None
        with open(path, "rb") as f:
            data = f.read(MAX_MANIFEST_BYTES + 1)
        if len(data) > MAX_MANIFEST_BYTES:
            return None
        manifest = json.loads(data.decode("utf-8"))
    except Exception:  # whatever the folder holds, a restore goes on as before
        return None
    return manifest if isinstance(manifest, dict) else None


def _mapping_check(manifest: dict | None, p: Pseudonymiser) -> str:
    """One of :data:`MAPPING_CHECKS`: how the mapping now compares with the one *manifest*
    was written under (``"not recorded"``: no manifest, an unreadable one, one of
    version 1, or one written with no digest). Issues the warning for a change; it names no
    value."""
    try:
        written = manifest["mapping"]
        nonce = bytes.fromhex(written["nonce"])
        was_key, was = written["key"], written["digest"]
    except Exception:  # whatever the folder holds, a restore goes on as before
        return "not recorded"
    if was is None:
        return "not recorded"
    if was_key is not None:
        key = _key_or_none(p)
        status = (
            "no key"
            if key is None
            else "other key"
            if was_key != _key_id(key, nonce)
            else None
        )
    else:
        key = p.state_secret()
        status = "no key" if key is None else None
    if status is None:
        now = p.mapping.state_digest(key=key, nonce=nonce)
        status = "unchanged" if was == now else "changed"
    if MAPPING_CHECKS[status]:
        warnings.warn(MAPPING_CHECKS[status], MappingChangedWarning, stacklevel=3)
    return status


def _span_count(result) -> int:
    return sum(
        map(len, (result.replacements, result.post_replacements, result.transformed))
    )


def _is_one_component(name: str) -> bool:
    return name not in ("", ".", "..") and not any(c in name for c in "/\\\0")


def _check_folders(source: Path, out: Path) -> None:
    a, b = source.resolve(), out.resolve()
    if not a.is_dir():
        raise NotADirectoryError("the source is not a folder")

    def same(
        p: Path, q: Path
    ) -> bool:  # by file identity: a case-insensitive disk spells one folder many ways
        try:
            return os.path.samefile(p, q)
        except OSError:
            return False

    if (
        a == b
        or a in b.parents
        or b in a.parents
        or any(same(p, a) for p in (b, *b.parents))
        or any(same(p, b) for p in (a, *a.parents))
    ):
        raise ValueError("the output folder must be outside the source folder")
    if b.exists() and any(b.iterdir()):
        raise ValueError("the output folder must be new or empty")


def _folded(name: str) -> str:
    """What a case- and form-insensitive disk would take as the same name."""
    return unicodedata.normalize("NFD", name).casefold()


def _check_targets(targets: list[str], shown: list[str] | None = None) -> None:
    """Raise, before anything is written, if the files could not all be written. The messages
    name files as *shown* (default: *targets*), which the caller makes their pseudonymised
    paths, never the originals: a message may end up in a log or before a model."""
    files, folders = {}, {}
    for target, path in zip(targets, shown or targets):
        parts = target.split("/")
        if any(len(part.encode()) > _MAX_NAME_BYTES for part in parts):
            raise ValueError(f"a file or folder name would be too long: {path}")
        key = tuple(map(_folded, parts))
        if key in files:
            both = " and ".join(dict.fromkeys((files[key], path)))
            raise ValueError(
                f"two source files would both be written under one name: {both}"
            )
        files[key] = path
        folders.update({key[:i]: path for i in range(1, len(key))})
    if both := files.keys() & folders.keys():
        raise ValueError(
            f"a file and a folder would be written under one name: {files[min(both)]}"
        )


_PARTIAL = re.compile(r"\.nyms-partial-[0-9a-f]{32}")


def _clean_partial(parent: Path) -> None:
    """Remove the partial folders that a killed run left in *parent*: on the way back they
    hold originals. One whose run still holds its lock stays, and so does one without a lock
    (written before there was one) or one that is not this user's."""
    try:
        locks = list(parent.glob(".nyms-partial-*.lock"))
    except OSError:
        return
    for lock in locks:
        partial = lock.with_suffix("")
        if not _PARTIAL.fullmatch(partial.name) or lock.is_symlink():
            continue
        try:
            with file_lock(lock, blocking=False):
                if partial.is_dir() and not partial.is_symlink():
                    shutil.rmtree(partial)
            lock.unlink()
        except OSError:  # in use, or not ours to remove
            continue


@contextmanager
def _alive(staging: Path) -> Iterator[None]:
    """While this lasts, :func:`_clean_partial` in another run leaves *staging* alone; after a
    kill it does not. The lock file gets the name that is looked for only once it is held. On
    a disk without locks there is no such file, and a partial folder is never cleaned."""
    lock = Path(f"{staging}.lock")
    fresh = (
        lock if os.name == "nt" else Path(f"{staging}.new")
    )  # Windows: no open renames
    held = file_lock(fresh)
    try:
        held.__enter__()
    except OSError:
        held = None
    else:
        with suppress(OSError):
            fresh.rename(lock)
    try:
        yield
    finally:
        if held is not None:
            held.__exit__()
        for left in {fresh, lock}:
            with suppress(OSError):
                left.unlink()


def _write_all(
    out: Path,
    files: list[tuple[str, bytes]],
    *,
    shown: list[str] | None = None,
    private: bool = False,
) -> None:
    """Write every file into *out*, or none: a partial folder never takes its place. *shown*:
    how error messages name the files (default: as written); *private*: readable by the
    owner only, as the mapping is."""
    _check_targets([target for target, _ in files], shown)
    out.parent.mkdir(parents=True, exist_ok=True)
    _clean_partial(out.parent)
    staging = out.parent / f".nyms-partial-{uuid.uuid4().hex}"
    folder_mode, file_mode = (0o700, 0o600) if private else (0o777, 0o666)
    failed, failure = False, None
    try:
        with _alive(staging):
            _write_staged(
                staging, out, files, folder_mode=folder_mode, file_mode=file_mode
            )
    except OSError as e:
        failed, failure = True, e.errno
    if failed:  # raised here so that no path travels with the error
        raise OSError(
            failure, f"the output folder could not be written (errno {failure})"
        )


def _write_staged(
    staging: Path,
    out: Path,
    files: list[tuple[str, bytes]],
    *,
    folder_mode: int,
    file_mode: int,
) -> None:
    """Write *files* into *staging*, then rename it to *out*; on any failure remove it."""

    def private_open(path, flags):
        return os.open(path, flags, file_mode)

    try:
        staging.mkdir(mode=folder_mode)
        for target, data in files:
            path = staging / target
            for folder in reversed(path.relative_to(staging).parents[:-1]):
                (staging / folder).mkdir(mode=folder_mode, exist_ok=True)
            with open(path, "xb", opener=private_open) as f:  # never over another file
                f.write(data)
        if out.exists():
            out.rmdir()  # checked empty
        staging.rename(out)
    finally:
        if staging.exists():
            shutil.rmtree(staging)  # only what this call made


def pseudonymise_tree(
    source: str | os.PathLike,
    out: str | os.PathLike,
    *,
    pseudonymiser: Pseudonymiser,
    suffixes: Collection[str] = TEXT_SUFFIXES,
    extractors: Mapping[str, Callable[[Path], str]] = EXTRACTORS,
) -> dict:
    """Write the pseudonymised copy of *source* into the new folder *out*; return the manifest
    with ``left_out``, the number of entries that were not copied.

    *extractors* (``suffix -> path -> text``) reads files that are not text themselves; an
    extractor raises ``ValueError`` for a file it cannot read, which is then left out."""
    source, out, p = Path(source), Path(out), pseudonymiser
    _check_folders(source, out)
    files, left_out = _text_files(source, suffixes, extractors)
    for _, text in files:  # first reading: learn every value, from the texts first
        p.pseudonymise(text)
    for relative, _ in files:
        for stem, _ in _parts(relative):
            _pseudonymise_name(stem, p)
    planned = []
    for relative, text in files:
        names, spans, spelling = [], 0, []
        for i, (stem, suffix) in enumerate(_parts(relative)):
            new, spellings, n = _pseudonymise_name(stem, p)
            spelling += [[i, *how] for how in spellings]
            if suffix.lower() in extractors:
                suffix += ".txt"  # what is written is its text
            if not _is_one_component(new + suffix):
                raise ValueError("a surrogate is not usable in a file name")
            names.append(new + suffix)
            spans += n
        result = p.pseudonymise(text)
        planned.append(
            (
                "/".join(names),
                result.text.encode(),
                spans + _span_count(result),
                {"spelling": spelling} if spelling else {},
            )
        )
    manifest = {
        "version": MANIFEST_VERSION,
        "files": [
            {"path": t, "sha256": hashlib.sha256(d).hexdigest(), "spans": n, **spelling}
            for t, d, n, spelling in planned
        ],
        "mapping": mapping_state(p),
    }
    listing = (json.dumps(manifest, indent=2) + "\n").encode()
    # two files under one name differ in nothing that may be shown but their place
    place = {r: i for i, r in enumerate(sorted(r.as_posix() for r, _ in files), 1)}
    shown = [
        f"{t} (file {place[r.as_posix()]} of the {len(files)} read, sorted by path)"
        for (t, *_), (r, _) in zip(planned, files)
    ]
    _write_all(
        out,
        [(t, d) for t, d, *_ in planned] + [(MANIFEST_NAME, listing)],
        shown=[*shown, MANIFEST_NAME],
    )
    return {**manifest, "left_out": left_out}


def reidentify_tree(
    source: str | os.PathLike,
    out: str | os.PathLike,
    *,
    pseudonymiser: Pseudonymiser,
    suffixes: Collection[str] = TEXT_SUFFIXES,
) -> dict:
    """Put the originals back into every text file and name of *source* (edited or new files
    included), writing into the new folder *out*.

    A name whose original would not be one plain path component keeps its token. ``mapping``
    in the result compares the mapping with the one *source*'s manifest records (one of
    :data:`MAPPING_CHECKS`); a change is also issued as a
    :class:`~nyms.errors.MappingChangedWarning`. What is written is readable by its owner
    only, as the mapping is.
    """
    source, out, p = Path(source), Path(out), pseudonymiser
    _check_folders(source, out)
    manifest = _read_manifest(source)
    mapping = _mapping_check(manifest, p)
    spellings = _recorded_spellings(manifest)
    files, left_out = _text_files(source, suffixes, written_by_nyms=True)
    restored, unmatched, planned, shown = 0, set(), [], []
    for relative, text in files:
        names, path = [], unicodedata.normalize("NFC", relative.as_posix())
        shown.append(path)
        for i, (stem, suffix) in enumerate(_parts(relative)):
            stem = unicodedata.normalize("NFC", stem)
            name = _restore_name(stem, p, spellings.get((path, i), {})) + suffix
            names.append(name if _is_one_component(name) else stem + suffix)
        result = p.reidentify(text)
        restored += result.restored
        unmatched.update(result.unmatched)
        planned.append(("/".join(names), result.text.encode()))
    _write_all(out, planned, shown=shown, private=True)
    return {
        "files": len(planned),
        "restored": restored,
        "unmatched": sorted(unmatched),
        "left_out": left_out,
        "mapping": mapping,
    }
