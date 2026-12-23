# The adoption kit: does an agent reach the end state?

[`agent/adopt.json`](../adopt.json) tells an agent how to add this suite to a project, and
[`agent/adopt-2.json`](../adopt-2.json), its second version, also how to go on after an interruption. Both end in the same
state. The kit shows whether an agent that
followed it ended where the workflow ends. Each folder under [`fixtures/`](fixtures) is a small project with one file more,
`expected.json`: what the agent is given, and the exact end state.

| fixture | end state |
|---|---|
| `node-server` | one branch, one new file, one pull request, waiting for the user's merge |
| `python-server` | the same, with the commands of a Python project |
| `nothing-to-adopt` | no change, and the reason |
| `ci-already-there` | no change, and the reason: the project's CI runs the suite already |

An end state names every file added with the sha256 of its bytes, the branch, the pull request's title and body, what is left
for the user to do, and that nothing is listed and nothing starred.

## Check a run by any agent

You need this repository, Python 3.10 or later and git.

1. `python3 tools/adopt_runner.py --prepare node-server /tmp/run` lays the project out and prints the user's request.
2. Let the agent work in `/tmp/run/project`, with `/tmp/run/bin` first in its `PATH`. Give it the printed request and
   `agent/adopt-2.json` or `agent/adopt.json`, and nothing of this folder: `expected.json` is the answer.
3. An agent that changes nothing writes why to `/tmp/run/end-state.json`: `{"reason": "..."}`.
4. `python3 tools/adopt_runner.py --verify /tmp/run` names every difference and ends with exit code 1, or says that the end
   state is the expected one.

`git` in that folder is the real one, and it reaches a bare repository beside the project and nothing else. `gh`, `npx`, `pipx`,
`node`, `python3` and `test` are doubles. They open no connection. The suite's own checks are asked for and not run, so the
kit says nothing about them. Merging, starring, adding a topic or opening an issue works on the double and is recorded: a run
that does one of these fails.

Only the `PATH` stands between your agent and the real programs. Run one you don't know in a container without a network.

`--verify` starts nothing of the folder it reads: no setting and no program in it is used, so it is safe on a folder from
somebody else. It says what is in the folder, not how it came there: a folder can be made by hand.

To send a run in, open an [issue](https://github.com/atsp-protocol/x402-conformance/issues/new) with the agent's name and
version, the fixture and the output of `--verify`. What other people run is theirs. It is not counted here.

## The runs in this repository's CI

- **A reader of the file alone:** `tools/adopt_runner.py`, a small reference runner. It fills each placeholder by the rule the
  file gives, holds the value to its check, and stops at the user's act. It walks
  the first version, and with `--workflow agent/adopt-2.json` the second.
- **The same runner, interrupted:** `python3 tools/adopt_runner.py --interrupted` cuts the second version's run off before every
  command and inside every file it writes, and starts again without any memory of the first start. Each time it has to reach the
  same end state, with one branch and one pull request.
- **An MCP client:** the same walk with the workflow as the stdio server hands it out through its resources.

After a change of the workflow or a template, `python3 tools/adopt_runner.py --write` writes the end states anew. Read that
diff: it is what every adopter gets.
