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
without the manifest, a known value comes back spelt as the mapping knows it. The same holds
for the values in a text ("20 12 34 56" of a number first read as "20123456"): in a file that
was not changed since, each comes back as it stood there (:func:`_spelled_in_text`), also when
the mapping has another original for it by now (:meth:`~nyms.mapping.MappingStore.as_of`).

In a Markdown file the same rule reads the targets of links and images, ``src`` and ``href``,
code spans of one word, URLs and paths (:mod:`nyms.markdown`), percent escapes included. The
text pass runs first, on every file, as without this; then the names it left in a target get
tokens (:func:`_pseudonymise_links`), which the way back undoes first (:func:`_undo_links`).
So a link target can never change what becomes of the rest of a text. A link to a file of the
folder still points at it, except where a date in the name was moved. The rest is text: a name
in a code span or block is replaced too, since a name in clear costs more than code that does
not run. A file whose front matter writes text as escapes is left out, as YAML is; a token
there (``author: [PERSON_1]``) reads as a YAML list. Under a strategy whose surrogates hold a
space, targets are read as text only. Encodings elsewhere in an accepted file (HTML entities,
percent escapes) are not decoded, so what they hide is not seen. Text already shaped like a
token in the source is taken for one, and is filled in on the way back, also when the value
it then stands for was first read in a link.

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
import time
from bisect import bisect_left
import unicodedata
import uuid
import warnings
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import MappingProxyType
from urllib.parse import quote

from nyms.core import NAME_TITLES, Pseudonymiser
from nyms.detect import uses_crlf
from nyms.documents import EXTRACTORS
from nyms.errors import MappingChangedWarning, OtherRootKeyError
from nyms.mapping import file_lock
from nyms.markdown import SUFFIXES as MARKDOWN_SUFFIXES
from nyms.markdown import front_matter, link_targets
from nyms.spans import WEAK_SCORE, Span

TEXT_SUFFIXES = frozenset(
    {".txt", ".md", ".markdown", ".rst", ".csv", ".tsv", ".json", ".jsonl"}
    | {".yaml", ".yml", ".log"}
)
#: suffixes whose strings may be written as escapes, which the detectors cannot read
_ESCAPING_SUFFIXES = frozenset({".json", ".jsonl", ".yaml", ".yml"})
_ESCAPE = re.compile(
    r"\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8}|\\x[0-9a-fA-F]{2}"
    r"|\b[^\W\d_]''(?=[^\W\d_])"  # O''Hara, as YAML writes an apostrophe in single quotes
)
#: a shorter part of a person's name is not looked for in file names
_MIN_NAME_PART = 3
_MAX_NAME_BYTES = 255
_GENITIVE = r"(?:['’]?s)?"
MANIFEST_NAME = "nyms-manifest.json"
#: 2 adds ``mapping`` (:func:`mapping_state`); a manifest without it (version 1) restores
#: as before, reported as ``"not recorded"``; 3 adds a file's ``spelling``, where a name was
#: written otherwise than the mapping spells it (:func:`_spelling`), and ``targets`` and
#: ``written``, the same for the link targets of a Markdown file (:func:`_pseudonymise_links`);
#: 4 has ``spelled`` in its place, the same for every value in a text of any kind
#: (:func:`_spelled_in_text`), and ``relinks``, which originals the file was written under.
#: A file may also have ``line_ends`` (``"crlf"``), where its text has none left to show them
MANIFEST_VERSION = 4
_NAME_SEPARATORS = re.compile(r"[_\-.+]")
#: a date as names and paths write it, which text seldom does: ``20240305`` (a time may follow:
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
_SEPARATORS = re.compile(r"[ _\-.,+'’@]{0,3}")
#: in a text, what may stand between them: also line ends, brackets and other marks, never a
#: character that could be part of a word
_TEXT_SEPARATORS = re.compile(r"[\s_\-‐-―.,+'’@/\\():;&*|\"]{0,40}")
#: ``(0, _RESPACED, case, gaps)``: the value's letters and digits with other characters
#: between them, each gap its place and what stands there ("2 " of "20 12")
_RESPACED = -1
_GAP = re.compile(r"(\d{1,4})(\D.*)", re.DOTALL)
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
    if suffix in MARKDOWN_SUFFIXES and _ESCAPE.search(front_matter(text)):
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


class _Known:
    """:func:`_known_values` to look for in names and paths: a value is tried only where its
    first word stands, and its pattern is compiled when it is first tried."""

    def __init__(self, values: list[tuple[str, str, str]]):
        self._by_word: dict[str, list[int]] = {}
        self._values = values
        self._patterns: dict[int, re.Pattern] = {}
        for i, (sought, *_) in enumerate(values):
            first = _WORD.search(_spaced(sought))
            self._by_word.setdefault(first[0].casefold() if first else "", []).append(i)

    def _pattern(self, i: int) -> re.Pattern:
        if i not in self._patterns:
            sought, entity_type, _ = self._values[i]
            # a genitive ending on a name stays outside what is replaced
            ending = _GENITIVE if entity_type in ("PERSON", "ORG") else ""
            self._patterns[i] = re.compile(
                rf"(?<![^\W_]){re.escape(_spaced(sought))}(?={ending}(?![^\W_]))",
                re.IGNORECASE,
            )
        return self._patterns[i]

    def find(self, spaced: str) -> list[tuple[int, int, str, str]]:
        """``(start, end, type, value)`` of every known value in a :func:`_spaced` name."""
        words = {w.casefold() for w in _WORD.findall(spaced)} | {""}
        words |= {w[:-1] for w in words if w.endswith("s")}  # a genitive
        return [
            (m.start(), m.end(), *self._values[i][1:])
            for i in sorted(i for w in words for i in self._by_word.get(w, ()))
            for m in self._pattern(i).finditer(spaced)
        ]


