# nyms.errors

The one error a caller of the functions other programs call has to handle.

[`DeidentificationError`](#nyms.errors.DeidentificationError) means “nothing was pseudonymised, nothing partial was
returned”: a model pass was unreachable, timed out or answered something unparseable, or the
mapping store could not be opened. A caller that stores or sends text should then neither
store nor send it, and retry later. The message never quotes the text being processed.

### Exceptions

| [`DamagedRecordWarning`](#nyms.errors.DamagedRecordWarning)   | Records of the mapping could not be read and are left aside: text holding their surrogates is not restored until they are put back from a backup.                                                                                                                            |
|-------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`DateSettingWarning`](#nyms.errors.DateSettingWarning)     | The dates of a restored text may be wrong: they were moved back with another setting than the one on file, in a project where an earlier version kept none; or under a `quasi_scope` that moved none; or not at all, by a policy that moves no dates in a project that does. |
| [`DeidentificationError`](#nyms.errors.DeidentificationError)  | Pseudonymisation failed as a whole; no partial result exists.                                                                                                                                                                                                                |
| [`KeyTextError`](#nyms.errors.KeyTextError)           | The text of a key is neither hex nor base64.                                                                                                                                                                                                                                 |
| [`MappingChangedWarning`](#nyms.errors.MappingChangedWarning)  | What is being restored was written under another state of the mapping (records added or set aside since) or another key: check what came back.                                                                                                                               |
| [`OtherRootKeyError`](#nyms.errors.OtherRootKeyError)      | The root key set now is another one than the project was keyed by.                                                                                                                                                                                                           |
| [`WeakKeyWarning`](#nyms.errors.WeakKeyWarning)         | The key or root key in the environment may have been typed: it could be guessed from what a pseudonymised folder carries.                                                                                                                                                    |

### *exception* nyms.errors.DamagedRecordWarning

Bases: [`UserWarning`](https://docs.python.org/3/builtins/exceptions.html#UserWarning)

Records of the mapping could not be read and are left aside: text holding their
surrogates is not restored until they are put back from a backup.

### *exception* nyms.errors.DateSettingWarning

Bases: [`UserWarning`](https://docs.python.org/3/builtins/exceptions.html#UserWarning)

The dates of a restored text may be wrong: they were moved back with another setting
than the one on file, in a project where an earlier version kept none; or under a
`quasi_scope` that moved none; or not at all, by a policy that moves no dates in a
project that does.

### *exception* nyms.errors.DeidentificationError

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

Pseudonymisation failed as a whole; no partial result exists.

### *exception* nyms.errors.KeyTextError

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

The text of a key is neither hex nor base64.

### *exception* nyms.errors.MappingChangedWarning

Bases: [`UserWarning`](https://docs.python.org/3/builtins/exceptions.html#UserWarning)

What is being restored was written under another state of the mapping (records added
or set aside since) or another key: check what came back.

### *exception* nyms.errors.OtherRootKeyError

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

The root key set now is another one than the project was keyed by.

### *exception* nyms.errors.WeakKeyWarning

Bases: [`UserWarning`](https://docs.python.org/3/builtins/exceptions.html#UserWarning)

The key or root key in the environment may have been typed: it could be guessed from what a
pseudonymised folder carries. Make a random one.
