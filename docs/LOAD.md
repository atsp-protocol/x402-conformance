# How the hosted service behaves under load

Written by `python3 tools/load_page.py` from the records it links; don't edit it by hand. Every number stands in its record.

**What was measured.** Simulated agents that start together and walk the path a real agent takes on the hosted service:
read `llms.txt`, open the MCP connection, list the tools, ask for one explanation and run one check. The targets of those
checks are our own Range cases, which answer at once. Many of the answers come from the edge cache, and the column says how
many.

**What was not measured.** No throughput: the clients keep to a pace below the limit for one caller. No target that is slow,
dead or hostile. Not how long a full run waits for its turn, how long a new container takes to start under load, what the
service costs, or how it recovers when a container dies. No paid run was made. All requests of a run came from one machine,
and so from one address.

**No promise.** These are runs on our own hosts against our own targets, on one day each. They say nothing about your traffic,
and they are no service level.

| day (UTC) | clients | cache | target | requests | completed | p50 ms | p95 ms | p99 ms | busy | 5xx | from the cache | seconds | what the hosts ran | record |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-22 | 100 | allowed | the Range | 500 | 100 of 100 | 208.2 | 637.2 | 1,000.7 | 0% | 0% | 159 | 80.3 | `a4c0e4ff` | [live-20261222T113244Z.json](../evidence/agent-load/live-20261222T113244Z.json) |

The times are from a client's request to the end of its answer. "busy" is the share of answers that asked the client to come
back later, "5xx" the share of server errors. "not recorded" means that the record doesn't hold the value.
