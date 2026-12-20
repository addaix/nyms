"""A span-classification model as a detector (GLiNER): labels spans directly, on this machine.

Unlike a generative model, GLiNER returns character offsets, so there is nothing to locate
afterwards, and it runs on a CPU. The text does not leave the machine; the weights are
downloaded from the Hugging Face hub the first time the detector reads a text, never when it
is built. Needs the ``gliner`` extra of this package.

The default model, ``urchade/gliner_multi_pii-v1`` (Apache-2.0 on its model card), names
English, French, German, Spanish, Portuguese and Italian as its languages: **not Danish**.
Its accuracy on this package's labelled sets is in ``docs/research/gliner-measured-2026-12-10.md``.

Such a model reads a limited number of words and drops the rest without saying so, which
here would be a leak, so the text is read in overlapping windows of ``max_words``. GLiNER
also tokenizes with truncation, so a backbone whose tokenizer states a limit cuts silently
there, which a window of identifiers (IBANs, e-mail addresses, ids) reaches long before 200
words. So when the loaded model exposes its tokenizer, a window also stops before its
subwords and the label prompt would pass the smaller of ``max_tokens`` and the tokenizer's
own ``model_max_length`` (#65). (The default model's mDeBERTa tokenizer states no limit;
GLiNER's own limit is then its ``max_len`` of 384 words, under which ``max_words`` stays.) What two windows report over the same characters becomes
one span covering both, so a name cut by a window's edge is never preferred to the whole
name; its type is the most identifying of theirs (the lowest tier), so a person inside an
organisation's name is never kept as the organisation.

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

import logging
import re
import threading
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from functools import lru_cache
from types import MappingProxyType
from typing import Any, ClassVar

from nyms.errors import DeidentificationError
from nyms.spans import Span
from nyms.taxonomy import tier_of

_log = logging.getLogger(__name__)

DEFAULT_GLINER_MODEL = "urchade/gliner_multi_pii-v1"
DEFAULT_THRESHOLD = 0.5
#: words per window, well under what the model reads, and the words two windows share
DEFAULT_MAX_WORDS = 200
DEFAULT_OVERLAP_WORDS = 30
#: the most subwords a window may fill (with the label prompt); a tokenizer that states a
#: lower limit lowers it, and the subwords kept free on top of the label prompt's own count
DEFAULT_MAX_TOKENS = 512
TOKEN_MARGIN = 16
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
#: Words GLiNER takes for a person though they name no one (nyms#77, measured in
#: docs/research/gliner-measured-2026-12-10.md): pronouns, and the generic role nouns of
#: forms and letters ("Customer", "IT manager", "Sir or Madam", "Kunden"). A PERSON span made
#: only of these words is dropped. Left out on purpose, because they are also names (a name
#: left in clear is a leak, a pronoun replaced is only noise): Han, Ham, Man, Will, Guest,
#: Owner, Mark, and role words that are surnames (Partner, Dommer, Klager).
PERSON_STOP_WORDS = frozenset(
    (
        # English pronouns and indefinites
        "i me my mine myself you your yours yourself yourselves he him his himself she her "
        "hers herself we us our ours ourselves they them their theirs themselves it its "
        "everyone everybody someone somebody anyone anybody nobody who whom "
        # English generic roles
        "customer customers client clients employee employees staff user users manager "
        "managers admin administrator team colleague colleagues member members applicant "
        "applicants patient patients tenant landlord sender recipient name sir madam "
        "support department person people visitor visitors "
        # Danish pronouns and indefinites ("I" is the plural you)
        "jeg mig min mit mine du dig din dit dine hun hende hendes vi os vores jer jeres "
        "de dem deres sig sin sit sine alle nogen ingen enhver "
        # Danish generic roles
        "kunde kunden kunder kunderne medarbejder medarbejderen medarbejdere medarbejderne "
        "ansat ansatte bruger brugeren brugere brugerne leder lederen chef chefen kollega "
        "kollegaen kolleger kollegaer navn navnet afsender afsenderen modtager modtageren "
        # what joins them ("Sir or Madam", "the customer")
        "or and the a an eller og en et den det"
    ).split()
)
#: entity type -> words a span of that type may not be made of only
DEFAULT_STOP_WORDS: Mapping[str, frozenset[str]] = MappingProxyType(
    {"PERSON": PERSON_STOP_WORDS}
)
_POSSESSIVE = re.compile(r"['’]s\b")
_LETTERS = re.compile(r"[^\W\d_]+")


def is_stop_span(span: Span, stop_words: Mapping[str, frozenset[str]]) -> bool:
    """Whether every word of *span* (casefolded, a possessive ``'s`` aside) is a stop word of
    its type: ``"IT manager"``, ``"user's name"`` and ``"Sir or Madam"`` are, ``"Ada"`` and
    ``"IT manager Ada Holm"`` are not.

    >>> stop = {"PERSON": PERSON_STOP_WORDS}
    >>> [is_stop_span(Span(0, 1, "PERSON", t), stop) for t in ("user's name", "Ada", "Kunden")]
    [True, False, True]
    """
    words = _LETTERS.findall(_POSSESSIVE.sub("", span.text).casefold())
    stop = stop_words.get(span.entity_type, frozenset())
    return bool(words) and all(w in stop for w in words)


_UNSET = object()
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
    text: str,
    *,
    max_words: int,
    overlap: int,
    cost: Callable[[str], int] | None = None,
    budget: int | None = None,
) -> Iterator[tuple[int, str]]:
    """``(offset, piece)`` windows of at most *max_words* words, *overlap* of them shared.

    With *cost* (a word's subwords) and *budget*, a window also ends before its words'
    cost would pass *budget*; a window always holds at least one word, the next one
    always starts at least one word further on, and the shared words are at most half of
    a short window (so windows of dense identifiers do not crawl one word at a time).

    >>> list(word_windows("a b c d e", max_words=3, overlap=1))
    [(0, 'a b c'), (4, 'c d e')]
    >>> list(word_windows("a bb c dd e", max_words=9, overlap=1, cost=len, budget=3))
    [(0, 'a bb'), (2, 'bb c'), (5, 'c dd'), (7, 'dd e')]
    """
    if not 0 <= overlap < max_words:
        raise ValueError("overlap must be at least 0 and less than max_words")
    words = [m.span() for m in _WORD_RE.finditer(text)]
    first = 0
    while first < len(words):
        end, used = first, 0
        while end < len(words) and end - first < max_words:
            step = cost(text[slice(*words[end])]) if cost is not None else 0
            if budget is not None and end > first and used + step > budget:
                break
            used += step
            end += 1
        start = words[first][0]
        yield start, text[start : words[end - 1][1]]
        if end >= len(words):
            break
        first = max(first + 1, end - min(overlap, (end - first) // 2))


def _tokenizer(model: Any) -> Any:
    return getattr(
        getattr(model, "data_processor", None), "transformer_tokenizer", None
    )


def subword_counter(model: Any) -> Callable[[str], int] | None:
    """``word -> subwords`` from the tokenizer a GLiNER model reads with, or ``None`` when
    the model does not expose one (then windows are counted in words only, with a warning)."""
    tokenize = getattr(_tokenizer(model), "tokenize", None)
    if not callable(tokenize):
        _log.warning(
            "gliner: the model exposes no tokenizer; windows are counted in words only"
        )
        return None
    return lru_cache(maxsize=4096)(lambda word: max(1, len(tokenize(word))))


def tokenizer_limit(model: Any) -> int | None:
    """The subwords the model's tokenizer keeps, when it states a finite limit (a tokenizer
    without one reports a huge ``model_max_length`` and cuts nothing)."""
    limit = getattr(_tokenizer(model), "model_max_length", None)
    return limit if isinstance(limit, int) and 0 < limit < 10**6 else None


def _join_overlapping(spans: list[Span], text: str) -> list[Span]:
    """One span for each run of overlapping ones: all their characters, the best score
    among them and the type of the most identifying of them (the lowest tier, then the
    longest): a PERSON joined with an ORG stays a PERSON, which every policy replaces.

    >>> a = Span(0, 11, "PERSON", "Hans Jensen", 0.9, "g")
    >>> b = Span(5, 26, "ORG", "Jensen Consulting ApS", 0.8, "g")
    >>> [(s.text, s.entity_type) for s in _join_overlapping([a, b], "Hans Jensen Consulting ApS")]
    [('Hans Jensen Consulting ApS', 'PERSON')]
    """

    def rank(s: Span) -> tuple[int, int]:
        return (tier_of(s.entity_type), -s.length)

    out: list[
        tuple[Span, tuple[int, int]]
    ] = []  # (joined span, rank of its type's part)
    for s in sorted(spans, key=lambda s: (s.start, -s.end)):
        if not out or s.start >= out[-1][0].end:
            out.append((s, rank(s)))
            continue
        joined, best = out[-1]
        end = max(joined.end, s.end)
        better = rank(s) < best
        out[-1] = (
            replace(
                joined,
                end=end,
                text=text[joined.start : end],
                score=max(joined.score, s.score),
                entity_type=s.entity_type if better else joined.entity_type,
            ),
            min(best, rank(s)),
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
    #: subwords the model reads; ``None`` counts words only
    max_tokens: int | None = DEFAULT_MAX_TOKENS
    #: ``model -> (word -> subwords)``, or ``None`` where the model gives no tokenizer
    subwords: Callable[[Any], Callable[[str], int] | None] = subword_counter
    #: entity type -> words a span of it may not be made of only (pronouns, role nouns);
    #: pass ``{}`` to keep every span the model reports
    stop_words: Mapping[str, frozenset[str]] = field(
        default_factory=lambda: DEFAULT_STOP_WORDS
    )
    name: str = "gliner"
    is_model: ClassVar[bool] = True
    entity_type: str | None = None  # it emits several types

    def __post_init__(self) -> None:
        self._loaded: Any = None
        self._cost: Any = _UNSET  # the model's word -> subwords, once read
        self._limit: int | None = None  # its tokenizer's own limit, when it states one
        self._lock = threading.Lock()

    def _model(self) -> Any:
        with self._lock:
            if self._loaded is None:
                self._loaded = self.load(self.model)
            return self._loaded

    def __call__(self, text: str) -> list[Span]:
        found: list[Span] = []
        failure = None
        if not _WORD_RE.search(text):
            return []
        try:
            cost, budget = self._budget()
            for offset, piece in word_windows(
                text,
                max_words=self.max_words,
                overlap=self.overlap_words,
                cost=cost,
                budget=budget,
            ):
                answers = self._model().predict_entities(
                    piece, list(self.labels), threshold=self.threshold
                )
                spans = (self._span(a, piece, offset) for a in answers)
                found.extend(
                    s for s in spans if not is_stop_span(s, self.stop_words)
                )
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

    def _budget(self) -> tuple[Callable[[str], int] | None, int | None]:
        """The words' cost and the subwords a window may spend: what the model reads less
        the label prompt (a marker and the label's subwords per label, a separator and the
        tokenizer's own markers) and :data:`TOKEN_MARGIN`; ``(None, None)`` without one."""
        if self.max_tokens is None:
            return None, None
        if self._cost is _UNSET:
            model = self._model()
            self._cost, self._limit = self.subwords(model), tokenizer_limit(model)
        cost = self._cost
        if cost is None:
            return None, None
        limit = min(self.max_tokens, self._limit or self.max_tokens)
        prompt = sum(1 + sum(map(cost, label.split())) for label in self.labels) + 3
        budget = limit - prompt - TOKEN_MARGIN
        if budget < 1:
            raise DeidentificationError(
                f"{self.name}: the labels leave no room for text in {self.max_tokens} subwords"
            )
        return cost, budget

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
