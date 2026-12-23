# Deploying the hosted Range and MCP surface on Cloudflare (owner only)

Deploys run from the owner's logged-in machine, by the owner or on their word. No token is in any file of this
repository. Each section's heading says when it was last run.

## Preconditions
1. The Range (XC-275) and the hosted MCP surface (XC-274) are merged, each with its second read and CI green.
2. deploy/cloudflare/hosts.json holds the public addresses, custom domains on x402conformance.dev (the workers.dev
   names stay as a fallback), and deploy/cloudflare/range-worker/answers.json was generated for them
   (`python3 tools/range_worker.py --check` exits 0).
3. The MCP container needs a Workers Paid plan and Docker running locally at deploy time.

## 0. Once: log in, in your own shell (run by the owner, 20 Dec 2026)
    npx wrangler login

## Order
Deploy the MCP Worker (section 2) before the Range (section 1): the Range counts its hits in a class of the MCP Worker
(XC-315, `UsageStats` in stats.js), and a binding to a class that is not deployed yet is refused. The counters need no
token and no setting. `GET /stats` on the MCP host shows them. NOT RUN with the counters yet.

## 1. The Range (a plain Worker, static answers) (run by the owner, 20 Dec 2026)
    cd deploy/cloudflare/range-worker && npx wrangler deploy
    ../verify.sh "$(python3 -c "import json;print(json.load(open('../hosts.json'))['range_base'])")"

Expect `verify: 11/11 cases trip their named check`. P6 sends a header of about 27 KB: if the edge refuses it,
verify.sh shows P6 not tripped; then P6 is marked local-only before the Range is announced.

Run on 20 Dec 2026 from main af3351b1: Worker version 6eab2427-a51b-4d1c-af7d-479944ea394e at
https://x402conf-range.ledgerguard-global.workers.dev; `GET /range` 200; verify.sh against it: 11/11, P6's large header
included, so no case is local-only.

## 2. The hosted MCP surface (Containers) (first deployed 20 Dec 2026)
Live since 22 Dec 2026, 21:23 UTC: main f9401e91, Worker version e9af888d.
The paid tier (XC-281) is off unless you set its settings on the Worker; the Worker passes each one to the container
at start (mcp-container/src/index.js, PAID). Your settings, never committed: Base Sepolia only (Solana devnet stays
off until you give a devnet address, so no SVM line), the public address from hosts.json, and the price of one full
run in USDC atomic units (6 decimals: 100000 is 0.10 USDC). Each command asks for the value:

    cd deploy/cloudflare/mcp-container
    npx wrangler secret put X402_PAID_FACILITATOR    # https://x402.org/facilitator
    npx wrangler secret put X402_PAID_PUBLIC_BASE    # https://mcp.x402conformance.dev (hosts.json mcp_base)
    npx wrangler secret put X402_PAID_NETWORKS       # eip155:84532
    npx wrangler secret put X402_PAID_PAY_TO_EVM     # your Base Sepolia address
    npx wrangler secret put X402_PAID_AMOUNT         # 100000

Without X402_PAID_PUBLIC_BASE the container refuses to start; without X402_PAID_NETWORKS it defaults to both testnets
and refuses to start for want of a Solana address. To leave the paid tier off, set none of them.

Full runs wait in one queue (XC-291) at its defaults, 4 at once and 120 s at most before a caller is answered busy
(not charged); the Worker does not pass X402_FULL_RUN_CONCURRENCY or X402_FULL_RUN_MAX_WAIT_MS, so these are not set
from here. The front Worker waits 180 s for an answer. At most two of the four run against one target host (XC-341); the others against it wait in
the same queue, and checks of other targets go past them.

One admission for all containers (XC-357). Up to ten containers run, and each has a queue of its own, so "at most two
against one target host" and the arrival order held inside one container only. With the secret `COORDINATOR_SECRET` set,
every container asks one object of the front Worker (mcp-container/src/coordinator.mjs) before a run or a check starts:
at most two against one target host over all containers, at most each container's own four, whoever waits first is served
first. Set it once, before the deploy that brings it; it is random and nobody needs to know it:

    openssl rand -hex 32 | npx wrangler secret put COORDINATOR_SECRET

