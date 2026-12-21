"""Read one PDF's text layer, in a child process: ``nyms.documents.pdf_text`` loads this file
by its path and runs :func:`main`, so that a hostile file can be killed. It imports nothing of
nyms (the child starts fast, and no other ``nyms`` can stand in for it) and only ``pypdf``
when it reads. Prints the text on stdout; on refusal, exits 2 with the reason (one of
:data:`REFUSALS`, never the file's name or text) on the last line of stderr."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

#: what the reader's output starts with: anything else on stdout is no reader's
HEADER = b"nyms-pdf-text 1\n"
#: what the reader may say about a file (never its name or its text)
REFUSALS = frozenset(
    {
        "encrypted",
        "too many pages",
        "too much page content",
        "too much text",
        "not a readable .pdf file",
        "no usable PDF reader",
    }
)


def read_pdf(
    path: str | Path, *, max_pages: int, max_chars: int, max_content_bytes: int
) -> str:
    """The text layer of the PDF at *path*, read in this process (``nyms.documents.pdf_text``
    runs it in a child process)."""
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
        if str(e) in REFUSALS:
            raise
        raise ValueError("not a readable .pdf file") from None
    except Exception:
        raise ValueError("not a readable .pdf file") from None
    return "".join(f"{page}\n" for page in pages if page)


def main(argv: list[str]) -> int:
    """``argv``: ``[<this file>, <pdf path>, <limits as JSON>]``; the limits are
    :func:`read_pdf`'s, plus ``max_memory_bytes``, the address-space cap set first (POSIX)."""
    path, limits = argv[1], json.loads(argv[2])
    memory = limits.pop("max_memory_bytes", None)
    if memory and os.name == "posix":
        import resource

        try:  # the soft limit only, never above the hard one (a user may not raise it)
            _, hard = resource.getrlimit(resource.RLIMIT_AS)
            cap = memory if hard == resource.RLIM_INFINITY else min(memory, hard)
            resource.setrlimit(resource.RLIMIT_AS, (cap, hard))
        except (ValueError, OSError):
            pass
    try:
        text = read_pdf(path, **limits)
    except ValueError as e:
        sys.stderr.write(f"\n{e}\n")
        return 2
    sys.stdout.buffer.write(HEADER + text.encode("utf-8", "surrogatepass"))
    return 0
