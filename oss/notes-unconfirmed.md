# Notes: observations I did **not** turn into issue reports

Kept for honesty and for the next person who picks this up.

## 1. Duplicate completion ids under concurrency (unconfirmed)

`id` values look like `chatcmpl-<integer>` and every value I observed was below 1000, which suggests a small id space. In one 10-way concurrent burst I got `chatcmpl-13` twice; an earlier 8-way run produced 7 distinct ids for 8 requests. Subsequent attempts — one 20-way burst and five 10-way bursts (68 responses total) — produced no duplicates.

Raw data: `../evidence/oss-ollama/id-collision.json`.

**Why not reported:** I cannot reproduce it on demand, and I have not read the id-generation code, so I cannot claim a cause (counter wrapped? per-worker counter? race?). Filing a "sometimes duplicate ids" issue with 1 observation in 68 would waste a maintainer's time. What would settle it: `grep` the id generator in the repo, or 500+ concurrent requests on a machine that can serve them.

**Why it matters if real:** clients key stream state by completion id; a collision mixes two conversations.

## 2. Queued requests have no backpressure signal

With `OLLAMA_NUM_PARALLEL=1` and 40 concurrent requests, callers simply wait (my suite's 20–30s client timeouts fired). No `429`, no `Retry-After`, no queue-depth header. That is a design choice for a single-GPU local server, not a defect — but a product built on top of it has no way to shed load, so I recorded it rather than filed it.

## 3. Model-quality noise is not a product bug

Against a 135M model, "stream and non-stream answers differ" and "the response did not contain my marker" are expected. My suite's equality/isolation cases are written for deterministic backends; against a stochastic model they need `temperature=0` plus tolerance, and isolation must be judged on server-side evidence (distinct ids, no interleaving) rather than on model obedience. See `README.md` for the four suite cases I discounted for this reason.

## 4. What I would test next on this target

- Cancellation: does an aborted client request actually stop generation? (Would need server-side instrumentation, e.g. `ollama ps` sampling or CPU observation.)
- `keep_alive` / model swap under load: request latency during a load of another model.
- Tool calling through the OpenAI-compatible surface vs the native `/api/chat` surface — where do they diverge?
- Context-overflow behaviour per model family: is the truncation policy the same for all architectures, and does it ever truncate the system message?
