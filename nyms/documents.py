"""The text of a document file, for reading only: a ``.docx`` with the standard library, a
``.pdf`` with ``pypdf`` (the ``pdf`` extra).

What comes out is the text of the body, headers, footers, footnotes, endnotes and comments,
one paragraph a line, table cells included. Nothing else of the file is carried over:
formatting, pictures, charts, document properties (author, company) and tracked deletions
stay behind, which is what pseudonymising a copy wants. There is no way back into the
original layout; a re-identified answer is text. Ruby readings are dropped. Text shown in
capitals by its style is stored as typed, so a name typed in lower case comes out in lower
case, where detectors see it less well.

:data:`EXTRACTORS` maps a suffix to such a function; another format is one more
``path -> str`` entry, given to :func:`nyms.tree.pseudonymise_tree`.

A PDF is read the same way, one way only (nyms#6): the text layer of its pages, in the order
``pypdf`` finds it. A scan has no text layer and comes out empty; letters a PDF places one
by one may come out spaced (``H a n s``), where no detector reads a name, so **check the
text of a PDF before sharing it**. Without ``pypdf`` installed, ``.pdf`` is not in
:data:`EXTRACTORS`, and a folder run leaves PDF files out, as it does any unknown file.
"""

from __future__ import annotations

import re
import zipfile
from collections.abc import Callable, Iterator, Mapping
from importlib import metadata
from importlib.util import find_spec
from pathlib import Path
from types import MappingProxyType
from xml.etree import ElementTree
from xml.parsers import expat

#: the parts of a .docx that hold running text, in reading order
_DOCX_PARTS = re.compile(
    r"word/(?P<kind>header|document|footer|footnotes|endnotes|comments)\d*\.xml"
)
_PART_ORDER = ("header", "document", "footer", "footnotes", "endnotes", "comments")
#: limits on what is unpacked (a zip bomb is far beyond them, a long book well within)
MAX_UNPACKED_BYTES = 32 * 1024 * 1024
MAX_PARTS = 100
MAX_PARAGRAPHS = 200_000
_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
#: the same vocabulary in a file saved as "Strict Open XML": read as the one above, or such
#: a file would come out empty, its names unread and nothing said
_STRICT_WORD = "{http://purl.oclc.org/ooxml/wordprocessingml/main}"
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
#: elements that stand between words: without a character for them, words run together
#: and a name hides inside the result
_MARKS = {f"{_WORD}tab": "\t", f"{_WORD}ptab": "\t", f"{_WORD}br": "\n",
          f"{_WORD}cr": "\n", f"{_WORD}sym": " ",
          f"{_WORD}noBreakHyphen": "-"}  # fmt: skip
#: not read: a paragraph inside another (a text box) is its own line, a ruby reading would
#: run into its base text, and a fallback repeats what was just read
#: (and paragraph or run properties hold tab-stop definitions, not tabs)
_SKIPPED = frozenset(
    {f"{_WORD}p", f"{_WORD}rt", f"{_WORD}pPr", f"{_WORD}rPr", _FALLBACK}
)


def _paragraphs(root: ElementTree.Element) -> Iterator[str]:
    for paragraph in root.iter(f"{_WORD}p"):
        pieces = []
        stack = list(paragraph)[::-1]
        while stack:
            element = stack.pop()
            if element.tag in _SKIPPED:
                continue
            if element.tag == f"{_WORD}t":
                pieces.append(element.text or "")
            elif element.tag in _MARKS:
                pieces.append(_MARKS[element.tag])
            stack.extend(list(element)[::-1])
        yield "".join(pieces)


def _parse(data: bytes) -> ElementTree.Element:
    def refuse(*_):  # a document part declares none, and entities expand
        raise ValueError("a part declares a document type")

    check = expat.ParserCreate()  # sees the declaration in any encoding
    check.StartDoctypeDeclHandler = refuse
    check.Parse(data, True)
    root = ElementTree.fromstring(data)
    for element in root.iter():
        if element.tag.startswith(_STRICT_WORD):
            element.tag = _WORD + element.tag[len(_STRICT_WORD) :]
    for parent in list(root.iter()):
        for child in [c for c in parent if c.tag == _FALLBACK]:
            parent.remove(child)
    return root


def docx_text(path: str | Path) -> str:
    """The running text of the ``.docx`` file at *path*.

    Raises ``ValueError`` (naming no file) for anything that is not a readable document.
    """
    try:
        with zipfile.ZipFile(path) as archive:
            found = [
                (m, info)
                for info in archive.infolist()
                if (m := _DOCX_PARTS.fullmatch(info.filename))
            ]
            if not any(m["kind"] == "document" for m, _ in found):
                raise ValueError("no document part")
            if (
                len(found) > MAX_PARTS
                or sum(info.file_size for _, info in found) > MAX_UNPACKED_BYTES
            ):
                raise ValueError("too large")
            lines: list[str] = []
            for _, info in sorted(
                found,
                key=lambda f: (_PART_ORDER.index(f[0]["kind"]), f[1].filename),
            ):
                for line in _paragraphs(_parse(archive.read(info))):
                    lines.append(line)
                    if len(lines) > MAX_PARAGRAPHS:
                        raise ValueError("too many paragraphs")
    except Exception:
        raise ValueError("not a readable .docx file") from None
    return "".join(f"{line}\n" for line in lines)