def _known(p: Pseudonymiser) -> _Known:
    """What *p* knows now, built once per state of the mapping."""
    key = ("names in paths", tuple(p.names))
    return p.mapping.memo(key, lambda: _Known(_known_values(p)))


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
    written_apart = [m.span() for m in _NAME_DATE.finditer(stem) if m["a"] or m["b"]]
    # one that stays would give away how far the dates of the text were moved
    as_written += [
        Span(m.start(), m.end(), "DATE", m[0], 1.0, "name_date")
        for m in _NAME_DATE.finditer(stem)
        if not any(d.start <= m.start() and m.end() <= d.end for d in dates)
    ]
    spans = sensitive(as_written) + sensitive(
        s
        for s in p.detect(spaced)
        if not any(s.overlaps(d) for d in dates)
        and not any(a < s.end and s.start < b for a, b in written_apart)
    )
    found = _known(p).find(spaced)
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


def _spelling(
    written: str, value: str, *, separators: re.Pattern = _SEPARATORS
) -> tuple[int, int, str, list[str]] | None:
    """How *written* spells some words of *value*, saying nothing of what they are, or
    ``None`` when it does so in no way this can say. The letter case is one for all words, or
    one for each with commas between.

    >>> _spelling("jensen", "Hans Jensen"), _spelling("HANS_JENSEN", "Hans Jensen")
    ((1, 1, 'lower', []), (0, 2, 'upper', ['_']))
    >>> _spelling("Hans-JENSEN", "Hans Jensen"), _spelling("Bo", "Hans Jensen")
    ((0, 2, 'as is,upper', ['-']), None)
    >>> _spelling("20 12 34 56", "20123456"), _spelling("0102031234", "010203-1234")
    ((0, -1, 'as is', ['2 ', '4 ', '6 ']), (0, -1, 'as is', []))
    """
    words = _WORD.findall(value)
    folded = [w.casefold() for w in words]
    mine = list(_WORD.finditer(written))
    here = [m[0].casefold() for m in mine]
    gaps = [written[a.end() : b.start()] for a, b in zip(mine, mine[1:])]
    for first in range(len(words) - len(here) + 1) if here else ():
        if folded[first : first + len(here)] != here:
            continue
        pairs = [(m[0], w) for m, w in zip(mine, words[first:])]
        one = [c for c, f in _CASES.items() if all(f(w) == m for m, w in pairs)]
        each = [next((c for c, f in _CASES.items() if f(w) == m), "") for m, w in pairs]
        how = (first, len(here), one[0] if one else ",".join(each), gaps)
        if _spelled(value, *how, separators=separators) == written:
            return how
    gaps, count = [], 0
    for run in re.finditer(r"[^\W_]+|[\W_]+", written):
        if run[0][0].isalnum():
            count += len(run[0])
        else:
            gaps.append(f"{count}{run[0]}")
    for case in _CASES:
        how = (0, _RESPACED, case, gaps)
        if _spelled(value, *how, separators=separators) == written:
            return how
    return None


#: a word of a value: a run of letters and digits
_WORD = re.compile(r"[^\W_]+")


def _respaced(
    value: str, case: str, gaps: list[str], separators: re.Pattern
) -> str | None:
    """The letters and digits of *value* with *gaps* between them, or ``None``."""
    bare, out, done = "".join(_WORD.findall(value)), "", 0
    if case not in _CASES or len(_CASES[case](bare)) != len(bare):
        return None
    bare = _CASES[case](bare)
    for gap in gaps:
        m = _GAP.fullmatch(gap)
        if (
            not m
            or not separators.fullmatch(m[2])
            or not done <= int(m[1]) <= len(bare)
        ):
            return None
        out += bare[done : int(m[1])] + m[2]
        done = int(m[1])
    return out + bare[done:]


def _spelled(
    value: str,
    first: int,
    count: int,
    case: str,
    gaps: list[str],
    *,
    separators: re.Pattern = _SEPARATORS,
) -> str | None:
    """The words of *value* that a :func:`_spelling` says, or ``None`` when it does not fit
    (a manifest is only a file in a folder: anyone may have changed it)."""
    words = _WORD.findall(value)
    if (first, count, case, gaps) == _WHOLE:
        return value
    if count == _RESPACED:
        return _respaced(value, case, gaps, separators)
    if (
        not (0 <= first and 1 <= count and first + count <= len(words))
        or len(gaps) != count - 1
        or not all(separators.fullmatch(g) for g in gaps)
    ):
        return None
    cases = case.split(",")
    cases = cases * count if len(cases) == 1 else cases
    if len(cases) != count or not set(cases) <= _CASES.keys():
        return None
    chosen = [_CASES[c](w) for c, w in zip(cases, words[first : first + count])]
    return chosen[0] + "".join(g + w for g, w in zip(gaps, chosen[1:]))


