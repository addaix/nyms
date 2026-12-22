"""Where a Markdown text holds links, and the YAML at its top.

A folder run (:mod:`nyms.tree`) reads a Markdown file as text, which misses two things: a
name in a path or a URL is written as in a file name (``scans/hans-jensen_cpr.png``,
``Hans%20Jensen.pdf``), and a quoted value of the YAML at the top may be escaped.
:func:`link_targets` finds the first, for the rule of file names; :func:`front_matter`
the second, for the rule of YAML files. No parser and no dependency: a word with a ``/`` in it
counts too, wherever it stands (a path in a code block), and so does what only looks like a
link, since :mod:`nyms.tree` can undo whatever it does in one.

>>> text = "![scan](scans/Hans_Jensen.png 'a title') and <https://example.com/hans-jensen>"
>>> [text[a:b] for a, b, _ in link_targets(text)]
['scans/Hans_Jensen.png', 'https://example.com/hans-jensen']
"""

from __future__ import annotations

import re
from collections.abc import Iterator

SUFFIXES = frozenset({".md", ".markdown"})

#: the longest inline target looked for: a longer one is text to :func:`_inline`
MAX_TARGET_CHARS = 4096
#: an embedded image: letters and digits by the thousand, and no path in them
_EMBEDDED = re.compile(r"data:[^,\s]{0,200};base64,", re.IGNORECASE)
#: parentheses open at once in a target, as strict readers count them
MAX_PARENTHESES = 32
_OPENING = re.compile(r"\]\([ \t]*")
#: a title after an inline target: a quote or a parenthesis after white space
_TITLE = re.compile(r"[ \t]+[\"'(].*", re.DOTALL)
#: a surrogate in brackets, which a URL outside a link would not hold
_TOKEN = r"\[[A-Z][A-Z_]*_\d+\]"
_OTHERS = re.compile(
    # [label]: target
    r"^ {0,3}\[[^\]\n]{1,999}\]:[ \t]*(?:<(?P<angle>[^<>\n]*)>|(?P<definition>[^\s<]\S*))"
    # <img src="target">, <a href='target'>
    r"|\b(?:src|href)[ \t]{0,9}=[ \t]{0,9}(?:\"(?P<double>[^\"\n]*)\"|'(?P<single>[^'\n]*)')"
    # `one/word/of_code`, which is mostly a path or a name
    r"|`(?P<code>[^`\s]+)`"
    # [[page|text]]
    rf"|\[\[(?P<wiki>(?:[^\[\]|\n]|{_TOKEN})+)(?=\||\]\])"
    # <https://...> and a URL in the text
    rf"|(?P<url>\bhttps?://(?:[^\s<>\"'`()\[\]]|{_TOKEN})+)"
    # a path in the text or in a code block
    rf"|(?<![^\s\"'=:,;(])(?P<path>(?:[^\s<>\"'`()\[\]/]|{_TOKEN}){{0,255}}/(?:[^\s<>\"'`()\[\]]|{_TOKEN})+)",
    re.MULTILINE,
)
_FRONT_MATTER = re.compile(
    r"\A\ufeff?---[ \t]*\r?\n(?P<yaml>.*?)^(?:---|\.\.\.)[ \t]*\r?$",
    re.DOTALL | re.MULTILINE,
)


def _inline(text: str) -> Iterator[tuple[int, int, bool]]:
    """The targets of ``[text](target "title")`` and ``![text](target)``; one with a space
    outside ``<...>`` is no link to a strict reader, but it is written, so it counts."""
    for opening in _OPENING.finditer(text):
        start = opening.end()
        limit = min(len(text), start + MAX_TARGET_CHARS)
        if text.startswith("<", start):
            end = text.find(">", start, limit)
            if end > 0 and "\n" not in text[start:end]:
                yield start + 1, end, True
            continue
        depth, end = 0, start
        while end < limit and text[end] not in "\r\n":
            if text[end] == "(":
                depth += 1
                if depth > MAX_PARENTHESES:
                    end = limit
                    break
            elif text[end] == ")":
                if depth == 0:
                    break
                depth -= 1
            end += 1
        if end >= limit or text[end] != ")":
            continue  # it does not close on its line
        target = _TITLE.sub("", text[start:end], count=1).rstrip()
        yield start, start + len(target), False


def link_targets(text: str) -> list[tuple[int, int, bool]]:
    """``(start, end, may hold spaces)`` of every link target in *text*, in order and apart:
    inline links and images, link definitions, wiki links, ``src`` and ``href``, code spans of one
    word, and URLs and paths in the text."""
    found = list(_inline(text))
    for m in _OTHERS.finditer(text):
        kind = m.lastgroup
        found.append(
            (*m.span(kind), kind in ("angle", "double", "single", "code", "wiki"))
        )
    apart: list[tuple[int, int, bool]] = []
    for start, end, spaces in sorted(found, key=lambda t: (t[0], -t[1])):
        if start < end and (not apart or start >= apart[-1][1]):
            apart.append((start, end, spaces))
    return [a for a in apart if not _EMBEDDED.match(text, a[0], a[1])]


def front_matter(text: str) -> str:
    """The YAML between ``---`` lines at the top of *text*, or ``""``.

    >>> front_matter("---\\ntitle: x\\n---\\nText"), front_matter("Text")
    ('title: x\\n', '')
    """
    m = _FRONT_MATTER.match(text)
    return m["yaml"] if m else ""
