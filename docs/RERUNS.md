# Reruns on new releases: the owner-go queue

When a project I have run the suite against and sent a report to publishes a new release, `tools/release_watch.py`
(task XC-167) puts that release in a queue. Nothing in the queue runs or sends anything by itself. Each day or week I
go through the queue with the team. A rerun happens only for an entry I have approved, and a new report or email
follows only from that rerun.

## What the watch does and does not do

- It asks only the public registries, `registry.npmjs.org`, `pypi.org` and `api.github.com`, over https, through one
  `fetch` function. That function refuses any other host, any `http://` URL, an IP address, a port and a
  `user@host` URL before it makes a request, and it follows no redirect. A watchlist that names any such feed is
  refused as a whole before the first request.
- It never contacts a project's own host, runs no check, sends no mail and posts no bus line.
- It writes only under `--queue` and to the `--digest` file.

## The watchlist (private, never committed)

The list of reported projects stays private, so no watchlist is in this repository. Pass it with `--watchlist FILE`:

```json
{
  "projects": [
    {
      "project": "example-server",
      "last_tested": "1.2.0",
      "report_date": "2026-12-01",
      "feeds": [
        {"type": "npm", "name": "example-server"},
        {"type": "pypi", "name": "example-server"},
        {"type": "github-releases", "name": "example-org/example-server"},
        {"type": "github-tags", "name": "example-org/example-server"}
      ]
    }
  ]
}
```

- `last_tested` is the version the report covered.
- `report_date` is the day the report was sent. The free period ends six months later. You can set
  `free_period_end` (YYYY-MM-DD) to change that.
- A feed can also give a `url` in place of a `name`. The URL has to pass the same host rule.

Only release versions count, such as `1.4.0` or `v1.4.0`. Drafts and pre-releases (`2.0.0-rc.1`) are skipped.

## The owner's queue session

```sh
python3 tools/release_watch.py watch --watchlist ~/private/watchlist.json --queue ~/private/rerun-queue --digest ~/private/rerun-digest.md
python3 tools/matrix_withdraw.py --due --results DIR
```

1. `release_watch.py watch` writes one JSON entry per project into the queue and a markdown digest of everything
   still open.
2. `python3 tools/matrix_withdraw.py --due --results DIR` (task XC-165) runs in the same session. It lists each
   listed row whose latest run did not pass and exits 1 when one is 14 days old or more; it writes nothing. I then
   withdraw that row with `--slug S --report REF` once the project has its private report, within the 14 days
   [MATRIX.md](MATRIX.md) promises.
3. For each entry I agree to rerun:
   `python3 tools/release_watch.py approve --entry ~/private/rerun-queue/example-server.json --by OWNER_LOGIN`.
   approve refuses an entry whose free period has ended, by today's date, even if no watch has marked it expired yet.
4. The team runs the suite under the usual run rules and writes the report. Then:
   `python3 tools/release_watch.py done --entry FILE --report REF`.

## Entry states

| State | Set by | Meaning |
|---|---|---|
| `awaiting-owner-go` | `watch` | A release newer than the version last tested. A still newer release replaces its version. |
| `approved` | `approve --by` | The owner said go. The approver and the time are recorded, and `watch` leaves the entry alone. |
| `done` | `done --report` | The rerun is reported. A later release moves this record to `queue/done/` and queues the new one. |
| `expired: free period ended DATE` | `watch` | Found after the free period. `approve` refuses it. |
| `renewal-reminder` | `watch` | Written once, five months after the report. It cannot be approved. |

These are the only state changes. A version already tested, or already in a `done` entry, is never queued again.
`--facts FILE`, which maps each URL to its answer, replaces the registry calls in tests. `--today YYYY-MM-DD` sets the
date.
