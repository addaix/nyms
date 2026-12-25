"""``python -m nyms`` / ``nyms``: the CLI, built from the same functions the library exposes.

nyms pseudonymise --path letter.md --project case-2026 --names "Rasmus Jensen" --out letter.pseud.md
nyms reidentify --path answer.md --project case-2026
nyms detect "Rasmus Jensen, tlf. 12 34 56 78"   # spans and the policy's decision, nothing stored
nyms check --path draft.md --project case-2026  # would this leak?
nyms readable 010190-1234                       # a keyed hash as words
"""

import sys

import cw

from nyms.tools import _dispatch_funcs

#: The verbs whose output is a text: written as it is, for a pipe or a file.
TEXT_VERBS = ("pseudonymise-text", "reidentify-text")


def _write_text(text: str, *, out=None, err=None) -> int:
    """*text* on stdout with its own line ends and none added, except on a terminal, whose
    prompt would follow it on the line."""
    out = sys.stdout if out is None else out
    if out.isatty() and not text.endswith("\n"):
        text += "\n"
    raw = getattr(out, "buffer", None)  # Windows would write "\r\n" for each "\n"
    if raw is None:  # a test's StringIO has none
        out.write(text)
    else:
        out.flush()
        # a byte of the command line that is no UTF-8 goes out as it came in
        raw.write(text.encode("utf-8", "surrogateescape"))
        raw.flush()
    return 0


def main() -> int:
    # Positional parameters stay positional even with a default (the text); keyword-only
    # parameters become flags (--path, --project, ...).
    return cw.dispatch(
        _dispatch_funcs,
        prog="nyms",
        convention=cw.Convention(naming=cw.BY_NAME_IF_KWONLY),
        egress=_write_text if sys.argv[1:2] and sys.argv[1] in TEXT_VERBS else None,
    )


if __name__ == "__main__":
    raise SystemExit(main())