def _runs(
    stem: str, p: Pseudonymiser, found: list[tuple[int, int, str, str]]
) -> list[tuple[int, int, str, str]]:
    """*found* (``(start, end, type, value)``) in order, apart, and outside the tokens."""
    tokens = [
        m.span()
        for pattern in (_BRACKET_TOKEN, p.token_re)
        for m in pattern.finditer(stem)
    ]
    runs: list[list] = []
    for start, end, entity_type, value in sorted(found, key=lambda f: (f[0], -f[1])):
        if any(start < b and a < end for a, b in tokens):
            continue
        if runs and start < runs[-1][1]:  # overlapping findings: replace all they cover
            run = runs[-1]
            if end > run[1]:
                run[1], run[3] = end, stem[run[0] : end]
            continue
        runs.append([start, end, entity_type, value])
    return [tuple(run) for run in runs]


def _pseudonymise_name(stem: str, p: Pseudonymiser) -> tuple[str, list[Spelling], int]:
    """*stem* with tokens for what is sensitive in it, how those were written where the
    mapping spells them otherwise, and how many were put in."""
    stem = unicodedata.normalize("NFC", stem)
    out, done, spellings = "", 0, []
    runs = _runs(stem, p, _name_findings(stem, p))
    for start, end, entity_type, value in runs:
        surrogate, suffix = p.mapping.resolve(entity_type, value)
        out += stem[done:start]
        written = stem[start:end].removesuffix(suffix)
        original = p.mapping.original(surrogate) or written
        how = _spelling(written, original) if written != original else None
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
    originals = _originals(p)
    if not originals:
        return stem

    def original(m: re.Match) -> str:
        value = originals[m[0]]
        how = spellings.get(m.start())
        return (_spelled(value, *how) if how else None) or value

    return _any_surrogate(p).sub(original, stem)


def _originals(p: Pseudonymiser) -> dict[str, str]:
    return p.mapping.memo(
        "originals", lambda: {r.surrogate: r.original for r in p.mapping.records()}
    )


def _any_surrogate(p: Pseudonymiser) -> re.Pattern:
    """Any surrogate of the project, the longest first; matches nothing when there is none."""

    def compiled():
        longest_first = sorted(_originals(p), key=len, reverse=True)
        return re.compile("|".join(map(re.escape, longest_first)) or r"(?!)")

    return p.mapping.memo("any surrogate", compiled)


# -- link targets of a Markdown file ----------------------------------------
_PERCENT = re.compile(r"(?:%[0-9a-fA-F]{2})+")
#: how a value stands in a link target, by the number the manifest gives
_ENCODINGS = (
    str,
    lambda s: s.replace(" ", "%20"),
    lambda s: quote(s, safe=""),
    lambda s: _PERCENT.sub(lambda m: m[0].lower(), quote(s, safe="")),
    # an accent apart from its letter, as macOS often writes a file's name
    lambda s: quote(unicodedata.normalize("NFD", s), safe=""),
    lambda s: _PERCENT.sub(
        lambda m: m[0].lower(), quote(unicodedata.normalize("NFD", s), safe="")
    ),
)
#: in place of a :data:`Spelling`'s words: the whole value, as the mapping has it
_WHOLE = (0, 0, "as is", [])


#: a character and the marks written after it
_LETTER_AND_MARKS = re.compile(r".[\u0300-\u036f]*", re.DOTALL)


def _decoded(target: str) -> tuple[str, list[int]]:
    """*target* without its percent escapes, and where each character of that starts in
    *target* (the end last). Escapes that are not UTF-8 stay as they are, and an accent
    written apart from its letter is read with it.

    >>> _decoded("J%C3%B8rgen")
    ('Jørgen', [0, 1, 7, 8, 9, 10, 11])
    >>> _decoded("A%CC%8Ase")
    ('Åse', [0, 7, 8, 9])
    """
    out, starts, done = "", [], 0
    for m in _PERCENT.finditer(target):
        try:
            text = bytes.fromhex(m[0].replace("%", "")).decode("utf-8")
        except UnicodeDecodeError:
            continue
        out += target[done : m.start()] + text
        starts += range(done, m.start())
        at = m.start()
        for c in text:
            starts.append(at)
            at += 3 * len(c.encode("utf-8"))
        done = m.end()
    return _composed(out + target[done:], [*starts, *range(done, len(target) + 1)])


def _composed(text: str, starts: list[int]) -> tuple[str, list[int]]:
    """*text* in NFC, and *starts* (a place for each of its characters, the end last) for that."""
    if unicodedata.is_normalized("NFC", text):
        return text, starts
    out, places = "", []
    for m in _LETTER_AND_MARKS.finditer(text):
        letter = unicodedata.normalize("NFC", m[0])
        out += letter
        places += [starts[m.start()]] * len(letter)
    return out, [*places, starts[-1]]


