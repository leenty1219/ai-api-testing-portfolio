# AI / LLM Streaming API — Testing Portfolio

Hands-on QA work on AI products: a runnable test suite, five reproducible defect reports (two Critical), real-model quality data with its cost, and defects found in a popular open-source AI server in the wild. Everything here was executed on real processes; every finding comes with a repro script and a log. Nothing is mocked up for show.

Chinese originals live next to the English summaries; the evidence files are language-neutral.

## What I do

I test AI products end to end — the streaming API, the resilience around it, and the quality of what the model actually says. I read the contract before I touch the product, script the whole matrix, run it for real, and hand back reports a developer can act on the same day.

## How I test

| Area | What I actually check |
|---|---|
| API contract | OpenAI-compatible schema, SSE framing, `[DONE]`, `finish_reason`, `usage`, stream vs non-stream parity, Unicode/emoji integrity |
| Concurrency & isolation | N parallel streams must not cross-contaminate; per-stream markers; 5xx and latency under burst |
| Timeouts & disconnects | Upstream stall must be timed out server-side; client disconnect must cancel generation and free the slot — verified through `/metrics`, not by eyeballing |
| Input robustness | Malformed JSON, wrong types, oversized bodies, unknown routes: expect 4xx + a stable error envelope, never a dead process, never a stack trace |
| Output quality | Strict-JSON mode, citation grounding, arithmetic consistency, "I don't know" behaviour, instruction following, prompt-injection resistance, determinism — judged by deterministic rules, so results are reproducible |
| Third-party targets | The same suite pointed at a real endpoint, plus a compatibility matrix for the behaviours OpenAI promises but a self-hosted server may not |

## What you get

A one-page test plan with explicit pass criteria · an executable suite with machine-readable `results.json` · one standalone repro script per defect · reports in the standard format (severity, environment, repro steps, actual vs expected, impact, evidence, fix suggestion) · a triage list of what I deliberately did **not** report and why.

## What is in here

| Path | What it is |
|---|---|
| `server/mock-llm-server.mjs` | System under test: a zero-dependency OpenAI-compatible streaming server (Node 18+), deterministic stub model, runs offline |
| `tests/test_llm_api.py` | Functional + resilience suite, 16 cases, stdlib only, can point at any OpenAI-compatible endpoint |
| `tests/quality_eval.py` | Output-quality probes (7): JSON mode, grounding, arithmetic, refusal on unknowns, instruction following, prompt-injection resistance, determinism |
| `tests/probe_oss_matrix.py` | 8-probe OpenAI-compatibility matrix for third-party endpoints (`n`, `stream_options`, `max_completion_tokens`, error surfaces, context overflow, concurrency) |
| `tests/repro/bug0X_*.py` | One self-contained repro per defect; each starts its own process, proves the bug, exits 0 |
| `test-plan.md` | One-page test plan: scope, method, pass criteria, what is out of scope |
| `test-execution-log.md` | 23 real execution records with pass/fail and pointer to evidence |
| `bugs/BUG-01..05.md` | Five defect reports (Chinese originals); English versions in `bugs/en/` |
| `real-model-report.en.md` | Live-model quality run: results per probe, the judge defects it exposed, and the cost |
| `oss/` | Defects found in a real open-source AI server, with upstream-format issue drafts |
| `evidence/` | Raw artefacts: `results.json`, server logs per run, repro output, quality results, real-model run, OSS compatibility matrix |
| `run-all.sh` | One command to re-run everything |

## Run it

```bash
./run-all.sh                 # SUT + suite + quality probes + all five repros
python3 tests/test_llm_api.py --base-url http://127.0.0.1:PORT/v1   # against another endpoint
```

Requirements: Node 18+, Python 3.8+, no third-party packages.

## Defects found

| ID | Severity | Defect |
|---|---|---|
| BUG-01 | Critical | A malformed JSON body crashes the server process (unhandled rejection, whole service down) |
| BUG-02 | Critical | Cross-request state leak: a concurrent second request receives the first request's chunks |
| BUG-03 | High | No idle timeout upstream: a stalled provider hangs the request forever with no error path |
| BUG-04 | High | Client disconnect mid-stream leaves the upstream request orphaned and never cancelled |
| BUG-05 | Medium | Streaming termination contract violated: no `[DONE]`, no `finish_reason`, no `usage` on the stream |

