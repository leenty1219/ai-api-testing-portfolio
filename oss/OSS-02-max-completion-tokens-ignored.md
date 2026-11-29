# `max_completion_tokens` is silently ignored (while `max_tokens` works)

**Severity:** Medium (silent cost/latency blow-up for clients that use the current OpenAI parameter)
**Component:** `POST /v1/chat/completions` request decoding
**Version:** Ollama 0.40.19, macOS 27.0.1 arm64, model `smollm2:135m`
**Repro rate:** 3/3
**Upstream status:** already tracked in open issue [#7125](https://github.com/ollama/ollama/issues/7125) (2024-10-08). No duplicate opened — our version matrix (0.40.19, 3/3, with the `max_tokens` control) was added to that thread: [#issuecomment-7257298020](https://github.com/ollama/ollama/issues/7125#issuecomment-7257298020).

## What happened

`max_completion_tokens` — the field OpenAI introduced to replace the deprecated `max_tokens` — is accepted (no 4xx) and then ignored. `max_tokens` is honoured. Same prompt, same model, only the field name differs:

| Request | `completion_tokens` | `finish_reason` |
|---|---|---|
| `"max_tokens": 4` | **4** | `length` |
| `"max_completion_tokens": 4` | **64** | `stop` |

## Steps to reproduce

```bash
for f in max_tokens max_completion_tokens; do
  echo "== $f"
  curl -s http://127.0.0.1:11434/v1/chat/completions \
    -H 'content-type: application/json' \
    -d "{\"model\":\"smollm2:135m\",\"$f\":4,\"messages\":[{\"role\":\"user\",\"content\":\"List numbers 1 to 30\"}]}" \
  | jq '{usage: .usage.completion_tokens, finish: .choices[0].finish_reason}'
done
```

## Actual

```
== max_tokens
{"usage": 4, "finish": "length"}
== max_completion_tokens
{"usage": 64, "finish": "stop"}
```

## Expected

Either honour `max_completion_tokens` as an alias of `max_tokens` (what OpenAI does today), or reject it with a 4xx "unsupported parameter" so the caller knows its budget is not being applied. Accepting the field and ignoring it is the one option that fails silently.

## Why it matters

- Newer OpenAI SDKs and gateways send `max_completion_tokens`; a caller that sets a 100-token budget to cap cost/latency gets an unbounded generation instead, with no signal.
- With a long generation and many requests this is a direct cost and tail-latency regression that only shows up on the bill.
- It also breaks the `finish_reason` contract downstream: callers rely on `length` to detect truncation, and here it never arrives.

## Suggested fix

Map `max_completion_tokens` onto the same internal `num_predict` field, with `max_tokens` kept as the legacy alias; if both are present, pick one deterministically and document it.