def _target_findings(
    plain: str, p: Pseudonymiser, known: _Known
) -> list[tuple[int, int, str, str]]:
    """As :func:`_name_findings`, for a link target the text pass has been over: what it could
    not read there. A date it left or moved stays as it is."""
    spaced = _spaced(plain)
    dates = [s for s in p.detect(plain) if s.entity_type == "DATE"]
    compact = [
        Span(m.start(), m.end(), "DATE", m[0], 1.0, "name_date")
        for m in _NAME_DATE.finditer(plain)
        if not any(d.start < m.end() and m.start() < d.end for d in dates)
    ]
    # a guess at a name is not enough: "Final_Report.pdf"
    read = [
        s
        for s in p.detect(spaced)
        if s.entity_type != "DATE"
        and (s.entity_type != "PERSON" or s.score >= WEAK_SCORE)
        and not any(s.overlaps(d) for d in (*dates, *compact))
    ]
    accepted, rejected = p.policy.split(read + compact)
    accepted += [k for k in rejected if p.policy.transforms(k)]
    found = known.find(spaced)
    covered = [(start, end) for start, end, *_ in found]
    found += [
        (s.start, s.end, s.entity_type, plain[s.start : s.end])
        for s in accepted
        if not any(a <= s.start and s.end <= b + 1 for a, b in covered)
    ]
    return found


#: what may stand between the parts of an undone token
_BETWEEN = re.compile(r"(?:[ _\-.,+'’@]|%(?:20|5[Ff]|2[DdEeCcBb7]|40)){0,3}")

#: What a token in a link target was before :func:`_pseudonymise_links` put it there: words of
#: the value (``[first, count, case, gaps, encoding]``: a :data:`Spelling`, then an index of
#: :data:`_ENCODINGS`), each followed by the token the text pass had put in for them, if any
#: (``[..., surrogate]``), and the characters between those.
Parts = list


def _words(value: str) -> set[str]:
    return {w.casefold() for w in _WORD.findall(value)}


def _as_encoded(raw: str, plain: str, original: str) -> list | None:
    """*raw*, which reads *plain*, as words of *original*: a part of :data:`Parts`."""
    for way in (_spelling(plain, original), _WHOLE):
        for number, encode in enumerate(_ENCODINGS if way else ()):
            if encode(_spelled(original, *way) or "") == raw:
                return [*way, number]
    return None


def _parts_of(
    target: str,
    first: int,
    last: int,
    original: str,
    replaced: list[tuple[int, int, str]],
) -> Parts | None:
    """``target[first:last]`` (the text pass's output) as :data:`Parts` of a token that stands
    for *original*, or ``None`` when nothing here says it exactly. *replaced* is what the text
    pass put in, and what stood there."""
    inside = [r for r in replaced if first <= r[0] and r[1] <= last]
    parts: Parts = []
    done = first
    for start, end, source in [*inside, (last, last, "")]:
        bit = target[done:start]
        done = end
        whole = None if _BETWEEN.fullmatch(bit) else _encoded_part(bit, original)
        before = "" if whole else _BETWEEN.match(bit)[0]
        rest = "" if whole else bit[len(before) :]
        after = next(
            rest[k:] for k in range(len(rest) + 1) if _BETWEEN.fullmatch(rest, k)
        )
        words = rest[: len(rest) - len(after)]
        if words and not (whole := _encoded_part(words, original)):
            return None
        parts += [part for part in (before, whole, after) if part]
        if source:
            token = _as_encoded(source, source, original)
            if token is None:
                return None
            parts.append([*token, target[start:end]])
    return parts


def _encoded_part(raw: str, original: str) -> list | None:
    return _as_encoded(raw, _decoded(raw)[0], original)


def _joined(
    parts: Parts,
    original: str,
    originals: Mapping[str, str],
    *,
    as_written: bool = False,
) -> tuple[str, dict[int, str]] | None:
    """:data:`Parts` as the text they stand for: what the text pass had made of it, or with
    *as_written* what it read; and the words each token of the text pass in it stood for, by
    its offset. ``None`` when they are not words of the value, each once, with what may stand
    between them; a token among them must stand for no other word either, so a manifest that
    somebody changed cannot bring in another name, nor one twice."""
    out, used, tokens = "", set(), {}
    words = [part for part in parts if not isinstance(part, str)]
    if not words:
        return None
    for part in parts:
        if isinstance(part, str):
            if not _BETWEEN.fullmatch(part):
                return None
            out += part
            continue
        first, count, case, gaps, number, *token = part
        spelled = _spelled(original, first, count, case, gaps)
        if spelled is None or (not count and len(words) > 1):
            return None
        mine = set(range(first, first + min(count, len(original))))
        if mine & used:
            return None
        used |= mine
        if token and not as_written:
            # "Nordvang" of a firm, in a token of the person who has that name
            if not _words(spelled) <= _words(originals.get(token[0], "")):
                return None
            tokens[len(out)] = _ENCODINGS[number](spelled)
            out += token[0]
        else:
            out += _ENCODINGS[number](spelled)
    return out, tokens


