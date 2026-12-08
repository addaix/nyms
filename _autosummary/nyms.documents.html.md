# nyms.documents

The text of a document file, for reading only: a `.docx` with the standard library.

What comes out is the text of the body, headers, footers, footnotes, endnotes and comments,
one paragraph a line, table cells included. Nothing else of the file is carried over:
formatting, pictures, charts, document properties (author, company) and tracked deletions
stay behind, which is what pseudonymising a copy wants. There is no way back into the
original layout; a re-identified answer is text. Ruby readings are dropped. Text shown in
capitals by its style is stored as typed, so a name typed in lower case comes out in lower
case, where detectors see it less well.

[`EXTRACTORS`](#nyms.documents.EXTRACTORS) maps a suffix to such a function; another format (PDF, say) is one more
`path -> str` entry, given to [`nyms.tree.pseudonymise_tree()`](nyms.tree.html.md#nyms.tree.pseudonymise_tree).

### Module Attributes

| [`MAX_UNPACKED_BYTES`](#nyms.documents.MAX_UNPACKED_BYTES)   | limits on what is unpacked (a zip bomb is far beyond them, a long book well within)   |
|-----------------------------------------------------------------------|---------------------------------------------------------------------------------------|
| [`EXTRACTORS`](#nyms.documents.EXTRACTORS)           | suffix -> `path -> text`, for files whose text is not the file itself                 |

### Functions

| [`docx_text`](#nyms.documents.docx_text)(path)   | The running text of the `.docx` file at *path*.   |
|--------------------------------------------------------------------|---------------------------------------------------|

### nyms.documents.EXTRACTORS *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [Callable](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[Path](https://docs.python.org/3/library/pathlib.html#pathlib.Path)], [str](https://docs.python.org/3/builtins/stdtypes.html#str)]]* *= mappingproxy({'.docx': <function docx_text>})*

suffix -> `path -> text`, for files whose text is not the file itself

### nyms.documents.MAX_UNPACKED_BYTES *= 33554432*

limits on what is unpacked (a zip bomb is far beyond them, a long book well within)

### nyms.documents.docx_text(path)

The running text of the `.docx` file at *path*.

Raises `ValueError` (naming no file) for anything that is not a readable document.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
