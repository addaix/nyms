# nyms.taxonomy

The entity taxonomy: what kinds of things nyms detects, and how sensitive each is.

Three axes, following the terminology research (`docs/research/terminology-and-regulation.md`):
the **identifier class** (credential, direct identifier, quasi-identifier, sensitive attribute,
organisation identifier), a **tier** that says what the default policy does with it, and
**aliases** that map the type onto the names Presidio, Google DLP and HIPAA use, so a reader
coming from those tools finds their footing.

Tiers:

- `0`: block. Credentials. Replaced always, whatever the policy says, unless a policy
  excludes the type explicitly.
- `1`: replace by default. Direct identifiers of a natural person.
- `2`: policy decides. Quasi-identifiers and sensitive attributes. The default policy
  replaces the ones that identify a party (organisation numbers and names, amounts) and keeps
  the ones the reader usually needs to reason (dates, postcodes, URLs), but reports them.

A type can carry the boolean `special_category` (GDPR Art. 9); none of the built-in
types is one, a caller or a model detector adds those it needs.

The registry is a plain dict so a caller can add a type (`ENTITY_TYPES['POLICY_NUMBER'] =
EntityType(...)`) before building detectors for it.

```pycon
>>> ENTITY_TYPES['CPR'].tier, ENTITY_TYPES['DATE'].tier
(1, 2)
```

### Module Attributes

| [`SURROGATE_TYPE`](#nyms.taxonomy.SURROGATE_TYPE)   | The pseudo-type of a span that is one of the project's own surrogates.   |
|-------------------------------------------------------------------|--------------------------------------------------------------------------|

### Functions

| [`is_special_category`](#nyms.taxonomy.is_special_category)(entity_type)   | Whether a type is flagged as a GDPR Art.                          |
|-------------------------------------------------------------------------------------|-------------------------------------------------------------------|
| [`tier_of`](#nyms.taxonomy.tier_of)(entity_type)               | The tier of a type, `2` for an unregistered one (policy decides). |

### Classes

| [`EntityType`](#nyms.taxonomy.EntityType)(name, identifier_class, tier[, ...])   | One entity type and its place in the taxonomy.   |
|----------------------------------------------------------------------------------------------------|--------------------------------------------------|

### *class* nyms.taxonomy.EntityType(name, identifier_class, tier, description='', aliases=tuple(), special_category=False)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One entity type and its place in the taxonomy.

#### special_category *: [bool](https://docs.python.org/3/builtins/functions.html#bool)* *= False*

Whether the type is a special category of personal data under GDPR Art. 9 (health,
ethnic origin, religion, politics, trade union, genetic, biometric, sex life).
The presets replace such a type whatever its tier; the run report counts them.

### nyms.taxonomy.SURROGATE_TYPE *= 'SURROGATE'*

The pseudo-type of a span that is one of the project’s own surrogates. Such spans take
part in overlap resolution (so a surrogate is never re-detected as a name) and are then
dropped: a policy never acts on them.

### nyms.taxonomy.is_special_category(entity_type)

Whether a type is flagged as a GDPR Art. 9 special category (`False` if unregistered).

```pycon
>>> is_special_category('PERSON')
False
>>> ENTITY_TYPES['DIAGNOSIS'] = EntityType('DIAGNOSIS', SENSITIVE, 2, special_category=True)
>>> is_special_category('DIAGNOSIS')
True
>>> del ENTITY_TYPES['DIAGNOSIS']
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### nyms.taxonomy.tier_of(entity_type)

The tier of a type, `2` for an unregistered one (policy decides).

```pycon
>>> tier_of('CREDENTIAL'), tier_of('UNKNOWN')
(0, 2)
```

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)
