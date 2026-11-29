# BUG-03 — No idle/total timeout: a stalled upstream hangs the connection forever

| Field | Value |
|---|---|
| ID | BUG-03 |
| Severity | **High** (P0) |
| Type | Reliability / timeout control / resource leak |
| Component | `server/mock-llm-server.mjs` → `streamCompletion()`: after the model stops emitting, it neither writes an error frame nor calls `res.end()` / `res.destroy()` |
| Repro rate | 100% (every `STALL` prompt) |
| Environment | macOS 27.0.1 · Node v26.8.1 · client timeout set to 45s to separate "server closed" from "client gave up" |
| Found by | `tests/test_llm_api.py` TC-10 |
| Repro | `tests/repro/bug03_no_idle_timeout.py` → `evidence/repro/bug03_no_idle_timeout.log` |

## Steps to reproduce

1. Start the SUT.
2. Send a streaming request whose prompt contains `STALL` (simulates a wedged upstream that stops producing tokens):
   `POST /v1/chat/completions` `{"stream":true,"messages":[{"role":"user","content":"STALL please"}]}`
3. Wait 45s without a short client timeout; meanwhile read `GET /metrics` from another connection.

## Actual

```
client aborted after 45.0s (timeout: timed out)
frames received: 0
server-side metrics while client is gone: active_streams=1 requests_total=3
```

After two frames the server stops emitting and **never closes the connection**; it stays open until the client times out. `/metrics` still counts the stream as active.

## Expected

- An idle timeout (15–30s without a token ⇒ upstream wedged) that closes the SSE stream with an explicit error frame (`finish_reason:"error"` or `event: error`), then `res.end()`;
- 504 for non-streaming requests;
- `active_streams` back to 0 after the timeout.

## Impact

- Every hung connection pins a socket and a generation context. With keep-alive and mobile clients this accumulates silently — zombies never release, and the failure eventually shows up as "new users cannot connect" rather than as an error.
- The client cannot distinguish "still generating" from "dead", so it only recovers via its own timeout; the user stares at a spinner.
- No log line: the process is healthy, so monitoring is blind to it.

## Evidence

`evidence/repro/bug03_no_idle_timeout.log` (45s hang + metrics snapshot) · `evidence/run-20261129/results.json` → TC-10 (`client had to abort after 35.0s: timeout: timed out`)

## Suggested fix

1. One watchdog per stream: reset on every token; on expiry `res.end()` / `destroy()` and log `event=upstream_idle_timeout`.
2. Add a wall-clock cap so slow-drip streams (one token per 20s) cannot dodge the idle timer.
3. Emit an `event: error` frame so clients can show "generation interrupted, retry".
4. Regression: TC-10 asserts the server closes first, in < 30s, and `active_streams` returns to 0.
