# OSS-01 — Over-long prompt is silently truncated (behaviour observation, not a defect report)

**Status: not a defect.** This is documented `num_ctx` behaviour, not a bug. Kept in the repo because the *observation* is worth a recommendation, and because deciding "this is not a bug" is part of the job.
**Target:** Ollama 0.40.19, macOS 27.0.1 arm64, model `smollm2:135m` (see `observation-oss01.txt` in `../evidence/oss-ollama/`).
**Repro rate:** 2/2.

## What I observed

Sending a 720,047-character prompt (≈180k tokens) to a model whose context window is 4k returned `200 OK` with `prompt_tokens: 2050`. The instruction at the very start of the prompt never reached the model: the answer simply continued the filler text placed after it.

Control run with the same instruction and a short filler answer is normal, `prompt_tokens: 50`.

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

```json
{"usage": {"prompt_tokens": 2050, "completion_tokens": 20},
 "content": "The quick brown fox jumps over the lazy dog. The quick brown"}
```

## Why this is not a bug

1. **It is documented behaviour.** `docs/context-length.mdx` states the default context on this class of machine: *"< 24 GiB VRAM: 4k context"*. Truncating input to the allocated context is what `num_ctx` means; a 180k-token prompt cannot fit in 4k.
2. **The user can change it.** `OLLAMA_CONTEXT_LENGTH=…` at `ollama serve`, or the app's context slider. Anyone who needs more sets it.
3. **No data is corrupted and no security boundary is crossed** — the request is answered with the model that actually exists on this machine.
4. Compare with a genuine defect shape: the *server* silently ignoring a limit the *caller* set (OSS-02). Here the caller set nothing; the limit is a resource limit of the runtime, and it is documented.

Had I filed this, it would have been closed as "expected: set num_ctx". That is the fastest way to lose a maintainer's attention for the two reports that do matter.

## What is still worth saying (recommendation, not a bug)

The truncation is **silent and head-biased**:

- nothing in the response indicates that ~99% of the input was dropped (`prompt_tokens: 2050` looks like a short prompt, not a truncated one);
- what survives is the **tail**. For chat shaped like `[system prompt][history][user question]`, dropping the head is the worst possible policy: the system prompt and the earliest turns vanish first, and the model answers confidently from whatever remains.

Cheap improvements, if upstream ever wants them:

1. include a warning field or a `truncated: true` flag in the response when input was cut;
2. truncate from the middle (keep the first turns + the latest turns), which is what most chat products do;
3. mention the truncation policy in `docs/context-length.mdx` next to the default values, so a caller debugging "my instructions were ignored" finds it in one search.

No issue filed. If someone on the project asks, the one-line version is: *"context truncation is silent and drops the head of the prompt; consider surfacing it and truncating the middle."*
