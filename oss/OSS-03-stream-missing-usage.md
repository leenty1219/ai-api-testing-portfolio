# Streamed chat completions never include `usage`, even with `stream_options.include_usage`

**Severity:** Low (interop / cost observability)
**Component:** `POST /v1/chat/completions` with `"stream": true`
**Version:** Ollama 0.40.19, macOS 27.0.1 arm64, model `smollm2:135m`
**Repro rate:** 3/3

## What happened

In the OpenAI API, a caller can ask for accounting on a streamed response:

```json
{"stream": true, "stream_options": {"include_usage": true}}
```

The server then sends a final chunk with `usage` populated (and `choices: []`). Against Ollama the stream completes correctly (`finish_reason: "stop"` then `data: [DONE]`) but **no frame ever contains `usage`** — not with `stream_options`, not without it.

## Steps to reproduce

```bash
curl -sN http://127.0.0.1:11434/v1/chat/completions \
  -H 'content-type: application/json' \
  -d '{"model":"smollm2:135m","stream":true,"max_tokens":16,
       "stream_options":{"include_usage":true},
       "messages":[{"role":"user","content":"Say OK"}]}' | grep -c '"usage"'
```

## Actual

```
0            # no frame carries a usage object
data: [DONE] # the stream itself terminates correctly
```

37 frames, `finish_reason: "stop"`, `data: [DONE]` present — only the accounting is missing.

## Expected

With `include_usage: true`, emit one extra final chunk carrying `usage` (`prompt_tokens`, `completion_tokens`, `total_tokens`), as OpenAI does.

## Why it matters

- Any product built on the streaming path (chat UIs, agents, gateways) takes the token counts from `usage`. With streaming — which is the default for chat — token accounting silently reads zero, so per-user cost dashboards, quota enforcement and rate limiting are all wrong.
- Non-streaming requests do return `usage`, so the same application reports cost on one code path and not the other. That asymmetry is exactly the kind of bug that survives a code review.

## Suggested fix

Accept `stream_options.include_usage` and append the usage chunk after the last content chunk, before `data: [DONE]`.
