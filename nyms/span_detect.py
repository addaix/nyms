"""A span-classification model as a detector (GLiNER): labels spans directly, on this machine.

Unlike a generative model, GLiNER returns character offsets, so there is nothing to locate
afterwards, and it runs on a CPU. The text does not leave the machine; the weights are
downloaded from the Hugging Face hub the first time the detector reads a text, never when it
is built. Needs the ``gliner`` extra of this package.

The default model, ``urchade/gliner_multi_pii-v1`` (Apache-2.0 on its model card), names
English, French, German, Spanish, Portuguese and Italian as its languages: **not Danish**.
Its accuracy on this package's labelled sets has not been measured.

Such a model reads a limited number of words and drops the rest without saying so, which
here would be a leak, so the text is read in overlapping windows of ``max_words``. What two
windows report over the same characters becomes one span covering both, so a name cut by a
window's edge is never preferred to the whole name.

It also cannot report an entity longer than a dozen words (``max_width`` in the default
model's configuration), which a long address or e-mail address reaches: use
``deterministic+gliner``, not ``gliner`` alone, unless names are all you are after.

>>> class Fake:
...     def predict_entities(self, text, labels, *, threshold):
...         i = text.index("Ada")
...         return [{"start": i, "end": i + 3, "label": "person", "score": 0.9}]
>>> detector = GlinerDetector(load=lambda model: Fake())
>>> [(s.text, s.entity_type) for s in detector("Mail from Ada today.")]
[('Ada', 'PERSON')]
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from functools import lru_cache
from types import MappingProxyType
from typing import Any, ClassVar

from nyms.errors import DeidentificationError
from nyms.spans import Span

DEFAULT_GLINER_MODEL = "urchade/gliner_multi_pii-v1"
DEFAULT_THRESHOLD = 0.5
#: words per window, well under what the model reads, and the words two windows share
DEFAULT_MAX_WORDS = 200
DEFAULT_OVERLAP_WORDS = 30
#: model label -> nyms entity type
GLINER_LABELS: Mapping[str, str] = MappingProxyType(
    {
        "person": "PERSON",
        "organization": "ORG",
        "email": "EMAIL",
        "phone number": "PHONE",
        "address": "ADDRESS",
        "national id number": "ID_NUMBER",
        "passport number": "ID_NUMBER",
        "iban": "IBAN",
        "password": "CREDENTIAL",
        "api key": "CREDENTIAL",
    }
)
#: how the model counts words
_WORD_RE = re.compile(r"\w+(?:[-_]\w+)*|\S")


@lru_cache(maxsize=2)
def load_gliner(model: str) -> Any:
    """The GLiNER model called *model*: anything with ``predict_entities``. Kept for the
    process, since every new detector would otherwise load the weights again."""
    try:
        from gliner import GLiNER
    except ImportError as e:
        raise DeidentificationError(
            "gliner: not installed; install this package's 'gliner' extra"
        ) from e
    return GLiNER.from_pretrained(model)


def word_windows(
    text: str, *, max_words: int, overlap: int
) -> Iterator[tuple[int, str]]:
    """``(offset, piece)`` windows of at most *max_words* words, *overlap* of them shared.

    >>> list(word_windows("a b c d e", max_words=3, overlap=1))
    [(0, 'a b c'), (4, 'c d e')]
    """
    if not 0 <= overlap < max_words:
        raise ValueError("overlap must be at least 0 and less than max_words")
    words = [m.span() for m in _WORD_RE.finditer(text)]
    for first in range(0, len(words), max_words - overlap):
        window = words[first : first + max_words]
        start = window[0][0]
        yield start, text[start : window[-1][1]]
        if first + max_words >= len(words):
            break


def _join_overlapping(spans: list[Span], text: str) -> list[Span]:
    """One span for each run of overlapping ones: all their characters, the type of the
    longest of them and the best score among them."""
    out: list[tuple[Span, int]] = []  # (joined span, length of its longest part)
    for s in sorted(spans, key=lambda s: (s.start, -s.end)):
        if not out or s.start >= out[-1][0].end:
            out.append((s, s.length))
            continue
        joined, longest = out[-1]
        end = max(joined.end, s.end)
        out[-1] = (
            replace(
                joined,
                end=end,
                text=text[joined.start : end],
                score=max(joined.score, s.score),
                entity_type=s.entity_type if s.length > longest else joined.entity_type,
            ),
            max(longest, s.length),
        )
    return [s for s, _ in out]


@dataclass
class GlinerDetector:
    """``text -> spans`` from a GLiNER model. See the module docstring.

    *load* turns the model name into the model; it runs once, on the first text. Any
    failure, or an answer that does not fit the text, raises
    :class:`~nyms.errors.DeidentificationError`, whose message never quotes the text.
    """

    model: str = DEFAULT_GLINER_MODEL
    load: Callable[[str], Any] = load_gliner
    labels: Mapping[str, str] = field(default_factory=lambda: GLINER_LABELS)
    threshold: float = DEFAULT_THRESHOLD
    max_words: int = DEFAULT_MAX_WORDS
    overlap_words: int = DEFAULT_OVERLAP_WORDS
    name: str = "gliner"
    is_model: ClassVar[bool] = True
    entity_type: str | None = None  # it emits several types

    def __post_init__(self) -> None:
        self._loaded: Any = None
        self._lock = threading.Lock()

    def _model(self) -> Any:
        with self._lock:
            if self._loaded is None:
                self._loaded = self.load(self.model)
            return self._loaded

    def __call__(self, text: str) -> list[Span]:
        found: list[Span] = []
        failure = None
        try:
            for offset, piece in word_windows(
                text, max_words=self.max_words, overlap=self.overlap_words
            ):
                answers = self._model().predict_entities(
                    piece, list(self.labels), threshold=self.threshold
                )
                found.extend(self._span(a, piece, offset) for a in answers)
        except DeidentificationError as e:
            failure = str(e)
        except Exception as e:  # the library's own failure, whatever its type
            failure = (
                f"{self.name}: loading or calling {self.model!r} failed "
                f"({type(e).__name__})"
            )
        if failure:
            # raised outside the except block, so no library message (which may quote
            # the text) rides along as the exception's context
            raise DeidentificationError(failure)
        return _join_overlapping(found, text)

    def _span(self, answer: Mapping, piece: str, offset: int) -> Span:
        start, end = answer["start"], answer["end"]
        if answer["label"] not in self.labels or not 0 <= start < end <= len(piece):
            raise DeidentificationError(
                f"{self.name}: an answer does not fit the text or the labels asked for"
            )
        return Span(
            offset + start,
            offset + end,
            self.labels[answer["label"]],
            piece[start:end],
            float(answer["score"]),
            self.name,
        )
