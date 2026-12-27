#!/bin/sh
# tools/quickstart.sh <framework>: from a clean checkout to a first conformance result for one framework quickstart.
#
#   sh tools/quickstart.sh express|hono|next|fastapi|flask|go
#
# It builds the probe if ts/dist is missing, installs the quickstart's pinned dependencies under examples/<framework>/,
# starts the quickstart on a free port behind the facilitator double, runs R0-R10 against its paid route and writes
# examples/<framework>/quickstart-result.json. It exits 0 only when the probe ran, every check passed and the whole
# run took under 300 s; it prints the elapsed seconds either way. Nothing leaves loopback.
set -eu
fw=${1:-}
case "$fw" in
  express|hono|next|fastapi|flask|go) ;;
  *) echo "usage: sh tools/quickstart.sh express|hono|next|fastapi|flask|go" >&2; exit 2 ;;
esac
root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"
t0=$(date +%s)
# The address the quickstart is paid at: yours when you set it. Otherwise one for tests, whose key anybody can have (it is
# sha256("x402-conformance: an address for tests")): this run settles on a double, so nothing is ever paid to it.
export PAY_TO_EVM="${PAY_TO_EVM:-0x789Df09f16803E86c01b6DF944eDB852504a1510}" PAY_TO_SOLANA="${PAY_TO_SOLANA:-2tTRG2oR3k7qkSNHqb7WjJAuFrKuL74ZAnodD6wtoz5N}"
say() { echo "quickstart $fw: $*"; }
if [ ! -f ts/dist/src/cli.js ]; then
  say "building the probe (ts/dist is missing)"
  (cd ts && npm ci --no-audit --no-fund --silent && npx tsc -p .)
fi
dir=examples/$fw
route=paid
case "$fw" in
  express|hono)
    say "npm ci in $dir"
    (cd "$dir" && npm ci --no-audit --no-fund --silent)
    start="node $dir/server.mjs" ;;
  next)
    say "npm ci in $dir"
    (cd "$dir" && npm ci --no-audit --no-fund --silent)
    route=api/paid
    start="cd $dir && npx next dev -H 127.0.0.1" ;;
  fastapi|flask)
    say "venv and pip install in $dir"
    python3 -m venv "$dir/.venv"
    "$dir/.venv/bin/pip" install -q --disable-pip-version-check -r "$dir/requirements.txt"
    start="$dir/.venv/bin/python $dir/server.py" ;;
  go)
    say "go build in $dir"
    (cd "$dir" && go build -o quickstart-server .)
    start="$dir/quickstart-server" ;;
esac
installed=$(( $(date +%s) - t0 ))
# Two free ports, for the quickstart and for the probe's facilitator double, picked only now and held together, so they
# differ. They lie below the range the system hands out by itself (32768 and up on Linux, 49152 on macOS): a port from
# that range could go to the double, which starts first and would then answer in the quickstart's place (a false R0).
ports=$(python3 -c '
import random, socket
held = []
for port in random.sample(range(22000, 32000), 200):
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", port))
    except OSError:
        continue
    held.append(s)
    if len(held) == 2:
        break
else:
    raise SystemExit("no two free ports between 22000 and 32000")
print(*(s.getsockname()[1] for s in held))')
port=${ports% *}
double=${ports#* }
range=$(cat /proc/sys/net/ipv4/ip_local_port_range 2>/dev/null | tr '\t' ' ')
say "installed in $installed s; probing http://127.0.0.1:$port/$route, facilitator double on $double (the system's own ports: ${range:-not read})"
out=$dir/quickstart-result.json
log=$dir/quickstart-probe.log
rc=0
node ts/dist/src/cli.js probe --resource "http://127.0.0.1:$port/$route" --port "$double" --start "export PORT=$port X402_OPEN_PAYMENTS=$root/$dir/open-payments.jsonl; $start" --out "$out" >"$log" 2>&1 || rc=$?
elapsed=$(( $(date +%s) - t0 ))
[ "$rc" = 0 ] || { say "the probe exited $rc; its last lines:"; tail -n 8 "$log"; }
# The result must exist, every check must have passed, and the run must have fit the budget.
python3 - "$out" "$rc" "$elapsed" "$fw" <<'EOF'
import json, sys
out, rc, elapsed, fw = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
try:
    d = json.load(open(out))
except Exception as e:  # noqa: BLE001  no result file is a failed quickstart
    print(f"quickstart {fw}: no result ({e}); probe exit {rc}; {elapsed} s")
    sys.exit(1)
results = d.get("results") or []
failed = [r.get("check", "?").split(" ")[0] for r in results if not r.get("pass")]
ran = len(results) >= 11
ok = rc == 0 and ran and not failed and elapsed < 300
print(f"quickstart {fw}: {'pass' if ok else 'FAIL'}: {len(results)} checks, failed {failed or 'none'}, probe exit {rc}, {elapsed} s"
      + ("" if elapsed < 300 else " (over the 300 s budget)") + ("" if ran else " (the probe did not run R0-R10)"))
sys.exit(0 if ok else 1)
EOF
