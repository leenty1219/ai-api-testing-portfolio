# BUG-01 — A malformed JSON body terminates the whole server process

| Field | Value |
|---|---|
| ID | BUG-01 |
| Severity | **Critical** (P0) |
| Type | Availability / input validation — single-request DoS |
| Component | `server/mock-llm-server.mjs` → `handleCompletions()`: `JSON.parse` and the `messages` check run unguarded inside the `req.on('end')` callback |
| Repro rate | 100% (3/3) |
| Environment | macOS 27.0.1 · Node v26.8.1 · SUT on `127.0.0.1:8787` (`TICK_MS=25`) · client: Python 3.8.10 stdlib `http.client` |
| Found by | `tests/test_llm_api.py` TC-12 / TC-13 |
| Repro | `tests/repro/bug01_malformed_json_crashes.py` → `evidence/repro/bug01_malformed_json_crashes.log` |

## Steps to reproduce

1. `node server/mock-llm-server.mjs`
2. Open a normal stream (stands in for another user in-flight):
   `POST /v1/chat/completions` `{"stream":true,"messages":[{"role":"user","content":"a perfectly good long generation"}]}`
3. Send a truncated JSON body from another connection:
   `POST /v1/chat/completions` with body `{"messages": [`
4. Poll `GET /healthz`.

## Actual

```
HTTP result: status=None error='RemoteDisconnected: Remote end closed connection without response'
SUT alive: False  exit code: 1
stderr:
  SyntaxError: Unexpected end of JSON input
      at JSON.parse (<anonymous>)
      at handleCompletions (…/mock-llm-server.mjs:218:21)
      at IncomingMessage.<anonymous> (…/mock-llm-server.mjs:248:7)
  Node.js v26.8.1
```

The connection is reset with no response; the process exits; the in-flight stream above dies with it. TC-13 (valid JSON, wrong shape: `{"messages":"not-an-array"}`) takes the same path. The suite had to restart the SUT twice to finish the run (`sut_restarts=2`).

## Expected

- 4xx (400/422) with a stable JSON error envelope, e.g. `{"error":{"type":"invalid_request_error","message":"body is not valid JSON"}}`
- No stack trace in the response
- Process survives; other in-flight requests unaffected

## Impact

- **Any unauthenticated client can kill the instance with one ~16-byte request**, taking every concurrent stream with it.
- Behind a load balancer the attacker can rotate replicas and sustain 5xx; logs show only a process exit, with no request-level record, so triage is expensive.
- Effectively zero-cost DoS.

## Evidence

`evidence/repro/bug01_malformed_json_crashes.log` (stack + exit code) · `evidence/run-20261129/results.json` → TC-12, TC-13 (`SUT exited rc=1`) · `evidence/run-20261129/sut-run1..3.log`

## Suggested fix

1. Wrap parse + schema validation; map every failure to a 4xx JSON envelope (use a schema validator instead of hand-written `if`s).
2. Add a last-resort `process.on('uncaughtException'|'unhandledRejection')` that logs structurally and exits gracefully — never silently.
3. Regression: TC-12/13 in CI, asserting 4xx + `alive=True` + no `at Object.` / `node:internal` in the body.
