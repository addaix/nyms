# nyms.tree

A folder in, a pseudonymised sibling folder and a manifest out, and the way back.

Text files (`TEXT_SUFFIXES`, UTF-8) are rewritten under one project, so a person gets
one token in every file. **Everything else is left out of the output**, never copied: another
suffix (e-mail and HTML files included, since they hide text in encodings the detectors do
not read), JSON or YAML with `\u` escapes for the same reason, a file that is not UTF-8
or not readable, hidden files, links. The output appears only when all of it was written,
with a manifest (`MANIFEST_NAME`) of each file’s path, hash and span count, and of the
state of the mapping it was written under ([`mapping_state()`](#nyms.tree.mapping_state): salted, keyed digests, never
a value, the key or the project’s size). On the way back, a manifest at the top of the folder is compared with the mapping
as it is then: when records were added or set aside since, or another key is in use, the
result says so ([`MAPPING_CHECKS`](#nyms.tree.MAPPING_CHECKS)) and a [`MappingChangedWarning`](nyms.errors.html.md#nyms.errors.MappingChangedWarning) is
issued.

A Word document, or a PDF with the `pdf` extra, is read as text ([`nyms.documents`](nyms.documents.html.md#module-nyms.documents)) and written as `<name>.docx.txt` or `<name>.pdf.txt`;
the document itself is never copied.

File and folder names get tokens only (a date in a name is not shifted but replaced), from
the first-pass detectors and from what the project knows, in any letter case, the parts of a
person’s name included; `_`, `-` and `.` are also read as spaces, and `20240305` as a
date. **Check names before sharing**: a new value no detector sees there stays
(`HansJensen.txt`). A name comes back as it was written (“Jensen, Hans”, “hans_jensen”): the
manifest says which words of the value each token stood for, in what letter case and with
which separators, never a value (`_spelling()`). For a file moved or renamed since, or
without the manifest, a known value comes back spelt as the mapping knows it. Encodings inside an accepted file (HTML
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

### Module Attributes

| [`MANIFEST_VERSION`](#nyms.tree.MANIFEST_VERSION)   | 2 adds `mapping` ([`mapping_state()`](#nyms.tree.mapping_state)); a manifest without it (version 1) restores as before, reported as `"not recorded"`; 3 adds a file's `spelling`, where a name was written otherwise than the mapping spells it (`_spelling()`)   |
|---------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`Spelling`](#nyms.tree.Spelling)           | `(offset of the token in the new name, first word of the value, number of words, letter case, separators between them)`                                                                                                                                                              |
| [`MAX_MANIFEST_BYTES`](#nyms.tree.MAX_MANIFEST_BYTES) | the largest manifest read on the way back; a larger one is "not recorded"                                                                                                                                                                                                            |
| [`MAPPING_CHECKS`](#nyms.tree.MAPPING_CHECKS)     | what [`reidentify_tree()`](#nyms.tree.reidentify_tree) reports under `mapping`, and the warning for each change                                                                                                                                                     |

### Functions

| [`mapping_state`](#nyms.tree.mapping_state)(p, \*[, nonce])                     | `{"nonce": hex, "key": id or None, "digest": hex or None}`: which key and which state of the mapping a tree is written under.                        |
|----------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`pseudonymise_tree`](#nyms.tree.pseudonymise_tree)(source, out, \*, pseudonymiser) | Write the pseudonymised copy of *source* into the new folder *out*; return the manifest with `left_out`, the number of entries that were not copied. |
| [`reidentify_tree`](#nyms.tree.reidentify_tree)(source, out, \*, pseudonymiser)   | Put the originals back into every text file and name of *source* (edited or new files included), writing into the new folder *out*.                  |

### nyms.tree.MANIFEST_VERSION *= 3*

2 adds `mapping` ([`mapping_state()`](#nyms.tree.mapping_state)); a manifest without it (version 1) restores
as before, reported as `"not recorded"`; 3 adds a file’s `spelling`, where a name was
written otherwise than the mapping spells it (`_spelling()`)

### nyms.tree.MAPPING_CHECKS *= mappingproxy({'unchanged': None, 'changed': 'the mapping changed since this folder was written, or it was written in another project: check what came back', 'other key': 'this folder was written under another key of the project: check what came back', 'no key': 'this folder was written under a key or a mapping this project does not have here (or cannot read): check what came back', 'not recorded': None})*

what [`reidentify_tree()`](#nyms.tree.reidentify_tree) reports under `mapping`, and the warning for each change

### nyms.tree.MAX_MANIFEST_BYTES *= 67108864*

the largest manifest read on the way back; a larger one is “not recorded”

### nyms.tree.Spelling

`(offset of the token in the new name, first word of
the value, number of words, letter case, separators between them)`

* **Type:**
  how one token in a name was written

alias of [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`int`](https://docs.python.org/3/builtins/functions.html#int), [`int`](https://docs.python.org/3/builtins/functions.html#int), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### nyms.tree.mapping_state(p, `*`, nonce=None)

`{"nonce": hex, "key": id or None, "digest": hex or None}`: which key and which state
of the mapping a tree is written under. Salted with a fresh *nonce*, so two folders cannot
be linked to each other or to a project; the digest
([`state_digest()`](nyms.mapping.html.md#nyms.mapping.MappingStore.state_digest)) is keyed with the project’s key when it
has one (never creating one; one that cannot be read counts as none), else with the
project’s [`state_secret()`](nyms.core.html.md#nyms.core.Pseudonymiser.state_secret), so nothing in it can be guessed.
With neither (a store the caller gave, and no key) the digest is `None`.

```pycon
>>> p = Pseudonymiser("demo", store={}, key=b"k" * 32)
>>> before = mapping_state(p, nonce=b"n")
>>> _ = p.pseudonymise("Mail ada@example.com")
>>> after = mapping_state(p, nonce=b"n")
>>> sorted(before), before["key"] == after["key"], before["digest"] == after["digest"]
(['digest', 'key', 'nonce'], True, False)
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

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

A name whose original would not be one plain path component keeps its token. `mapping`
in the result compares the mapping with the one *source*’s manifest records (one of
[`MAPPING_CHECKS`](#nyms.tree.MAPPING_CHECKS)); a change is also issued as a
[`MappingChangedWarning`](nyms.errors.html.md#nyms.errors.MappingChangedWarning). What is written is readable by its owner
only, as the mapping is.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)
