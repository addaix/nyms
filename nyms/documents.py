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


#: limits on a PDF: pages read, and characters of text kept
MAX_PDF_PAGES = 2_000
MAX_PDF_CHARS = 20_000_000


def pdf_text(path: str | Path) -> str:
    """The text layer of the ``.pdf`` file at *path*, page by page (needs ``pypdf``).

    Raises ``ValueError`` (naming no file) for anything that is not a readable PDF, an
    encrypted one included, and ``ImportError`` when ``pypdf`` is not installed.
    """
    try:
        from pypdf import PdfReader
    except ImportError:
        raise ImportError(
            "reading a PDF needs the optional dependency: pip install 'nyms[pdf]'"
        ) from None
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            raise ValueError("encrypted")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise ValueError("too many pages")
        pages, size = [], 0
        for page in reader.pages:
            text = (page.extract_text() or "").rstrip("\n")
            size += len(text)
            if size > MAX_PDF_CHARS:
                raise ValueError("too much text")
            pages.append(text)
    except Exception:
        raise ValueError("not a readable .pdf file") from None
    return "".join(f"{page}\n" for page in pages if page)


def _extractors() -> Mapping[str, Callable[[Path], str]]:
    found: dict[str, Callable[[Path], str]] = {".docx": docx_text}
    if find_spec("pypdf") is not None:
        found[".pdf"] = pdf_text
    return MappingProxyType(found)


#: suffix -> ``path -> text``, for files whose text is not the file itself (``.pdf`` only
#: when ``pypdf`` is installed)
EXTRACTORS: Mapping[str, Callable[[Path], str]] = _extractors()
