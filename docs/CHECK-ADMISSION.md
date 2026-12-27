# How a new check is admitted

A check is admitted when it has the parts below: six, and a seventh for one that comes from a finding. `python3 tools/check_admission.py --check` asks for each of them, for every
check id that main holds and the last release does not, and CI runs it on every pull request. It names the id and the
part that is missing. Checks of 2.0.0 and earlier are not judged again.

| part | what is asked | where it stands |
|---|---|---|
| class | normative, security profile or resilience | the catalogue, `src/x402conf/spec.py` |
| ground | normative: an anchor in the pinned specification. The other two: the failure it guards against, reproduced | `docs/check-ids.json`, or the proposal |
| faulty build | at least one that the check is proven to catch | the catalogue; the test or the double it names must hold (below) |
| control | at least one correct build that passes, and never the same test as the faulty build | the catalogue; the test it names must hold (below) |
| fix text | what to do when it fails | [FIXES.md](FIXES.md) |
| proposal | how the specification was read, and where to object, in public | [docs/proposals/checks](proposals/checks/README.md) |
| real thing | only for a check that comes from a finding: it was seen on the published version that has it (below) | [evidence/seen-on-the-real-thing.json](../evidence/seen-on-the-real-thing.json) |

The proposal is on main no later than the commit that adds the check, so anybody can object before a release holds it.

**A check from a coordinated disclosure** has no proposal until the finding is public. Its id then stands in
`docs/proposals/checks/disclosed.json` with the day the finding became public, and nothing else: a description there is
refused, and so is a day to come.

**Of every check in the catalogue**, a released one too, the gate asks that its tests use code of the suite, and that each test
it names exists. An entry that is only a model may stand when its place of running says so in fixed words: "a model in the
suite's own tests that can't be pointed at anything of yours". Today there is none.

**What the gate runs and what it only sees.** A Python reference is run, and so is a double. For a TypeScript reference the
gate sees that a test of that name is there, not in a comment and not marked `.skip` or `.todo`; that it passes is the ts
job's to show.

**Seen on the real thing.** A faulty build and a control are written by the one who writes the check. So a check can be right in its
words and empty in its cases: it catches the build made for it, and passes the published software that has the fault, because that
software refuses the case earlier, for another reason. So a check that comes from a finding is run on it before it counts as cover:

1. **red** on a published version that has the fault, for the fault's own reason: the reason is compared, not the colour;
2. **green** on a mended version, one of our own making when none is published;
3. the **sound case** accepted by the untouched version, so that the check doesn't fail a good one.

A fault that shows only by chance or by time is red in N of M tries, and both numbers are written. When a mended version is published,
the old one stays the red one, by its version and hash. The record is
[evidence/seen-on-the-real-thing.json](../evidence/seen-on-the-real-thing.json). "Not run", with the reason why, is allowed; such a check
is listed as not seen and counts as no cover. A record names no fault that isn't public. The proposal of a new check says it in one line,
`Comes from a finding: yes.` or `Comes from a finding: no.`, and the gate asks for the record. The checks of the suite that aren't public
are held to the same rule, and nothing of them stands in the record.

**What the gate cannot judge:**
- whether a test that uses the suite's code tests the right thing. It sees that the code is used, not what for;
- whether the reading is right and whether the check is worth having. That is for the review and for whoever objects;
  [ROADMAP.md](ROADMAP.md#how-i-decide-what-goes-in) says how I decide;
- whether a disclosure mark is true. Anybody could write one to go round the proposal, so the review looks for the public
  advisory.

**A check that asks for a limit** plants a value right beyond it, beside any value far beyond it, and has a control on it: the limit itself is
right (XC-448). Software whose rule is only a little off passes a check that plants a hundred times too much. Where the specification gives
no number, the planted value leaves room for software that is right, and the control is what the stock software does.

## When you think a check is wrong

File it with the [false positive form](https://github.com/atsp-protocol/x402-conformance/issues/new?template=false-positive.yml). It gets a row in the
[false-positive register](FALSE-POSITIVES.md) that stays, and one of two outcomes:

- **a fix**: the check changes, and a regression test keeps the change;
- **a documented exception**: the check stays, and the row says why the behaviour is graded as it is.
