# BUG-02 — Concurrent streams share one generation cursor, leaking content across requests

| Field | Value |
|---|---|
| ID | BUG-02 |
| Severity | **Critical** (P0) |
| Type | Data integrity / tenant isolation — cross-request content leak |
| Component | `server/mock-llm-server.mjs` → module-level `let cursor = {id,text,pos}`; `streamCompletion()` slices every frame from that shared cursor |
| Repro rate | 100% (8/8 parallel requests wrong) |
| Environment | macOS 27.0.1 · Node v26.8.1 · 8 parallel SSE requests via `ThreadPoolExecutor` |
| Found by | `tests/test_llm_api.py` TC-07 |
| Repro | `tests/repro/bug02_cross_request_leak.py` → `evidence/repro/bug02_cross_request_leak.log` |

## Steps to reproduce

1. Start the SUT.
2. Fire 8 simultaneous streaming requests with **distinct** prompts: `MARKER-00 write about topic 00` … `MARKER-07 …`.
3. Reassemble each response's `delta.content` and compare with its own marker.

## Actual

```
expected   own?      first 64 chars of received text
MARKER-00  NO        'ER-07 write about topic hes. For this demo the m'
MARKER-01  NO        'Short answer about "MARKhen the generation finis'
MARKER-02  NO        '07": the streaming path odel is deterministic, s'
MARKER-03  NO        'emits one SSE frame per o answers are reproducib'
...
lengths: [48, 48, 48, 48, 34, 24, 24, 24]     # a single stream is ~300 chars
```

All 8 responses lose their own marker and carry fragments of other requests (e.g. `MARKER-07`); the answer is chopped into 24-char pieces and scattered across requests, most of which end after a single frame.

## Expected

Each response contains only its own prompt content and the full answer length (~300 chars), independent of concurrency.

## Impact

- **Session isolation is broken**: fragments of user A's prompt appear in user B's answer. If prompts carry customer names, ticket IDs or private data, this is a cross-tenant data leak — the highest class of defect in a real LLM gateway.
- Output is unusable: 8/8 answers truncated (24–48 chars vs 300 expected) **without any error**, so it looks like a bad model rather than a bug — monitoring never fires.
- No attacker needed: two users at the same time trigger it.

## Evidence

`evidence/repro/bug02_cross_request_leak.log` (interleaved fragments, lengths) · `evidence/run-20261129/results.json` → TC-07 (`leaks=8`, `lens=[48,48,48,48,34,24,24,24]`)

## Suggested fix

1. Keep generation state in request scope (`const cursor = {...}` inside `streamCompletion()`); ban module-level mutable state by review rule.
2. Guard with the concurrency test (TC-07): N streams, assert each contains only its own marker.
3. Additionally assert "each response length == single-request length" on every load run — that catches this class of regression even when markers happen to match.
