# nyms.errors

The one error a caller of the functions other programs call has to handle.

[`DeidentificationError`](#nyms.errors.DeidentificationError) means “nothing was pseudonymised, nothing partial was
returned”: a model pass was unreachable, timed out or answered something unparseable, or the
mapping store could not be opened. A caller that stores or sends text should then neither
store nor send it, and retry later. The message never quotes the text being processed.

### Exceptions

| [`DamagedRecordWarning`](#nyms.errors.DamagedRecordWarning)   | Records of the mapping could not be read and are left aside: text holding their surrogates is not restored until they are put back from a backup.   |
|-------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------|
| [`DeidentificationError`](#nyms.errors.DeidentificationError)  | Pseudonymisation failed as a whole; no partial result exists.                                                                                       |
| [`MappingChangedWarning`](#nyms.errors.MappingChangedWarning)  | What is being restored was written under another state of the mapping (records added or set aside since) or another key: check what came back.      |
| [`OtherRootKeyError`](#nyms.errors.OtherRootKeyError)      | The root key set now is another one than the project was keyed by.                                                                                  |

### *exception* nyms.errors.DamagedRecordWarning

Bases: [`UserWarning`](https://docs.python.org/3/builtins/exceptions.html#UserWarning)

Records of the mapping could not be read and are left aside: text holding their
surrogates is not restored until they are put back from a backup.

### *exception* nyms.errors.DeidentificationError

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

Pseudonymisation failed as a whole; no partial result exists.

### *exception* nyms.errors.MappingChangedWarning

Bases: [`UserWarning`](https://docs.python.org/3/builtins/exceptions.html#UserWarning)

What is being restored was written under another state of the mapping (records added
or set aside since) or another key: check what came back.

### *exception* nyms.errors.OtherRootKeyError

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

The root key set now is another one than the project was keyed by.