def _text_pass(result, p: Pseudonymiser, text: str) -> list[tuple[int, int, str]]:
    """``(start, end, source)`` in *text* (its output) of every name the text pass replaced:
    the surrogate, and what stood there. Empty with a second stage, whose offsets differ."""
    if result.post_replacements:
        return []
    found, moved = [], 0
    for span, new in sorted(
        [*result.replacements, *result.transformed], key=lambda r: r[0].start
    ):
        start = span.start + moved
        moved += len(new) - span.length
        surrogate = _any_surrogate(p).match(new)
        if span.entity_type not in ("PERSON", "ORG") or not surrogate:
            continue
        suffix = new[surrogate.end() :]
        if text.startswith(new, start) and span.text.endswith(suffix):
            source = span.text[: len(span.text) - len(suffix)]
            found.append((start, start + surrogate.end(), source))
    return found


def _as_it_was(
    target: str, replaced: list[tuple[int, int, str]]
) -> tuple[str, list[int], list[int]]:
    """*target* before the text pass *replaced* names in it and without its percent escapes,
    where each character of that starts in the one before the text pass, and where each of
    those stands in *target* now."""
    read, back, done = "", [], 0
    for start, end, source in replaced:
        read += target[done:start] + source
        back += [*range(done, start), *[start] * len(source)]
        done = end
    read += target[done:]
    back += range(done, len(target) + 1)
    return (*_decoded(read), back)


def _read_target(
    target: str, p: Pseudonymiser, known: _Known, replaced: list[tuple[int, int, str]]
) -> list[tuple[int, int, str, str]]:
    """``(start, end, type, value)`` of each name in *target* as :func:`_as_it_was`, a link
    target the text pass has been over: percent escapes are read, and the names the text pass
    *replaced* are read with what stands around them ("Hans_Jensen" is one name, not two)."""
    plain, *_ = _as_it_was(target, replaced)
    return _runs(plain, p, _target_findings(plain, p, known))


def _surrogate_in_link(
    p: Pseudonymiser, entity_type: str, value: str
) -> tuple[str, str]:
    """:meth:`MappingStore.resolve` for a name in a link target, except that it leaves what
    the texts already use as it is: "Mette Holm" in a link does not turn the "Mette Holms" of
    a text, whose token is written, into a genitive."""
    known = p.mapping.surrogate_of
    if known(entity_type, value) is None and any(
        known(entity_type, value + genitive) is not None
        for genitive in ("s", "'s", "\u2019s")
    ):
        return p.mapping.add(entity_type, value), ""
    return p.mapping.resolve(entity_type, value)


def _placed(
    target: str,
    p: Pseudonymiser,
    replaced: list[tuple[int, int, str]],
    names: list[tuple[int, int, str, str]],
) -> list[tuple[int, int, str, str]]:
    """*names* (:func:`_read_target`) by where they stand in *target* now, those left out that
    share a part of a token with something else."""
    plain, at, back = _as_it_was(target, replaced)
    inside = {start: end for start, end, _ in replaced}
    placed = []
    for start, end, entity_type, value in names:
        _, suffix = _surrogate_in_link(p, entity_type, value)
        first, stop = (
            back[at[start]],
            at[start + len(plain[start:end].removesuffix(suffix))],
        )
        last = back[stop - 1]  # where its last character stands
        last = inside.get(last, last + 1)
        if any(
            first < b and a < last and not first <= a < b <= last
            for a, b, _ in replaced
        ):
            continue
        placed.append((first, last, entity_type, value))
    return placed


def _pseudonymise_target(
    target: str,
    p: Pseudonymiser,
    replaced: list[tuple[int, int, str]],
    names: list[tuple[int, int, str, str]],
) -> tuple[str, list]:
    """*target* with one token for each of its *names*, and ``[offset of the token, parts]``
    for each that is not one word, the value itself. What nothing can bring back exactly stays."""
    out, done, changes = "", 0, []
    for first, last, entity_type, value in _placed(target, p, replaced, names):
        surrogate, _ = _surrogate_in_link(p, entity_type, value)
        raw = target[first:last]
        if first < done:
            continue
        original = p.mapping.original(surrogate) or value
        if " " not in original and (first, last, original) in replaced:
            continue
        parts = _parts_of(target, first, last, original, replaced)
        joined = _joined(parts, original, _originals(p)) if parts else None
        if joined is None or joined[0] != raw:
            continue
        out += target[done:first]
        changes.append([len(out), parts])
        out += surrogate
        done = last
    return out + target[done:], changes


def _read_links(result, p: Pseudonymiser) -> list[tuple[int, int, list, list]]:
    """``(start, end, replaced, names)`` of every link target in the text of *result* (what
    the text pass returned; a line end counts as one character). Nothing new gets a token
    here: the targets of every file are read with what the texts and file names taught."""
    text = result.text.replace("\r\n", "\n") if uses_crlf(result.text) else result.text
    if any(" " in surrogate for surrogate in _originals(p)):
        return []
    replaced = _text_pass(result, p, text)
    starts = [start for start, *_ in replaced]
    known, read = _known(p), []
    for start, end, _ in link_targets(text):
        mine = replaced[bisect_left(starts, start) : bisect_left(starts, end)]
        here = [(a - start, b - start, source) for a, b, source in mine if b <= end]
        read.append((start, end, here, _read_target(text[start:end], p, known, here)))
    return read


