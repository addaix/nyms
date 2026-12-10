"""The text of a document file, for reading only: a ``.docx`` with the standard library.

What comes out is the text of the body, headers, footers, footnotes, endnotes and comments,
one paragraph a line, table cells included. Nothing else of the file is carried over:
formatting, pictures, charts, document properties (author, company) and tracked deletions
stay behind, which is what pseudonymising a copy wants. There is no way back into the
original layout; a re-identified answer is text. Ruby readings are dropped. Text shown in
capitals by its style is stored as typed, so a name typed in lower case comes out in lower
case, where detectors see it less well.

:data:`EXTRACTORS` maps a suffix to such a function; another format is one more
``path -> str`` entry, given to :func:`nyms.tree.pseudonymise_tree`.

A ``.pdf`` is read through its text layer (:func:`pdf_text`, the ``pdf`` extra: ``pypdf``),
one way only: the text comes out, the layout never goes back. A scanned page has no text
layer and gives nothing, so it is refused rather than passed on empty. Words broken across a
line end with a hyphen stay broken, where a detector may miss a name.
"""

from __future__ import annotations

import re
import zipfile
from collections.abc import Callable, Iterator, Mapping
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


#: suffix -> ``path -> text``, for files whose text is not the file itself
#: limits on a PDF: the file, the pages read, the decoded page contents (where the parsing
#: time goes: a small file can hold a huge compressed stream), the characters kept
MAX_PDF_BYTES = 64 * 1024 * 1024
MAX_PDF_PAGES = 2_000
MAX_PDF_PAGE_CONTENT = 4 * 1024 * 1024
MAX_PDF_CONTENT = 32 * 1024 * 1024
MAX_PDF_CHARS = 32 * 1024 * 1024
#: content-stream operators run in all, Form XObjects drawn from a page included (each time
#: they are drawn), and seconds spent: what bounds the time a hostile PDF can take
MAX_PDF_OPERATORS = 1_000_000
MAX_PDF_SECONDS = 20.0


class _Refused(ValueError):
    """A PDF this module refuses on purpose (its message is kept)."""


class _OverBudget(BaseException):
    """Raised from inside pypdf's text extraction, which catches ``Exception`` around
    each Form XObject it draws: only a ``BaseException`` stops it."""


def _form_bytes(resources, seen: set, depth: int = 0) -> int:
    """The decoded size of the Form XObjects *resources* can draw, each counted once,
    nested ones included: content the page's own stream does not hold."""
    if depth > 32:
        raise _Refused("too deeply nested drawings")
    total = 0
    xobjects = (resources or {}).get("/XObject") or {}
    for ref in xobjects.values():
        key = getattr(ref, "idnum", None) or id(ref)
        if key in seen:
            continue
        seen.add(key)
        form = ref.get_object()
        if form.get("/Subtype") == "/Form":
            total += len(form.get_data())
            if total > MAX_PDF_CONTENT:
                raise _Refused("too much page content")
            total += _form_bytes(form.get("/Resources"), seen, depth + 1)
    return total


def pdf_text(path: str | Path) -> str:
    """The text layer of the PDF at *path*, a page per block; ``ValueError`` when it has none.

    Needs ``pypdf`` (the ``pdf`` extra); without it every PDF is refused with a
    ``ValueError`` that says so, and is left out of a tree. Any failure inside pypdf (a
    damaged file, a decompression bomb it stops, an encryption it cannot read) is a
    ``ValueError`` too, so one bad file never stops a folder. pypdf's own log, which may
    quote bytes of the document, is silenced while it reads.
    """
    import logging
    import time

    try:
        from pypdf import PdfReader
    except ImportError:
        raise ValueError("reading a PDF needs pypdf: pip install 'nyms[pdf]'") from None
    if Path(path).stat().st_size > MAX_PDF_BYTES:
        raise ValueError("too large a file")
    log = logging.getLogger("pypdf")
    level = log.level
    log.setLevel(logging.CRITICAL + 1)
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            raise _Refused("an encrypted PDF")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise _Refused("too many pages")
        pages, size, content, seen = [], 0, 0, set()
        budget = {"ops": 0, "deadline": time.monotonic() + MAX_PDF_SECONDS}

        def count(*_):
            budget["ops"] += 1
            if budget["ops"] > MAX_PDF_OPERATORS or (
                not budget["ops"] % 1024 and time.monotonic() > budget["deadline"]
            ):
                raise _OverBudget

        for page in reader.pages:
            stream = page.get_contents()
            own = len(stream.get_data()) if stream is not None else 0
            resources = page.get("/Resources")
            drawn = own + _form_bytes(resources, set())  # its forms included
            content += own + _form_bytes(resources, seen)  # a shared form counts once
            if drawn > MAX_PDF_PAGE_CONTENT or content > MAX_PDF_CONTENT:
                raise _Refused("too much page content")
            if time.monotonic() > budget["deadline"]:
                raise _Refused("too much page content")
            text = (page.extract_text(visitor_operand_before=count) or "").strip()
            size += len(text)
            if size > MAX_PDF_CHARS:
                raise _Refused("too large")
            pages.append(text)
    except _Refused:
        raise
    except _OverBudget:
        raise _Refused("too much page content") from None
    except Exception:  # pypdf's many failure types, RecursionError and limits included
        raise ValueError("not a readable PDF") from None
    finally:
        log.setLevel(level)
    text = "\n\n".join(t for t in pages if t)
    if not text:
        raise ValueError("no text layer (a scanned PDF?)")
    return text


EXTRACTORS: Mapping[str, Callable[[Path], str]] = MappingProxyType(
    {".docx": docx_text, ".pdf": pdf_text}
)
