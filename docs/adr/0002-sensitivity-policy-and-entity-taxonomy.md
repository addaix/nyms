# ADR 0002: sensitivity policy and entity taxonomy

*2026-11-08 · status: accepted · research: [terminology-and-regulation](../research/terminology-and-regulation.md) §3 and §5*

## Context

The user asked to choose what counts as sensitive, "before a sensitivity detection process, or even after one, once a list of items has been extracted", and for amounts and other non-identifying sensitive values to be in scope. Existing tools pick entities before detection (Presidio's `entities=` argument) and threshold scores after; Google DLP attaches a sensitivity level to each type; HIPAA's 18 classes and GDPR Art. 9 define legal sensitivity. No tool has Danish entity types.

## Decision

**Taxonomy** (`nyms.taxonomy.ENTITY_TYPES`): a small registry with three axes per type: identifier class (credential, direct, quasi, sensitive, organisation), tier (0 block, 1 replace by default, 2 policy decides) and aliases to Presidio, DLP and HIPAA names. Fifteen types in v1: CREDENTIAL, PERSON, CPR, EMAIL, PHONE, ADDRESS, IBAN, BANK_ACCOUNT, CASE_ID (tiers 0 and 1); CVR, ORG, AMOUNT, DATE, POSTCODE_CITY, URL (tier 2). The registry is a dict so a caller adds a type by assignment.

**Policy** (`nyms.policy.Policy`): a dataclass evaluated **after** detection: `include`/`exclude` types, `min_score` (global and per type), `allow` (never replace) and `deny` (always replace) lists on span text, and a `keep` hook. All detectors run; the policy decides; the run report lists what was detected and kept. The same object also filters detectors **before** detection (`detector_filter`, `prefilter=True` on the facade) for callers who want to skip work. Presets: `default` (tiers 0 and 1 plus CVR, ORG, AMOUNT), `identifiers` (tiers 0 and 1), `strict` (everything detected, no threshold). `with_names(...)` adds the parties to the deny list. Policies serialise to and from dicts.

**Order of operations in a run**: every detector's spans, overlap resolution (ADR 0003), the policy's split into replaced and kept, then a second pass with the project's known values (ADR 0003). Tier 0 (credentials) is replaced whatever `include` says unless excluded explicitly.

## Alternatives considered

- Policy before detection only: cheaper, but the report could not say what was seen and kept. Rejected as the only mode; offered as `prefilter`.
- Per-rule action lists (replace, mask, redact, generalise) as in the research's proposed object: deferred. v1 has two actions, replace and keep. Masking and date generalisation are additions at this seam. (Date shifting and generalisation: added by [ADR 0007](0007-quasi-identifier-actions-and-routes.md).)
- Art. 9 as a boolean flag per type: deferred with the above (shipped later, see the amendment below).

## Consequences

Dates, postcodes and URLs stay in the text by default and appear in `report["kept"]`, so a user who needs them replaced sees them and switches to `strict` or adds the type. Amounts are replaced by default because the first use case is a legal and financial dispute; `identifiers` keeps them.

## Amendment: what shipped of the deferred actions and the Art. 9 flag (issue 4)

The two deferrals above are closed as follows. **Actions** live in `Policy.actions`, one action per entity type (not the research's per-rule lists): date shifting and generalisation ([ADR 0007](0007-quasi-identifier-actions-and-routes.md)), amount scaling and place generalisation (amendments there), and **masking** (`actions={"PHONE": "mask"}`): the letters and digits of CPR, PHONE, EMAIL, IBAN, BANK_ACCOUNT, ID_NUMBER and CASE_ID are written as `*`, separators kept, and the last four characters of an IBAN, a bank account and a phone number kept (`nyms.quasi.MASK_KEEP`, overridable with `Pseudonymiser(mask_keep=...)`); the last digits of a personal identity number are not kept, as they carry the sex and a check digit. Masking is not reversible and is reported in `report["irreversible"]`; a value with nothing to mask is replaced by a surrogate; credentials and names cannot be masked (credentials are always replaced, a masked name is no use to a reader). **Art. 9** is a boolean `special_category` on `EntityType`, off for every built-in type (none of them is a special category in itself); a type registered with it is replaced by every preset whatever its tier, so a health or religion type added by a caller or a model detector fails closed, and `report["special_category"]` counts those spans by what happened to them (replaced, transformed, kept). Decided as recommended (owner, 4 Dec): the flag drives the presets and the report, not a legal conclusion; whether a text holds special-category data stays the detector's and the caller's judgement. The date shift offset is per scope, as ADR 0007 says, which is the "project-constant offset" the issue asked for. Masking keeps the value's length and shape (an e-mail is written `***@***.***`, lengths hidden); with nothing kept it gives every CPR the same string, so prefer a surrogate when the reader must tell two people apart and `mask` when only the shape matters. A masked type inside a kept URL, or one only a model found, is replaced by a surrogate (it cannot be masked in place); a keep count that would leave nothing hidden replaces the value. The Art. 9 flag is read when a span is judged, so a type registered after the policy was built, or a policy loaded from a dict, still replaces it, whatever its score.
