# nyms.tree

A folder in, a pseudonymised sibling folder and a manifest out, and the way back.

Text files (`TEXT_SUFFIXES`, UTF-8) are rewritten under one project, so a person gets
one token in every file. **Everything else is left out of the output**, never copied: another
suffix (e-mail and HTML files included, since they hide text in encodings the detectors do
not read), JSON or YAML with `\u` escapes for the same reason, a file that is not UTF-8
or not readable, hidden files, links. The output appears only when all of it was written,
with a manifest (`MANIFEST_NAME`) of each file’s path, hash and span count.

A Word document, or a PDF with the `pdf` extra, is read as text ([`nyms.documents`](nyms.documents.html.md#module-nyms.documents)) and written as `<name>.docx.txt` or `<name>.pdf.txt`;
the document itself is never copied.

File and folder names get tokens only (a date in a name is not shifted but replaced), from
the first-pass detectors and from what the project knows, in any letter case, the parts of a
person’s name included; `_`, `-` and `.` are also read as spaces. \*\*Check names before
sharing\*\*: a new value no detector sees there stays (`HansJensen.txt`). A known value in a
name comes back spelt as the mapping knows it. Encodings inside an accepted file (HTML
entities, percent escapes) are not decoded, so what they hide is not seen. Text already shaped like a token in the source
is taken for one, and is filled in on the way back.

Unicode form is normalised, as for any text, and so are mixed line ends; a file written with “rn” throughout keeps them. The tree is read twice, so
that a value first seen in the last file is also replaced in the first: a model detector is
called twice per file.

```pycon
>>> from tempfile import TemporaryDirectory
>>> from nyms.core import Pseudonymiser
>>> p = Pseudonymiser("demo", names=["Hans Jensen"], store={}, key=b"k" * 32)
>>> with TemporaryDirectory() as tmp:
...     _ = (Path(tmp) / "in").mkdir()
...     _ = (Path(tmp) / "in" / "hans_jensen.md").write_text("Hans Jensen called.")
...     _ = pseudonymise_tree(Path(tmp) / "in", Path(tmp) / "out", pseudonymiser=p)
...     [(f.name, f.read_text()) for f in (Path(tmp) / "out").glob("*.md")]
[('[PERSON_1].md', '[PERSON_1] called.')]
```

### Functions

| [`pseudonymise_tree`](#nyms.tree.pseudonymise_tree)(source, out, \*, pseudonymiser)   | Write the pseudonymised copy of *source* into the new folder *out*; return the manifest with `left_out`, the number of entries that were not copied.   |
|------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`reidentify_tree`](#nyms.tree.reidentify_tree)(source, out, \*, pseudonymiser)     | Put the originals back into every text file and name of *source* (edited or new files included), writing into the new folder *out*.                    |

### nyms.tree.pseudonymise_tree(source, out, \*, pseudonymiser, suffixes=frozenset({'.csv', '.json', '.jsonl', '.log', '.markdown', '.md', '.rst', '.tsv', '.txt', '.yaml', '.yml'}), extractors=mappingproxy({'.docx': <function docx_text>}))

Write the pseudonymised copy of *source* into the new folder *out*; return the manifest
with `left_out`, the number of entries that were not copied.

*extractors* (`suffix -> path -> text`) reads files that are not text themselves; an
extractor raises `ValueError` for a file it cannot read, which is then left out.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.tree.reidentify_tree(source, out, `*`, pseudonymiser, suffixes=frozenset({'.csv', '.json', '.jsonl', '.log', '.markdown', '.md', '.rst', '.tsv', '.txt', '.yaml', '.yml'}))

Put the originals back into every text file and name of *source* (edited or new files
included), writing into the new folder *out*.

A name whose original would not be one plain path component keeps its token.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)