def _spelled_in_text(result, p: Pseudonymiser, links: list) -> list[list]:
    """How the text pass's values were written in the text of *result*, where the mapping has
    them otherwise: ``[*spelling, offsets]``, the spelling (:func:`_spelling`) and where the
    surrogates of values written so stand (a line end counts as one character). What none of
    those says (a value with a word more or less) is left to the mapping."""
    text = result.text.replace("\r\n", "\n") if uses_crlf(result.text) else result.text
    originals, places = _originals(p), {}
    for m in _any_surrogate(p).finditer(text):
        places.setdefault(m[0], []).append(m.start())
    sources = {}
    for surrogate, forms in p.written_forms(result).items():
        if len(forms) == len(places.get(surrogate, ())):  # each lines up with its own
            sources |= {at: (surrogate, f) for at, f in zip(places[surrogate], forms)}
    for start, _, here, _ in links:  # a name beside others in a link target
        for a, b, source in here:
            sources[start + a] = (text[start + a : start + b], source)
    found: dict[str, list] = {}
    for at, (surrogate, source) in sorted(sources.items()):
        original = originals[surrogate]
        if source == original or at not in places.get(surrogate, ()):
            continue
        if how := _spelling(source, original, separators=_TEXT_SEPARATORS):
            found.setdefault(json.dumps(how), [*how, []])[-1].append(at)
    return list(found.values())


def _pseudonymise_links(result, p: Pseudonymiser, read: list) -> tuple[str, dict]:
    """The text of *result* with tokens for the names it could not read in link targets
    (*read*, from :func:`_read_links`), and what the way back needs: ``targets``, ``[offset,
    target, changes]`` of each target this changed, with which :func:`_undo_links` gives the
    text pass's output back exactly. Offsets count a line end as one character."""
    crlf = uses_crlf(result.text)
    text = result.text.replace("\r\n", "\n") if crlf else result.text
    relinks = p.mapping.relinks
    out, length, done, targets = [], 0, 0, []
    for start, end, here, names in read:
        target, changes = _pseudonymise_target(text[start:end], p, here, names)
        if changes:
            out += [text[done:start], target]
            targets.append([length + start - done, target, changes])
            length += start - done + len(target)
            done = end
    if (
        p.mapping.relinks != relinks
    ):  # a value got another original on the way: say it by that
        return _pseudonymise_links(result, p, read)
    new = "".join(out) + text[done:]
    if _undo_links(new, p, [(at, t, dict(c)) for at, t, c in targets])[0] != text:
        return result.text, {}
    found = {"targets": targets} if targets else {}
    return new.replace("\n", "\r\n") if crlf else new, found


def _undo_links(
    text: str,
    p: Pseudonymiser,
    places: list[tuple[int, str, dict]],
    *,
    as_written: bool = False,
) -> tuple[str, dict[int, str]]:
    """*text* with the targets at *places* (``(offset, target, {offset: parts})``) as they
    were before :func:`_pseudonymise_links`, or with *as_written* before the text pass; and
    what each token this put back stood for, by its offset."""
    out, done, length, tokens = [], 0, 0, {}
    originals = _originals(p)
    for at, target, changes in places:
        pieces, end = [text[done:at]], 0
        for m in _any_surrogate(p).finditer(target):
            parts = changes.get(m.start())
            joined = parts and _joined(
                parts, originals[m[0]], originals, as_written=as_written
            )
            if not joined:
                continue
            pieces.append(target[end : m.start()])
            start = length + sum(map(len, pieces))
            tokens |= {start + k: words for k, words in joined[1].items()}
            pieces.append(joined[0])
            end = m.end()
        pieces.append(target[end:])
        out.append("".join(pieces))
        length += len(out[-1])
        done = at + len(target)
    return "".join(out) + text[done:], tokens


def _places_in_edited(text: str, recorded: Mapping[str, list[dict]]) -> list:
    """The places of recorded targets in a text that was edited or is new: the same target
    again, the first with the first spelling it had, and so on."""
    seen: dict[str, int] = {}
    places = []
    for start, end, _ in link_targets(text):
        target = text[start:end]
        if uses := recorded.get(target):
            nth = seen[target] = seen.get(target, -1) + 1
            places.append((start, target, uses[min(nth, len(uses) - 1)]))
    return places


#: a value that is words and blanks only, and ``](`` with a path, no blank, no parenthesis
_NAME_WORDS = re.compile(r"[^\W\d_]+(?: [^\W\d_]+)+")
_NEW_LINK = re.compile(r"(?<=\]\()[^\s()<>]*/[^\s()<>]*(?=\))")


