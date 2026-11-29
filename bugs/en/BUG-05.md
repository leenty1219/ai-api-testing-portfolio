# BUG-05 — The stream has no termination contract: no `[DONE]`, `finish_reason` always null, `usage` never sent

| Field | Value |
|---|---|
| ID | BUG-05 |
| Severity | **Medium** (P1, interoperability) |
| Type | API contract / SDK compatibility / truncation & billing detection |
| Component | `server/mock-llm-server.mjs` → `streamCompletion()` ends with a `delta:{content:""}` + `finish_reason:null` frame and then just `res.end()`; no `usage` on any frame |
| Repro rate | 100% (every streaming response) |
| Environment | macOS 27.0.1 · Node v26.8.1 · client parses SSE per the OpenAI convention (reads `data:` lines, looks for `[DONE]`) |
| Found by | `tests/test_llm_api.py` TC-04 |
| Repro | `tests/repro/bug05_stream_termination_contract.py` → `evidence/repro/bug05_stream_termination_contract.log` |

## Steps to reproduce

1. Start the SUT.
2. `POST /v1/chat/completions` `{"stream":true,"messages":[{"role":"user","content":"explain streaming"}]}`
3. Parse every frame and check: any `data: [DONE]`, any non-null `choices[0].finish_reason`, any `usage`.

## Actual

```
frames: 14
finish_reasons seen: []
saw 'data: [DONE]' : False
usage received     : None
last frame         : [{'index': 0, 'delta': {'content': ''}, 'finish_reason': None}]
reconstructed text : 'l is deterministic, so answers are reproducible across runs.'
```

The body is complete but there is **no termination signal at all**. The non-streaming path, by contrast, returns `finish_reason="stop"` and `usage` — the same API has two inconsistent contracts.

## Expected

- Final chunk carries `choices[0].finish_reason` ∈ {`stop`, `length`, `content_filter`};
- Stream terminated by a separate `data: [DONE]`;
- `usage` available (`stream_options.include_usage` or attached to the final chunk) for billing and stats;
- On `max_tokens` truncation, `finish_reason="length"` (note: `max_tokens` is currently ignored entirely — see `backlog.md` B-01).

## Impact

- **"Finished" and "dropped" are indistinguishable**: the disconnects caused by BUG-01/BUG-03/BUG-04 look exactly like a normal completion, so clients render a truncated answer as final and never retry. This defect is what hides the other three.
- **SDK interoperability breaks**: clients and gateways that follow the OpenAI convention (LangChain, Vercel AI SDK, in-house proxies) rely on `[DONE]` to close the stream and on `finish_reason` to detect truncation; without `usage`, downstream token accounting is estimated or recorded as zero.
- Data pipelines store unfinished answers as final and feed them into retrieval/vector stores, poisoning downstream context.

## Evidence

`evidence/repro/bug05_stream_termination_contract.log` (14 frames, last-frame shape) · `evidence/run-20261129/results.json` → TC-04 (`done=False finish_reasons=[] usage=None`)

## Suggested fix

1. Finish every stream with `finish_reason:"stop"` (`length` when truncated), then a standalone `data: [DONE]\n\n`.
2. Support `stream_options.include_usage`; emit a final `usage` chunk.
3. Build both paths from one completion-object constructor — that shared function is what prevents this drift.
4. Regression: TC-04 asserts `done=True` + `finish_reason` + `usage`; add "client drops before `[DONE]` ⇒ reported as truncation, not success".
