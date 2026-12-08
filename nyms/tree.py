"""A folder in, a pseudonymised sibling folder and a manifest out, and the way back.

Text files (:data:`TEXT_SUFFIXES`, UTF-8) are rewritten under one project, so a person gets
one token in every file; file and folder names go through the same detectors. **Everything
else is left out of the output**, never copied: another suffix, a file that is not UTF-8,
hidden files and symlinks. The output holds a manifest (:data:`MANIFEST_NAME`) of each
written file's path, hash and span count; it names nothing of the source.

Limits. In a file or folder name, ``_``, ``-`` and ``.`` are also read as spaces, and a
value the project already knows is matched in any letter case. A new value no detector sees
there stays (``HansJensen.txt`` is not seen), and a replaced one comes back spelt as the
mapping knows it, not necessarily with the name's own case and separators. Line endings and
Unicode form are normalised, as for any text. The tree is read twice, so
that a value first seen in the last file is also replaced in the first: a model detector is
called twice per file.

>>> from tempfile import TemporaryDirectory
>>> from nyms.core import Pseudonymiser
>>> from nyms.detect import default_detectors
>>> p = Pseudonymiser("demo", detectors=default_detectors(names=["Hans Jensen"]),
...                   store={}, key=b"k" * 32)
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
from collections.abc import Collection, Iterator
from pathlib import Path

from nyms.core import Pseudonymiser

TEXT_SUFFIXES = frozenset(
    {".txt", ".md", ".markdown", ".rst", ".csv", ".tsv", ".json", ".jsonl"}
    | {".yaml", ".yml", ".xml", ".html", ".htm", ".log", ".eml"}
)
MANIFEST_NAME = "nyms-manifest.json"
MANIFEST_VERSION = 1
_NAME_SEPARATORS = re.compile(r"[_\-.]")
_BRACKET_TOKEN = re.compile(r"\[[A-Z][A-Z_]*_\d+\]")


def _text_files(
    root: Path, suffixes: Collection[str]
) -> tuple[list[tuple[Path, str]], int]:
    """``([(relative path, text), ...], number of entries left out)``, in a stable order."""
    found, left_out = [], 0
    for folder, dirs, files in os.walk(root):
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
                continue
            text = None
            if (
                not name.startswith(".")
                and path.suffix.lower() in suffixes
                and not path.is_symlink()
            ):
                try:
                    text = path.read_bytes().decode("utf-8")
                except UnicodeDecodeError:
                    pass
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


def _spaced(stem: str, p: Pseudonymiser) -> str:
    """*stem* with separators read as spaces, tokens left whole; the length is unchanged."""
    tokens = [
        m.span()
        for pattern in (_BRACKET_TOKEN, p.token_re)
        for m in pattern.finditer(stem)
    ]
    return "".join(
        " "
        if _NAME_SEPARATORS.match(c) and not any(a <= i < b for a, b in tokens)
        else c
        for i, c in enumerate(stem)
    )


def _splice(stem: str, replacements: list[tuple[int, int, str]]) -> str:
    for start, end, new in sorted(replacements, reverse=True):
        stem = stem[:start] + new + stem[end:]
    return stem


def _replace_known(stem: str, p: Pseudonymiser) -> tuple[str, int]:
    """Values the project knows (and its listed names), in any letter case."""
    known = [(r.original, r.entity_type) for r in p.mapping.records()]
    known += [(name, "PERSON") for name in p.names]
    spaced, found = _spaced(stem, p), []
    for value, entity_type in sorted(known, key=lambda k: -len(k[0])):
        words = _NAME_SEPARATORS.sub(" ", value)
        for m in re.finditer(
            rf"(?<![^\W_]){re.escape(words)}(?![^\W_])", spaced, re.IGNORECASE
        ):
            if not any(m.start() < end and start < m.end() for start, end, _ in found):
                surrogate = p.mapping.resolve(entity_type, value)
                found.append((m.start(), m.end(), surrogate))
    return _splice(stem, found), len(found)


def _pseudonymise_name(stem: str, p: Pseudonymiser) -> tuple[str, int]:
    stem, count = _replace_known(stem, p)
    result = p.pseudonymise(stem)  # as written, so that a date still reads as one
    stem, count = result.text, count + _span_count(result)
    spaced = _spaced(stem, p)
    result = p.pseudonymise(spaced)
    if result.text == spaced:
        return stem, count
    count += _span_count(result)
    if result.post_replacements or result.transformed:
        return result.text, count  # offsets no longer line up: keep the spaced form
    return _splice(
        stem, [(s.start, s.end, new) for s, new in result.replacements]
    ), count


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
    if a == b or a in b.parents or b in a.parents:
        raise ValueError("the output folder must be outside the source folder")
    if b.exists() and any(b.iterdir()):
        raise ValueError("the output folder must be new or empty")


def _write(out: Path, relative: str, data: bytes) -> None:
    path = out / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "xb") as f:  # never over another file
        f.write(data)


def pseudonymise_tree(
    source: str | os.PathLike,
    out: str | os.PathLike,
    *,
    pseudonymiser: Pseudonymiser,
    suffixes: Collection[str] = TEXT_SUFFIXES,
) -> dict:
    """Write the pseudonymised copy of *source* into the new folder *out*; return the manifest
    with ``left_out``, the number of entries that were not copied."""
    source, out, p = Path(source), Path(out), pseudonymiser
    _check_folders(source, out)
    files, left_out = _text_files(source, suffixes)
    for relative, text in files:  # first reading: learn every value
        p.pseudonymise(text)
        for stem, _ in _parts(relative):
            _pseudonymise_name(stem, p)
    planned, seen = [], {MANIFEST_NAME.casefold()}
    for relative, text in files:
        names, spans = [], 0
        for stem, suffix in _parts(relative):
            new, n = _pseudonymise_name(stem, p)
            if not _is_one_component(new + suffix):
                raise ValueError("a surrogate is not usable in a file name")
            names.append(new + suffix)
            spans += n
        target = "/".join(names)
        if target.casefold() in seen:
            raise ValueError(f"two source files would both be written as {target!r}")
        seen.add(target.casefold())
        result = p.pseudonymise(text)
        planned.append((target, result.text.encode(), spans + _span_count(result)))
    out.mkdir(parents=True, exist_ok=True)
    for target, data, _ in planned:
        _write(out, target, data)
    manifest = {
        "version": MANIFEST_VERSION,
        "project": p.project,
        "mapping_records": sum(1 for _ in p.mapping.records()),
        "files": [
            {"path": t, "sha256": hashlib.sha256(d).hexdigest(), "spans": n}
            for t, d, n in planned
        ],
    }
    _write(out, MANIFEST_NAME, (json.dumps(manifest, indent=2) + "\n").encode())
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
    restored, unmatched, planned, seen = 0, set(), [], set()
    for relative, text in files:
        names = []
        for stem, suffix in _parts(relative):
            name = p.reidentify(stem).text + suffix
            names.append(name if _is_one_component(name) else stem + suffix)
        target = "/".join(names)
        if target.casefold() in seen:
            raise ValueError("two files would be restored under one name")
        seen.add(target.casefold())
        result = p.reidentify(text)
        restored += result.restored
        unmatched.update(result.unmatched)
        planned.append((target, result.text.encode()))
    out.mkdir(parents=True, exist_ok=True)
    for target, data in planned:
        _write(out, target, data)
    return {
        "files": len(planned),
        "restored": restored,
        "unmatched": sorted(unmatched),
        "left_out": left_out,
    }
