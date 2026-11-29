# Found in the wild — Ollama 0.40.19 (self-hosted, local)

**Target:** [Ollama](https://github.com/ollama/ollama) — self-hosted LLM runtime with an OpenAI-compatible endpoint.
**Version:** `ollama version is 0.40.19` (Homebrew, arm64, macOS 27.0.1), model `smollm2:135m` (270 MB), server on `127.0.0.1:11434`.
**Why this target:** one of the most widely deployed open-source AI products, with an OpenAI-compatible surface that real products sit on top of, and it can be exercised honestly from a laptop with no vendor account.
**How:** everything below was executed against a local `ollama serve`. No third-party infrastructure was touched, no load was generated elsewhere, no vulnerability exploitation was attempted — these are API-contract and data-integrity observations.

Raw artefacts: `../evidence/oss-ollama/` (`compat-matrix.json`, `results.json`, `id-collision.json`). Repro commands are in each report.

## Results, with upstream status

| ID | Severity | Finding | Upstream status |
|---|---|---|---|
| OSS-01 | — (not a defect) | Prompt over the context window is silently truncated (~180k tokens → 2,050) with `200 OK`; leading instructions are dropped | **Judged a non-defect**: this is documented `num_ctx` behaviour (`docs/context-length.mdx`: 4k default below 24 GiB VRAM). Rewritten as a behaviour observation + recommendation, no issue filed |
| OSS-02 | Medium | `max_completion_tokens` silently ignored (64 tokens returned when 4 requested) while `max_tokens` is honoured | **Upstream already open**: [#7125](https://github.com/ollama/ollama/issues/7125) (2024-10-08). Our version matrix and 3/3 repro were added as a comment on the thread instead of opening a duplicate: [#issuecomment-7257298020](https://github.com/ollama/ollama/issues/7125#issuecomment-7257298020) |
| OSS-03 | — (retracted) | Streamed responses "never carry `usage`" | **Retracted — my measurement was wrong.** `stream_options.include_usage` is implemented and documented (`[x]` in `docs/api/openai-compatibility.mdx`); 0.40.19 returns a final chunk with `choices: []` and full `usage`. The probe built the right body and then discarded it. See the retraction note in `OSS-03-stream-missing-usage.md` |
| OSS-04 | Low | Wrong-typed `messages` returns the raw Go decoder error (`[]openai.Message`, `ChatCompletionRequest`) while other invalid input gets the validator's clean message | **Filed**: [#20005](https://github.com/ollama/ollama/issues/20005) — low severity, error text only |
| — | Note | `n > 1` returns a single choice | **Known limitation, not a bug**: `n` is an unchecked item in the upstream compatibility table (`docs/api/openai-compatibility.mdx`). Not reported |
| — | Note | One duplicate completion id in 68 concurrent responses; id space looks like `chatcmpl-<int < 1000>` | Not reproducible on demand — kept as a note in `notes-unconfirmed.md`, not filed |

So: **one issue filed, one evidence comment on an existing issue, one retraction of my own claim, one finding relabelled as documented behaviour.** That is the honest shape of a real testing round.

## Honest scoring of the suite's own signals

Six of the 12 suite cases came back red against Ollama. **Four of those were my expectations being wrong, not product defects:**

| Case | Why it is not a product bug |
|---|---|
| TC-01 health check | Ollama exposes `/api/version` and `/`, not `/healthz`. Test-target assumption, not a defect. |
| TC-05 / TC-06 stream vs non-stream equality | A stochastic 135M model with `temperature` unset does not repeat itself. Equality assertions belong to deterministic backends (or need `temperature=0` plus tolerance). |
| TC-07 cross-request marker echo | A 135M model does not reliably echo a marker token; a "missing marker" here is model quality, not a leak. Isolation was instead verified on server-side evidence (distinct ids, no interleaving, all streams reaching `[DONE]`) — that passed. |
| TC-04 `usage` on stream | `usage` is absent unless `stream_options.include_usage` is requested. My case asserted it unconditionally; the compatibility matrix (P-01) tests it properly and passes. |

A red case is a hypothesis, not a finding. Only the four rows above survived re-testing with targeted, model-independent evidence — and one of them (OSS-03) then failed that re-test too, which is why it is now a retraction.

## Harness defects this round exposed (kept, fixed, in the repo)

1. **SSE decoding**: the suite read the stream through `resp.fp.readline()`, which for `Transfer-Encoding: chunked` yields raw chunk-size lines (`e4\r\n`). My own stub writes one event per chunk, so the framing accident aligned and hid it; a real server that packs several events per chunk broke every streaming case. Fixed with a byte-level reader that splits on the blank-line event terminator (`tests/test_llm_api.py`, `SseReader`). All five repros and all 16 suite results were re-run unchanged after the fix.
2. **Probe that measured the wrong body**: P-01 constructed a request with `stream_options.include_usage` and then called a helper that builds its own body without it — the measurement never applied to what it claimed to test. Fixed; that is what produced OSS-03 in the first place.

Both are the same failure mode as the thing I test for: **a green-looking result that proves nothing.**