Each affects real deployments: 01 and 02 are availability and data-isolation failures, 03 and 04 are resource leaks that surface as an outage only under load, 05 breaks every client library that trusts the OpenAI stream contract.

## Found in the wild — Ollama 0.40.19

Run locally against `ollama serve` (Homebrew 0.40.19, macOS 27.0.1 arm64, model `smollm2:135m`) with the same suite plus a compatibility matrix. Each finding was checked against upstream before anything was sent:

| ID | Severity | Finding | Upstream status |
|---|---|---|---|
| OSS-02 | Medium | `max_completion_tokens` accepted and **silently ignored** (64 tokens returned when 4 requested) while `max_tokens` is honoured — token budgets and `finish_reason: length` both disappear | Already open upstream ([#7125](https://github.com/ollama/ollama/issues/7125)); our 3/3 matrix added as a comment instead of a duplicate ([link](https://github.com/ollama/ollama/issues/7125#issuecomment-7257298020)) |
| OSS-04 | Low | Wrong-typed `messages` returns the raw Go decoder error (`[]openai.Message`, `ChatCompletionRequest`) while other invalid input gets a clean validator message | **Filed**: [#20005](https://github.com/ollama/ollama/issues/20005) — duplicate search done first, error text only |
| OSS-01 | — | Over-long prompt (≈180k tokens) silently truncated to 2,050 tokens with `200 OK`; the leading instruction is dropped | **Judged not a defect**: documented `num_ctx` behaviour. Kept as a behaviour observation + recommendation (surface it, truncate the middle) |
| OSS-03 | — | "Streamed responses never carry `usage`" | **Retracted**: my probe built the right request and then sent a different one. 0.40.19 returns `usage` for `stream_options.include_usage`, and upstream documents it as supported. Cause and fix are kept in the repo |

Net: **one issue filed, one evidence comment on an existing thread, one claim retracted, one finding relabelled as documented behaviour.** Details, repro commands and evidence in `oss/`.

Honest scoring: 6 of 12 suite cases came back red against Ollama, but **4 of those were my expectations being wrong** (a stochastic 135M model does not repeat itself; a minimal local server has no `/healthz`; `usage` is only sent when requested). Documented in `oss/README.md` rather than filed — a red case is a hypothesis, not a finding.

Also kept in the repo because they are the same failure mode I test for: the suite's SSE client decoded chunked bodies incorrectly (my own stub happened to hide it), and the compatibility probe measured a request it never sent. Both are fixed; both would have produced confident, wrong findings.

## Real-model run, with the bill

`evidence/real-model/` holds a quality run against a live endpoint (`auto/deepseek-flash` through a local OpenAI-compatible gateway): 7 probes × 3 rounds, **30 requests**, `max_tokens=300`, **≈$0.0032 total**. English summary: `real-model-report.en.md`.

Headline: the endpoint answered `200 OK` with an **empty `content`** on 2 of 7 probes because the 300-token budget was fully consumed by `reasoning_tokens` — no error, no warning, and my own first-round judge scored those empty answers as passes. Both the product defect (silent empty answer under a token cap) and the harness defect (false green) are documented, with the judge fixes kept in the repo.

## Honest limits

- The SUT for BUG-01…05 is a demo I wrote: the defects are real and reproducible, but the target is mine, so severity follows the SLOs I defined in the test plan.
- One real model, 30 requests, ≈$0.003 — enough to prove the probes catch real failure modes, not enough for any vendor comparison.
- Not covered: multimodal, function calling, RAG retrieval quality, token-billing accuracy, soak beyond 40 concurrent users.

## What this portfolio shows

- Designing a test plan before touching the product, including what is out of scope.
- Finding the failures that matter: crash on bad input, isolation between tenants, hangs and leaks, silent truncation.
- Separating a real defect from a wrong expectation when testing someone else's product.
- Writing a defect report someone else can reproduce in minutes — steps, evidence, expected vs actual, impact.
- Building a suite that can be pointed at a third-party endpoint, with no dependency on my own stub.
- Reporting cost and coverage honestly instead of claiming a clean run.

## Contact

Chinese/English both fine. Delivery: WeChat Pay / Alipay; work is scoped in writing before start —
inputs, outputs, acceptance criteria, and a seven-day fix window after delivery.