def _reidentify_recorded(
    text: str,
    p: Pseudonymiser,
    *,
    linked: Pseudonymiser,
    unchanged: _Recorded | None = None,
    recorded: Mapping[str, list[dict]] = MappingProxyType({}),
):
    """As ``p.reidentify(text)``, after what :func:`_pseudonymise_links` did is undone: from
    *unchanged* when the file is as it was written, each value as it stood there, else
    wherever a *recorded* target stands. A path in a link that a model wrote in such a text
    gets its names without blanks, or it would be no link. *p* and *linked* have the
    originals that the text and its link targets were written under."""
    crlf = uses_crlf(text)
    lines = text.replace("\r\n", "\n") if crlf else text
    originals = _originals(p)
    written = {}
    if unchanged is not None:
        undone, stood_for = _undo_links(lines, linked, unchanged.places)
        # version 3 numbered every surrogate; reidentify numbers those that stand alone
        old = {m.start(): i for i, m in enumerate(_any_surrogate(p).finditer(undone))}
        for number, (at, surrogate) in enumerate(p.standing(undone)):
            how = unchanged.spelled.get(at) or unchanged.numbered.get(old.get(at))
            if at in stood_for:
                written[number] = (surrogate, stood_for[at])
            elif how and (
                spelled := _spelled(
                    originals[surrogate], *how, separators=_TEXT_SEPARATORS
                )
            ):
                written[number] = (surrogate, spelled)
    else:
        places = _places_in_edited(lines, recorded)
        undone, _ = _undo_links(lines, linked, places, as_written=True)

        def without_blanks(m: re.Match) -> str:
            value = originals[m[0]]
            return value.replace(" ", "%20") if _NAME_WORDS.fullmatch(value) else m[0]

        undone = _NEW_LINK.sub(
            lambda m: _any_surrogate(p).sub(without_blanks, m[0]), undone
        )
    result = p.reidentify(
        undone.replace("\n", "\r\n") if crlf else undone, written=written, alone=False
    )
    count = len(_any_surrogate(p).findall(text)) - len(
        _any_surrogate(p).findall(undone)
    )
    return replace(result, restored=result.restored + max(count, 0))


def _checked(spelling, *, numbers: int) -> tuple | None:
    """A spelling from a manifest when it is one: *numbers* integers, a letter case, the
    separators, and for a link target the encoding."""
    *places, case, gaps = spelling[: numbers + 2]
    if (
        len(places) == numbers
        and all(type(n) is int for n in places)
        and isinstance(case, str)
        and isinstance(gaps, list)
        and all(isinstance(g, str) for g in gaps)
    ):
        return (*places, case, gaps)
    return None


def _entries(manifest: dict | None) -> Iterator[tuple[str, dict]]:
    files = manifest.get("files") if manifest else None
    for entry in files if isinstance(files, list) else ():
        if isinstance(entry, dict) and isinstance(entry.get("path"), str):
            yield unicodedata.normalize("NFC", entry["path"]), entry


def _recorded_spellings(
    manifest: dict | None,
) -> dict[tuple[str, int], dict[int, tuple]]:
    """``{(path, component): {offset: spelling}}`` from a manifest; what is malformed in it is
    left out."""
    found: dict[tuple[str, int], dict[int, tuple]] = {}
    for path, entry in _entries(manifest):
        try:
            for spelling in entry.get("spelling", ()):
                if how := _checked(spelling, numbers=4):
                    component, offset, *how = how
                    found.setdefault((path, component), {})[offset] = tuple(how)
        except (TypeError, ValueError, KeyError):
            continue
    return found


def _checked_parts(parts) -> Parts | None:
    """The parts of a token from a manifest when they are some."""
    checked: Parts = []
    for part in parts if isinstance(parts, list) else ():
        if isinstance(part, str):  # what it may be, _joined() checks
            checked.append(part)
        elif isinstance(part, list) and len(part) in (5, 6) and type(part[4]) is int:
            how = _checked(part, numbers=2)
            if how is None or not 0 <= part[4] < len(_ENCODINGS):
                return None
            if not all(isinstance(token, str) for token in part[5:]):
                return None
            checked.append([*how, *part[4:]])
        else:
            return None
    return checked or None


@dataclass(frozen=True)
class _Recorded:
    """What a manifest says of one text."""

    sha256: str = ""
    #: ``(offset, target, {offset: parts})`` of each link target :func:`_pseudonymise_links`
    #: changed
    places: list = field(default_factory=list)
    #: how values were written, by the offset of their surrogate (:func:`_spelled_in_text`)
    spelled: Mapping[int, tuple] = field(default_factory=dict)
    #: the same by the surrogate's number in the text, from a manifest of version 3
    numbered: Mapping[int, tuple] = field(default_factory=dict)
    #: how many relinks the mapping had seen when the names and the text were written, and
    #: when the link targets were (``None``: not said, before version 4)
    relinks: tuple[int, int] | None = None
    #: the text had CRLF line ends, all of them inside values, so what was written has none
    crlf: bool = False


def _relinks(entry: dict, manifest: dict) -> tuple[int, int] | None:
    said = entry.get("relinks", [0, 0])
    fits = isinstance(said, list) and [type(n) for n in said] == [int, int]
    version = manifest.get("version")
    return tuple(said) if fits and type(version) is int and version >= 4 else None


