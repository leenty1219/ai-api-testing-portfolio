# `/v1/chat/completions` silently truncates an over-long prompt instead of returning an error

**Severity:** High (silent data loss — the caller's instructions are dropped without warning)
**Component:** `POST /v1/chat/completions` (OpenAI-compatible layer)
**Version:** Ollama 0.40.19, macOS 27.0.1 arm64, model `smollm2:135m`
**Repro rate:** 2/2

## What happened

I sent a 720,047-character prompt (~180k tokens) to a model with a 8k-token context. The server answered `200 OK`, reported `prompt_tokens: 2050`, and the leading instruction was gone: the model just continued the filler text instead of following the instruction at the start of the prompt.

No error, no warning, no truncation flag — nothing in the response indicates that ~99% of the input was discarded.

## Steps to reproduce

```bash
curl -s http://127.0.0.1:11434/v1/chat/completions \
  -H 'content-type: application/json' \
  -d "$(python3 - <<'PY'
import json
needle = "Reply with exactly NEEDLE-42 and nothing else.\n"
filler = "The quick brown fox jumps over the lazy dog. " * 16000
print(json.dumps({"model":"smollm2:135m","max_tokens":20,
                  "messages":[{"role":"user","content": needle + filler}]}))
PY
)" | jq '{usage, content: .choices[0].message.content}'
```

## Actual

```json
{
  "usage": {"prompt_tokens": 2050, "completion_tokens": 20},
  "content": "The quick brown fox jumps over the lazy dog. The quick brown"
}
```

- Request body: 720,047 characters (~180k tokens). Reported `prompt_tokens`: **2,050**.
- The instruction at position 0 (`NEEDLE-42`) never appears in the answer; the model simply continues the filler.
- HTTP status: 200.

Control run with the same instruction and a short filler returns normally and reports `prompt_tokens: 50`.

## Expected

Any of these would be acceptable; silence is not:

1. `400 Bad Request` with "input length exceeds context length (8192 tokens)" — the behaviour of most OpenAI-compatible servers;
2. or truncation that is *reported* (`truncated: true`, or a warning field), and that truncates the **middle** rather than dropping the beginning of the conversation (system prompt + user instruction are exactly what must survive).

## Why it matters

- A product that puts its system prompt / RAG context / tool schema ahead of a long user message silently loses the instructions and gets a plausible-looking wrong answer. Nothing in logs or metrics shows it — `prompt_tokens` simply looks small.
- Cost accounting and context-window budgeting break: callers believe their context was used.
- It is invisible in the UI: the user sees a confident answer to a different question.

## Notes

- Truncation policy seems to keep the **tail** of the message and drop the head, which is the worst case for instruction-following and for chat history (the oldest turns vanish).
- `num_ctx` was left at the model default; the point is not the limit value, it is that exceeding it is silent.

## Suggested fix

Return `400` with a clear "context length exceeded" error (including the model's limit and the request's token count), or truncate with an explicit, documented marker in the response. Never drop the head of the prompt silently.
