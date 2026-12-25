"""The sensitivity policy: which detected spans get replaced, which are kept and reported.

A :class:`Policy` is evaluated **after** detection (all detectors run, the policy decides),
which is what lets the run report say what it saw and chose to keep. A policy can also be
applied **before** detection through :meth:`Policy.detector_filter`, to skip detectors whose
type it will never act on; both orders are supported because the user asked for both.

Four presets:

- :meth:`Policy.default`: tiers 0 and 1, plus organisation identifiers and amounts; dates,
  postcodes and URLs are kept and reported.
- :meth:`Policy.identifiers`: tiers 0 and 1 only.
- :meth:`Policy.narrative`: tiers 0 and 1, and every date shifted by the project's keyed
  offset (:mod:`nyms.quasi`), so a chronology stays readable and the real dates do not leave.
- :meth:`Policy.strict`: everything detected.

**Actions.** A type the policy acts on is replaced by a surrogate unless ``actions`` names
another action for it (:data:`ACTIONS`): ``"shift"`` or ``"shift_weeks"`` (dates moved by the
keyed offset, reversible), ``"month"`` or ``"year"`` (dates generalised, not reversible),
``"generalise"`` (a postcode and town replaced by a coarser place from a hierarchy you pass,
not reversible; on a street ``ADDRESS`` only the street is replaced, by a surrogate, and the
trailing postcode and town become the coarser place), ``"scale"`` (amounts multiplied by one keyed factor, reversible),
``"mask"`` (the letters and digits of an identifier hidden but the last few of an account or
a phone number, not reversible).

**Special categories (GDPR Art. 9).** A type flagged ``special_category`` in the taxonomy
(health, religion, ethnic origin and the rest of Art. 9 (1)) is replaced by the presets like
a tier 0 or 1 type, whatever tier it was registered at: a type added with the flag fails
closed instead of being kept and reported.

Allow and deny lists are matched on the span text, case-insensitively: ``allow`` is never
replaced (a public institution's name, say), ``deny`` is always replaced (the parties'
names, which no detector may know). A policy is a plain dataclass, so it serialises to and
from a dict (:meth:`to_dict`, :meth:`from_dict`) and can live in a project file.

>>> from nyms.spans import Span
>>> p = Policy.default()
>>> p.accepts(Span(0, 10, 'CPR', '010190-1234', 0.9))
True
>>> p.accepts(Span(0, 10, 'DATE', '01.01.1990', 0.9))
False
>>> Policy.strict().accepts(Span(0, 10, 'DATE', '01.01.1990', 0.9))
True
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, asdict

from nyms.detect import detector_entity_type
from nyms.spans import Span
from nyms.taxonomy import ENTITY_TYPES, SURROGATE_TYPE, is_special_category, tier_of

DEFAULT_MIN_SCORE = 0.5
#: The actions other than replacing by a surrogate, and the types each applies to.
ACTIONS: dict[str, frozenset[str]] = {
    "shift": frozenset({"DATE"}),
    "shift_weeks": frozenset({"DATE"}),
    "month": frozenset({"DATE"}),
    "year": frozenset({"DATE"}),
    "generalise": frozenset({"POSTCODE_CITY", "ADDRESS"}),
    "scale": frozenset({"AMOUNT"}),
    "mask": frozenset(
        {"CPR", "PHONE", "EMAIL", "IBAN", "BANK_ACCOUNT", "ID_NUMBER", "CASE_ID"}
    ),
}
#: The actions that cannot be undone by :meth:`Pseudonymiser.reidentify` (reported as such).
IRREVERSIBLE_ACTIONS = frozenset({"month", "year", "generalise", "mask"})
_ALWAYS_TIERS = (0, 1)


def _always_types() -> set[str]:
    """The types the presets replace: tiers 0 and 1, and every special-category type."""
    return {
        n
        for n, t in ENTITY_TYPES.items()
        if t.tier in _ALWAYS_TIERS or t.special_category
    }


_DEFAULT_EXTRA_TYPES = ("CVR", "ORG", "AMOUNT")


@dataclass
class Policy:
    """What to do with detected spans. See the module docstring."""

    name: str = "default"
    include: frozenset[str] | None = None  # None: every type not excluded
    exclude: frozenset[str] = frozenset()
    min_score: float = DEFAULT_MIN_SCORE
    min_score_by_type: dict[str, float] = field(default_factory=dict)
    allow: frozenset[str] = frozenset()  # never replaced (span text, casefolded)
    deny: frozenset[str] = frozenset()  # always replaced
    keep: Callable[[Span], bool] | None = None  # extra post-detection veto hook
    actions: dict[str, str] = field(
        default_factory=dict
    )  # type -> action other than replace

    def __post_init__(self):
        for t, a in self.actions.items():
            if a != "replace" and t not in ACTIONS.get(a, ()):
                raise ValueError(
                    f"action {a!r} does not apply to {t!r}; actions: "
                    + ", ".join(
                        f"{k} ({', '.join(sorted(v))})" for k, v in ACTIONS.items()
                    )
                )
        # an action on a type is a wish to act on it: the type joins include
        acted = {t for t, a in self.actions.items() if a != "replace"}
        if self.include is not None and not acted <= self.include:
            self.include = frozenset(self.include | acted)
        self.exclude = frozenset(self.exclude - acted)

    # -- presets -------------------------------------------------------------
    @classmethod
    def default(cls, **changes) -> Policy:
        types = _always_types()
        types.update(_DEFAULT_EXTRA_TYPES)
        return cls(name="default", include=frozenset(types), **changes)

    @classmethod
    def identifiers(cls, **changes) -> Policy:
        types = _always_types()
        return cls(name="identifiers", include=frozenset(types), **changes)

    @classmethod
    def narrative(cls, **changes) -> Policy:
        """Identifiers replaced and dates shifted: for a story told over time (a dispute, a
        case history), where the intervals matter and the real dates should not leave.

        >>> Policy.narrative().action_for('DATE')
        'shift'
        """
        types = _always_types()
        changes.setdefault("actions", {"DATE": "shift"})
        return cls(name="narrative", include=frozenset(types | {"DATE"}), **changes)

    @classmethod
    def strict(cls, **changes) -> Policy:
        return cls(name="strict", include=None, min_score=0.0, **changes)

    # -- evaluation ----------------------------------------------------------
    def wants(self, entity_type: str) -> bool:
        """Whether this policy acts on a type at all (pre-detection filter)."""
        if entity_type in self.exclude:
            return False
        if is_special_category(entity_type):
            return True  # read when asked, not when the policy was built: fails closed
        if self.include is None:
            return True
        return entity_type in self.include or tier_of(entity_type) == 0

    def detector_filter(self, detectors: Iterable) -> list:
        """The detectors whose entity type this policy wants; a pre-detection filter.

        A detector that declares no single type (a plain function, a model) can emit any, so
        it is kept: the policy still decides on each span it finds, after detection.
        """
        return [
            d
            for d in detectors
            if (t := detector_entity_type(d)) is None or self.wants(t)
        ]

    def action_for(self, entity_type: str) -> str:
        """``"replace"``, or the other action this policy takes on *entity_type*."""
        return self.actions.get(entity_type, "replace")

    def transforms(self, span: Span) -> bool:
        """Whether *span* is one this policy transforms in place (shifts, generalises) rather
        than replaces by a surrogate or keeps. The allow list keeps, the deny list replaces,
        and the ``keep`` hook can veto, as for replacement."""
        key = span.text.casefold().strip()
        return (
            self.action_for(span.entity_type) != "replace"
            and self.wants(span.entity_type)
            and span.score
            >= self.min_score_by_type.get(span.entity_type, self.min_score)
            and key not in self.allow
            and key not in self.deny
            and (self.keep is None or self.keep(span))
        )

    def accepts(self, span: Span) -> bool:
        """Whether *span* gets replaced by a surrogate under this policy (post-detection
        decision). A span the policy transforms instead (:meth:`transforms`) is not."""
        if span.entity_type == SURROGATE_TYPE:
            return False
        key = span.text.casefold().strip()
        if tier_of(span.entity_type) == 0 and span.entity_type not in self.exclude:
            return True  # credentials: replaced always, allow list notwithstanding
        if key in self.allow:
            return False
        if key in self.deny:
            return True
        if self.action_for(span.entity_type) != "replace":
            return False  # transformed in place (see transforms), or kept
        if not self.wants(span.entity_type):
            return False
        threshold = self.min_score_by_type.get(span.entity_type, self.min_score)
        if span.score < threshold and not is_special_category(span.entity_type):
            return False
        if self.keep is not None and not self.keep(span):
            return False
        return True

    def split(self, spans: Iterable[Span]) -> tuple[list[Span], list[Span]]:
        """``(replaced, kept)`` under this policy."""
        replaced, kept = [], []
        for s in spans:
            (replaced if self.accepts(s) else kept).append(s)
        return replaced, kept

    # -- serialisation -------------------------------------------------------
    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("keep")
        for k in ("include", "exclude", "allow", "deny"):
            d[k] = sorted(d[k]) if d[k] is not None else None
        return d

    @classmethod
    def from_dict(cls, d: dict) -> Policy:
        d = dict(d)
        for k in ("include", "exclude", "allow", "deny"):
            if d.get(k) is not None:
                d[k] = frozenset(d[k])
        d["actions"] = dict(d.get("actions") or {})
        return cls(**d)

    def with_names(self, *names: str) -> Policy:
        """A copy whose deny list also holds *names* (casefolded): the parties you know.

        >>> p = Policy.default().with_names('Acme ApS')
        >>> 'acme aps' in p.deny
        True
        """
        return Policy(
            **{
                **asdict(self),
                "deny": self.deny | {n.casefold().strip() for n in names},
            }
        )


#: The preset policies by name: what a project's settings and the verbs offer.
#: Add one of your own in place (``POLICIES["mine"] = ...``), so both see it.
POLICIES = {
    "default": Policy.default,
    "identifiers": Policy.identifiers,
    "narrative": Policy.narrative,
    "strict": Policy.strict,
}
