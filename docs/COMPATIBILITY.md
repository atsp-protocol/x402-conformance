# Compatibility of the machine-readable files

<!-- Written by tools/schema_compat.py --docs from agent/compat.json. Edit that file, not this page. -->

The files this project writes for programs carry a name with a number, for example
`x402-conformance.adoption/1`. The number is the major version. This page says what a reader built
for one version may assume of the next.

## The rule

- Inside one major version a field is only added, and only as optional.
- A field is never removed, its type and its meaning never change, and no value leaves an enumeration.
- Anything else takes the next major version, and the row of that format then names the oldest version a current reader still reads.
- A schema never gains a required member inside a major version. Where this project wants its own file to carry a member always, the member stays optional in the schema and a test of this repository holds our file to it, so a file from an older writer keeps validating.

## The formats

The oldest version read is the oldest one a current reader of this project still reads.

| format | schema | what it is | oldest version read |
|---|---|---|---|
| `x402-conformance.adoption/1` | [agent/schemas/adopt.schema.json](../agent/schemas/adopt.schema.json) | the adoption workflow, `agent/adopt.json` | this one |
| `x402-conformance.adoption/2` | [agent/schemas/adopt-2.schema.json](../agent/schemas/adopt-2.schema.json) | the adoption workflow, second version, `agent/adopt-2.json` | `x402-conformance.adoption/1` |
| `x402-conformance.advertised/1` | [agent/schemas/advertised.schema.json](../agent/schemas/advertised.schema.json) | what a seller advertises, the seller's own file | this one |
| `x402-conformance.check-catalog/2` | [agent/schemas/catalog.schema.json](../agent/schemas/catalog.schema.json) | the check catalogue, `agent/catalog.json` | this one |
| `x402-conformance.compat/1` | [agent/schemas/compat.schema.json](../agent/schemas/compat.schema.json) | this table, `agent/compat.json` | this one |
| `x402-conformance.case/1` | [corpus/case.schema.json](../corpus/case.schema.json) | an anonymised case, `corpus/cases/*.json` | this one |
| `x402-conformance.report/1` | [corpus/report.schema.json](../corpus/report.schema.json) | the report every entry point writes | this one |

## How it is held

`python3 tools/schema_compat.py --check` compares every schema file under `agent/schemas/` and `corpus/` with the same
file at the last release, on every pull request. Inside one major version it fails on a removed property, a changed type,
a removed enumeration value and a newly required property. A schema file without a row in
[agent/compat.json](../agent/compat.json) fails too.

It compares the schemas and not the meaning. Not held by a machine:

- whether a field still means what it meant;
- a new value in an enumeration: it is allowed, so a reader needs an answer for a value it does not know;
- a tighter or looser pattern, length, number or format, and a member that is no longer required;
- a member that older files carried without the schema naming it: a property that is added with a type refuses such a file if its type was another;
- a new alternative under oneOf, which may fit a file that fitted exactly one before;
- a change in a definition that only an `if`, a `not` or a dependent schema refers to;
- the files that name a format and have no schema file, for example `agent/index.json`.

## For a reader

Read the name first and refuse a major version you do not know. Inside one you know, ignore a member you do not know, and
do not depend on an optional one being there. A schema that is closed to unknown members refuses a file from a newer
release of the same major version: validate a file with the schema of the release that wrote it, or of a later one.
