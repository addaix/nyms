# nyms.routes

Model routes by data class: which kind of model may see which data, and on what terms.

Pseudonymisation lowers what a model provider receives; it does not make personal data
anonymous (ADR 0001), so where text may go still depends on what it is. This module reads a
small table (`DEFAULT_TABLE_PATH`, a JSON file: data, not code) of **data classes**
(`public`, `internal`, `personal`, `special`) against **routes** (`local`,
`confidential`, `tenant`, `contracted_cloud`, `public_cloud`), each cell a rule:
`"send"`, `"pseudonymise"` (send only the pseudonymised text) or `"forbid"`. Each class
also lists the controls that must be in place (a processing agreement, a measured detector
recall, a key held locally…). The research behind the table is in
`docs/research/privacy-toolkit-2026-12-04.md`; a client’s own scheme replaces it with
`table=`.

Which provider, plan and account counts as which route changes month to month, so it is not
in this table: classify the route yourself, with its date.

```pycon
>>> route_rule("personal", "contracted_cloud")
'pseudonymise'
>>> route_rule("special", "public_cloud")
'forbid'
>>> d = check_route("personal", "contracted_cloud", controls={"processing_agreement"})
>>> d.allowed, d.pseudonymise, "key_held_locally" in d.missing
(False, True, True)
```

### Functions

| [`check_route`](#nyms.routes.check_route)(data_class, route, \*[, ...])   | Whether *data_class* may go to *route* given the *controls* in place: allowed only when the rule is not `forbid` and every control the class requires is among *controls*.   |
|----------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`load_table`](#nyms.routes.load_table)([path])                          | The routes table at *path* (JSON), checked: every rule is one of `RULES` and every route is declared.                                                                        |
| [`route_rule`](#nyms.routes.route_rule)(data_class, route, \*[, table])  | `"send"`, `"pseudonymise"` or `"forbid"` for *data_class* on *route*.                                                                                                        |
| [`validate_table`](#nyms.routes.validate_table)(table)                       | *table*, if every rule is one of `RULES`, every route is declared and `unclassified_is` names a class; else `ValueError` (a misspelt "Forbid" must not read as allowed).     |

### Classes

| [`RouteDecision`](#nyms.routes.RouteDecision)(allowed, pseudonymise, rule, ...)   | What [`check_route()`](#nyms.routes.check_route) decided.   |
|----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------|

### *class* nyms.routes.RouteDecision(allowed, pseudonymise, rule, missing)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What [`check_route()`](#nyms.routes.check_route) decided.

### nyms.routes.check_route(data_class, route, `*`, controls=(), table=None)

Whether *data_class* may go to *route* given the *controls* in place: allowed only when
the rule is not `forbid` and every control the class requires is among *controls*.

```pycon
>>> check_route("public", "public_cloud").allowed
True
```

* **Return type:**
  [`RouteDecision`](#nyms.routes.RouteDecision)

### nyms.routes.load_table(path=PosixPath('/home/runner/work/nyms/nyms/nyms/data/routes.json'))

The routes table at *path* (JSON), checked: every rule is one of `RULES` and
every route is declared.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### nyms.routes.route_rule(data_class, route, `*`, table=None)

`"send"`, `"pseudonymise"` or `"forbid"` for *data_class* on *route*. Data with no
class is treated as the table’s `unclassified_is` class (fail closed); a route the class
does not list is forbidden; an unknown route raises.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.routes.validate_table(table)

*table*, if every rule is one of `RULES`, every route is declared and
`unclassified_is` names a class; else `ValueError` (a misspelt “Forbid” must not read
as allowed).

* **Return type:**
  [`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)
