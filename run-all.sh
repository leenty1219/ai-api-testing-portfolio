#!/usr/bin/env bash
# Re-run the whole sample. Everything here is real execution: the suite manages
# the SUT process, restarts it after the crash reproductions, and archives logs.
#
#   ./run-all.sh              # default port 8787
#   PORT=9100 ./run-all.sh
set -u
cd "$(dirname "$0")"

PORT="${PORT:-8787}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="evidence/run-$STAMP"
mkdir -p "$OUT"

echo "== 0/3 environment"
node -v || { echo "node not found"; exit 2; }
python3 -V
echo "   out dir: $OUT"

echo
echo "== 1/3 functional + resilience suite (16 cases)"
python3 tests/test_llm_api.py \
  --server-cmd "PORT=$PORT node server/mock-llm-server.mjs" \
  --out-dir "$OUT" 2>&1 | tee "$OUT/console.log"
SUITE_RC=${PIPESTATUS[0]}

echo
echo "== 2/3 output-quality probes (7 probes)"
PORT="$PORT" node server/mock-llm-server.mjs > "$OUT/sut-quality.log" 2>&1 &
QPID=$!
for _ in $(seq 1 40); do curl -sf "http://127.0.0.1:$PORT/healthz" >/dev/null 2>&1 && break; sleep 0.25; done
mkdir -p "$OUT/quality"
python3 tests/quality_eval.py --base-url "http://127.0.0.1:$PORT" \
  --out "$OUT/quality/quality-results.json" 2>&1 | tee "$OUT/quality/quality-run.log"
QUAL_RC=${PIPESTATUS[0]}
kill "$QPID" 2>/dev/null; wait "$QPID" 2>/dev/null

echo
echo "== 3/3 bug reproductions (each starts its own SUT)"
mkdir -p "$OUT/repro"
for f in tests/repro/bug0*.py; do
  name="$(basename "$f" .py)"
  echo "--- $name"
  ( cd tests/repro && python3 "$(basename "$f")" ) 2>&1 | tee "$OUT/repro/$name.log" | tail -6
done

echo
echo "== summary"
echo "   suite exit=$SUITE_RC (1 = failures present, expected for this SUT)"
echo "   quality exit=$QUAL_RC (1 = failures present, expected for the stub model)"
echo "   artifacts: $OUT"
python3 - "$OUT/results.json" <<'PY' 2>/dev/null || true
import json, sys
r = json.load(open(sys.argv[1]))
cases = r["runs"][0]["cases"]
bad = [c for c in cases if c["status"] != "PASS"]
print("   cases=%d pass=%d fail=%d sut_restarts=%s" % (
    len(cases), len(cases) - len(bad), len(bad), r.get("sut_restarts")))
for c in bad:
    print("     %-6s %-4s %s" % (c["case"], c.get("severity", ""), c["title"]))
PY
