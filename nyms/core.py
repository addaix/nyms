"""The facade: detect, pseudonymise, re-identify, check. One object, six seams.

::

    from nyms import Pseudonymiser
    p = Pseudonymiser('case-2026', names=['Rasmus Jensen'])
    result = p.pseudonymise(text)      # result.text goes to the AI; result.report says what happened
    answer = p.reidentify(ai_output)   # answer.text has the originals back; answer.unmatched lists invented tokens
    p.check(outgoing_text)             # originals that would leak, before anything is sent

The seams, each one keyword argument of :class:`Pseudonymiser`:

==============  =====================================================  ==========================================
seam            v1 default (no new dependency)                         replacement it allows
==============  =====================================================  ==========================================
detectors       :func:`nyms.detect.default_detectors` (regex, checksum, gazetteer)   any callable ``text -> spans``; a Presidio adapter
post_detectors  none                                                   the model-based second pass (spaCy/DaCy, GLiNER, an LLM via ``aix``/``creel``), run on the already-pseudonymised text
policy          :meth:`nyms.policy.Policy.default`                     ``Policy.strict()``, ``identifiers()``, a policy file
strategy        :class:`nyms.surrogates.Counter` (``[PERSON_1]``)      ``KeyedWords``, ``RandomWords``, ``Aliases``
store           ``dol`` files under ``~/.local/share/nyms/<project>/mapping``   any ``MutableMapping``; ``encrypt=True`` for Fernet at rest
forms_store     the same, in ``written`` beside it (memory only with a ``store`` of your own)   any ``MutableMapping``, oldest first
key             :func:`nyms.keys.resolve_key` (env var, key file)      ``keyring``, ``config2py``, a passphrase
==============  =====================================================  ==========================================

Not seams, written directly on purpose: the span data model, the report's shape, the
tolerant re-identification matcher, the order of the stages.

How a run works. The text is NFC-normalised and its line ends made ``\\n`` (a text with
``\\r\\n`` throughout gets them back in the output, and re-identified values follow the
line ends of the text they go into). Stage 1: every detector's spans, overlap
resolution (strong spans before weak, longer before shorter), the policy's split into
replaced and kept; an accepted span nested inside a kept one (a CPR number inside a URL the
policy keeps) is still replaced. New values enter the mapping, and a second pass adds
detectors for everything the project knows (its values, name components, its own surrogates)
so every occurrence is consistent. Stage 2, when ``post_detectors`` are given: they run on the
pseudonymised text, where the surrogates are protected from re-detection, and what they find
is replaced and added to the mapping too.

>>> p = Pseudonymiser(store={})
>>> r = p.pseudonymise("Rasmus Jensen (CPR 010190-1234) skylder 12.500 kr. Rasmus Jensens advokat ringede.")
>>> r.text
'[PERSON_1] (CPR [CPR_1]) skylder [AMOUNT_1]. [PERSON_1]s advokat ringede.'
>>> p.reidentify("Svar: [PERSON_1] skal betale [AMOUNT_1]. [person 1]s sag.").text
'Svar: Rasmus Jensen skal betale 12.500 kr. Rasmus Jensens sag.'
>>> p.check("Rasmus Jensen bor her")
['Rasmus Jensen']
>>> p.pseudonymise(r.text).text == r.text   # idempotent: surrogates are never re-detected
True
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
import re
import unicodedata
import warnings
from collections import Counter as _Counter
from bisect import bisect_left, bisect_right, insort
from contextlib import suppress
from collections.abc import (
    Callable,
    Collection,
    Iterable,
    Mapping,
    MutableMapping,
    Sequence,
)
from dataclasses import dataclass, field, is_dataclass, replace
from functools import cached_property
from itertools import takewhile
from types import MappingProxyType

from nyms.detect import (
    bundled_surnames,
    _touching,
    phone_readers,
    addresses_below_names,
    names_before_values,
    HASH_TOKEN_RE,
    Detector,
    DetectorLike,
    default_detectors,
    detect,
    detect_raw,
    detector_entity_type,
    detector_name,
    is_joined_name,
    is_listed_surname,
    JOINED_NAME_DETECTOR,
    NAME_STOPWORDS,
    PLACED_NAME_YIELDS_TO,
    towns_beside_no_name,
    known_values_detectors,
    lone_surnames_last,
    normalise_text,
    split_name_above,
    SHARED_NAME_DETECTOR,
    _CAP_WORD,
    _HSPACE,
    _MONTHS_EN,
    uses_crlf,
    without_cut_names,
)
from nyms.addresses import make_has_postcode
from nyms.keys import private_secret, resolve_key
from nyms.mapping import (
    MappingStore,
    Record,
    canon,
    encrypted,
    LocalFormsStore,
    local_mapping_store,
    normalise,
    file_lock,
    project_dir,
)
from nyms.policy import ACTIONS, IRREVERSIBLE_ACTIONS, Policy
from nyms.errors import DateSettingWarning, DeidentificationError
from nyms.quasi import (
    DEFAULT_AMOUNT_SCALE_RANGE,
    DEFAULT_MAX_SHIFT_DAYS,
    LAST_DAY,
    amount_factor,
    amount_spans,
    date_offset,
    date_spans,
    generalise_date_text,
    MASK_KEEP,
    mask_text,
    generalise_address_text,
    generalise_place_text,
    looks_like_code,
    range_parts,
    scale_amount_text,
    scale_amounts,
    shift_date_text,
    shift_dates,
)
from nyms.lexicon import (
    BESIDE_NAMES as _BESIDE_NAMES,
    BESIDE_VALUES as _BESIDE_VALUES,
    BESIDE_VALUES_AND_NAMES as _BESIDE_VALUES_AND_NAMES,
    CONJUNCTIONS as _CONJUNCTIONS,
    FORM_WORDS,
    JOB_WORDS,
    LISTED_SURNAME_DETECTOR,
    NAME_TITLES,
    NOBODYS_COMPONENTS,
    NOT_GIVEN_NAMES,
    NOT_NAMES,
    name_words,
)
from nyms.spans import WEAK_SCORE, Span, apply_replacements, resolve_overlaps
from nyms.surrogates import Counter, Strategy
from nyms.taxonomy import SURROGATE_TYPE, is_special_category, tier_of

#: The file beside the mapping that says how each scope of a project moves its dates.
_DATE_SETTING = "date-shift.setting.json"
#: What the fingerprint of the key that moves them is made of.
_DATE_KEY = "nyms date shift check"

#: How many recently pseudonymised texts keep their per-occurrence forms (see
#: :meth:`Pseudonymiser.reidentify`).
FORMS_KEPT = 64


#: How many of them the project keeps on disk, for a process that opens it again.
FORMS_ON_DISK = 2000

#: How many it has dropped since that it still knows gave their output.
FORMS_DROPPED = 20_000

#: Stands among them for those that a damaged list held.
_LOST = "lost"


def _digest(text: str, *, key: bytes = b"") -> str:
    """The key of a pseudonymised text's written forms: the line ends after it do not count,
    since an editor or a shell adds or drops one. With *key*, nobody without it can tell
    whether a text they hold is among them."""
    data = text.rstrip("\r\n").encode("utf-8", "surrogatepass")
    if key:
        return hmac.new(key, b"nyms written forms\0" + data, "sha256").hexdigest()
    return hashlib.sha256(data).hexdigest()


def _says_more(out: str, surrogates: Iterable[str]) -> bool:
    """Whether *out* has a word beside its *surrogates* and their genitives."""
    for surrogate in sorted(surrogates, key=len, reverse=True):
        out = re.sub(rf"{re.escape(surrogate)}(?:['\u2019]?[sS]\b)?", " ", out)
    return any(c.isalnum() for c in out)


def _is_entry(found: object) -> bool:
    """Whether *found* is an entry :meth:`Pseudonymiser._keep_forms` wrote: ``{"forms":
    {surrogate: [form, ...]}, "of": {surrogate: mark of its record}}``, with a mark for each
    surrogate of the text, and maybe ``"alone"``, the surrogates whose forms are parts of a
    name the text never has in full."""
    if not isinstance(found, dict) or found.keys() - {"alone"} != {"forms", "of"}:
        return False
    forms, of, alone = found["forms"], found["of"], found.get("alone", [])
    return (
        isinstance(forms, dict)
        and isinstance(of, dict)
        and forms.keys() <= of.keys()
        and isinstance(alone, list)
        and all(isinstance(sur, str) for sur in alone)
        and all(isinstance(mark, str) for mark in of.values())
        and all(
            isinstance(fs, list) and all(isinstance(f, str) for f in fs)
            for fs in forms.values()
        )
    )


def _without_those_alone(entry: dict) -> dict:
    """*entry* without the forms that are a part of a name standing alone."""
    alone = entry.get("alone", ())
    forms = {sur: fs for sur, fs in entry["forms"].items() if sur not in alone}
    return {"forms": forms, "alone": []}


def _agreed(one: dict, other: dict) -> dict:
    """The forms on which two entries for one output agree, as ``{"forms": ..., "alone":
    ...}``: two texts gave it, and it may be either. All of them; else those of the names
    that are in full somewhere, since a name standing alone in one of them may be in full in
    the other; else none, the stored originals. Where only line ends differ, plain ones."""
    alone = sorted({*one.get("alone", ()), *other.get("alone", ())})
    a, b = one["forms"], other["forms"]
    in_full = [
        _without_those_alone({"forms": x, "alone": alone})["forms"] for x in (a, b)
    ]
    for (x, y), left in (((a, b), alone), (in_full, [])):
        if x == y:
            return {"forms": x, "alone": left}
        if _lf(x) == _lf(y):
            return {"forms": _lf(x), "alone": left}
    return {"forms": {}, "alone": []}


def _marks(rec: Record) -> list[str]:
    """What says that *rec* is the record a text was written with, the newest first: when it
    was made, and its original, or the genitive of it that the record was first made with. A
    token issued again for someone else has another, and so has a corrected record."""
    now = normalise(rec.entity_type, rec.original)
    had = (
        was
        for _, was in sorted(rec.formerly, reverse=True)
        if normalise(rec.entity_type, was) in {now + ending for ending in _GENITIVES}
    )
    return [
        hashlib.sha256(repr((rec.created, rec.entity_type, o)).encode()).hexdigest()[
            :16
        ]
        for o in (rec.original, *had)
    ]


CAVEAT = (
    "Pseudonymised, not anonymous: the mapping store and key re-identify everything replaced; "
    "a deterministic pass catches patterns and listed names, not unlisted names, roles, rare "
    "events or context that identifies without an identifier."
)


@dataclass
class Result:
    """What :meth:`Pseudonymiser.pseudonymise` returns. Spans refer to the normalised input
    (NFC, line ends ``\\n``); :attr:`text` has ``\\r\\n`` again when the input used them
    throughout, so slice the normalised input (:func:`nyms.detect.normalise_text`), not it."""

    text: str
    replaced: list[Span]
    kept: list[Span]
    replacements: list[tuple[Span, str]]
    report: dict = field(default_factory=dict)
    #: Stage-2 replacements (``post_detectors``), with offsets in the stage-1 output.
    post_replacements: list[tuple[Span, str]] = field(default_factory=list)
    #: Quasi-identifiers transformed in place (a date shifted or generalised): ``(span, new)``.
    #: Not surrogates, so not in :attr:`mapping`.
    transformed: list[tuple[Span, str]] = field(default_factory=list)
    #: How each part of the text wrote its values (:meth:`Pseudonymiser._spelled`): one part,
    #: unless it was given as several. Sensitive.
    spelled: list[list[tuple[str, str, bool]]] = field(
        default_factory=list, repr=False, compare=False
    )

    @property
    def mapping(self) -> dict[str, str]:
        """``{surrogate: original}`` for this run only. Sensitive."""
        return {
            sur: span.text
            for span, sur in [*self.replacements, *self.post_replacements]
        }


@dataclass
class Reidentified:
    """What :meth:`Pseudonymiser.reidentify` returns."""

    text: str
    restored: int
    unmatched: list[str]
    #: name parts a model kept alone ("Mr Zodiac") that fit more than one person: left as is
    ambiguous: list[str] = field(default_factory=list)
    #: dates moved back by the project's offset (policies that shift dates)
    dates_shifted_back: int = 0
    #: amounts divided by the project's factor (policies that scale amounts)
    amounts_scaled_back: int = 0


class Pseudonymiser:
    """The facade. See the module docstring for the seams."""

    def __init__(
        self,
        project: str = "default",
        *,
        detectors: Iterable[DetectorLike] | None = None,
        post_detectors: Iterable[DetectorLike] = (),
        policy: Policy | None = None,
        strategy: Strategy | None = None,
        store: MutableMapping[str, dict] | None = None,
        key: bytes | None = None,
        names: Iterable[str] = (),
        rootdir=None,
        encrypt: bool = False,
        prefilter: bool = False,
        quasi_scope: str | None = None,
        max_shift_days: int = DEFAULT_MAX_SHIFT_DAYS,
        places: Mapping[str, Sequence[str]] | None = None,
        place_level: int = 1,
        address_locales: dict | None = None,
        amount_scale_range: tuple[float, float] = DEFAULT_AMOUNT_SCALE_RANGE,
        mask_keep: Mapping[str, int] | None = None,
        forms_store: MutableMapping[str, dict] | None = None,
    ):
        self.project = project
        # the scope whose dates share one keyed offset (nyms.quasi): the project by default
        self.quasi_scope = project if quasi_scope is None else quasi_scope
        self.max_shift_days = max_shift_days
        self.amount_scale_range = amount_scale_range
        # characters kept at the end of a masked value, per type (nyms.quasi.MASK_KEEP)
        self.mask_keep = {**MASK_KEEP, **(mask_keep or {})}
        for t, n in self.mask_keep.items():
            if (
                t not in ACTIONS["mask"]
                or not isinstance(n, int)
                or isinstance(n, bool)
                or n < 0
            ):
                raise ValueError(
                    f"mask_keep[{t!r}] must be a count >= 0 for a maskable type, not {n!r}"
                )
        self.policy = Policy.default() if policy is None else policy
        # the place hierarchy (postcode or town -> municipality, region, ...): data you pass
        self.places = places
        self.place_level = place_level
        # what ends an address, for 'generalise': your own locale table's postcodes, if given
        # (give your candidate generator the same table, nyms.addresses.make_address_candidates)
        self._has_postcode = (
            None if address_locales is None else make_has_postcode(address_locales)
        )
        if (
            any(
                self.policy.action_for(t) == "generalise"
                for t in ("POSTCODE_CITY", "ADDRESS")
            )
            and not places
        ):
            raise ValueError(
                "the 'generalise' action on POSTCODE_CITY or ADDRESS needs places=, a mapping from a "
                "postcode or town to its ancestors (nearest first)"
            )
        self._key = key
        self.names = [n for n in names if n and n.strip()]
        # a declared name outranks the word lists: "Anne Mobil" keeps her surname
        declared = name_words(self.names)
        self._no_names = {
            "not_names": NOT_NAMES - declared,
            "nobodys": NOBODYS_COMPONENTS - declared,
        }
        #: how each recently pseudonymised text wrote each value, per occurrence, keyed by
        #: a digest of that output (see :meth:`_surface_forms`), so a text's own round trip
        #: gives it back exactly and no other text borrows its forms
        self._forms: dict[str, dict] = {}
        #: the same for the project opened again: beside the default store, else the
        #: caller's *forms_store*, else nowhere
        self._kept_forms = forms_store
        self._forms_key = b""
        self.detectors = list(
            default_detectors(names=self.names) if detectors is None else detectors
        )
        self.post_detectors = list(post_detectors)
        # a kept URL also shields its inside in stage 2, so a model pass that flags a name
        # inside a link does not break the link (only URLs: a model's wider address span
        # must win over a kept postcode)
        self._containers = [
            d
            for d in default_detectors()
            if detector_entity_type(d) in SHIELD_TYPES
            and not self.policy.wants(detector_entity_type(d))
        ]
        # what a date gives way to, before the filter: without the phone detector, "12.03.24"
        # of a phone nobody wants would be read as a date (nyms#135)
        self._phones = phone_readers(self.detectors)
        if prefilter:
            self.detectors = self.policy.detector_filter(self.detectors)
        # a date action needs the regex date detector in stage 1: re-identification finds the
        # dates to move back with it, so both directions must see the same dates
        for etype, name in (("DATE", "date"), ("AMOUNT", "amount")):
            if self.policy.action_for(etype) != "replace" and not any(
                detector_name(d) == name for d in self.detectors
            ):
                self.detectors += [
                    d for d in default_detectors() if detector_name(d) == name
                ]
        self._date_check = self._amount_check = self._state_secret = None
        self._key_ok: set[str | tuple[str, str, str]] = set()
        lock = None
        generation = None
        if store is None:
            self._date_check = (
                project_dir(project, rootdir=rootdir) / "date-shift.check"
            )
            self._amount_check = (
                project_dir(project, rootdir=rootdir) / "amount-scale.check"
            )
            codec = encrypted(self.key) if encrypt else None
            store = local_mapping_store(project, rootdir=rootdir, codec=codec)
            if encrypt and forms_store is not None:
                raise ValueError(
                    "encrypt=True covers the default stores only: leave out forms_store=, "
                    "or encrypt that one yourself and pass a store= of your own too"
                )
            if forms_store is None:
                self._forms_key = self.key if encrypt else b""
                self._kept_forms = LocalFormsStore(
                    project, rootdir=rootdir, codec=codec
                )
            lock = file_lock(project_dir(project, rootdir=rootdir) / ".lock")
            generation = project_dir(project, rootdir=rootdir) / "generation"
            self._state_secret = project_dir(project, rootdir=rootdir) / "state.secret"
        self.mapping = MappingStore(
            store,
            strategy=Counter() if strategy is None else strategy,
            lock=lock,
            generation=generation,
        )
        # a model detector that shields tokens by shape learns this strategy's shape
        self.detectors, self.post_detectors = (
            [self._bind_shape(d) for d in ds]
            for ds in (self.detectors, self.post_detectors)
        )
        # a model's span inside a kept container (a name in a URL) is replaced: the model was
        # asked about exactly that; only the deterministic heuristics are shielded
        self._model_names = {
            detector_name(d)
            for d in (*self.detectors, *self.post_detectors)
            if getattr(d, "is_model", False)
        }

    @property
    def token_re(self) -> re.Pattern:
        """The shape of the tokens the strategy issues: the one definition that shields them
        from re-detection and lists the leftover ones. A strategy without a fixed shape (random
        words) falls back to the keyed-hash shape."""
        return self._token_shape

    @cached_property
    def _token_shape(self) -> re.Pattern:
        return getattr(self.mapping.strategy, "token_re", HASH_TOKEN_RE)

    def _issued_positions(self, text: str) -> list[tuple[int, int]]:
        """Where tokens nyms issued stand in *text* (bracketed or ``#`` ones only: a label
        the author wrote may hold a name). One scan for the token shapes and a set lookup,
        not one scan per record; a token of no known shape is still looked for by itself."""

        def issued():
            tokens = {
                r.surrogate
                for r in self.mapping.records()
                if r.surrogate.startswith(("[", "#"))
            }
            shapes = (_TOKEN_RE, self.token_re)
            odd = sorted(t for t in tokens if not any(p.fullmatch(t) for p in shapes))
            return frozenset(tokens), tuple(odd)

        tokens, odd = self.mapping.memo(("issued", self.token_re.pattern), issued)
        found = {
            (m.start(), m.end())
            for shape in (_TOKEN_RE, self.token_re)
            for m in shape.finditer(text)
            if m.group(0) in tokens
        }
        found.update(
            (m.start(), m.end()) for t in odd for m in re.finditer(re.escape(t), text)
        )
        return sorted(found)

    def _known(self, extra_names=(), *, trades_before_tokens: bool = True) -> list:
        """The known-value detectors, compiled once per table state (the mapping's
        :attr:`signature`), not once per pass: rebuilt only when a record is added or changed."""
        names = tuple(extra_names)
        return self.mapping.memo(
            ("known", names, self.token_re.pattern, trades_before_tokens),
            lambda: known_values_detectors(
                self.mapping,
                extra_names=names,
                token_re=self.token_re,
                trades_before_tokens=trades_before_tokens,
            ),
        )

    def _bind_shape(self, detector):
        if getattr(detector, "token_re", False) is None and is_dataclass(detector):
            return replace(detector, token_re=self.token_re)
        return detector

    @cached_property
    def key(self) -> bytes:
        return self._key if self._key is not None else resolve_key(self.project)

    def state_secret(self, *, create: bool = False) -> bytes | None:
        """A random secret of the project, kept beside its local mapping and never in what is
        shared: what a digest of the mapping is keyed with when the project has no key (see
        :func:`nyms.tree.mapping_state`). It is not a key, so making it pins nothing.
        ``None`` for a store the caller gave (there is no folder to keep it in), when there is
        none yet and *create* is false, or when it cannot be read or written; never raises."""
        if self._state_secret is None:
            return None
        return private_secret(self._state_secret, create=create)

    def existing_key(self) -> bytes | None:
        """The project's key when it has one, else ``None``; unlike :attr:`key`, never
        creates one. Raises ``ValueError`` as :func:`~nyms.keys.resolve_key` does (an
        environment variable set but empty, say)."""
        if self._key is not None:
            return self._key
        try:
            return resolve_key(self.project, create=False)
        except FileNotFoundError:
            return None

    # -- the four verbs -------------------------------------------------------
    def detect(self, text: str) -> list[Span]:
        # as pseudonymise() resolves them: a declared name outranks the word lists
        text = normalise_text(text)
        found = resolve_overlaps(
            without_cut_names(detect_raw(text, self.detectors, phones=self._phones)),
            **self._no_names,
        )
        return [part for span in found for part in split_name_above(span, text)]

    def pseudonymise(self, text: str, *, parts_at: str = "") -> Result:
        """Replace what the policy wants replaced in *text*. *parts_at*: what stands between
        the texts it was joined from, when it is several
        (:meth:`keep_forms_of_parts` takes them from there)."""
        crlf = uses_crlf(
            text
        )  # the output keeps "\r\n" line ends (spans refer to "\n")
        text = normalise_text(text)
        # The detectors run once per text (a model detector costs a call): their spans are
        # reused by both passes; only the known-value detectors are rebuilt between passes.
        raw = detect_raw(text, self.detectors, phones=self._phones)
        raw = [self._as_stored(s, text) for s in raw]
        held: list[Span] = []
        if self.post_detectors:
            # a name read over a wide gap gives way to what is no person (_decide), and the
            # model pass may still find that: "Anne  Holm & Lund" is held for stage 2
            # so is a surname read alone: a model may know the first name before it
            # and "Bager-Lund", which it may know as the end of "Price Bager-Lund"
            later = ("spaced_name", LISTED_SURNAME_DETECTOR, JOINED_NAME_DETECTOR)
            held = [s for s in raw if s.detector in later]
            raw = [s for s in raw if s.detector not in later]

        replaced, kept, transformed, unread, replacements, out = self._stage_one(
            text, raw
        )
        first = out
        # Stage 2: detectors that run on the pseudonymised text (the model pass seam), in two
        # passes like stage 1, so a value the model reported once is replaced everywhere.
        post_replacements: list[tuple[Span, str]] = []
        moved_at: list[tuple[int, int, str]] = []
        if self.post_detectors:
            # a span that runs over a token of stage 1 keeps only what is outside it, so no
            # token is ever stored as part of a value (it would not come back)
            # only tokens nyms issued: a bracketed label the author wrote may hold a name
            # a value stage 1 moved (a shifted date) is never stored as moved: it would come
            # back moved, not as it was (#135); see _over_moved
            issued_at = _new_positions(
                replacements, transformed
            ) + self._issued_positions(out)
            moved_at = _moved_positions(
                replacements,
                transformed,
                undone=lambda span: (
                    self.policy.action_for(span.entity_type) in _UNDONE_ON_REIDENTIFY
                ),
            )
            # a generalised address holds an issued token: only the text around it is
            # moved text a span may take in (no token is ever part of a stored value)
            moved_at = _around_tokens(moved_at, out, issued_at)
            post_found = _outside_tokens(
                detect_raw(out, self.post_detectors), out, issued_at
            )
            if held:
                met = _meeting(
                    [s for s in [*raw, *replaced] if s.entity_type != "PERSON"],
                    Span.overlaps,
                )
                applied = replacements + transformed
                cut = _meeting([s for s, _ in applied], Span.overlaps)
                # what stage 1 left of each: "Holm" of "Anne  Holm"; never of "Advokat-Holm",
                # where Holm is known: a trade alone would stand for a person
                held = [
                    s for s in held if s.detector != JOINED_NAME_DETECTOR or not cut(s)
                ]
                left = _outside_tokens(
                    [s for s in held if not met(s)],
                    text,
                    _places(s for s, _ in applied),
                )
                past = _meeting(
                    post_found, lambda s, f: s.overlaps(f) and not s.contains(f)
                )
                left = [
                    replace(s, start=a, end=b)
                    for s, (a, b) in zip(left, _positions_after(left, applied))
                ]
                post_found = post_found + [s for s in left if not past(s)]
            post_raw = _over_moved(post_found, out, moved_at)
            # a span widened over a moved value, or read apart from it, is always replaced:
            # kept, the part past the moved value would stay in clear (a masked phone's
            # last digits)
            as_found = {id(s) for s in post_found}
            widened = {(s.start, s.end) for s in post_raw if id(s) not in as_found}
            container_names = {detector_name(d) for d in self._containers}
            # what stage 1 kept whole or moved, where no shared word is a name
            applied = replacements + transformed
            days = _positions_after(
                [k for k in [*kept, *(k for k, _ in transformed)] if _is_day(k)],
                applied,
            )
            dated = _positions_after([k for k in kept if _is_dated(k)], applied)
            closed = _positions_after([k for k in kept if self._is_allowed(k)], applied)
            closed += {(a, b) for a, b, _ in moved_at} - set(days)

            moved = transformed or unread
            regex_found = {
                "DATE": date_spans(out, phones=self._phones) if moved else [],
                "AMOUNT": amount_spans(out) if moved else [],
            }

            def decide_post():
                found, kept_here = self._decide(
                    out,
                    # a token here may be one stage 1 just wrote: a known "Bager" before it
                    # is replaced
                    self._known(self.names, trades_before_tokens=False)
                    + self._containers,
                    raw=post_raw,
                    closed=closed,
                    dated=dated,
                    days=days,
                    moved=[(a, b) for a, b, _ in moved_at if not _is_words(out[a:b])],
                )
                found = [s for s in found if s.detector not in container_names]
                # a date or amount the model found and the regex did not ("the spring of
                # 2023") cannot be moved: replaced, not kept (fail closed); one on a moved
                # value is left
                untouched = (
                    [
                        k
                        for k in kept_here
                        if k.entity_type in regex_found
                        and self.policy.transforms(k)
                        and not any(k.overlaps(r) for r in regex_found[k.entity_type])
                    ]
                    + [
                        k  # a masked type only the model found cannot be masked: replaced
                        for k in kept_here
                        if self.policy.action_for(k.entity_type) == "mask"
                        and self.policy.transforms(k)
                        and "*" not in k.text
                    ]
                    + [k for k in kept_here if (k.start, k.end) in widened]
                )
                if untouched:
                    ids = {id(k) for k in untouched}
                    found = resolve_overlaps(found + untouched, **self._no_names)
                    kept_here = [k for k in kept_here if id(k) not in ids]
                return found, kept_here

            post_replaced, _ = decide_post()
            for s in post_replaced:
                self._surrogate_for(s)
            post_replaced, post_kept = decide_post()
            post_replacements = self._replacements(post_replaced)
            out = apply_replacements(out, post_replacements)
            kept = kept + [
                k
                for k in post_kept
                if k.detector not in ("known_values", "surrogates", *container_names)
            ]
        on_moved = _meeting(
            [Span(a, b, "DATE", "") for a, b, _ in moved_at], Span.overlaps
        )
        # where a part ends, in the text the places of all of these refer to
        ends = (
            [m.start() for m in re.finditer(re.escape(parts_at), first)]
            if parts_at
            else []
        )
        by_part: list[list[tuple[Span, str]]] = [[] for _ in range(len(ends) + 1)]
        for r in [*_placed(replacements, transformed), *post_replacements]:
            by_part[bisect_right(ends, r[0].start)].append(r)
        moved_values = {id(s) for s, _ in post_replacements if on_moved(s)}
        spelled = [self._spelled(rs, moved=moved_values) for rs in by_part]
        if not parts_at:
            self._keep_forms(out, spelled[0], crlf=crlf)
        return Result(
            out.replace("\n", "\r\n") if crlf else out,
            replaced,
            kept,
            replacements,
            self._report(replaced, kept, post_replacements, transformed),
            post_replacements,
            transformed,
            spelled,
        )

    def _stage_one(self, text: str, raw: list[Span]):
        """Stage 1 on *text*, with the spans *raw* its detectors found: ``(replaced, kept,
        transformed, unread, replacements, out)``.

        :meth:`reidentify` moves back every date it reads in the output, so those must be the
        dates that were moved. A date read there and not in *raw* is one a value now replaced
        ran into ("Hans May⏎12. juni 2024", read as "May⏎12"; "+45.12.26.65.49.07-08-70"): it
        is taken in, whatever the policy does with dates (nyms#140, nyms#150). A moved date
        that is not read there as it stands is replaced by a surrogate instead."""
        reads_dates = self.policy.wants("DATE") and any(
            detector_name(d) == "date" for d in self.detectors
        )
        undone = self.policy.action_for("DATE") in _UNDONE_ON_REIDENTIFY
        seen = {(s.start, s.end) for s in raw if s.entity_type == "DATE"}
        lost: set[tuple[int, int]] = set()
        while True:
            found = self._stage_one_once(text, raw, lost)
            _, _, transformed, _, replacements, out = found
            if not reads_dates:
                return found
            applied = replacements + transformed
            read = date_spans(out, phones=self._phones)
            new = _outside_of(read, applied, text)
            new = [s for s in new if (s.start, s.end) not in seen]
            again = {(s.start, s.end) for s in read}
            moved = [s for s, _ in transformed if undone and s.entity_type == "DATE"]
            missed = {
                (s.start, s.end)
                for s, at in zip(moved, _positions_after(moved, applied))
                if at not in again
            }
            if not new and not missed:
                return found
            seen.update((s.start, s.end) for s in new)
            lost |= missed
            raw = raw + new

    def _with_ranges(self, text: str, raw: list[Span]) -> list[Span]:
        """*raw* with every date the policy replaces widened to the range or list it ends
        ("3-5, 7 March"): its other days are the same kind of value (nyms#177). A day that
        any other span holds, a known value's too, stays that one's; and a date that runs
        into another span ("7 June" of "3, 5 and 7 June Street 12") or that the policy would
        no longer replace is left as it is. What is moved is widened in :meth:`_transform`.
        """
        parts = {
            id(s): found
            for s in raw
            if s.entity_type == "DATE"
            and self.policy.accepts(s)
            and (found := range_parts(text, s.start, s.end))
        }
        if not parts:
            return raw
        # a shorter list stored before ("5 and 7 March") holds no day of this one
        known = detect_raw(text, self._known(self.names))
        near = _touching([*raw, *(s for s in known if s.entity_type != "DATE")])
        out, end = [], 0  # where the last widened date ended: two never share a day
        for s in sorted(raw, key=lambda s: s.start):
            if id(s) in parts and all(
                o.entity_type == "DATE" or s.contains(o) for o in near(s.start, s.end)
            ):
                a, b = _with_free_parts(
                    s,
                    parts[id(s)],
                    lambda part: part[0] >= end and all(o is s for o in near(*part)),
                )
                wide = replace(s, start=a, end=b, text=text[a:b])
                if (a, b) != (s.start, s.end) and self.policy.accepts(wide):
                    end, s = b, wide
            out.append(s)
        return out

    def _stage_one_once(
        self, text: str, raw: list[Span], lost: Collection[tuple[int, int]]
    ):
        """:meth:`_stage_one` with the dates *raw* holds, those at *lost* replaced."""

        # Pass 1: the detectors plus what the project already knows (its values, the name
        # components of the known parties, its own surrogates); new values enter the mapping.
        # With a model pass, a word several known people share is left to stage 2: beside a
        # name nobody knows ("Zorb Holm", "Quorn & Holm") the model must read it whole, and
        # what it does not report is replaced after it.
        def decide():
            return self._decide(
                text,
                self._known(self.names),
                raw=raw,
                with_shared=not self.post_detectors,
            )

        replaced, _ = decide()
        # the other values first: a day that one of them holds is not its date's
        for s in replaced:
            if s.entity_type != "DATE":
                self._surrogate_for(s)
        widened = self._with_ranges(text, raw)
        if widened != raw:
            raw = widened
            replaced, _ = decide()
        for s in replaced:
            self._surrogate_for(s)
        # Pass 2: the same, now knowing this document's new values, so every occurrence is
        # consistent; a span pass 1 attributed to a real detector keeps that attribution.
        first = {(s.start, s.end): s for s in replaced}
        replaced, kept = decide()
        replaced = [
            _settled(first.get((s.start, s.end), s), s)
            if s.detector in KNOWN_NAME_DETECTORS
            else s
            for s in replaced
        ]
        # Quasi-identifier actions (a date shifted, generalised) on the spans the policy
        # transforms; one the parser cannot read is replaced by a surrogate (fail closed).
        transformed, unread, inner = self._transform(text, kept, replaced, lost)
        done = {id(s) for s, _ in transformed} | {id(u.origin) for u in unread}
        kept = [k for k in kept if id(k) not in done]
        replaced = [r for r in replaced if id(r) not in inner] + [
            u.span for u in unread
        ]
        replacements = self._replacements(replaced)
        out = apply_replacements(text, replacements + transformed)
        return replaced, kept, transformed, unread, replacements, out

    def _date_offset(self, action: str, *, back: bool = False) -> int:
        """The days *action* moves a date by; *back*: for dates moved before."""
        days = date_offset(  # first: a setting it refuses is not written down
            self.key,
            self.quasi_scope,
            max_days=self.max_shift_days,
            whole_weeks=action == "shift_weeks",
        )
        now = (self.quasi_scope, action, repr(self.max_shift_days))
        if self._date_check is not None and now not in self._key_ok:
            if self._is_kept_offset(days, action, back=back):
                self._key_ok.add(now)
        return days

    def _amount_factor(self):
        self._check_key(
            self._amount_check, f"nyms amount scale check {self.amount_scale_range}"
        )
        return amount_factor(
            self.key, self.quasi_scope, scale_range=self.amount_scale_range
        )

    def _kept_date_settings(self, key: bytes | None = None) -> tuple[dict, str]:
        """What is on file of how this project moved dates: ``{"moved_before": whether an
        earlier version, which kept no setting, did, "scopes": {scope: [action,
        max_shift_days]}}``; and the scope of this object, as the file names it. *key*: the
        project's, where one must not be made."""
        what = f"nyms date shift setting {self.quasi_scope}"
        scope = hmac.new(key or self.key, what.encode(), hashlib.sha256)
        scope = scope.hexdigest()[:16]
        path = self._date_check.with_name(_DATE_SETTING)
        if not path.exists():
            return {"moved_before": self._date_check.exists(), "scopes": {}}, scope
        return json.loads(path.read_text("utf-8")), scope

    def _keep_date_setting(self, action: str) -> dict:
        """Write down how this scope moves dates, if nobody has, and the key's fingerprint;
        what is on file then. The setting goes first: the fingerprint alone would say that an
        earlier version moved dates."""
        path = self._date_check.with_name(_DATE_SETTING)
        try:
            with self.mapping._lock:
                kept, scope = self._kept_date_settings()  # another may have been first
                if self._date_check.exists():
                    self._check_date_key()
                if scope not in kept["scopes"]:
                    from dol.atomic import atomic_write

                    kept["scopes"][scope] = [action, self.max_shift_days]
                    path.parent.mkdir(parents=True, exist_ok=True)
                    atomic_write(path, json.dumps(kept).encode())
                self._check_date_key()
        except OSError as e:
            raise DeidentificationError(
                f"project {self.project!r}: what its dates are moved with ({path.name} and "
                f"{self._date_check.name}) cannot be written "
                f"({e.strerror or type(e).__name__}), so no date is moved; free some space, "
                "or let this user write in the project's folder"
            ) from e
        return kept

    def _is_kept_offset(self, offset: int, action: str, *, back: bool) -> bool:
        """Whether the dates of this scope are on file as moved by *offset* days. The offset
        depends on *action* and ``max_shift_days`` too: a scope's first move writes both, a
        move *back* writes nothing, and a setting that gives another offset raises. Where an
        earlier version, which kept no setting, moved dates before the file was made, moving
        back with another only warns: the text may be from then."""
        try:
            kept, scope = self._kept_date_settings()
            on_file = scope in kept["scopes"] and self._date_check.exists()
            if not back and not on_file:
                kept = self._keep_date_setting(action)
            elif self._date_check.exists():
                self._check_date_key()
            if scope not in kept["scopes"]:
                if kept["scopes"] and not kept["moved_before"]:
                    warnings.warn(
                        f"project {self.project!r}: no date was moved under this "
                        "quasi_scope and key, only under another: a text from there gets "
                        "wrong dates back",
                        DateSettingWarning,
                        stacklevel=5,
                    )
                return False
            was, max_days = kept["scopes"][scope]
            moved_before = kept["moved_before"]
            kept_offset = date_offset(
                self.key,
                self.quasi_scope,
                max_days=max_days,
                whole_weeks=was == "shift_weeks",
            )
        except (OSError, ValueError, TypeError, KeyError) as e:
            raise DeidentificationError(
                f"project {self.project!r}: {_DATE_SETTING}, the settings its dates were moved "
                "with, cannot be read; put it back from a backup"
            ) from e
        if (
            kept_offset == offset
        ):  # without the key's fingerprint, the next move writes it
            return _DATE_KEY in self._key_ok
        said = (
            f"project {self.project!r}: its dates are moved with the action {was!r} and "
            f"max_shift_days={max_days!r}, not with {action!r} and "
            f"max_shift_days={self.max_shift_days!r}"
        )
        if not (back and moved_before):
            raise DeidentificationError(
                f"{said}, which would bring them back wrong. Use the first two, or another "
                "quasi_scope or project"
            )
        warnings.warn(
            f"{said}. A text older than that setting may come back right this way: check its "
            "dates",
            DateSettingWarning,
            stacklevel=5,
        )
        return False

    def _check_date_key(self) -> None:
        self._check_key(self._date_check, _DATE_KEY)

    def _check_key(self, path, what: str) -> None:
        """Dates move by an offset and amounts by a factor derived from the key, so what was
        moved must always be moved the same way: the first move writes a fingerprint of the
        key (and of the settings that change the result) next to the mapping, and a different
        one raises instead of moving values silently wrong."""
        if path is None or what in self._key_ok:
            return
        mark = hmac.new(self.key, what.encode(), hashlib.sha256).hexdigest()[:16]
        if path.exists():
            try:
                on_file = path.read_text("utf-8").strip()
            except (OSError, UnicodeDecodeError) as e:
                raise DeidentificationError(
                    f"project {self.project!r}: {path.name}, the fingerprint of the key that "
                    "moved its dates or amounts, cannot be read; put it back from a backup"
                ) from e
            if on_file != mark:
                raise DeidentificationError(
                    f"project {self.project!r}: its dates or amounts were moved under another "
                    "key or setting; with this one they would come back wrong"
                )
        else:
            from dol.atomic import atomic_write

            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(path, mark.encode())
        self._key_ok.add(what)

    def _transform(
        self,
        text: str,
        kept: list[Span],
        replaced: list[Span],
        lost: Collection[tuple[int, int]] = (),
    ) -> tuple[list[tuple[Span, str]], list[Span], set[int]]:
        """``(transformed, unread, inner)`` for the kept spans the policy transforms in place.

        *unread* are replaced by a surrogate instead (fail closed): a date the parser cannot
        read, one without a year, one holding a replaced span (a name inside it), or one that
        is an end of a range or list ("3.-5. marts"), which is widened to the whole range, or
        one at a place in *lost*.
        *inner* holds the ids of replaced spans absorbed by a widened or tokenised date.
        """
        out, unread, inner = [], [], set()
        near = _touching([*replaced, *kept])
        near_replaced = _touching(replaced)
        # ranges taken so far, in order: two never share a character (#139)
        widened: list[tuple[int, int]] = []

        def is_widened(a: int, b: int) -> bool:
            i = bisect_left(widened, (b, b))
            return i > 0 and widened[i - 1][1] > a

        for k in kept:
            if not self.policy.transforms(k):
                continue
            s = k
            parts = (
                range_parts(text, k.start, k.end) if k.entity_type == "DATE" else None
            )

            # a part another span or an earlier widening holds is that one's ("7" of "og 7.
            # april 2024"): the widening takes the free parts, never none of them (#142)
            def is_free(part):
                return all(o is k for o in near(*part)) and not is_widened(*part)

            start, end = _with_free_parts(k, parts or (), is_free)
            if (start, end) != (k.start, k.end):
                # the whole range or list becomes one span, replaced
                wide = Span(
                    start, end, k.entity_type, text[start:end], k.score, k.detector
                )
                if all(
                    o is k or k.contains(o) for o in near(start, end)
                ) and not is_widened(start, end):
                    s = wide
                    insort(widened, (start, end))
            absorbed = {id(r) for r in near_replaced(s.start, s.end) if s.contains(r)}
            if parts or absorbed or (k.start, k.end) in lost:
                inner |= absorbed
                unread.append(_Same(s, k))
                continue
            action = self.policy.action_for(k.entity_type)
            if action == "mask":
                new = mask_text(k.text, self.mask_keep.get(k.entity_type, 0))
                if new is not None and k.entity_type == "EMAIL":
                    new = re.sub(
                        r"\*+", "***", new
                    )  # no lengths of the name or the domain
            elif action == "generalise" and k.entity_type == "ADDRESS":
                parts = generalise_address_text(
                    k.text,
                    self.places,
                    self.place_level,
                    has_postcode=self._has_postcode,
                )
                new = None
                if parts is not None:  # the street is replaced, the town coarsened
                    surrogate, _ = self.mapping.resolve("ADDRESS", parts[0])
                    new = f"{surrogate}{parts[1]}{parts[2]}"
            elif action == "generalise":
                new = generalise_place_text(k.text, self.places, self.place_level)
            elif action == "scale":
                new = (
                    None
                    if looks_like_code(text, k)
                    else scale_amount_text(k.text, self._amount_factor())
                )
            elif action in ("shift", "shift_weeks"):
                new = (  # one that cannot move needs no setting
                    shift_date_text(k.text, self._date_offset(action))
                    if _can_move(k.text)
                    else None
                )
            else:
                new = generalise_date_text(k.text, action)
            if new is None:
                unread.append(_Same(k, k))
            else:
                out.append((k, new))
        return out, unread, inner

    def _spelled(
        self, replacements: list[tuple[Span, str]], *, moved: Collection[int] = ()
    ) -> list[tuple[str, str, bool]]:
        """``(surrogate, form, whether that is the value in full)`` for each occurrence of a
        value, in order. A genitive gets its form without the suffix. A span whose ``id`` is
        in *moved* holds a moved date or amount, not what the text had: it gets the original.
        The rest of a name whose start was replaced just before it counts as in full."""
        out = []
        before: Span | None = None
        for s, _ in sorted(replacements, key=lambda r: r[0].start):
            last, before = before, s
            sur, suffix = self._surrogate_for(s)
            rec = self.mapping.record(sur)
            if rec is None:
                continue
            surface = (
                s.text[: len(s.text) - len(suffix)]
                if suffix and not s.value
                else s.text
            )
            in_full = normalise(s.entity_type, surface) == rec.normalised
            # "Holm" | "van der Vexholt": the original would write the word before it twice
            words = last.text.split() if last and last.end + 1 == s.start else []
            joined = normalise(s.entity_type, f"{words[-1]} {surface}") if words else ""
            rest = bool(joined) and f" {joined} " in f" {rec.normalised} "
            form = rec.original if id(s) in moved and not in_full else surface
            out.append((sur, form.strip(), in_full or rest))
        return out

    def _surface_forms(
        self,
        spelled: Iterable[tuple[str, str, bool]],
        *,
        line_end: str = "\n",
        as_found: bool = False,
        alone: bool = False,
    ) -> dict[str, list[str]]:
        """``{surrogate: [form, ...]}``: how each occurrence of a value was written
        (:meth:`_spelled`), for a surrogate whose occurrences were not all written as its
        stored original (``Mette Holm`` once, ``Mette\nHolm`` later: one value, one
        surrogate). An occurrence that stands for the value under another name (a surname
        alone) gets that name if the text has the value itself too: else the same output may
        be another text's, with the name in full, and it gets the original. (Of two texts
        that differ only in that, the later one's forms are used once the first is no longer
        kept.) With *alone* it gets that name there too: for a project that keeps the forms
        of its texts, and so sees when another gave the same output (nyms#194). With *as_found* each gets its own text. :meth:`reidentify` uses them only when
        the surrogate occurs as many times as it has forms, so each lines up with its own.
        A form is written with *line_end* where the value had a line break."""
        found: dict[str, list[tuple[str, bool]]] = {}
        for sur, form, in_full in spelled:
            found.setdefault(sur, []).append((form, in_full))
        forms = {
            sur: [form.replace("\n", line_end) for form, _ in fs]
            for sur, fs in found.items()
            if as_found or alone or any(in_full for _, in_full in fs)
        }

        def may_change(sur: str) -> bool:
            # "Lars Vexholts" is stored as "Lars Vexholt" once a later text says so
            rec = None if as_found else self.mapping.record(sur)
            return (
                rec is not None
                and rec.entity_type in ("PERSON", "ORG")
                and rec.normalised.endswith(_GENITIVES)
            )

        return {
            sur: fs
            for sur, fs in forms.items()
            if any(f != fs[0] for f in fs)
            or fs[0] != self.mapping.original(sur)
            or may_change(sur)
        }

    def _keep_forms(
        self, out: str, spelled: list[tuple[str, str, bool]], *, crlf: bool
    ) -> None:
        """Note how the text that became *out* wrote its values (*spelled*), here and in the
        project. An output with a value gets an entry, even with no forms, so a later text
        with the same output is seen to collide."""
        if not spelled:
            return
        # the output shows its line ends itself, unless every one was inside a value
        line_end = "\r\n" if crlf and "\n" not in out else "\n"
        records = {sur: self.mapping.record(sur) for sur, _, _ in spelled}
        if None in records.values():  # another process removed it since
            return
        of = {sur: _marks(rec)[0] for sur, rec in records.items()}
        key = _digest(out, key=self._forms_key)
        # a token alone is any text's, a model's answer or a cell of a column: not the project's
        in_project = self._kept_forms is not None and out.strip() not in of
        found = {"forms": self._surface_forms(spelled, line_end=line_end), "alone": []}
        if in_project and _says_more(out, of):
            forms = self._surface_forms(spelled, line_end=line_end, alone=True)
            alone = sorted(forms.keys() - found["forms"].keys())
            if alone:
                found = {"forms": forms, "alone": alone}

        def entry() -> dict:
            # without a name alone it is as the releases before wrote it, for them to read
            return {k: v for k, v in {**found, "of": of}.items() if k != "alone" or v}

        seen = self._forms.pop(key, None)
        if self._forms_in(seen) is not None:
            found = _agreed(found, seen)
        if in_project:
            try:
                with (
                    self.mapping._lock
                ):  # no other process between the look and the write
                    prev = self._entry_kept(key)
                    if prev is not None:
                        found = _agreed(found, prev)
                    elif found["alone"] and self._may_clash(key):
                        found = _without_those_alone(found)
                    if isinstance(self._kept_forms, dict):
                        # so it is the newest now; a store of files goes by their age, and
                        # one whose write may fail keeps what it has
                        self._kept_forms.pop(key, None)
                    self._kept_forms[key] = entry()
                    if len(self._kept_forms) > FORMS_ON_DISK:
                        self._drop_oldest_forms()
            except Exception as e:  # whatever the store raises: the text itself is done
                found = _without_those_alone(found)
                warnings.warn(
                    f"how this text wrote its names could not be kept ({type(e).__name__}): "
                    "a project opened again gives it the stored originals",
                    stacklevel=3,
                )
        # (re)inserted last, so eviction drops the oldest
        self._forms[key] = entry()
        while len(self._forms) > FORMS_KEPT:
            del self._forms[next(iter(self._forms))]

    @cached_property
    def _dropped_key(self) -> str:
        """Where the project keeps which outputs it dropped: no text with a value is empty."""
        return _digest("", key=self._forms_key)

    def _dropped(self) -> list[str]:
        """The start of the digest of each output the project dropped, the oldest first."""
        try:
            kept = self._kept_forms[self._dropped_key]
        except KeyError:
            return []
        if not isinstance(kept, dict) or not isinstance(kept.get("dropped"), list):
            raise ValueError("the list of dropped texts is damaged")
        return kept["dropped"]

    def _drop_oldest_forms(self) -> None:
        """Make room in the project, some at once, since that reads the age of all."""
        kept = [k for k in self._kept_forms if k != self._dropped_key]
        # what it dropped takes a place too
        too_many = max(1, len(kept) + 1 - FORMS_ON_DISK)
        old = kept[: too_many + FORMS_ON_DISK // 10]
        try:
            dropped = self._dropped()
        except OSError:  # it may be read the next time: nothing is dropped now
            return
        except Exception:  # damaged: any text may clash, until this one is dropped too
            dropped = [_LOST]
        dropped = [*dropped, *(k[:16] for k in old)][-FORMS_DROPPED:]
        self._kept_forms[self._dropped_key] = {"dropped": dropped}
        for key in old:
            with suppress(KeyError):  # another process dropped it
                del self._kept_forms[key]  # not pop: it would read it

    def _may_clash(self, key: str) -> bool:
        """Whether a text the project no longer knows gave the output *key* too: it dropped
        one, or cannot read what it has."""
        try:
            if key in self._kept_forms:
                return self._forms_in(self._kept_forms[key]) is None
            return not {key[:16], _LOST}.isdisjoint(self._dropped())
        except Exception:
            return True

    def _forms_in(self, entry: object) -> dict[str, list[str]] | None:
        """The forms *entry* holds; ``None`` for no entry, a damaged one, or one written when
        a token of it stood for another record: the mapping was put back or changed since."""
        if not _is_entry(entry):
            return None
        for sur, mark in entry["of"].items():
            rec = self.mapping.record(sur)
            if rec is None or mark not in _marks(rec):
                return None
        return entry["forms"]

    def _entry_kept(self, key: str) -> dict | None:
        """The project's entry for *key*, when it has one that holds (:meth:`_forms_in`)."""
        if self._kept_forms is None:
            return None
        try:
            entry = self._kept_forms[key]
            return None if self._forms_in(entry) is None else entry
        except Exception:  # none there, or none that can be read: the originals serve
            return None

    def _forms_of(self, out: str, *, alone: bool = True) -> dict[str, list[str]]:
        """How the text that became *out* wrote its values, when that is known: what this
        object saw and what the project keeps, and nothing where the two differ (one of them
        has seen another text with the same output). A part of a name that stood alone
        (*alone*) only when the project still has the entry, and so has seen no such text."""
        key = _digest(out, key=self._forms_key)
        seen, kept = self._forms_in(self._forms.get(key)), self._entry_kept(key)
        found = {"forms": {}}
        if seen is not None and kept is not None:
            found = _agreed(self._forms[key], kept)
        elif seen is not None or kept is not None:
            found = kept or self._forms[key]
        if alone and kept is not None:
            return found["forms"]
        return _without_those_alone(found)["forms"]

    def keep_forms_of_parts(
        self, result: Result, given: Sequence[str], parts: Sequence[str]
    ) -> None:
        """Note how each text of *given* wrote its values, when they were pseudonymised as
        one (*result*, with ``parts_at``) and became *parts*
        (:func:`nyms.text.pseudonymise_texts`)."""
        if not len(result.spelled) == len(given) == len(parts):
            return  # a separator is gone, or one more was there: nobody's forms for sure
        for text, part, spelled in zip(given, parts, result.spelled):
            crlf = uses_crlf(text)
            out = part.replace("\r\n", "\n") if crlf else part
            self._keep_forms(out, spelled, crlf=crlf)

    def written_forms(self, result: Result) -> dict[str, list[str]]:
        """How each occurrence of a value was written in the text *result* came from, for the
        surrogates where that is not simply the stored original (:meth:`_surface_forms`), a
        surname alone as itself; a line end is ``\\n``."""
        placed = _placed(result.replacements, result.transformed)
        spelled = self._spelled([*placed, *result.post_replacements])
        return self._surface_forms(spelled, as_found=True)

    def as_of(self, relinks: int) -> Pseudonymiser:
        """This pseudonymiser with the originals its mapping had when it had seen *relinks*
        relinks (:meth:`MappingStore.as_of`), for putting back a text written then."""
        then = self.mapping.as_of(relinks)
        if then is self.mapping:
            return self
        other = copy.copy(self)
        other.mapping = then
        return other

    def _surrogate_for(self, s: Span) -> tuple[str, str]:
        """:meth:`MappingStore.resolve` for a span. A shared word, or a listed surname
        alone, never turns a value already issued into its genitive: "Thoma", a name of two
        people, is not what the "Thomas" of "Hr. Thomas" comes from, whose token may be
        written already."""
        text = s.value or s.text
        if s.detector == "spaced_name":  # the wide gap is this place's, not the name's
            text = " ".join(text.split())
        if (
            (s.detector == SHARED_NAME_DETECTOR or _is_listed_surname(s))
            and self.mapping.surrogate_of(s.entity_type, text) is None
            and any(
                self.mapping.surrogate_of(s.entity_type, text + genitive) is not None
                for genitive in _GENITIVES
            )
        ):
            return self.mapping.add(s.entity_type, text), ""
        return self.mapping.resolve(s.entity_type, text)

    def _as_stored(self, s: Span, text: str) -> Span:
        """*s* with its genitive where that is how the project stores a listed surname:
        "Jensens" of "Hr. Jensens bil", from before the "s" was left out."""
        issued = self.mapping.surrogate_of
        if not _is_listed_surname(s) or issued("PERSON", s.text) is not None:
            return s
        for genitive in _GENITIVES:
            end = s.end + len(genitive)
            if (
                text[s.end : end].casefold() == genitive
                and issued("PERSON", text[s.start : end]) is not None
            ):
                return replace(s, end=end, text=text[s.start : end])
        return s

    def _replacements(self, spans: list[Span]) -> list[tuple[Span, str]]:
        out = []
        for s in spans:
            # A span with a value stands for a known name; its text excludes any genitive by
            # construction (the gazetteer leaves the "s" outside the span), so no suffix.
            surrogate, suffix = self._surrogate_for(s)
            out.append((s, surrogate + ("" if s.value else suffix)))
        return out

    def _is_allowed(self, kept: Span) -> bool:
        """Whether the allow list keeps *kept*: a shared word in it stays in clear too."""
        return kept.text.casefold().strip() in self.policy.allow

    def _with_shared(
        self,
        text: str,
        accepted: list[Span],
        shared: list[Span],
        *,
        rejected: list[Span],
        closed: Iterable[tuple[int, int]],
        dated: Iterable[tuple[int, int]],
        days: Iterable[tuple[int, int]],
        whole_ones: bool,
    ) -> list[Span]:
        """*accepted* (disjoint) and, where nothing else covers them, the words *shared*
        that several known people have. One that holds an accepted name ("Smed-Lund", where
        Lund is known alone) replaces it; one that runs into another span, or into *closed*,
        keeps what is left of it ("Vexholt" of "Vexholt-Hans Dahl"). A month inside one of
        *dated* ("3 May 2024") is no name, and inside one of *days* ("12 May") only once the
        word is a value of its own; a name that runs into a date ("Lund-May 2024") is one.

        *rejected* (disjoint) are the spans the policy keeps or transforms in place. A
        shared word that runs into a transformed one is replaced with it, as one value: the
        rest of either would be read, or moved, as something it is not. So is one that runs
        into a new name ("Britt Berg", which "12 May" left of "Kl. 12 May-Britt Berg"). Unless
        *whole_ones*, a word that nothing cuts and none of these touches is left as it is in
        the text, for a later stage to read whole."""
        in_date, in_day = _inside_any(dated), _inside_any(days)
        shared = [
            s
            for s in _outermost(shared)
            if not in_date(s)
            and (
                self.mapping.surrogate_of(s.entity_type, s.text) is not None
                or not in_day(s)
            )
        ]
        holds = _contained_by(shared)
        words = set(_places(shared))

        def gives_way(s: Span) -> bool:
            if (s.start, s.end) in words:
                # a model may call a lone surname a company: stored as one, it would cut
                # every longer name it is part of from then on
                return s.entity_type != "PERSON" and s.detector in self._model_names
            return s.entity_type == "PERSON" and holds(s)

        cut_names = _new_names_across(accepted, shared)
        cut_ids = {id(s) for s in cut_names}
        accepted = [s for s in accepted if id(s) not in cut_ids]
        firm = _places(s for s in accepted if not gives_way(s))
        free = _what_is_left(shared, [*closed, *firm])
        # what a closed range cut out of a shared word goes back to the name it held
        covered = _contained_by(free)
        rest = [s for s in accepted if not covered(s)]
        free = _what_is_left(free, _places(rest))
        moved = [k for k in rejected if self.policy.transforms(k)]
        if not whole_ones:
            uncut = {id(s) for s in shared}
            untouched = _what_is_left(free, _places([*moved, *cut_names]))
            untouched = {id(s) for s in untouched}  # a cut one is a new span
            free = [s for s in free if id(s) not in uncut or id(s) not in untouched]
        free = _joined(_joined([*free, *cut_names], [], text), moved, text)
        covered = _contained_by(free)
        return sorted([s for s in rest if not covered(s)] + free, key=lambda s: s.start)

    def _decide(
        self,
        text: str,
        detectors: list[DetectorLike],
        *,
        raw: list[Span] = (),
        with_shared: bool = True,
        closed: Iterable[tuple[int, int]] = (),
        dated: Iterable[tuple[int, int]] = (),
        days: Iterable[tuple[int, int]] = (),
        moved: Iterable[tuple[int, int]] = (),
    ) -> tuple[list[Span], list[Span]]:
        """The spans of *text* to replace and those to keep, over every detector's spans and
        *raw* (spans already found): :meth:`_decide_once`, until every date it went by is one
        that stands.

        A date a replaced span cut ("56 June" of "20 12 34 56 June Berg") is no date, so what
        gave way to it is read without it: the phone (nyms#151). What is left of it may open
        another one ("12.06.2024" of "Hans May⏎12.06.2024"), which is read first."""
        known = detect_raw(text, detectors)
        if moved:
            in_moved = _inside_any(moved)
            known = [
                s
                for s in known
                if s.detector not in KNOWN_NAME_DETECTORS or not in_moved(s)
            ]
        raw = names_before_values(
            addresses_below_names(list(raw) + known, text),
            lambda s: self.policy.accepts(s) or self.policy.transforms(s),
        )
        while True:
            accepted, rejected = self._decide_once(
                text,
                raw,
                with_shared=with_shared,
                closed=closed,
                dated=dated,
                days=days,
            )
            cut = _cut_dates(raw, accepted, rejected)
            if not cut:
                return accepted, rejected
            gone = [s for s in raw if id(s) in cut]
            raw = [s for s in raw if id(s) not in cut]
            readers = {s.detector for s in gone}
            readers = [d for d in self.detectors if detector_name(d) in readers]
            readers = [d for d in readers if isinstance(d, Detector)]  # never a model
            if readers:
                dates = [s for s in raw if s.entity_type == "DATE"]
                known_dates = {(s.start, s.end) for s in [*gone, *dates]}
                masked = _masked(text, accepted)
                again = [
                    s
                    for s in detect_raw(masked, readers, phones=self._phones)
                    if s.entity_type == "DATE" and (s.start, s.end) not in known_dates
                ]
                # where a cut date was, or one that such a date now runs into ("59 April" of
                # "25.10.59 April 15, 1972"), and so on
                again_at, dates_at = _touching(again), _touching(dates)
                there, seen, new = list(gone), set(), {}
                while there:
                    d = there.pop()
                    for s in again_at(d.start, d.end):
                        if id(s) in new:
                            continue
                        new[id(s)] = s
                        for o in dates_at(s.start, s.end):
                            if id(o) not in seen:
                                seen.add(id(o))
                                there.append(o)
                raw += new.values()

    def _decide_once(
        self,
        text: str,
        raw: list[Span],
        *,
        with_shared: bool,
        closed: Iterable[tuple[int, int]],
        dated: Iterable[tuple[int, int]],
        days: Iterable[tuple[int, int]],
    ) -> tuple[list[Span], list[Span]]:
        """Resolve overlaps over *raw*, let the policy split them, then promote accepted
        spans nested inside kept ones (an identifier inside a kept URL). Last, a word several
        known people share takes the places nothing else covers; without *with_shared*, only
        where something cuts it (:meth:`_with_shared`, also for *closed*, *dated* and
        *days*)."""
        raw = towns_beside_no_name(
            raw, text, lambda s: self.policy.accepts(s) or self.policy.transforms(s)
        )
        # a name read over a wide gap is the reading to give up where anything else was found:
        # "Anne Marie  DK 10150817" is a VAT number beside a name, "Anne  Holm & Lund A/S" a firm
        others = [s for s in raw if s.entity_type != "PERSON"]
        if others:
            met = _meeting(others, Span.overlaps)
            raw = [s for s in raw if s.detector != "spaced_name" or not met(s)]
        # nor is a trade a person where the surname joined to it is known ("Smed-Holm")
        joined = [s for s in raw if s.detector == JOINED_NAME_DETECTOR]
        if joined:
            knows = _meeting(
                [s for s in raw if s.detector in KNOWN_NAME_DETECTORS],
                lambda s, k: s.contains(k) and s.length > k.length,
            )
            gone = {id(s) for s in joined if knows(s)}
            raw = [s for s in raw if id(s) not in gone]
        # a run too weak to be replaced never cuts "O'Hara Smith" in two
        elided = [s for s in raw if s.detector == "elided_name"]
        if elided:
            cuts = _crossing(elided)
            raw = [
                s
                for s in raw
                if s.entity_type != "PERSON" or self.policy.accepts(s) or not cuts(s)
            ]
        # a surname this policy reads in a longer name is that person's
        read = [
            s
            for s in raw
            if s.entity_type == "PERSON"
            and s.detector not in KNOWN_NAME_DETECTORS
            and self.policy.accepts(s)
        ]
        as_read = {id(s) for s in read}
        raw = lone_surnames_last(raw, lambda s: id(s) in as_read)
        # and one an earlier text had alone does not cut that name ("Zerlinda Hansen" once
        # "Hansen" is stored), unless it is a guess ("Ifølge Hansen") or opens with a word of
        # forms ("Lejeren Hansen"): that word would stand for the person from then on
        in_name = _touching(
            [
                s
                for s in read
                if s.score >= PLACED_NAME_YIELDS_TO
                and len(words := s.text.split()) > 1
                and words[0].casefold() not in FORM_WORDS
            ]
        )
        in_a_name = [
            s
            for s in raw
            if s.detector in ("known_values", "known_components")
            and s.entity_type == "PERSON"
            and (s.value or s.text).casefold() == s.text.casefold()
            and (s.text.casefold() in bundled_surnames() or is_joined_name(s.text))
            and any(
                n.length > s.length and n.contains(s) for n in in_name(s.start, s.end)
            )
        ]
        # in a company that is kept, that surname is hidden with the name it ends ("Karen
        # Hansen ApS"), and alone where the name is only a guess ("Nordisk Hansen ApS")
        whole_names = _names_to_their_surname(in_a_name, in_name, raw)
        dropped = {id(s) for s in in_a_name}
        raw = [s for s in raw if id(s) not in dropped]
        # nor does a run too weak hide a surname that is one by itself ("Zerlinda Hansen"
        # at the start of a sentence is too weak, "Hansen" is not)
        lone = [s for s in raw if s.detector == LISTED_SURNAME_DETECTOR]
        if lone:
            meets = _meeting(lone, Span.overlaps)
            raw = [
                s
                for s in raw
                if s.entity_type != "PERSON" or self.policy.accepts(s) or not meets(s)
            ]
        shared = [
            s
            for s in raw
            if s.detector == SHARED_NAME_DETECTOR
            and s.value is None  # read on over a hyphen, it may be one person's name
            and self.policy.accepts(s)
        ]
        # "Williams", a name of two people, is not the genitive of a known William
        genitives = {(s.start, s.end - 1) for s in shared if s.text[-1] in "sS"}
        raw = [
            s
            for s in raw
            if s.detector != SHARED_NAME_DETECTOR
            and not (s.entity_type == "PERSON" and (s.start, s.end) in genitives)
        ]
        # a shared word that is a stored value too, and runs into a date to be moved ("12."
        # after "Lund-May"): :meth:`_with_shared` takes both as one
        at_shared = set(_places(shared))
        into_moved = _crossing(
            [s for s in raw if at_shared and self.policy.transforms(s)]
        )
        raw = [
            s
            for s in raw
            if not (
                s.detector == "known_values"
                and (s.start, s.end) in at_shared
                and into_moved(s)
            )
        ]
        # four digits a date ends on are its year, not a postcode ("3 March 2023 Hans Jensen"
        # is not the town "2023 Hans Jensen"); eight digits grouped like a date
        # ("2023-03-01", "03.03.2023") are a date, not a phone number. A value the project
        # holds that goes on past the date is no date: "12.03.24.56", once it is a phone,
        # is that phone after a "+" too (nyms#133)
        in_a_phone = _dates_in_phones(
            [s for s in raw if s.entity_type == "PHONE" and self.policy.accepts(s)],
            [s for s in raw if s.entity_type == "DATE"],
            text,
        )
        raw = [s for s in raw if id(s) not in in_a_phone]
        dates = [s for s in raw if s.entity_type == "DATE"]
        if dates:
            raw = [
                s
                for s in raw
                if s.entity_type not in DATE_YIELDING_TYPES
                or not (met := [d for d in dates if s.overlaps(d)])
                or (
                    s.detector == "known_values"
                    and all(s.contains(d) and s.length > d.length for d in met)
                )
            ]
        winners = [
            part
            for w in resolve_overlaps(without_cut_names(raw), **self._no_names)
            for part in split_name_above(w, text)
        ]
        accepted, rejected = self.policy.split(
            w for w in winners if w.entity_type != SURROGATE_TYPE
        )
        # spans that may be promoted out of a rejected one, by start: each rejected span looks
        # only at those starting inside it, not at every raw span (nyms#91)
        promotable = [
            s
            for s in [*raw, *in_a_name, *whole_names.values()]
            if _promotable(s)
            or (s.start, s.end) in whole_names
            or s.detector == "elided_name"  # surer than the run it stands in
            or s.detector in self._model_names
            or s.detector in KNOWN_NAME_DETECTORS
        ]
        by_start = sorted(range(len(promotable)), key=lambda i: promotable[i].start)
        starts = [promotable[i].start for i in by_start]
        for k in rejected:
            within = sorted(  # in raw's order, as before
                by_start[j]
                for j in range(
                    bisect_left(starts, k.start), bisect_right(starts, k.end)
                )
                if promotable[by_start[j]].end <= k.end
            )
            inner = [
                s
                for s in (promotable[i] for i in within)
                if s.length < k.length
                and (
                    self.policy.accepts(s)
                    or (
                        self.policy.action_for(s.entity_type) == "mask"
                        and self.policy.transforms(s)
                        and not self.policy.transforms(k)
                    )
                )
            ]  # a masked type inside a kept container is replaced by a surrogate (fail closed)
            accepted.extend(resolve_overlaps(inner, **self._no_names))
        accepted = resolve_overlaps(accepted, **self._no_names)
        if shared:
            # "12 May" is no date in "Kl. 12 May-Britt Berg": a new name goes on after it
            whole = _outermost(shared)
            runs_on = _crossing(_new_names_across(accepted, whole))
            names = [w for w in whole if runs_on(w)]
            into_name = _crossing(names, starting_before=True)
            accepted, rejected = (
                [s for s in spans if not (_is_day(s) and into_name(s))]
                for spans in (accepted, rejected)
            )
            accepted = self._with_shared(
                text,
                accepted,
                shared,
                rejected=rejected,
                closed=[
                    *_places(k for k in rejected if self._is_allowed(k)),
                    *_places(w for w in winners if w.entity_type == SURROGATE_TYPE),
                    *closed,
                ],
                dated=[
                    *_places(k for k in rejected if _is_dated(k)),
                    *(m.span() for m in _MONTH_WITH_YEAR.finditer(text)),
                    *dated,
                ],
                days=[
                    *_places(k for k in rejected if _is_day(k)),
                    *(m.span() for m in _MONTH_AFTER_DAY.finditer(text)),
                    *days,
                ],
                whole_ones=with_shared,
            )
        accepted = _parts_before_their_name(accepted, text)
        if not with_shared:
            accepted = _without_parts_beside_a_name(accepted, rejected, text)
        inside = _contained_by(accepted)
        return accepted, [k for k in rejected if not inside(k)]

    def standing(self, text: str) -> list[tuple[int, str]]:
        """``(offset, surrogate)`` of those :meth:`reidentify` numbers for its *written*."""
        records = list(self.mapping.records())
        if not records:
            return []
        exact = {r.surrogate for r in records}
        pattern = _tolerant_pattern(
            [r.surrogate for r in records], parts=_name_part_index(records)
        )
        return [
            (m.start(), m[0])
            for m in pattern.finditer(text)
            if m.lastgroup not in ("titled", "alone") and m[0] in exact
        ]

    def reidentify(
        self,
        text: str,
        *,
        written: Mapping[int, tuple[str, str]] = MappingProxyType({}),
        alone: bool = True,
    ) -> Reidentified:
        """Put the originals back in *text* (a model's answer, or the pseudonymised text
        itself). When *text* is exactly what this project recently returned (the
        document's own round trip), a value it wrote in more than one way (``Mette Holm``,
        then ``Mette\nHolm``) comes back as each occurrence was written; any other text
        gets the stored original. *written* says it for single places, by the number of the
        surrogate among those in *text* that stand exactly as they were issued, from 0:
        ``{number: (surrogate, how it was written)}``; one that names another surrogate
        than stands there is ignored. Without *alone*, a surname that a text has only alone
        gets the stored original unless *written* says otherwise."""
        # read with the line ends it was pseudonymised with, given back with its own: a date
        # or a value over two lines is the same one in both
        crlf = uses_crlf(text)
        if crlf:
            text = text.replace("\r\n", "\n")

        def with_its_line_ends(text: str) -> str:
            return text.replace("\n", "\r\n") if crlf else text

        own = self._forms_of(text, alone=alone)
        if crlf:  # each "\n" becomes "\r\n" below
            own = _lf(own)
        # dates first: the ones in the model's text are all moved ones (or computed from
        # them); a date a surrogate stands for comes back below, as it was, and stays put
        text, shifted_back = self._unshift(text)
        text, scaled_back = self._unscale(text)
        records = list(self.mapping.records())
        if not records:
            return Reidentified(
                with_its_line_ends(text),
                0,
                _leftover_tokens(text, self.token_re),
                [],
                shifted_back,
                scaled_back,
            )
        by_canon = {canon(r.surrogate): r.original for r in records}
        exact = {r.surrogate: r.original for r in records}
        sur_of = {canon(r.surrogate): r.surrogate for r in records}
        seen: dict[str, int] = {}

        def as_written(sur: str | None, original: str) -> str:
            # the document's own round trip: the n-th occurrence gets the n-th form
            fs = forms.get(sur or "")
            if not fs:
                return original
            i = seen.get(sur, 0)
            seen[sur] = i + 1
            return fs[i] if i < len(fs) else fs[0]

        parts = _name_part_index(records)
        pattern = _tolerant_pattern([r.surrogate for r in records], parts=parts)
        count = 0
        ambiguous: set[str] = set()

        def surrogate_of(m: re.Match) -> str | None:
            """The surrogate a whole-token match stands for (``None``: a name part)."""
            if m.lastgroup in ("titled", "alone"):
                return None
            hit = m.group(0)
            return hit if hit in exact else sur_of.get(canon(hit))

        forms = {}
        if own:  # each occurrence lines up with its form only when the counts agree
            counts: dict[str, int] = {}
            for m in pattern.finditer(text):
                sur = surrogate_of(m)
                if sur is not None:
                    counts[sur] = counts.get(sur, 0) + 1
            forms = {k: v for k, v in own.items() if counts.get(k) == len(v)}

        number = -1

        def sub(m: re.Match) -> str:
            nonlocal count, number
            hit = m.group(0)
            if m.lastgroup in ("titled", "alone"):
                titled = m.lastgroup == "titled"
                part = m.group("part" if titled else "apart")
                original = _resolve_part(parts[part], titled=titled)
                if original is None:
                    ambiguous.add(hit)
                    return hit
                count += 1
                return (m.group("title") if titled else "") + original
            loose = hit.startswith(("[", "#"))
            original = exact.get(hit) if not loose else by_canon.get(canon(hit))
            if original is None:
                original = (
                    by_canon.get(canon(hit)) if loose or _looks_bracketed(hit) else None
                )
            if original is None:
                return hit
            count += 1
            number += hit in exact
            original = as_written(surrogate_of(m), original)
            if hit in exact and written.get(number, ("",))[0] == hit:
                original = written[number][1]
            return original

        restored = with_its_line_ends(pattern.sub(sub, text))
        return Reidentified(
            restored,
            count,
            _leftover_tokens(restored, self.token_re),
            sorted(ambiguous),
            shifted_back,
            scaled_back,
        )

    def _unscale(self, text: str) -> tuple[str, int]:
        """Every amount in *text* divided by the factor, when the policy scales amounts: the
        amounts the model repeated and the sums it computed from them."""
        if self.policy.action_for("AMOUNT") != "scale" or not self.policy.wants(
            "AMOUNT"
        ):
            return text, 0
        spans = [  # an allow-listed amount was sent as it is
            s
            for s in amount_spans(text)
            if s.text.casefold().strip() not in self.policy.allow
        ]
        return scale_amounts(text, self._amount_factor(), divide=True, spans=spans)

    def _unshift(self, text: str) -> tuple[str, int]:
        """Every date in *text* moved back by the offset, when the policy shifts dates: the
        dates the model repeated and the ones it computed from them (a deadline)."""
        action = self.policy.action_for("DATE")
        moves = action in ("shift", "shift_weeks") and self.policy.wants("DATE")
        settings, command = ("", "") if moves else self._how_dates_were_moved()
        if settings is None:
            return text, 0
        spans = [  # an allow-listed date was sent as it is
            s
            for s in date_spans(text, phones=self._phones)
            if s.text.casefold().strip() not in self.policy.allow and _can_move(s.text)
        ]
        if not spans:  # nothing to move, whatever the setting
            return text, 0
        if not moves:
            warnings.warn(
                f"project {self.project!r} moves dates{settings}, and this policy does not: "
                "the dates of this text stay as they are. If they were moved, open the "
                f"project with the policy that moved them{command}",
                DateSettingWarning,
                stacklevel=3,
            )
            return text, 0
        return shift_dates(text, -self._date_offset(action, back=True), spans=spans)

    def _how_dates_were_moved(self) -> tuple[str | None, str]:
        """For a warning: the setting this project moved dates with, as far as it is known,
        ``None`` where it moved none; and the command that brings it back, if one does."""
        if self._date_check is None or not self._date_check.exists():
            return None, ""
        try:
            key = self.existing_key()  # a text that is only read makes none
            if key is None:
                return "", ""
            kept, scope = self._kept_date_settings(key)
            if scope in kept["scopes"]:
                action, max_days = kept["scopes"][scope]
                command = (
                    f" (nyms configure --project {self.project} --policy narrative)"
                    if (action, max_days) == ("shift", DEFAULT_MAX_SHIFT_DAYS)
                    and self.quasi_scope == self.project  # as the command line has them
                    and self._key is None
                    else ""
                )
                said = f" with the action {action!r} and max_shift_days={max_days!r}"
                return said, command
            return " under another quasi_scope or key" if kept["scopes"] else "", ""
        except (OSError, ValueError, TypeError, KeyError):  # damaged: no matter here
            return "", ""

    def check(self, text: str) -> list[str]:
        """Originals from the mapping that occur in *text*: what would leak if it were sent."""
        text = normalise_text(text)
        return [
            rec.original
            for rec in self.mapping.records()
            if _contains_value(text, rec.entity_type, rec.original)
        ]

    # -- reporting ------------------------------------------------------------
    def _report(
        self,
        replaced: list[Span],
        kept: list[Span],
        post: list[tuple[Span, str]],
        transformed: list[tuple[Span, str]] = (),
    ) -> dict:
        by_type: dict[str, int] = {}
        by_detector: dict[str, int] = {}
        for s in [*replaced, *(s for s, _ in post)]:
            by_type[s.entity_type] = by_type.get(s.entity_type, 0) + 1
            by_detector[s.detector] = by_detector.get(s.detector, 0) + 1
        return {
            "project": self.project,
            "policy": self.policy.name,
            "replaced": len(replaced) + len(post),
            "replaced_by_type": dict(sorted(by_type.items())),
            "replaced_by_detector": dict(sorted(by_detector.items())),
            # GDPR Art. 9 special-category types seen in this run (flagged in the taxonomy),
            # by what happened to them: replaced, transformed or kept
            "special_category": _special_category_counts(
                replaced, post, transformed, kept
            ),
            # quasi-identifiers transformed in place: action -> count
            "transformed": dict(
                sorted(
                    _Counter(
                        self.policy.action_for(s.entity_type) for s, _ in transformed
                    ).items()
                )
            ),
            # actions in this run that reidentify cannot undo
            "irreversible": sorted(
                {self.policy.action_for(s.entity_type) for s, _ in transformed}
                & IRREVERSIBLE_ACTIONS
            ),
            "kept": [
                {
                    "entity_type": s.entity_type,
                    "text": s.text,
                    "score": s.score,
                    "detector": s.detector,
                }
                for s in kept
            ],
            "distinct_values_in_project": len(self.mapping),
            "detectors_run": sorted(
                {detector_name(d) for d in self.detectors}
                | {"known_values", "known_components", SHARED_NAME_DETECTOR}
            ),
            "post_detectors_run": sorted(detector_name(d) for d in self.post_detectors),
            "caveat": CAVEAT,
        }


#: Detectors of names the project knows (the parties, its table): exact, so a known name
#: inside a kept span ("2023 Hans Jensen" read as a postcode and town) is still replaced.
KNOWN_NAME_DETECTORS = frozenset(
    {"known_names", "known_values", "known_components", SHARED_NAME_DETECTOR}
)

#: Types a date beats outright when they overlap it (the date detector is the more specific).
DATE_YIELDING_TYPES = frozenset({"POSTCODE_CITY", "PHONE"})

#: Kept types whose spans shield their inside from the stage-2 (model) pass.
SHIELD_TYPES = frozenset({"URL"})

#: Entity types promoted out of a kept container span: structured identifiers, whose match is
#: unambiguous. Names are not (a first name inside a kept date: "1. Maj 2024").
PROMOTABLE_TYPES = frozenset(
    {
        "CPR",
        "CVR",
        "EMAIL",
        "PHONE",
        "IBAN",
        "BANK_ACCOUNT",
        "CASE_ID",
        "CREDENTIAL",
        "ID_NUMBER",
    }  # fmt: skip
)


def _special_category_counts(replaced, post, transformed, kept) -> dict:
    out: dict[str, dict[str, int]] = {}
    groups = {
        "replaced": [*replaced, *(s for s, _ in post)],
        "transformed": [s for s, _ in transformed],
        "kept": list(kept),
    }
    for what, spans in groups.items():
        for s in spans:
            if is_special_category(s.entity_type):
                row = out.setdefault(s.entity_type, {})
                row[what] = row.get(what, 0) + 1
    return dict(sorted(out.items()))


@dataclass(frozen=True)
class _Same:
    """A span to replace (*span*, perhaps widened) and the kept span it came from."""

    span: Span
    origin: Span


def _settled(first: Span, again: Span) -> Span:
    """Pass 1's span *first*, or pass 2's reading *again* of the same characters: pass 1's,
    unless it read a word as one known person's ("Holm" for "Mette Holm") and, now that the
    whole document is known, the word stands for itself ("Hans Holm" is in it too, nyms#119)."""
    return again if first.value is not None and again.value is None else first


def _parts_before_their_name(accepted: list[Span], text: str) -> list[Span]:
    """*accepted* (disjoint, in text order), where a word that stands for a known person
    right before that person's own full name stands for itself: "Smed Smed Hansen" is not
    "Smed Hansen Smed Hansen" (nyms#118)."""
    out = list(accepted)
    for i, (s, full) in enumerate(zip(accepted, accepted[1:])):
        if (
            s.detector == "known_components"
            and s.value is not None
            and full.entity_type == s.entity_type
            and normalise(s.entity_type, full.value or full.text)
            == normalise(s.entity_type, s.value)
            and text[s.end : full.start].isspace()
        ):
            out[i] = replace(s, value=None)
    return out


#: A capitalised word right before or right after a place, on its line.
_WORD_BEFORE = re.compile(rf"(?<![\w\-'\u2019.])(?P<word>{_CAP_WORD}){_HSPACE}\Z")
_WORD_AFTER = re.compile(rf"{_HSPACE}(?P<word>{_CAP_WORD})(?![\w\-'\u2019])")
_WORD_WINDOW = 40
#: Capitalised words that say nothing of a first name beside a surname.
_BESIDE_A_NAME = NAME_STOPWORDS | JOB_WORDS | NOT_NAMES | NOT_GIVEN_NAMES | FORM_WORDS


def _without_parts_beside_a_name(
    accepted: list[Span], rejected: list[Span], text: str
) -> list[Span]:
    """*accepted* without the lone words of known people that a capitalised word stands beside
    which nothing covers: in "Zorb Vexholt", beside a known Mette Vexholt, a model has to see
    both words to read the name (nyms#148). The model pass replaces what it leaves."""
    # a run too weak to be a name covers nothing
    taken = _touching([*accepted, *(s for s in rejected if s.entity_type != "PERSON")])

    def is_free_name(m: re.Match | None) -> bool:
        return (
            m is not None
            and not taken(*m.span("word"))
            and m["word"].casefold() not in _BESIDE_A_NAME
        )

    return [
        s
        for s in accepted
        if s.entity_type != "PERSON"
        or s.detector not in ("known_components", "known_values")
        or " " in s.text
        or not (
            is_free_name(
                _WORD_BEFORE.search(text, max(0, s.start - _WORD_WINDOW), s.start)
            )
            or is_free_name(_WORD_AFTER.match(text, s.end, s.end + _WORD_WINDOW))
        )
    ]


def _names_to_their_surname(
    surnames: list[Span],
    names_around: Callable[[int, int], Iterable[Span]],
    raw: list[Span],
) -> dict[tuple[int, int], Span]:
    """The sure names around *surnames*, by place, each ended after the surnames that
    follow each other in it: "Karen Hansen" of "Karen Hansen Holding ApS", whose "Holding" is
    no one's name."""
    if not surnames:
        return {}
    listed = bundled_surnames()
    ends = _touching(
        surnames
        + [s for s in raw if s.entity_type == "PERSON" and s.text.casefold() in listed]
    )
    out = {}
    for s in surnames:
        for n in names_around(s.start, s.end):
            sure = n.score >= WEAK_SCORE or n.detector == "elided_name"
            if sure and n.contains(s):
                inside = [e for e in ends(n.start, n.end) if n.contains(e)]
                end = 0
                for e in sorted(inside, key=lambda e: e.start):
                    if end and n.text[end - n.start : e.start - n.start].strip(" -"):
                        break
                    end = max(end, e.end)
                out[n.start, end] = replace(
                    n,
                    end=end,
                    text=n.text[: end - n.start],
                    score=max(n.score, WEAK_SCORE),
                )
    return out


#: What makes a name a genitive.
_GENITIVES = ("s", "'s", "\u2019s")


def _is_listed_surname(s: Span) -> bool:
    """Whether *s* is a common surname with no first name, for no one known."""
    return s.entity_type == "PERSON" and s.value is None and is_listed_surname(s.text)


#: A month where a date says so: with its year ("In May 2024", "3.-5. May 2024"), or after a
#: day ("12 May"), which may be a name after a number too ("Room 12 May").
_MONTH_WITH_YEAR = re.compile(rf"(?<!\w){_MONTHS_EN},?\s(?:19|20)\d\d(?!\w|[ -]?\d)")
_MONTH_AFTER_DAY = re.compile(
    rf"(?<!\w)\d{{1,2}}(?:st|nd|rd|th|\.)?\s{_MONTHS_EN}(?!\w)"
)
_A_YEAR = re.compile(r"(?<!\d)\d{4}(?!\d)")


def _masked(text: str, spans: Iterable[Span]) -> str:
    """*text* with every character of *spans* (disjoint) replaced by one no word, number or
    date holds, as the bracket of a token would stand there."""
    return apply_replacements(text, [(s, "]" * s.length) for s in spans])


def _outside_of(
    read: list[Span], applied: list[tuple[Span, str]], text: str
) -> list[Span]:
    """Those of *read*, spans of *text* once *applied* is, that touch nothing *applied* wrote,
    where they stand in *text* itself."""
    out, shift, last = [], 0, 0  # what is written ends at *last*, *shift* further on
    rest = iter(sorted(applied, key=lambda r: r[0].start))
    nxt = next(rest, None)
    for s in sorted(read, key=lambda s: s.start):
        while nxt is not None and nxt[0].start + shift < s.start:
            last = nxt[0].start + shift + len(nxt[1])
            shift += len(nxt[1]) - nxt[0].length
            nxt = next(rest, None)
        if s.start < last or (nxt is not None and nxt[0].start + shift < s.end):
            continue
        a, b = s.start - shift, s.end - shift
        out.append(replace(s, start=a, end=b, text=text[a:b]))
    return out


def _cut_dates(raw: list[Span], accepted: list[Span], rejected: list[Span]) -> set[int]:
    """The ids of the dates of *raw* that a span of *accepted* cut and no date stands on: one
    inside a span of either list (a link, an address) is part of that, not cut."""
    dates = [s for s in raw if s.entity_type == "DATE"]
    if not dates:
        return set()
    standing = [s for s in rejected + accepted if s.entity_type == "DATE"]
    on_a_date = _meeting(standing, Span.overlaps)
    crossed = _meeting(accepted, Span.overlaps)
    held = _contained_by(accepted + rejected)
    return {id(d) for d in dates if crossed(d) and not on_a_date(d) and not held(d)}


#: Four pairs with one separator between, as a phone is written and no date is; over the cells
#: of a table or the lines of a column only after a country code.
_FOUR_PAIRS = re.compile(
    r"(?:\+|00)45[\s.-]?\d\d([\s.-])\d\d(?:\1\d\d){2}"
    r"|\d\d([^\S\t\n\r\f\v]|[.-])\d\d(?:\2\d\d){2}"
)
#: What follows a number that is a day ("23. juni", "23rd June", "the 23 of June").
_ORDINAL = re.compile(r"\.|(?:st|nd|rd|th)\b|\s+of\b", re.IGNORECASE)
#: What says that the number after it is a phone.
_PHONE_LABEL = re.compile(
    r"(?<!\w)(?:tlf|tel|telefon\w*|telephone|phone|mobile?|mobil\w*|mob|fax)"
    r"(?:[ \xa0.]*(?:nr|no))?[ \xa0.:]*\Z",
    re.IGNORECASE,
)


def _dates_in_phones(phones: list[Span], dates: list[Span], text: str) -> set[int]:
    """The ids of the *dates* whose day is the last pair of one of *phones* ("20 12 34 56
    juni 2024") or its first ("Zerlinda May 92-88-54-09"), where the phone is written in four
    pairs or no month has that day: the date is none, and giving way to it would leave the
    phone in clear. Not where another phone stands clear of the date ("20 12 34 56 12
    juni"), nor where the number is marked as a day and nothing says it is a phone ("Lokale 20
    21 22 23. juni 2024")."""
    if not phones or not dates:
        return set()
    near = _touching(phones)

    def is_marked_a_day(p: Span) -> bool:
        return (
            _ORDINAL.match(text, p.end) is not None
            and not p.text.startswith(("+", "00"))
            and not _PHONE_LABEL.search(text, max(0, p.start - 20), p.start)
        )

    def holds_day(p: Span, d: Span) -> bool:
        if p.start < d.start and p.end < d.end:
            day, clear = text[d.start : p.end], lambda q: q.end <= d.start
            if day.isdigit() and int(day) <= LAST_DAY and is_marked_a_day(p):
                return False
        elif d.start < p.start and d.end < p.end:
            day, clear = text[p.start : d.end], lambda q: q.start >= d.end
        else:
            return False
        return (
            re.fullmatch(r"\d\d", day) is not None
            and (int(day) > LAST_DAY or _FOUR_PAIRS.fullmatch(p.text) is not None)
            and not any(clear(q) for q in near(p.start, p.end))
        )

    return {
        id(d)
        for d in dates
        if any(c.isalpha() for c in d.text)  # "1974-12-26" opens with its year
        and any(holds_day(p, d) for p in near(d.start, d.end))
    }


def _can_move(date: str) -> bool:
    """Whether a shift moves *date*: it is one, and it has its year."""
    return shift_date_text(date, 0) is not None


def _is_day(span: Span) -> bool:
    """Whether a date names no year ("12 May"): in "Room 12 May" it may be a name."""
    return span.entity_type == "DATE" and not _A_YEAR.search(span.text)


def _with_free_parts(
    s: Span,
    parts: Iterable[tuple[int, int]],
    is_free: Callable[[tuple[int, int]], bool],
) -> tuple[int, int]:
    """Where the date *s* starts and ends with the *parts* of its range or list
    (:func:`~nyms.quasi.range_parts`), on each side up to the first one that is not free."""
    sides = [x for x in parts if x[1] <= s.start], [x for x in parts if x[0] >= s.end]
    free = [part for side in sides for part in takewhile(is_free, side)]
    return min([s.start, *(a for a, _ in free)]), max([s.end, *(b for _, b in free)])


def _is_dated(span: Span) -> bool:
    """Whether a date names its year ("3 May 2024"): the month in it is no name."""
    return span.entity_type == "DATE" and not _is_day(span)


def _places(spans: Iterable[Span]) -> list[tuple[int, int]]:
    return [(s.start, s.end) for s in spans]


def _outermost(spans: list[Span]) -> list[Span]:
    """*spans* without those inside, or running into, a longer or earlier one."""
    out, end = [], -1
    for s in sorted(spans, key=lambda s: (s.start, -s.end)):
        if s.start >= end:
            out.append(s)
            end = s.end
    return out


def _lf(forms: Mapping[str, list[str]]) -> dict[str, list[str]]:
    """*forms* with every line end written ``\\n``."""
    return {k: [f.replace("\r\n", "\n") for f in fs] for k, fs in forms.items()}


def _crossing(
    others: list[Span], *, starting_before: bool = False
) -> Callable[[Span], bool]:
    """A test of whether a span overlaps one of *others* and neither contains the other
    (*starting_before*: and it starts first). It looks only at those near the span, not at
    all of them (nyms#91).

    >>> crosses = _crossing([Span(8, 16, "PERSON", "May-Lund")])
    >>> crosses(Span(5, 11, "DATE", "12 May")), crosses(Span(8, 11, "PERSON", "May"))
    (True, False)
    """

    def cross(s: Span, o: Span) -> bool:
        return s.start < o.start < s.end < o.end or (
            not starting_before and o.start < s.start < o.end < s.end
        )

    return _meeting(others, cross)


def _meeting(
    others: list[Span], meet: Callable[[Span, Span], bool]
) -> Callable[[Span], bool]:
    """A test of whether a span and one of *others* near it pass *meet*, which must be false
    for two spans that do not overlap."""
    ordered = sorted(others, key=lambda o: o.start)
    starts = [o.start for o in ordered]
    longest = max((o.length for o in ordered), default=0)

    def met(s: Span) -> bool:
        near = range(bisect_left(starts, s.start - longest), bisect_left(starts, s.end))
        return any(meet(s, ordered[i]) for i in near)

    return met


def _new_names_across(accepted: list[Span], shared: list[Span]) -> list[Span]:
    """The names of *accepted* that no mapping knew yet and that run into one of *shared*."""
    crosses = _crossing(shared)
    return [
        s
        for s in accepted
        if s.entity_type in ("PERSON", "ORG")
        and s.detector not in KNOWN_NAME_DETECTORS
        and crosses(s)
    ]


def _joined(free: list[Span], moved: list[Span], text: str) -> list[Span]:
    """*free*, where a span that runs across the edge of one of *moved* (disjoint), or of
    another free one, is one value with it, of its type.

    >>> t = "Room 12 May-Lund"
    >>> name, day = Span(8, 16, "PERSON", "May-Lund"), Span(5, 11, "DATE", "12 May")
    >>> [(s.entity_type, s.text) for s in _joined([name], [day], t)]
    [('DATE', '12 May-Lund')]
    """
    ours = {id(s) for s in free}
    groups: list[list[Span]] = []
    end = -1
    for s in sorted([*free, *moved], key=lambda s: (s.start, -s.end)):
        if s.start < end:
            groups[-1].append(s)
        else:
            groups.append([s])
        end = max(end, s.end)
    out = []
    for group in groups:
        first, last = group[0].start, max(s.end for s in group)
        whole = next((s for s in group if (s.start, s.end) == (first, last)), None)
        if whole is None:
            kind = next((s for s in group if id(s) not in ours), group[0])
            whole = replace(
                kind, start=first, end=last, text=text[first:last], value=None
            )
            out.append(whole)
        elif id(whole) in ours:
            out.append(whole)
        else:  # names inside one: it is replaced whole when it is transformed
            out.extend(s for s in group if id(s) in ours)
    return out


def _what_is_left(spans: list[Span], taken: Iterable[tuple[int, int]]) -> list[Span]:
    """*spans* without the characters of *taken*: one that overlaps a taken range keeps its
    pieces outside it, trimmed to whole words of three characters or more.

    >>> s = Span(0, 12, "PERSON", "Vexholt-Hans", 0.9, "x")
    >>> [(x.start, x.text) for x in _what_is_left([s], [(8, 12)])]
    [(0, 'Vexholt')]
    """
    ranges: list[tuple[int, int]] = []  # merged: disjoint and in order
    for a, b in sorted(taken):
        if ranges and a <= ranges[-1][1]:
            ranges[-1] = (ranges[-1][0], max(b, ranges[-1][1]))
        else:
            ranges.append((a, b))
    ends = [b for _, b in ranges]
    out = []
    for s in spans:
        at = s.start
        i = bisect_right(ends, s.start)
        cut = False
        while i < len(ranges) and ranges[i][0] < s.end:
            cut = True
            out.extend(_piece(s, at, ranges[i][0]))
            at = max(at, ranges[i][1])
            i += 1
        out.extend(_piece(s, at, s.end) if cut else [s])
    return out


def _piece(s: Span, start: int, end: int) -> list[Span]:
    """The part of *s* from *start* to *end* as a span of its own; none for a scrap."""
    if end <= start:
        return []
    words = re.search(
        r"\w(?:.*\w)?", s.text[start - s.start : end - s.start], re.DOTALL
    )
    if words is None:
        return []
    if len(words.group()) < 3 and not (
        # half of a double name ("Li" of "May-Li") is no scrap
        re.fullmatch(r"[^\W\d_]{2}", words.group()) and words.group()[0].isupper()
    ):
        return []
    return [
        replace(
            s, start=start + words.start(), end=start + words.end(), text=words.group()
        )
    ]


def _positions_after(
    spans: list[Span], applied: list[tuple[Span, str]]
) -> list[tuple[int, int]]:
    """Where *spans* sit once the replacements *applied* (disjoint) are made."""
    ends, shifts, shift = [], [0], 0
    for span, new in sorted(applied, key=lambda r: r[0].end):
        shift += len(new) - span.length
        ends.append(span.end)
        shifts.append(shift)
    return [
        (
            s.start + shifts[bisect_right(ends, s.start)],
            s.end + shifts[bisect_right(ends, s.end)],
        )
        for s in spans
    ]


def _contained_by(spans: list[Span]) -> Callable[[Span], bool]:
    """A test of whether some span of *spans* contains a span: one bisection over *spans*
    sorted by start, with the furthest end reached so far (nyms#91: not a scan per span).

    >>> inside = _contained_by([Span(0, 3, "X", "abc"), Span(1, 5, "X", "abcd")])
    >>> inside(Span(2, 4, "X", "ab")), inside(Span(2, 6, "X", "abcd")), inside(Span(0, 0, "X", ""))
    (True, False, True)
    """
    return _inside_any(_places(spans))


def _inside_any(ranges: Iterable[tuple[int, int]]) -> Callable[[Span], bool]:
    """:func:`_contained_by`, for ranges of characters."""
    starts, ends, furthest = [], [], -1
    for start, end in sorted(ranges):
        furthest = max(furthest, end)
        starts.append(start)
        ends.append(furthest)

    def inside(span: Span) -> bool:
        i = bisect_right(starts, span.start)
        return i > 0 and ends[i - 1] >= span.end

    return inside


def _promotable(span: Span) -> bool:
    return span.entity_type in PROMOTABLE_TYPES or tier_of(span.entity_type) == 0


# --------------------------------------------------------------------------- matching helpers

_TOKEN_RE = re.compile(
    r"\[\s*[A-Z][A-Z_]*\s*[_:\-\s]\s*[\w\-]+\s*\]|##[A-Z][A-Z_]*_[0-9a-fA-F]{6,}##"
)
_BRACKETED_RE = re.compile(r"^\[.*\]$|^\[?[A-Z][A-Z_]*[_:\-\s]\s*[\w\-]+\]?$")


def _looks_bracketed(s: str) -> bool:
    return bool(_BRACKETED_RE.match(s.strip()))


#: titles after which a model may keep one part of a person's name ("Mr Zodiac")


def _name_part_index(records) -> dict[str, dict[str, set[str]]]:
    """For each word of a multi-word PERSON surrogate: ``{original part: {"first"/"last"}}``.

    Only unbracketed surrogates of persons whose original also has two or more words are
    indexed: the first surrogate word stands for the first name, the last for the last name.

    >>> from nyms.mapping import Record
    >>> rec = Record("Zodiac Quill", "Rasmus Jensen", "PERSON", "rasmus jensen")
    >>> _name_part_index([rec])
    {'Zodiac': {'Rasmus': {'first'}}, 'Quill': {'Jensen': {'last'}}}
    """
    index: dict[str, dict[str, set[str]]] = {}
    for r in records:
        sur, orig = r.surrogate.split(), r.original.split()
        if r.entity_type != "PERSON" or r.surrogate.startswith("["):
            continue
        if len(sur) < 2 or len(orig) < 2:
            continue
        for word, original, where in (
            (sur[0], orig[0], "first"),
            (sur[-1], orig[-1], "last"),
        ):
            index.setdefault(word, {}).setdefault(original, set()).add(where)
    return index


def _resolve_part(candidates: dict[str, set[str]], *, titled: bool) -> str | None:
    """The original a kept name part stands for, or ``None`` when it is ambiguous.

    One candidate: that one. A surrogate word that is both the first and the last word of
    the same surrogate ("Zodiac Zodiac") means the surname after a title.
    """
    if len(candidates) == 1:
        return next(iter(candidates))
    if titled:
        lasts = [o for o, where in candidates.items() if where == {"last"}]
        if len(lasts) == 1 and all(
            "first" in w or "last" in w for w in candidates.values()
        ):
            return lasts[0]
    return None


_WORD_END_OR_GENITIVE = r"(?=[sS]?(?![\w]))"


def _tolerant_pattern(
    surrogates: list[str], *, parts: dict | None = None
) -> re.Pattern:
    """One alternation over every surrogate, longest first.

    Bracketed surrogates (``[PERSON_1]``) match loosely: brackets optional, separators loose,
    any case, a genitive allowed after the closing bracket, and a word boundary required when
    the bracket is missing so ``PERSON_1`` never matches inside ``PERSON_11``. Unbracketed
    surrogates (``Alder Brook``, a user alias) match exactly, case included, at word
    boundaries, so ordinary prose that happens to contain the words is left alone. A
    genitive "s" may follow a token without its bracket (``PERSON_1s``) and a surrogate of
    several words (``Alder Brooks`` from "Mette Holms"); it stays in the text.

    With ``parts`` (see :func:`_name_part_index`), a single word of a person surrogate also
    matches, after a title (``Mr Zodiac``, group ``titled``) or alone (group ``alone``),
    exact case, once no full surrogate fits there.
    """
    glued, worded = (
        [],
        [],
    )  # forms that start with "[" or "#", and those that start a word
    for s in sorted(surrogates, key=len, reverse=True):
        if s.startswith("##") and s.endswith("##") and len(s) > 4:
            # a keyed-hash token: one or more hashes may be lost, case may change, and the
            # bare ``TYPE_digest`` still identifies it (the digest is unique by construction);
            # a "#" the text has right before a whole token ("#Hans Jensen") is the text's
            pieces = [re.escape(p) for p in canon(s).split("_")]
            loose = r"[\s_\-]*".join(pieces)
            glued.append(rf"(?!#+{re.escape(s)})#{{1,3}}\s*(?i:{loose})#{{0,2}}")
            worded.append(rf"(?i:{loose}){_WORD_END_OR_GENITIVE}")
        elif s.startswith("[") and s.endswith("]"):
            pieces = [re.escape(p) for p in canon(s).split("_")]
            loose = r"[\s_\-]*".join(pieces)
            glued.append(rf"\[\s*(?i:{loose})\s*\]")
            worded.append(rf"(?i:{loose}){_WORD_END_OR_GENITIVE}")
        else:
            words = s.split()
            end = _WORD_END_OR_GENITIVE if len(words) > 1 else r"(?![\w])"
            exact = r"\s+".join(map(re.escape, words)) + end
            if re.match(
                r"\w", s.lstrip()
            ):  # the form drops leading space, so must its group
                worded.append(exact)
            else:  # an alias such as "[ORG_1] Nord": in the group of its first character
                glued.append(rf"(?<![\w]){exact}")
    words_body = "|".join(worded)
    if parts:
        words = "|".join(re.escape(w) for w in sorted(parts, key=len, reverse=True))
        titles = "|".join(re.escape(t) for t in NAME_TITLES)
        # "Mr Zodiac Zodiac": the full name wins, not "Mr Zodiac"
        full = rf"(?!(?:{'|'.join(glued + worded)}))"
        words_body = (
            rf"(?:{words_body})"
            rf"|(?P<titled>(?P<title>(?:{titles})\.?\s+){full}(?P<part>{words})(?![\w]))"
            rf"|(?P<alone>(?P<apart>{words})(?![\w]))"
        )
    # A word boundary before every form that starts with a word character, checked once for
    # them all; a bracketed or hashed token is matched whole even when glued to a word
    # ("Rapport_[PHONE_1]", nyms#129). The two groups never start on the same character,
    # so splitting them keeps each match what one longest-first alternation gave (a form is
    # placed by its first character, so an alias opening with "[" competes with "[ORG_1]").
    branches = ([f"(?:{'|'.join(glued)})"] if glued else []) + [
        rf"(?<![\w])(?:{words_body})"
    ]
    return re.compile("|".join(branches))


def _placed(
    replacements: list[tuple[Span, str]], transformed: list[tuple[Span, str]]
) -> list[tuple[Span, str]]:
    """*replacements* with their spans where the surrogates stand in the output of the first
    stage, which is where the spans of a second stage count."""
    in_order = sorted(replacements, key=lambda r: r[0].start)
    return [
        (replace(span, start=start, end=end), new)
        for (span, new), (start, end) in zip(
            in_order, _new_positions(replacements, transformed)
        )
    ]


def _new_positions(
    replacements: list[tuple[Span, str]], transformed: list[tuple[Span, str]]
) -> list[tuple[int, int]]:
    """Where the surrogates of *replacements* sit once both lists have been applied."""
    surrogates = {id(span) for span, _ in replacements}
    out, shift = [], 0
    for span, new in sorted(replacements + transformed, key=lambda r: r[0].start):
        if id(span) in surrogates:
            out.append((span.start + shift, span.start + shift + len(new)))
        shift += len(new) - span.length
    return out


_APOSTROPHES = frozenset("'\u2019")


def _trimmed(text: str, start: int, end: int) -> tuple[int, int]:
    """``text[start:end]`` without punctuation, symbols and space at its ends (the marks
    that belong to a letter stay)."""

    def edge(c: str) -> bool:
        return unicodedata.category(c)[0] in "PZSC"

    while start < end and edge(text[start]):
        start += 1
    while end > start and edge(text[end - 1]):
        end -= 1
    return start, end


_UNDONE_ON_REIDENTIFY = frozenset({"shift", "shift_weeks", "scale"})
"""Actions :meth:`Pseudonymiser.reidentify` undoes (a date shifted back, an amount scaled
back); the others (``mask``, ``generalise``, ``month``, ``year``) cannot be undone."""


def _moved_positions(
    replacements: list[tuple[Span, str]],
    transformed: list[tuple[Span, str]],
    *,
    undone: Callable[[Span], bool] = lambda span: True,
) -> list[tuple[int, int, str]]:
    """``(start, end, stands_for)`` of each value of *transformed* once both lists have
    been applied: where its moved text sits, and what a token over it may stand for: the
    text as written when re-identification would undo the move (``undone``), else the moved
    text itself (a masked or generalised value never comes back whole)."""
    moved = {id(span) for span, _ in transformed}
    out, shift = [], 0
    for span, new in sorted(replacements + transformed, key=lambda r: r[0].start):
        if id(span) in moved:
            stands_for = span.text if undone(span) else new
            out.append((span.start + shift, span.start + shift + len(new), stands_for))
        shift += len(new) - span.length
    return out


def _around_tokens(
    moved: list[tuple[int, int, str]], text: str, tokens: list[tuple[int, int]]
) -> list[tuple[int, int, str]]:
    """*moved* (see :func:`_moved_positions`) with every token of *tokens* taken out: a
    moved value that holds one (``[ADDRESS_1], Copenhagen``) becomes the pieces around
    it, each without its edge punctuation, standing for itself (such a value is never
    undone). One without a token is kept as it is.

    >>> _around_tokens([(0, 23, "x")], "[ADDRESS_1], Copenhagen", [(0, 11)])
    [(13, 23, 'Copenhagen')]
    """
    out = []
    for a, b, stands_for in moved:
        inside = sorted((x, y) for x, y in tokens if a < y and x < b)
        if not inside:
            out.append((a, b, stands_for))
            continue
        cuts = [a, *(e for x, y in inside for e in (x, y)), b]
        for start, end in zip(cuts[::2], cuts[1::2]):
            piece = text[start:end]
            lead = len(piece) - len(piece.lstrip(" ,.;:-"))
            piece = piece.strip(" ,.;:-")
            if piece:
                out.append((start + lead, start + lead + len(piece), piece))
    return out


def _is_words(moved: str) -> bool:
    """Whether a moved value left only words, which may be a name: "April", a town."""
    return not any(c.isdigit() or c == "*" for c in moved)


def _over_moved(
    spans: list[Span], text: str, moved: list[tuple[int, int, str]]
) -> list[Span]:
    """*spans* of stage 2 against the values stage 1 moved (``moved``, see
    :func:`_moved_positions`). One with nothing but a moved value is dropped: that value is
    already moved, and replaced it would come back moved. One that runs past a moved value
    ("12.05.23" of a shifted date, then ".56") covers the moved values it touches whole and
    stands for its text as it was before the move, so it is hidden and comes back as written
    (never cut down to a fragment, which would leave the rest in clear, #135). Two kinds of
    text beside a moved value are read apart from it: a small word ("hos", "Dear") is no
    part of any value (beside a name, only one that is never a name: "Per" is), and a name
    beside whole moved values is a name of its own, stored without them, so it is known
    wherever it stands alone, unless another span reads on over it or the value is only words
    (a date reduced to "April" may be the surname).

    >>> s = Span(5, 16, "PHONE", "12.05.23.56", 0.9, "model")
    >>> [(x.text, x.value) for x in _over_moved([s], "Tlf. 12.05.23.56", [(5, 13, "12.03.24")])]
    [('12.05.23.56', '12.03.24.56')]
    >>> _over_moved([Span(0, 10, "PHONE", "12.05.2023")], "12.05.2023", [(0, 10, "12.03.2024")])
    []
    >>> s = Span(0, 16, "PERSON", "12.05.2023 xavro", 0.9, "model")
    >>> [(x.start, x.text, x.value) for x in _over_moved([s], s.text, [(0, 10, "12.03.2024")])]
    [(11, 'xavro', None)]
    """

    def hits(start, end):
        return sorted((a, b, o) for a, b, o in moved if a < end and start < b)

    def widen(s, start, end):
        hit = hits(start, end)
        start, end = min(start, hit[0][0]), max(end, hit[-1][1])
        original, pos = [], start
        for a, b, o in hit:
            original += [text[pos:a], o]
            pos = b
        original.append(text[pos:end])
        return replace(
            s, start=start, end=end, text=text[start:end], value="".join(original)
        )

    def is_small(word, entity_type):
        if entity_type == "PERSON":
            return word in _BESIDE_VALUES_AND_NAMES
        if word in _BESIDE_VALUES:
            return True
        low = word.casefold()  # "Or" may be a name, "or" is not
        return low in _BESIDE_NAMES and (word == low or low not in _CONJUNCTIONS)

    def is_name(part):
        # small words alone, stored, would be replaced everywhere in the project
        words = re.findall(r"[^\W_]+", part.casefold())
        return any(w not in _BESIDE_NAMES and w not in _BESIDE_VALUES for w in words)

    def may_be_name(s, hit):
        """Whether *s*, small words and moved values, holds more than a value ("from April",
        the month left of a date): the words it covers may be a name."""
        return s.entity_type != "DATE" and any(
            (s.start < x or y < s.end)
            and _is_words(text[max(x, s.start) : min(y, s.end)])
            for x, y, _ in hit
        )

    read_on = _meeting(spans, lambda s, o: s.overlaps(o) and not s.contains(o))

    def pieces(s, hit):
        """The parts of *s* outside the values of *hit*, without the small words at their
        ends; a part of small words only is none."""
        cuts = [s.start, *(e for a, b, _ in hit for e in (a, b)), s.end]
        found = []
        for a, b in zip(cuts[::2], cuts[1::2]):
            words = [
                m
                for m in re.finditer(r"[^\W_]+", text[a : max(a, b)])
                if not is_small(m.group(), s.entity_type)
            ]
            if words:
                found.append((a + words[0].start(), a + words[-1].end()))
        return found

    out, wide = [], []
    for s in spans:
        hit = hits(s.start, s.end)
        if not hit:
            out.append(s)
            continue
        left = pieces(s, hit)
        if not left:
            if may_be_name(s, hit):
                wide.append(widen(s, s.start, s.end))
            continue  # nothing but the moved value: it stays moved
        a, b = left[0]
        if (
            len(left) == 1
            and s.entity_type == "PERSON"
            and not read_on(s)
            and is_name(text[a:b])
            and all(s.start <= x and y <= s.end for x, y, _ in hit)
            and not any(_is_words(text[x:y]) for x, y, _ in hit)
            and not any(c.isdigit() for c in text[a:b])
            and all(text[i - 1 : i].isspace() for i in [a] if i > s.start)
            and all(text[i : i + 1].isspace() for i in [b] if i < s.end)
        ):
            out.append(replace(s, start=a, end=b, text=text[a:b], value=None))
        else:
            wide.append(widen(s, s.start, s.end))
    # a widened span takes in every span it now overlaps (spans on both sides of one moved
    # value, a span of another type): one span, not two, since a longer span would win over
    # the other, which is dropped whole, and its part would stay in clear
    while True:
        merged: list[Span] = []
        for s in sorted(wide, key=lambda w: (w.start, -w.end)):
            if merged and s.start < merged[-1].end:
                last = merged[-1]
                keep = last if last.length >= s.length else s
                merged[-1] = widen(keep, last.start, max(last.end, s.end))
            else:
                merged.append(s)
        taken = [o for o in out if any(o.overlaps(w) for w in merged)]
        if not taken:
            return out + merged
        out = [o for o in out if not any(o.overlaps(w) for w in merged)]
        wide = merged + [  # taken in: covers both, stands for the widened one's type
            widen(w, min(w.start, o.start), max(w.end, o.end))
            for w in merged
            for o in taken
            if o.overlaps(w)
        ]


def _outside_tokens(
    spans: list[Span], text: str, tokens: list[tuple[int, int]]
) -> list[Span]:
    """*spans* with every character of *tokens* taken out: a span that overlaps one becomes
    its remaining pieces, without the punctuation around them. Dropped: a piece that is only
    a title, a greeting or a conjunction, a lone small letter, and a lone letter after an
    apostrophe (a possessive "s" or "S": stored, it would replace every "S" from then on)."""
    tokens = sorted(tokens)
    out = []
    for s in spans:
        hit = [(a, b) for a, b in tokens if a < s.end and s.start < b]
        if not hit:
            out.append(s)
            continue
        position = s.start
        for a, b in [*hit, (s.end, s.end)]:
            start, end = _trimmed(text, position, max(position, a))
            piece = text[start:end]
            if (
                piece
                and piece.casefold() not in _BESIDE_NAMES
                and not (
                    len(piece) == 1
                    and (piece.islower() or text[start - 1 : start] in _APOSTROPHES)
                )
            ):
                out.append(Span(start, end, s.entity_type, piece, s.score, s.detector))
            position = max(position, b)
    return out


def _leftover_tokens(text: str, token_re: re.Pattern | None = None) -> list[str]:
    """Tokens still in *text*: ones the model invented or we never issued. The loose
    bracketed and ``##`` shapes always count; *token_re* adds the strategy's own shape."""
    found = {m.group(0) for m in _TOKEN_RE.finditer(text)}
    if token_re is not None:
        found |= {m.group(0) for m in token_re.finditer(text)}
    return sorted(found)


def _contains_value(text: str, entity_type: str, original: str) -> bool:
    norm = normalise(entity_type, original)
    if not norm:
        return False
    if entity_type in ("PERSON", "ORG", "ADDRESS"):
        return (
            re.search(rf"(?<![\w]){re.escape(original)}(?![\w])", text) is not None
            or re.search(
                rf"(?<![\w]){re.escape(norm)}(?![\w])", normalise(entity_type, text)
            )
            is not None
        )
    return norm in normalise(entity_type, text) or original in text
