# AI / LLM Streaming API — Testing Portfolio

Hands-on QA work on a streaming LLM interface: a runnable test suite, five reproducible defect
reports (two Critical), and raw evidence for every claim. Everything here was executed on real
processes; every bug comes with a repro script and a log. Nothing is mocked up for show.

Chinese originals live next to the English summaries; the evidence files are language-neutral.

## What is in here

| Path | What it is |
|---|---|
| `server/mock-llm-server.mjs` | System under test: a zero-dependency OpenAI-compatible streaming server (Node 18+), deterministic stub model, runs offline |
| `tests/test_llm_api.py` | Functional + resilience suite, 16 cases, stdlib only, can point at any OpenAI-compatible endpoint |
| `tests/quality_eval.py` | Output-quality probes (7): JSON mode, grounding, arithmetic, refusal on unknowns, instruction following, prompt-injection resistance, determinism |
| `tests/repro/bug0X_*.py` | One self-contained repro per defect; each starts its own process, proves the bug, exits 0 |
| `test-plan.md` | One-page test plan: scope, method, pass criteria, what is out of scope |
| `test-execution-log.md` | 23 real execution records with pass/fail and pointer to evidence |
| `bugs/BUG-01..05.md` | Five defect reports in standard format (title, environment, steps, actual, expected, impact, evidence, suggested fix) |
| `evidence/` | Raw artefacts: `results.json`, server logs per run, repro output, quality results, real-model run |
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

Each affects real deployments: 01 and 02 are availability and data-isolation failures, 03 and 04
are resource leaks that surface as an outage only under load, 05 breaks every client library that
trusts the OpenAI stream contract.

## Testing a real model, not only the stub

`evidence/real-model/` holds a quality run against a live DeepSeek endpoint through a local
OpenAI-compatible gateway: the probe suite pointed at `auto/deepseek-flash` with a token budget,
capturing hallucination, format drift and refusal behaviour with the actual cost of the run.
Configuration lives in `real-model-report.md`.

## What this portfolio shows

- Designing a test plan before touching the product, including what is out of scope.
- Finding the failures that matter: crash on bad input, isolation between tenants, hangs and leaks.
- Writing a defect report someone else can reproduce in minutes — steps, evidence, expected vs actual, impact.
- Building a suite that can be pointed at a third-party endpoint, with no dependency on my own stub.
- Reporting cost and coverage honestly instead of claiming a clean run.

## Contact

Chinese/English both fine. Delivery: WeChat Pay / Alipay; work is scoped in writing before start —
inputs, outputs, acceptance criteria, and a seven-day fix window after delivery.
