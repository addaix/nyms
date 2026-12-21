# nyms.documents

The text of a document file, for reading only: a `.docx` with the standard library, a
`.pdf` with `pypdf` (the `pdf` extra).

What comes out is the text of the body, headers, footers, footnotes, endnotes and comments,
one paragraph a line, table cells included. Nothing else of the file is carried over:
formatting, pictures, charts, document properties (author, company) and tracked deletions
stay behind, which is what pseudonymising a copy wants. There is no way back into the
original layout; a re-identified answer is text. Ruby readings are dropped. Text shown in
capitals by its style is stored as typed, so a name typed in lower case comes out in lower
case, where detectors see it less well.

[`EXTRACTORS`](#nyms.documents.EXTRACTORS) maps a suffix to such a function; another format is one more
`path -> str` entry, given to [`nyms.tree.pseudonymise_tree()`](nyms.tree.html.md#nyms.tree.pseudonymise_tree).

A PDF is read the same way, one way only (nyms#6): the text layer of its pages, in the order
`pypdf` finds it. A scan has no text layer and comes out empty; letters a PDF places one
by one may come out spaced (`H a n s`), where no detector reads a name, so \*\*check the
text of a PDF before sharing it\*\*. Without `pypdf` installed, `.pdf` is not in
[`EXTRACTORS`](#nyms.documents.EXTRACTORS), and a folder run leaves PDF files out, as it does any unknown file.

### Module Attributes

| [`MAX_UNPACKED_BYTES`](#nyms.documents.MAX_UNPACKED_BYTES)   | limits on what is unpacked (a zip bomb is far beyond them, a long book well within)                                                                                                                                |
|-----------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`MAX_PDF_PAGES`](#nyms.documents.MAX_PDF_PAGES)        | pages read, characters of text kept, bytes of page content (summed over pages, so one stream shared by every page counts once per page), and the seconds and bytes of memory the child process reading it may use. |
| [`EXTRACTORS`](#nyms.documents.EXTRACTORS)           | suffix -> `path -> text`, for files whose text is not the file itself (`.pdf` only when `pypdf` 6 or later is installed)                                                                                           |

### Functions

| [`docx_text`](#nyms.documents.docx_text)(path)                | The running text of the `.docx` file at *path*.                            |
|---------------------------------------------------------------------------------|----------------------------------------------------------------------------|
| [`pdf_text`](#nyms.documents.pdf_text)(path, \*[, isolated]) | The text layer of the `.pdf` file at *path*, page by page (needs `pypdf`). |

### nyms.documents.EXTRACTORS *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [Callable](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[Path](https://docs.python.org/3/library/pathlib.html#pathlib.Path)], [str](https://docs.python.org/3/builtins/stdtypes.html#str)]]* *= mappingproxy({'.docx': <function docx_text>})*

suffix -> `path -> text`, for files whose text is not the file itself (`.pdf` only
when `pypdf` 6 or later is installed)

### nyms.documents.MAX_PDF_PAGES *= 2000*

pages read, characters of text kept, bytes of page content (summed over
pages, so one stream shared by every page counts once per page), and the seconds and bytes
of memory the child process reading it may use. A small file can hold forms drawn
thousands of times or fonts that take gigabytes; only a process that can be killed bounds
them all.

* **Type:**
  limits on a PDF

### nyms.documents.MAX_UNPACKED_BYTES *= 33554432*

limits on what is unpacked (a zip bomb is far beyond them, a long book well within)

### nyms.documents.docx_text(path)

The running text of the `.docx` file at *path*.

Raises `ValueError` (naming no file) for anything that is not a readable document.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.documents.pdf_text(path, `*`, isolated=True)

The text layer of the `.pdf` file at *path*, page by page (needs `pypdf`).

Read in a child process (*isolated*, the default) that is killed past
`MAX_PDF_SECONDS` and may use `MAX_PDF_MEMORY_BYTES` (on POSIX); starting it
costs about 0.15 s a file (`isolated=False` reads in this process, for trusted files). Raises
`ValueError` (naming no file) for anything that is not a readable PDF, an encrypted one
or one beyond the limits included, and `ImportError` when `pypdf` is not installed (a
broken install is a `ValueError`, so a folder run leaves the file out).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
