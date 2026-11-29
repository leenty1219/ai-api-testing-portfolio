# Found in the wild — Ollama 0.40.19 (self-hosted, local)

**Target:** [Ollama](https://github.com/ollama/ollama) — self-hosted LLM runtime, OpenAI-compatible endpoint.
**Version:** `ollama version is 0.40.19` (Homebrew, arm64, macOS 27.0.1), model `smollm2:135m` (270 MB), server on `127.0.0.1:11434`.
**Why this target:** it is one of the most widely deployed open-source AI products, it exposes an OpenAI-compatible surface that real products sit on top of, and it can be exercised honestly from a laptop with no vendor account.
**How:** everything below was executed against a local `ollama serve`. Nothing was probed beyond my own machine, no load was generated against anyone else's infrastructure, no vulnerability exploitation was attempted — these are API-contract and data-integrity defects, not security findings.

Raw artefacts: `../evidence/oss-ollama/` (`compat-matrix.json`, `results.json`, `id-collision.json`). Repro commands are in each report.

## What I ran

1. The 16-case functional/resilience suite (`tests/test_llm_api.py`), 12 cases applicable to a real endpoint (the `STALL` case is stub-specific, the rate-limit case is not meaningful on localhost).
2. An 8-probe OpenAI-compatibility matrix (`tests/probe_oss_matrix.py`) covering `stream_options.include_usage`, `n`, `max_completion_tokens`, stream metadata, empty/invalid input, unknown model, context overflow, and 8-way concurrency.
3. Targeted follow-ups for anything that looked like a defect, to separate real product behaviour from model noise.

## Results

| ID | Severity | Finding | Status |
|---|---|---|---|
| OSS-01 | High | Prompt silently truncated (~180k tokens → 2,050) with HTTP 200 and no warning; leading instructions dropped | Reproducible 2/2 |
| OSS-02 | Medium | `max_completion_tokens` silently ignored (64 tokens returned when 4 requested) while `max_tokens` is honoured | Reproducible 3/3 |
| OSS-03 | Low | Streamed responses never carry `usage`, even with `stream_options.include_usage: true` | Reproducible 3/3 |
| OSS-04 | Low | Inconsistent error surface: one bad input gets a clean message, another leaks Go internals (`[]openai.Message`) | Reproducible 2/2 |
| — | Note | One duplicate completion id in 68 concurrent responses; id space looks like `chatcmpl-<int < 1000>` | Not reproducible on demand — kept as a note, not reported |

## Honest scoring of the suite's own signals

Six of the 12 suite cases came back red against Ollama. **Four of those were my expectations being wrong, not product defects** — and saying so is part of the job:

| Case | Why it is not a product bug |
|---|---|
| TC-01 health check | Ollama exposes `/api/version` and `/`, not `/healthz`. Test-target assumption, not a defect. |
| TC-05 / TC-06 stream vs non-stream equality | A stochastic 135M model with `temperature` unset does not repeat itself. Equality assertions belong to deterministic backends (or need `temperature=0` plus tolerance). |
| TC-07 cross-request marker echo | A 135M model does not reliably echo a marker token; a "missing marker" here is model quality, not a leak. The *isolation* claim needs server-side evidence (distinct ids, no interleaving), which passed. |

This is the trap in third-party testing: a red case is a hypothesis, not a finding. Only OSS-01…04 survived re-testing with targeted, model-independent evidence.

## Upstream issue drafts

Written in the repo's own issue format and ready to file: `OSS-01-prompt-silent-truncation.md`, `OSS-02-max-completion-tokens-ignored.md`, `OSS-03-stream-missing-usage.md`, `OSS-04-error-leaks-go-types.md`.
**Not filed yet** — filing is an outward action and waits for the owner's approval (and `gh` is not installed on this machine to open them).
