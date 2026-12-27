# x402-conformance-mcp

x402 conformance and safety checks as tools, for MCP clients (Claude, Cursor, VS Code, Windsurf and others), the Vercel
AI SDK and LangChain. It's a thin entry point into the open
[x402-conformance](https://github.com/atsp-protocol/x402-conformance) suite: the same checks and check IDs as
the CLI, the GitHub Action and the test matchers, and the full `x402-conformance.report/1` report. It never pays or
touches mainnet; its probes sign test payments with a throwaway key that holds nothing.

<!-- mcp-name: io.github.atsp-protocol/x402-conformance -->

## MCP

```json
{ "mcpServers": { "x402-conformance": { "command": "npx", "args": ["-y", "x402-conformance-mcp"] } } }
```

The same server runs from the Docker image, which starts it on stdio when given no arguments:
`{ "mcpServers": { "x402-conformance": { "command": "docker", "args": ["run", "-i", "--rm", "ghcr.io/atsp-protocol/x402-conformance:2"] } } }`.
`npx -y x402-conformance-mcp --version` prints the version, and `--help` prints the client config and a link to docs/USING.md.

| tool | arguments | what it does |
|---|---|---|
| `x402_check_payment_required` | `url`, http or https | one unpaid GET to a paid URL; checks its 402 answer (P1-P7) |
| `x402_demo` | `fault`, optional: `none` or `serve_on_any_settle` | P1-P7 and R0-R10 against a built-in demo server, no wallet or setup; `fault: serve_on_any_settle` shows a failure |
| `x402_start_facilitator_double` | `port`, optional; 0 or omitted picks a free one | starts the facilitator double on loopback; point your server at its URL |
| `x402_probe_resource_server` | `resource_url` on loopback; `network`, optional: `auto`, `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1` or `eip155:84532` | R0-R10 against your server on loopback: no content on a timeout, a broken answer, `settlement_pending`, a failure or a duplicate. Start the double first |
| `x402_stop_facilitator_double` | none | stops the double |
| `x402_explain_check` | `id`, for example `R3`, `P5` or `R11a` | what a check tests and how to fix a failure, from docs/FIXES.md |
| `x402_share_case` | `report` from another x402 tool; optional `framework`, `sdk`, `sdk_version`, `network` | an anonymised corpus case and a pre-filled issue link; nothing is sent, the user decides |
| `x402_adoption_plan` | `path`, optional: `ci` (the default) or `listing` | the adoption plan for that path: its steps, every placeholder with its rule, the files to write, what only the user may do, and the stop rules. It returns the plan and does nothing else: no request, no write, no consent recorded |
| `x402_adopt` | none | the adoption plan (agent/adopt.json) once the user has asked to adopt; with no recorded request it asks the user through the client (MCP elicitation) first. It never lists a project: the first pull request adds a CI check only, and a listing is the user's own merge of a second one |
| `x402_full_run` | `url`, http or https; `facilitator`, optional (`operator_permission` is accepted and unlocks nothing) | hosted surface only, when its paid tier is on: the Full External Assessment of one URL, read-only: P1-P7, P11-P13 and P15 from one unpaid GET, plus one GET per origin for its [permission record](#hosted-permission-record); with that record, R16a (an unpaid HEAD), R24 (malformed payment headers) and, for a facilitator, D1 (its discovery endpoints). Local or self-hosted runs cover the rest of the suite. Paid through x402 on testnets only, free inside a project's free-run window; it never pays the target |

### Hosted, without MCP

`GET https://mcp.x402conformance.dev/check?url=<paid URL>` answers the report `x402_check_payment_required` gives, as
JSON, free. Percent-encode the URL. [openapi.json](https://mcp.x402conformance.dev/openapi.json) describes every hosted
HTTP route.

### When the hosted server refuses

A 429 (more than 600 requests a minute from one address, or 6,000 to the whole service) and a 503 (no slot came free, the service is starting, or it did not
answer) carry the same facts in the JSON body and as headers. On a JSON-RPC answer they are in `error.data` too, and on a tool's
"busy" result in `_meta["x402-conformance/refusal"]`.

| field | header | meaning |
|---|---|---|
| `ran` | `X-Ran` | `false`: nothing ran. `null` (`unknown`): the request was passed on and no answer came back, so it is not known |
| `not_done` | | what did not happen, in words; for a paid request also that nothing was charged |
| `retry_after_s` | `Retry-After` | when to come back |
| `request_id` | `X-Request-Id` | an id to quote. Send your own, 32 hexadecimal digits in lower case, and it is used |

### When a paid run is not served

`x402_full_run` and `GET /full-run` take one payment for one run. An answer that is no run carries these fields, in the
JSON body of the route and in `_meta["x402-conformance/payment-state"]` of the tool:

| field | meaning |
|---|---|
| `state` | `not_charged`, `running`, `settled` or `unknown` |
| `transaction` | the transaction, when the facilitator just named one; else null |
| `retry_same_payment`, `retry_after_s` | send the same payment again, and when |
| `code`, `valid_until` | a code for one free run, and how long it is good |

- `not_charged`: no money moved. That is also the answer when the address you named gave no answer to the first request: a
  timeout, a refused connection, a name that doesn't resolve. Nothing was graded and nothing was charged. Your payment isn't
  used. It ends by itself at its `validBefore`, or with its blockhash on Solana, and until then you can send it again, for this
  address or another one. Any HTTP status is an answer: the run is made and charged, and it costs the same when it fails.
- `unknown`: the facilitator's answer was lost or the settlement is still under way. Do not make a second payment. Look at
  the transaction or your balance, and send the same payment again.
- `settled`: the payment was charged. If the result did not reach you, send the same payment again within ten minutes: it
  is refused with a `code`. Send the code instead of a payment, in the header `X402-FREE-RUN-CODE` or as
  `_meta["x402-conformance/free-run-code"]`, for one free run of any URL.
  The server keeps no transaction. To find it: on an EVM network look for the nonce of your own authorization at the token's
  contract, on Solana for the transaction you signed.
- The answer to a payment that was sent before can carry `run_id`: the `X-Request-Id` of the request whose run it belongs to.
  Every answer of the server carries that header.
- What stays: if you leave, or the container dies, while the settlement is under way, you can be charged without an answer.
  The code is for that, but a container that has restarted, or another one, knows nothing of your payment, and after ten
  minutes it is forgotten. The server cannot know whether an answer arrived, so whoever paid can take the free run. A caller
  who has left is not charged as far as the server can see it. Whether it always sees one who
  hangs up at Cloudflare's edge is not known; the one who did in a trial with test money, on 22 Dec 2026, was not charged.

### Hosted permission record

The hosted service sends a target only unpaid GETs: one to the paid URL and one for the file below, which its operator
will see in the logs whether or not the file exists. To let it also run R16a, R24 or D1, the target's operator serves
this file at `https://<your-origin>/.well-known/x402-conformance-permission.json` (for D1, on the facilitator's origin):

```json
{
 "origin": "https://api.example.com",
 "checks": { "R16a": ["HEAD"], "R24": ["GET"], "D1": ["GET"] },
 "purpose": "x402 conformance assessment",
 "expires": "2027-01-31T00:00:00Z",
 "authorised_by": "Example Ltd, operations"
}
```

Name only the checks you allow. A record for another origin, an expired one, or one naming another method unlocks
nothing, and the check is reported as not run with the reason. The report carries the record's URL and SHA-256 for
every check it unlocked.

Try asking: "Run the x402 demo", "Check the 402 answer at http://127.0.0.1:4020/paid", or "Start the facilitator
double, I'll point my server at it, then probe http://127.0.0.1:4020/paid".

## Vercel AI SDK

```ts
import { generateText } from "ai";
import { x402ConformanceTools } from "x402-conformance-mcp/ai-sdk";

await generateText({ model, tools: x402ConformanceTools(), prompt: "Is the 402 answer at https://api.example.com/paid valid x402?" });
```

## LangChain and LangGraph

```ts
import { createReactAgent } from "@langchain/langgraph/prebuilt";
import { x402ConformanceTools } from "x402-conformance-mcp/langchain";

const agent = createReactAgent({ llm, tools: x402ConformanceTools() });
```

The AI SDK and LangChain adapters give an agent the four read-only tools (check, demo, explain, share). The double and
probe tools stay in MCP, where a person is driving. The adapters need `ai` 5.0.0 or later, or `@langchain/core` 0.3.0
or later, installed next to them; both are optional peer dependencies.

## The corpus

A failing report can become an anonymised case in the public
[corpus of recorded x402 failures](https://github.com/atsp-protocol/x402-conformance/tree/main/corpus).
`x402_share_case` prepares it and returns the link; the user reviews it and submits it, or doesn't. A report with a warning in it names each in `warnings`, first in the report: tell the user, though a warning fails nothing. Every report names
the entry point that produced it (`via: mcp`, `ai-sdk` or `langchain`) in the report and the User-Agent; there's no
other identifier and no telemetry.

Apache-2.0. Ryan Gillespie / Optitransfer.
