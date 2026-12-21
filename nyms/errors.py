"""The one error a caller of the functions other programs call has to handle.

:class:`DeidentificationError` means "nothing was pseudonymised, nothing partial was
returned": a model pass was unreachable, timed out or answered something unparseable, or the
mapping store could not be opened. A caller that stores or sends text should then neither
store nor send it, and retry later. The message never quotes the text being processed.
"""


class DeidentificationError(RuntimeError):
    """Pseudonymisation failed as a whole; no partial result exists."""


class MappingChangedWarning(UserWarning):
    """What is being restored was written under another state of the mapping (records added
    or set aside since) or another key: check what came back."""
