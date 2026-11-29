# OSS-03 — RETRACTED: "streamed responses never carry `usage`"

**Status: retracted. The measurement was wrong; the endpoint behaves correctly.**
Kept in the repository on purpose — a retraction is part of an honest test record, and the cause is more interesting than the claim was.

## What I originally claimed

That `POST /v1/chat/completions` with `"stream": true` never returns `usage`, even with `"stream_options": {"include_usage": true}`, so cost accounting on the streaming path reads zero.

## What is actually true

Ollama 0.40.19 does return the usage chunk when asked:

```
data: {"id":"chatcmpl-991","object":"chat.completion.chunk","choices":[],"usage":{"prompt_tokens":32,"prompt_tokens_details":{"cached_tokens":24},"completion_tokens":16,"total_tokens":48},"timings":{...}}

data: [DONE]
```

Frame count with `usage`: 1. Without `stream_options`: 0 — which is correct, matching OpenAI's behaviour.

Upstream also lists it as supported: `docs/api/openai-compatibility.mdx` → `stream_options` → `[x] include_usage`, and the request was tracked in [#15860](https://github.com/ollama/ollama/issues/15860), closed as completed on 2026-04-28.

## Why my measurement was wrong

The probe built the correct body:

```python
body = {"model": ..., "stream": True, "stream_options": {"include_usage": True}, ...}
```

…and then called a helper that constructs its own request body from a prompt string:

```python
r = hl.stream_chat(t, "Say OK", model=...)   # builds {model, stream, messages} -- no stream_options
```

The `body` above was never sent. The helper then correctly reported "no usage", because nothing had asked for it.

## Why this matters more than the claim did

1. **A test that does not test what it says is the most common way to produce a false finding.** The fix was one line (send the body you built); the deeper fix is that every probe should assert the *request it sent*, not only the response it got.
2. **The suite had the same class of bug in its streaming client** (see `README.md`, harness defects): it decoded chunked bodies incorrectly and only appeared correct because my own stub happened to write one event per chunk. Both defects share the shape "green because the setup made it green".
3. It is also a reminder that the upstream documentation is the first place to check a compatibility claim: `[x] include_usage` was one `curl` away from disproving my report.

## Actions taken

- Probe `tests/probe_oss_matrix.py` P-01 now sends its own body and counts `usage` frames; re-run against 0.40.19 → **OK** (`evidence/oss-ollama/compat-matrix.json`).
- `tests/test_llm_api.py` TC-04 now documents that a real endpoint returns `usage` only when `stream_options.include_usage` is requested; the case remains valid for the stub, which should emit it unconditionally.
- No issue was filed, and none will be.