#: limits on a PDF: pages read, characters of text kept, bytes of page content (summed over
#: pages, so one stream shared by every page counts once per page), and the seconds and bytes
#: of memory the child process reading it may use. A small file can hold forms drawn
#: thousands of times or fonts that take gigabytes; only a process that can be killed bounds
#: them all.
MAX_PDF_PAGES = 2_000
MAX_PDF_CHARS = 20_000_000
MAX_PDF_CONTENT_BYTES = 64 * 1024 * 1024
MAX_PDF_SECONDS = 60.0
MAX_PDF_MEMORY_BYTES = 2 * 1024 * 1024 * 1024
#: the oldest pypdf used: 6.0 bounds what a compressed stream may expand to
_MIN_PYPDF = 6
#: what the reader may say about a file (never its name or its text)
_PDF_REFUSALS = frozenset(
    {
        "encrypted",
        "too many pages",
        "too much page content",
        "too much text",
        "not a readable .pdf file",
        "no usable PDF reader",
    }
)


def pdf_text(path: str | Path, *, isolated: bool = True) -> str:
    """The text layer of the ``.pdf`` file at *path*, page by page (needs ``pypdf``).

    Read in a child process (*isolated*, the default) that is killed past
    :data:`MAX_PDF_SECONDS` and may use :data:`MAX_PDF_MEMORY_BYTES` (on POSIX). Raises
    ``ValueError`` (naming no file) for anything that is not a readable PDF, an encrypted one
    or one beyond the limits included, and ``ImportError`` when ``pypdf`` is not installed (a
    broken install is a ``ValueError``, so a folder run leaves the file out).
    """
    if find_spec("pypdf") is None:
        raise ImportError(
            "reading a PDF needs the optional dependency: pip install 'nyms[pdf]'"
        )
    limits = {
        "max_pages": MAX_PDF_PAGES,
        "max_chars": MAX_PDF_CHARS,
        "max_content_bytes": MAX_PDF_CONTENT_BYTES,
    }
    if not isolated:
        return _read_pdf(path, **limits)
    return _read_pdf_in_child(Path(path), limits)


def _read_pdf_in_child(path: Path, limits: dict) -> str:
    import json
    import os
    import subprocess
    import sys

    def cap_memory():  # in the child, before it runs
        import resource

        resource.setrlimit(
            resource.RLIMIT_AS, (MAX_PDF_MEMORY_BYTES, MAX_PDF_MEMORY_BYTES)
        )

    package_parent = str(Path(__file__).resolve().parents[1])
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        [package_parent] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else [])
    )
    try:
        done = subprocess.run(
            [sys.executable, "-m", "nyms._pdf_child", str(path), json.dumps(limits)],
            capture_output=True,
            timeout=MAX_PDF_SECONDS,
            env=env,
            preexec_fn=cap_memory if os.name == "posix" else None,
        )
    except subprocess.TimeoutExpired:
        raise ValueError("too slow to read") from None
    if done.returncode == 0:
        return done.stdout.decode("utf-8")
    said = done.stderr.decode("utf-8", "replace").strip().splitlines()[-1:]
    raise ValueError(
        said[0] if said and said[0] in _PDF_REFUSALS else "not a readable .pdf file"
    )


def _read_pdf(
    path: str | Path, *, max_pages: int, max_chars: int, max_content_bytes: int
) -> str:
    """The text layer, read in this process (the child's work: see :func:`pdf_text`)."""
    try:
        from pypdf import PdfReader
    except Exception:
        raise ValueError("no usable PDF reader") from None
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            raise ValueError("encrypted")
        if len(reader.pages) > max_pages:
            raise ValueError("too many pages")
        content = 0
        for page in reader.pages:
            stream = page.get_contents()
            content += len(stream.get_data()) if stream is not None else 0
            if content > max_content_bytes:
                raise ValueError("too much page content")
        pages, size = [], 0
        for page in reader.pages:
            text = (page.extract_text() or "").rstrip("\n")
            size += len(text)
            if size > max_chars:
                raise ValueError("too much text")
            pages.append(text)
    except ValueError as e:
        if str(e) in _PDF_REFUSALS:
            raise
        raise ValueError("not a readable .pdf file") from None
    except Exception:
        raise ValueError("not a readable .pdf file") from None
    return "".join(f"{page}\n" for page in pages if page)


def _pypdf_usable() -> bool:
    """``pypdf`` is installed, at version :data:`_MIN_PYPDF` or later (read from its
    metadata: importing it here would slow every import of nyms)."""
    if find_spec("pypdf") is None:
        return False
    try:
        major = int(metadata.version("pypdf").split(".")[0])
    except (metadata.PackageNotFoundError, ValueError):
        return False
    return major >= _MIN_PYPDF


def _extractors() -> Mapping[str, Callable[[Path], str]]:
    found: dict[str, Callable[[Path], str]] = {".docx": docx_text}
    if _pypdf_usable():
        found[".pdf"] = pdf_text
    return MappingProxyType(found)


#: suffix -> ``path -> text``, for files whose text is not the file itself (``.pdf`` only
#: when ``pypdf`` 6 or later is installed)
EXTRACTORS: Mapping[str, Callable[[Path], str]] = _extractors()