- The object holds the runs in progress and waiting in memory only, a target host as long as a run against it runs or
  waits. Nothing is written to its storage and no host is logged. Its address answers 404 without the secret.
- A container that dies gives its places back after 30 s. An object that restarts learns the runs in progress within 10 s,
  and until then may let more start than the caps allow.
- When the object cannot be reached, each container's own queue decides, as without the secret, and a log line that
  starts with `coordinator:` says so. For that time the caps hold in each container only: free checks can go two
  from each of up to ten containers against one target. A paid run does not start then (XC-358).
- Each run or check that is not answered from the edge costs two more requests to the Worker, and one more a second while it
  waits. To switch it off: `npx wrangler secret delete COORDINATOR_SECRET`, and containers started after that ask nobody.

What a paid request can cost its caller (XC-405, ts/mcp/src/charge.ts). It has 140 s from its arrival to the start of its
settlement, the verification and the wait included: the front's 180 s, less two calls to the facilitator of 15 s each
(the SDK asks twice when a settlement is still under way) and 10 s for the answer. A run that is not done by then is
stopped and not charged; nor is a caller who has left, as far as the server can see it. A settlement whose answer is lost is told as `unknown`, never as
failed and never with a new offer. The same payment sent again within ten minutes gets a code, and the code buys one
free run. Do not raise the front's wait or the facilitator's 15 s alone: a test holds the numbers together.

One payment, one run, in every container (XC-358, ts/mcp/src/shared-payments.ts). With `COORDINATOR_SECRET` set the same
object holds, for all containers, what each of them held by itself: a keyed hash of the payment, the id of its run, one word
and the code. Do not set the secret before the privacy page names these four (XC-410).

- A paid run takes its place in the queue first and its payment is verified then, so whoever cannot start before the
  deadline was asked for nothing. The deadline is the 140 s above, or the offer's `maxTimeoutSeconds` less 40 s when
  that is earlier.
- Before a settlement the container asks "may I settle now" and waits for the yes. Without a yes nothing is charged. From the yes on
  the payment counts as unknown, so a container that dies then leaves a payment that is settled again and never run
  again.
- When the object does not answer, a paid request is refused with 503 and that request charges nothing. Whether its payment
  was charged before is not known then, so the answer says `unknown` and asks for no second payment. Free checks go on.
- When the object restarts it has forgotten every payment. It hears of a run in progress within 10 s, and of a
  settlement under way within 2 s. A copy sent in that time can run beside the first, and as a rule only one of the two
  is allowed to settle; in those 2 s it can happen that both are. Then the chain takes the payment once, and nobody is
  charged twice. A payment settled before the restart is no longer known here: the facilitator says that it was used,
  and there is no code for it.
- Which rule holds is decided once, when a container starts, and is a line in its log that starts with `payments:`. A secret
  without `MCP_BASE` stops the start.

What stays:
- A caller who leaves, or a container that dies, while the settlement is under way can still be charged without an
  answer. The code is for that. Without the secret, a container that has restarted, or another one, knows nothing of the payment.
- After the ten minutes the payment is forgotten. A buyer whose outcome was never known can then be offered a new one.
- The server cannot know whether an answer arrived, so whoever paid can take the free run, needed or not.
- A caller who hangs up at Cloudflare's edge was not charged, in the one reading there is (22 Dec 2026, f9401e91, test
  money): the paid request went out at 21:25:29 UTC, the caller, a Node client over HTTP/1.1, was gone 5 s later, and when
  the payment ended at 21:30:29 the token's own contract had it unused. A run of that address takes about 15 s and by
  the code is charged when nobody sees the caller leave. NOT KNOWN is the reason: the reading shows the outcome, not that the server saw
  the caller go, and in Cloudflare's runtime on one machine (workerd) it did not. So such a caller may still be charged,
  and the code is for that.

