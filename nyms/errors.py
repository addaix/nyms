"""The one error a caller of the functions other programs call has to handle.

:class:`DeidentificationError` means "nothing was pseudonymised, nothing partial was
returned": a model pass was unreachable, timed out or answered something unparseable, or the
mapping store could not be opened. A caller that stores or sends text should then neither
store nor send it, and retry later. The message never quotes the text being processed.
"""


class DeidentificationError(RuntimeError):
    """Pseudonymisation failed as a whole; no partial result exists."""


class DamagedRecordWarning(UserWarning):
    """Records of the mapping could not be read and are left aside: text holding their
    surrogates is not restored until they are put back from a backup."""


class MappingChangedWarning(UserWarning):
    """What is being restored was written under another state of the mapping (records added
    or set aside since) or another key: check what came back."""


class DateSettingWarning(UserWarning):
    """The dates of a restored text may be wrong: they were moved back with another setting
    than the one on file, in a project where an earlier version kept none; or under a
    ``quasi_scope`` that moved none; or not at all, by a policy that moves no dates in a
    project that does."""


class KeyTextError(ValueError):
    """The text of a key is neither hex nor base64."""


class WeakKeyWarning(UserWarning):
    """The key or root key in the environment may have been typed: it could be guessed from what a
    pseudonymised folder carries. Make a random one."""


class OtherRootKeyError(ValueError):
    """The root key set now is another one than the project was keyed by."""
