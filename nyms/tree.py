"""A folder in, a pseudonymised sibling folder and a manifest out, and the way back.

Text files (:data:`TEXT_SUFFIXES`, UTF-8) are rewritten under one project, so a person gets
one token in every file. **Everything else is left out of the output**, never copied: another
suffix (e-mail and HTML files included, since they hide text in encodings the detectors do
not read), JSON or YAML with ``\\u`` escapes for the same reason, a file that is not UTF-8
or not readable, hidden files, links. The output appears only when all of it was written,
with a manifest (:data:`MANIFEST_NAME`) of each file's path, hash and span count.

A Word document, and a PDF with a text layer, is read as text (:mod:`nyms.documents`) and
written as ``<name>.docx.txt`` or ``<name>.pdf.txt``; the document itself is never copied.

The manifest also records how many values the project's mapping held. On the way back,
:func:`reidentify_tree` reads it and says which files were ``edited``, ``added`` or are
``missing`` since, and warns when the mapping holds fewer values than it did (their tokens
cannot come back).

File and folder names get tokens only (a date in a name is not shifted but replaced), from
the first-pass detectors and from what the project knows, in any letter case, the parts of a
person's name included; ``_``, ``-`` and ``.`` are also read as spaces. **Check names before
sharing**: a new value no detector sees there stays (``HansJensen.txt``). A known value in a
name comes back spelt as the mapping knows it. Encodings inside an accepted file (HTML
entities, percent escapes) are not decoded, so what they hide is not seen. Text already shaped like a token in the source
is taken for one, and is filled in on the way back.

Line endings and Unicode form are normalised, as for any text. The tree is read twice, so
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
import json
import os
import re
import shutil
import unicodedata
import uuid
from collections.abc import Callable, Collection, Iterator, Mapping
from pathlib import Path
from types import MappingProxyType

from nyms.core import NAME_TITLES, Pseudonymiser
from nyms.documents import EXTRACTORS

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
MANIFEST_VERSION = 2  # 2: the mapping's record count, checked on the way back
_NAME_SEPARATORS = re.compile(r"[_\-.]")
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
) -> tuple[list[tuple[Path, str]], int]:
    """``([(relative path, text), ...], number of entries left out)``, in a stable order."""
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
                continue  # nyms' own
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


def _pseudonymise_name(stem: str, p: Pseudonymiser) -> tuple[str, int]:
    """*stem* with tokens for what is sensitive in it, and how many were put in."""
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
    out = stem
    for start, end, _, entity_type, value in reversed(runs):
        surrogate, suffix = p.mapping.resolve(entity_type, value)
        out = out[:start] + surrogate + suffix + out[end:]
    return out, len(runs)


def _restore_name(stem: str, p: Pseudonymiser) -> str:
    """Tokens back to their values; nothing else in a name is touched (no date moves)."""
    for record in sorted(p.mapping.records(), key=lambda r: -len(r.surrogate)):
        stem = stem.replace(record.surrogate, record.original)
    return stem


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


def _check_targets(targets: list[str]) -> None:
    """Raise, before anything is written, if the files could not all be written. The messages
    name no file: on the way back the names are the originals."""
    files, folders = set(), set()
    for target in targets:
        parts = target.split("/")
        if any(len(part.encode()) > _MAX_NAME_BYTES for part in parts):
            raise ValueError("a file or folder name would be too long")
        key = tuple(map(_folded, parts))
        if key in files:
            raise ValueError("two source files would both be written under one name")
        files.add(key)
        folders.update(key[:i] for i in range(1, len(key)))
    if files & folders:
        raise ValueError("a file and a folder would be written under one name")


def _write_all(out: Path, files: list[tuple[str, bytes]]) -> None:
    """Write every file into *out*, or none: a partial folder never takes its place."""
    _check_targets([target for target, _ in files])
    out.parent.mkdir(parents=True, exist_ok=True)
    staging = out.parent / f".nyms-partial-{uuid.uuid4().hex}"
    failed, failure = False, None
    try:
        staging.mkdir()
        for target, data in files:
            path = staging / target
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "xb") as f:  # never over another file
                f.write(data)
        if out.exists():
            out.rmdir()  # checked empty
        staging.rename(out)
    except OSError as e:
        failed, failure = True, e.errno
    finally:
        if staging.exists():
            shutil.rmtree(staging)  # only what this call made
    if failed:  # raised here so that no path travels with the error
        raise OSError(
            failure, f"the output folder could not be written (errno {failure})"
        )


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
        names, spans = [], 0
        for stem, suffix in _parts(relative):
            new, n = _pseudonymise_name(stem, p)
            if suffix.lower() in extractors:
                suffix += ".txt"  # what is written is its text
            if not _is_one_component(new + suffix):
                raise ValueError("a surrogate is not usable in a file name")
            names.append(new + suffix)
            spans += n
        result = p.pseudonymise(text)
        planned.append(
            ("/".join(names), result.text.encode(), spans + _span_count(result))
        )
    manifest = {
        "version": MANIFEST_VERSION,
        # how many values the project's mapping held once this tree was written: a mapping
        # holding fewer on the way back has lost some, and their tokens cannot come back
        "records": len(p.mapping),
        "files": [
            {"path": t, "sha256": hashlib.sha256(d).hexdigest(), "spans": n}
            for t, d, n in planned
        ],
    }
    listing = (json.dumps(manifest, indent=2) + "\n").encode()
    _write_all(out, [(t, d) for t, d, _ in planned] + [(MANIFEST_NAME, listing)])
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

    A name whose original would not be one plain path component keeps its token.
    """
    source, out, p = Path(source), Path(out), pseudonymiser
    _check_folders(source, out)
    files, left_out = _text_files(source, suffixes)
    checked = _against_manifest(source, files, p)
    restored, unmatched, planned = 0, set(), []
    for relative, text in files:
        names = []
        for stem, suffix in _parts(relative):
            name = _restore_name(stem, p) + suffix
            names.append(name if _is_one_component(name) else stem + suffix)
        result = p.reidentify(text)
        restored += result.restored
        unmatched.update(result.unmatched)
        planned.append(("/".join(names), result.text.encode()))
    _write_all(out, planned)
    return {
        "files": len(planned),
        "restored": restored,
        "unmatched": sorted(unmatched),
        "left_out": left_out,
        **checked,
    }


def _against_manifest(
    source: Path, files: list[tuple[Path, str]], p: Pseudonymiser
) -> dict:
    """What changed since :func:`pseudonymise_tree` wrote *source*, from its manifest:
    ``edited``, ``added`` and ``missing`` paths, and a ``warning`` when the mapping holds
    fewer values than it did then. Nothing without a manifest (a folder nyms did not write)."""
    path = source / MANIFEST_NAME
    try:
        manifest = json.loads(path.read_text("utf-8"))
        listed = {f["path"]: f["sha256"] for f in manifest["files"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {"manifest": "none" if not path.exists() else "unreadable"}
    present = {}
    for relative, text in files:
        key = relative.as_posix()
        # a file is hashed as it was written: its text, normalised as nyms wrote it
        present[key] = hashlib.sha256(text.encode()).hexdigest()
    found = {
        "manifest": "read",
        "edited": sorted(k for k in present if k in listed and present[k] != listed[k]),
        "added": sorted(k for k in present if k not in listed),
        "missing": sorted(k for k in listed if k not in present),
    }
    recorded = manifest.get("records")
    if isinstance(recorded, int) and len(p.mapping) < recorded:
        found["warning"] = (
            f"the mapping holds {len(p.mapping)} values and held {recorded} when this "
            f"tree was written: tokens of the lost ones cannot come back"
        )
    return found