`python3 tools/paid_front_image.py` shows it with the real image and the front's own code, on a network that reaches
nothing; exit 1 means that somebody was charged for nothing.

After a deploy the old container goes on answering for a minute or more. Before you read anything live, ask for something
that only the new version answers, until it does so several times in a row. On 22 Dec 2026 a made-up
`X402-FREE-RUN-CODE` on `GET /full-run` was still answered 402 by the old version three times, and then 403 by the new one.

Cold start (XC-356). An idle container stops, and the first caller after that starts it again. The front Worker holds that
caller, asks the server inside for `/healthz` until it answers (at most 30 s), and then forwards the request, once. The
answer carries `X-Container-Start-Ms`, the milliseconds it was held; an answer from a running container carries no such
header. A container that does not start in that time is a 503 with `Retry-After`. Every 429 and 503 says whether anything
ran, when to come back and an id (XC-360, ts/mcp/README.md); the id holds nothing of the caller and is written to no log. Right after a deploy the first call
meets a new container: `python3 tools/cold_start_probe.py --live --go` measures it, once. On 22 Dec 2026, at
c68ee97e: 200 in 1.87 s, held 1,610 ms, no retry; five warm calls in 0.13 to 0.15 s (evidence/cold-start/).

Unknown addresses (XC-384). A `GET` or `HEAD` for an address that neither the front nor the server has is answered 404 by the
front Worker and wakes no container. The front forwards those two methods only for the addresses in `FORWARDED` (front.mjs), which
a test holds to the server's own source: an address added to the server goes on that list too. A `GET` that asks for
`text/event-stream` is forwarded whatever its address, and so is every `POST`. After a deploy, one `GET` for an address nobody has is
made and recorded in `evidence/hosted-404/`.

Volume (XC-313, XC-361). A burst waits before anybody is refused, and past the limits below a caller is refused and told
so. Fixed answers come from the edge and reach no container: a Range answer is kept for 300 s, a cached answer of the
MCP host for 60 s. The front Worker spreads the other requests over up to 10 containers (`max_instances`), one more for
every 8 in progress. In each container 4 checks of a URL, the paid assessment included, run at once, and at most 2 of
them against one target host; the others wait in arrival order, 120 s at the longest.

A caller is refused in these ways, and in no other for volume:

- **Busy.** A check that waited 120 s for its turn is not run. `/check` and `/full-run` answer `503` with `Retry-After`,
  the MCP tools an error that says `busy`; a paid one is told that it was not charged. A paid run that got
  its turn late and is not done within its whole time is stopped: `504`, not charged.
- **Too many requests.** One client past 600 requests a minute is answered `429` with `Retry-After`, and so is everybody
  past 6000 requests a minute to the whole service (XC-359). The GET stream an MCP client opens has a count of its own.
  With `COORDINATOR_SECRET` set the front Worker asks the coordinator before it routes a request, and a limited one
  reaches no container. The counts are in memory only, under a hash whose key is new at every start, for one minute.
  What a caller is refused past its own limit takes nothing from the others. An `IPv6` caller is its network, the first
  64 bits. Whoever has ten `IPv4` addresses, or ten such networks, can still use up the service's limit alone, and then
  everybody is refused until the minute ends. To switch the ceiling off, delete `COORDINATOR_SECRET`: containers started
  after that ask nobody, and the one admission (XC-357) goes off with it. Without the secret, or when the coordinator
  does not answer within 1 s, each container counts for itself as before, and nobody for the service. What the edge
  answers from its cache is not counted. Each request that is not costs one more call, to the coordinator's object.
- **No container.** A request that meets a container which does not start within 30 s, fails, or has not answered after
  180 s, is answered `503` with `Retry-After`.

