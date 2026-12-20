"""Read one PDF's text layer in a child process: ``nyms.documents.pdf_text`` runs this, so
that a hostile file can be killed. Prints the text on stdout; on refusal, exits 2 with the
reason (never the file's name or text) on the last line of stderr."""

import json
import sys

from nyms.documents import _read_pdf


def main(argv=None) -> int:
    path, limits = (argv or sys.argv)[1:3]
    try:
        text = _read_pdf(path, **json.loads(limits))
    except ValueError as e:
        sys.stderr.write(f"\n{e}\n")
        return 2
    sys.stdout.buffer.write(text.encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
