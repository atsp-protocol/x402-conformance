#!/usr/bin/env bash
# verify.sh BASE: every Range case at BASE/range/<id> trips the check it names.
#   ./verify.sh https://x402conf-range.<your-subdomain>.workers.dev
# Needs the x402conf CLI (pip install x402-conformance). Reads GET BASE/range, runs `x402conf resource` (P cases) or
# `x402conf live` (S cases) against each hosted case, and passes only when that case's own check fails. Exit 0 only
# when every case does.
set -u
BASE="${1:?usage: verify.sh BASE_URL}"
BASE="${BASE%/}"
command -v x402conf >/dev/null || { echo "verify: x402conf not on PATH (pip install x402-conformance)"; exit 2; }
INDEX="$(curl -fsS "$BASE/range")" || { echo "verify: GET $BASE/range failed"; exit 2; }
# every URL the live index hands out must be on BASE itself: a wrong or unset host in the answer table fails here
off="$(printf '%s' "$INDEX" | python3 -c 'import json,sys; b=sys.argv[1]; d=json.load(sys.stdin); print(sum(1 for c in d["cases"] if not c["url"].startswith(b + "/range/")) + (d.get("base") != b))' "$BASE")"
[ "$off" = "0" ] || { echo "verify: the index at $BASE/range names $off URL(s) not on $BASE: regenerate answers.json for this host"; exit 1; }
bad=0; n=0
while IFS=$'\t' read -r id kind; do
  n=$((n+1))
  mode=resource; [ "$kind" = "s" ] && mode=live
  out="$(x402conf "$mode" "$BASE/range/$id" 2>/dev/null)"
  verdict="$(printf '%s' "$out" | python3 -c '
import json, sys
cid = sys.argv[1]
t = sys.stdin.read()
try:
    doc, _ = json.JSONDecoder().raw_decode(t[t.index("{"):])
except ValueError:
    print("no-results"); sys.exit()
def walk(o):
    if isinstance(o, dict):
        if "check" in o and "pass" in o:
            yield o
        for v in o.values():
            yield from walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk(v)
mine = [c for c in walk(doc) if str(c["check"]).split(" ")[0] == cid]
print("tripped" if mine and all(c["pass"] is False for c in mine) else ("not-run" if not mine else "NOT-TRIPPED"))
' "$id")"
  printf '%-4s %-8s %s\n' "$id" "$mode" "$verdict"
  [ "$verdict" = "tripped" ] || bad=$((bad+1))
done < <(printf '%s' "$INDEX" | python3 -c 'import json,sys; [print(c["id"]+"\t"+c["kind"]) for c in json.load(sys.stdin)["cases"]]')
echo "verify: $((n-bad))/$n cases trip their named check"
[ "$n" -gt 0 ] && [ "$bad" -eq 0 ]
