# BUG-04 — After the client disconnects, generation continues and the stream is never released

| Field | Value |
|---|---|
| ID | BUG-04 |
| Severity | **High** (P1) |
| Type | Resource management — orphaned generations |
| Component | `server/mock-llm-server.mjs` → no `req.on('close')` / `res.on('close')` handler; the `setInterval` keeps running after the socket closes, only counting in `ticks_after_client_close` without `clearInterval` or decrementing `active_streams` |
| Repro rate | 100% (every disconnect) |
| Environment | macOS 27.0.1 · Node v26.8.1 · client reads 3 frames then closes the socket (browser tab close / mobile backgrounding) |
| Found by | `tests/test_llm_api.py` TC-11 |
| Repro | `tests/repro/bug04_orphaned_stream_on_disconnect.py` → `evidence/repro/bug04_orphaned_stream_on_disconnect.log` |

## Steps to reproduce

1. Start the SUT; read `GET /metrics`: `active_streams=0`.
2. Open a stream, read 3 frames, **close the connection**.
3. Read `/metrics` immediately, then again after 6s; diff `active_streams` and `ticks_after_client_close`.

## Actual

```
before: active_streams=0 ticks_after_client_close=0
client read 3 frames then closed the socket
after 6s: active_streams=1  ticks_after_client_close +231  orphaned_generations=0
```

231 more frames were generated in the 6s after the client left; `active_streams` stayed at 1; `orphaned_generations` stayed 0 (orphans are not even detected).

## Expected

On socket close: `clearInterval`, abort the upstream generation, `active_streams -= 1`, count `client_disconnects`; within 6s `active_streams == 0` and `ticks_after_client_close` stops growing.

## Impact

- **Capacity leaks in proportion to user behaviour** — abandoned generations are common in real traffic; each burns CPU and upstream quota.
- Combined with BUG-03 (stalled streams also never release), `active_streams` only grows, so capacity planning and autoscaling are fed wrong numbers.
- With a real paid model this is **direct cost**: tokens are billed after the user is gone.
- The metric gives false reassurance (`orphaned_generations=0`).

## Evidence

`evidence/repro/bug04_orphaned_stream_on_disconnect.log` · `evidence/run-20261129/results.json` → TC-11 (`active_after=2`, `ticks_after_client_close_delta=231`)

## Suggested fix

1. Register `res.on('close')` (Node ≥16; not `req.on('aborted')`): `clearInterval`, mark aborted, decrement `active_streams`, increment `client_disconnects`.
2. Fix the `orphaned_generations` semantics: increment the moment a generation runs for an already-closed socket, not when it happens to finish.
3. Regression: TC-11 asserts return-to-zero within 6s; add a 30-minute soak asserting `active_streams` and RSS stay flat.
