Confirming this on `ollama 0.40.19` (macOS arm64, `smollm2:135m`) with a black-box request-level test — the field is accepted *silently* (no 4xx, no warning) and then ignored, so a client that migrated from `max_tokens` gets no signal at all:

| Request field | `completion_tokens` | `finish_reason` |
|---|---|---|
| `"max_tokens": 4` | **4** | `length` |
| `"max_completion_tokens": 4` | **64** (model default) | `stop` |

Repro 3/3:

```bash
curl -s http://127.0.0.1:11434/v1/chat/completions -H 'content-type: application/json' \
  -d '{"model":"smollm2:135m","messages":[{"role":"user","content":"Count to 100."}],"max_completion_tokens":4,"stream":false}' \
  | jq '{usage:.usage, finish:.choices[0].finish_reason}'
```

With `"max_tokens": 4` instead, the same request returns `completion_tokens: 4`.

Impact: the parameter exists to cap cost and latency; a client that sets it gets the opposite of what it asked for, unbounded generation, and nothing in the response to catch it. Until the field is implemented, rejecting it with a clear error would be kinder than accepting and ignoring it — silent acceptance is what makes this expensive to detect in production.

Found while testing Ollama's OpenAI-compatible surface from the outside (no source access needed). If a PR adding `max_completion_tokens` as an alias would be welcome, I can put one together.