Every `429` limit is a line that starts with `limited:`, once a minute for a caller, with no address and no URL: in the front
Worker's log, or in the container's when that one decided. An idle
container stops, and Cloudflare bills a container only while it runs. When the log shows `slow queue:` lines (a run waited
10 s or more), give each container a larger size: add `"instance_type": "basic"` (then `"standard-1"`) beside
`max_instances` and deploy again. Larger sizes cost more while they run:
https://developers.cloudflare.com/containers/pricing/

Sign-in (XC-309) is off unless you set its settings; anonymous read-only access is the default either way. Some
remote stores need sign-in. To turn it on, create a GitHub OAuth app (GitHub, Settings, Developer settings, OAuth
Apps, New): homepage the project site, Authorization callback URL `<mcp_base>/oauth/callback`, no scopes needed.
Then set its id and secret, a signing key and the two variables (each command asks for the value):

    npx wrangler secret put OAUTH_GITHUB_CLIENT_ID      # the OAuth app's client id
    npx wrangler secret put OAUTH_GITHUB_CLIENT_SECRET  # the OAuth app's client secret
    npx wrangler secret put OAUTH_SIGNING_KEY           # 32 random bytes or more, e.g. openssl rand -base64 48
    npx wrangler secret put OAUTH_ISSUER                # the public base, hosts.json mcp_base
    npx wrangler secret put OAUTH_REDIRECT_ALLOW        # the exact redirect URIs the stores give, space-separated

The surface then answers `/.well-known/oauth-authorization-server` (RFC 8414) and
`/.well-known/oauth-protected-resource` (RFC 9728), registers clients at `/register` (RFC 7591, public clients only,
redirect URIs from the allow-list, exact match), and signs in at `/authorize` with PKCE S256 only, scope `read`.
Nothing is stored: client ids, codes and tokens are signed with OAUTH_SIGNING_KEY and expire (codes in 60 s, tokens
in an hour); the GitHub token is used once to read the login and id and dropped. Changing the signing key signs every
client out. Setting some of the five but not all makes the container refuse to start.

The payment monitor's receiver (XC-401, [docs/MONITOR.md](../../docs/MONITOR.md)) is off: `/monitor` answers `404` and nothing is kept.
It is switched on by the owner alone, and only when the privacy page that says what it keeps is on `main` and on the project site:

    printf on | npx wrangler secret put MONITOR_RECEIVER

- Any other value leaves it off. To stop it: `npx wrangler secret delete MONITOR_RECEIVER`. What is kept then goes when it is 35
  days old. Until then its holder can't delete it with the key, which the privacy page promises: once somebody uses the receiver,
  switch it off for a fault and not for good.
- `MONITOR_REPORTS_PER_MINUTE` (60, for one id) and `MONITOR_NEW_IDS_PER_DAY` (500, for everybody together) stand in
  `wrangler.jsonc`. Together they hold the cost: a report is two or three requests to a Durable Object and one row written.
- Each id has a Durable Object of its own, which deletes an hour when it is 35 days old and itself after the last one. No container
  starts for any of it, and it logs nothing.

Then write the commit into the image's sources, so that each report of the hosted check names it, and deploy. The first
command refuses a tree with uncommitted changes:

    (cd ../../.. && python3 tools/source_commit.py)
    npx wrangler deploy
    npx wrangler containers list
    curl -fsS "$(python3 -c "import json;print(json.load(open('../hosts.json'))['mcp_base'])")/healthz"

    curl -fsS "$(python3 -c "import json;print(json.load(open('../hosts.json'))['mcp_base'])")/stats"

`/stats` answers the usage counters as JSON, all 0 on the first deploy.

`/healthz` is answered by the front Worker itself, without waiting for the container, so it stays a
`200 ok` even while the container is cold or failed; `/mcp` is the one that needs the container, and answers
`503` with `Retry-After` when it cannot start in time.

Cloudflare says to wait several minutes after the first deploy before container requests succeed.

## Undo
    npx wrangler delete --name x402conf-range
    npx wrangler delete --name x402conf-mcp