def _recorded_texts(manifest: dict | None) -> dict[str, _Recorded]:
    """What a manifest says of each text, by its path; of a file with something malformed in
    it, nothing but its hash."""
    found: dict[str, _Recorded] = {}
    for path, entry in _entries(manifest):
        places, written, spelled = [], {}, {}
        try:
            for at, target, changes in entry.get("targets", ()):
                if type(at) is not int or not isinstance(target, str) or not target:
                    raise ValueError
                parts = {k: _checked_parts(v) for k, v in changes if type(k) is int}
                places.append((at, target, parts))
            for spelling in entry.get("written", ()):
                if how := _checked(spelling, numbers=3):
                    written[how[0]] = how[1:]
            for *spelling, offsets in entry.get("spelled", ()):
                if how := _checked(spelling, numbers=2):
                    spelled |= {at: how for at in offsets if type(at) is int}
        except (TypeError, ValueError, KeyError, IndexError):
            places, written, spelled = [], {}, {}
        sha256, relinks = str(entry.get("sha256")), _relinks(entry, manifest)
        crlf = entry.get("line_ends") == "crlf"
        found[path] = _Recorded(sha256, places, spelled, written, relinks, crlf)
    return found


def _by_target(places: Iterable[tuple[int, str, dict]]) -> dict[str, list[dict]]:
    found: dict[str, list[dict]] = {}
    for _, target, spellings in places:
        found.setdefault(target, []).append(spellings)
    return found


def _fits(places: list, text: str) -> bool:
    """Whether every place of a manifest is where it says, in order and apart."""
    done = 0
    text = text.replace("\r\n", "\n") if uses_crlf(text) else text
    for at, target, _ in places:
        if at < done or not text.startswith(target, at):
            return False
        done = at + len(target)
    return True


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
        try:
            key = p.existing_key()
        except OtherRootKeyError:
            status = "other key"
        except (ValueError, OSError):
            status = "no key"
        else:
            if key is None:
                status = "no key"
            else:
                status = None if was_key == _key_id(key, nonce) else "other key"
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
#: a lock file that is still being taken is this young, in seconds
_TAKING_A_LOCK = 60


def _clean_partial(parent: Path) -> None:
    """Remove the partial folders that a killed run left in *parent*: on the way back they
    hold originals. One whose run still holds its lock stays, and so does one without a lock
    (written before there was one) or one that is not this user's. A lock file that a run
    never came to hold goes too."""
    try:
        locks = list(parent.glob(".nyms-partial-*.lock"))
        locks += [
            new
            for new in parent.glob(".nyms-partial-*.new")
            if time.time() - new.lstat().st_mtime > _TAKING_A_LOCK
        ]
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
    for relative, text in files:
        for stem, _ in _parts(relative):
            _pseudonymise_name(stem, p)
    # every text and name is final before a link target is: what a target teaches is a new
    # value, and with it a text could come out otherwise than without the links
    results = [p.pseudonymise(text) for _, text in files]
    planned, read = [], []
    for (relative, _), result in zip(files, results):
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
        markdown = relative.suffix.lower() in MARKDOWN_SUFFIXES
        read.append(_read_links(result, p) if markdown else [])
        how = {"spelling": spelling, "spelled": _spelled_in_text(result, p, read[-1])}
        planned.append(("/".join(names), how, spans))
    written, relinks = [], p.mapping.relinks
    for (target, how, spans), (_, text), result, links in zip(
        planned, files, results, read
    ):
        new_text, found = _pseudonymise_links(result, p, links)
        spans += sum(len(changes) for _, _, changes in found.get("targets", ()))
        now = p.mapping.relinks
        found["relinks"] = [relinks, now] if now else []
        if uses_crlf(text) and "\n" not in new_text:
            found["line_ends"] = "crlf"
        how = {k: v for k, v in {**how, **found}.items() if v}
        spans += _span_count(result)
        written.append((target, new_text.encode(), spans, how))
    planned = written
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
    recorded = _recorded_texts(manifest)
    anywhere = _by_target(place for r in recorded.values() for place in r.places)
    files, left_out = _text_files(source, suffixes, written_by_nyms=True)
    restored, unmatched, planned, shown = 0, set(), [], []
    for relative, text in files:
        names, path = [], unicodedata.normalize("NFC", relative.as_posix())
        shown.append(path)
        mine = recorded.get(path, _Recorded())
        then, linked = (
            (p, p) if mine.relinks is None else (p.as_of(n) for n in mine.relinks)
        )
        for i, (stem, suffix) in enumerate(_parts(relative)):
            stem = unicodedata.normalize("NFC", stem)
            name = _restore_name(stem, then, spellings.get((path, i), {})) + suffix
            names.append(name if _is_one_component(name) else stem + suffix)
        same = hashlib.sha256(text.encode()).hexdigest() == mine.sha256
        if same and _fits(mine.places, text):
            result = _reidentify_recorded(text, then, linked=linked, unchanged=mine)
        elif manifest and relative.suffix.lower() in MARKDOWN_SUFFIXES:
            targets = {**anywhere, **_by_target(mine.places)}
            result = _reidentify_recorded(text, then, linked=linked, recorded=targets)
        else:
            result = then.reidentify(text)
        if same and mine.crlf and not uses_crlf(result.text):
            result = replace(result, text=result.text.replace("\n", "\r\n"))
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
