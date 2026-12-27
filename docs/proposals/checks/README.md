# Proposals for new checks

One file for each new check, named by its id (`R33.md`). It is on main no later than the commit that adds the check.
[CHECK-ADMISSION.md](https://github.com/atsp-protocol/x402-conformance/blob/main/docs/CHECK-ADMISSION.md) has the whole rule. Copy this, and keep the headings:

```markdown
# <id>: <what the check asks, in one sentence>

Comes from a finding: <yes or no>.

## Reading of the specification
The clause the check rests on, quoted, and how it was read. Or: the specification is silent, and where that was looked for.

## The reproduced failure
Only for a security-profile or resilience check: what goes wrong without it, and how it was reproduced.

## Where to object
https://github.com/atsp-protocol/x402-conformance/issues/new?template=false-positive.yml
```

`disclosed.json` is for a check that comes from a coordinated disclosure: its id and the day the finding became public,
as in `{"<id>": "2027-01-05"}`, and nothing else.
