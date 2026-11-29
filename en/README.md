# LLM API QA — sample of my work

**What I do:** I test AI products end to end — the streaming API, the resilience around it, and the quality of what the model actually says. I build a minimal test target, script the whole matrix, run it for real, and deliver bug reports a developer can act on the same day.

**How I test**

| Area | What I actually check |
|---|---|
| API contract | OpenAI-compatible schema, SSE framing, `[DONE]`, `finish_reason`, `usage`, stream vs non-stream parity, Unicode/emoji integrity |
| Concurrency & isolation | N parallel streams must not cross-contaminate; request markers per stream; 5xx and latency under burst |
| Timeouts & disconnects | Upstream stall must be timed out server-side; client disconnect must cancel generation and free the slot; verified through `/metrics`, not by eyeballing |
| Input robustness | Malformed JSON, wrong types, oversized bodies, unknown routes; expect 4xx + a stable error envelope, never a dead process, never a stack trace |
| Output quality | Strict-JSON mode, citation grounding, arithmetic consistency, "I don't know" behaviour, instruction following (length/format), prompt-injection resistance, determinism — judged by deterministic rules, so results are reproducible |

**What you get:** a one-page test plan with explicit pass criteria · an executable suite with a machine-readable `results.json` · one standalone repro script per bug · bug reports in the standard format (severity, environment, repro steps, actual vs expected, impact, evidence, fix suggestion) · a triage list of what I deliberately did *not* turn into a report and why.

**This sample, in numbers** (macOS 27.0.1, Node v26.8.1, Python 3.8.10, executed 2026-11-29):

- 16 functional/resilience cases — 7 pass, 9 fail; 7 quality probes — 1 pass, 6 fail.
- 2 of the failures take the whole process down (the suite restarts the SUT twice to keep going).
- 5 bug reports: 2 Critical, 2 High, 1 Medium. 4 more observed issues triaged into a backlog with reasons.
- `./run-all.sh` reproduces everything in ~2 minutes.

**Honest limits.** The SUT is a demo I wrote (`server/mock-llm-server.mjs`), not a vendor product: the defects are real and reproducible, but the target is mine, so severity follows the SLOs I defined in the test plan. Quality probes run against a deterministic stub here — they prove the *judges* catch these failure modes; pointing `--base-url` at a real endpoint requires a key. Not covered: multimodal, function calling, RAG retrieval quality, token-billing accuracy, soak beyond 40 concurrent users.

**Layout**

```
en/README.md              this page
en/bugs/BUG-01..05.md     English bug reports
../test-plan.md           scope, method, pass criteria
../test-execution-log.md  all 23 executed records with observed values
../bugs/                  Chinese originals (same IDs)
../tests/                 suite, quality probes, repro scripts
../evidence/              raw logs and results.json
```
