# Error responses leak internal Go type names for some malformed bodies

**Severity:** Low (information disclosure / inconsistent API surface)
**Component:** `POST /v1/chat/completions` request validation
**Version:** Ollama 0.40.19, macOS 27.0.1 arm64
**Repro rate:** 2/2
**Upstream status:** **filed** — [#20005](https://github.com/ollama/ollama/issues/20005). Duplicate check before filing: searched `cannot unmarshal string into Go struct field`, `openai.Message`, `invalid_request_error unmarshal`, `json unmarshal error returned to client`; the only related threads ([#12794](https://github.com/ollama/ollama/issues/12794), [#18051](https://github.com/ollama/ollama/issues/18051)) report the *functional* tool-call failure behind those decoder messages, not the error surface itself. Filed body kept in `issue-body-04.md`.

## What happened

Two malformed bodies get errors of very different quality. An empty `messages` array is rejected by the validator with a clean, caller-facing message; a `messages` value of the wrong JSON type bypasses the validator and surfaces the raw Go decoder error, including internal package and struct names.

## Steps to reproduce

```bash
curl -s http://127.0.0.1:11434/v1/chat/completions \
  -H 'content-type: application/json' \
  -d '{"model":"smollm2:135m","messages":[]}'; echo
curl -s http://127.0.0.1:11434/v1/chat/completions \
  -H 'content-type: application/json' \
  -d '{"model":"smollm2:135m","messages":"not-an-array"}'; echo
```

## Actual

```json
// messages: []            -> clean, actionable
{"error":{"message":"[] is too short - 'messages'","type":"invalid_request_error","param":null,"code":null}}

// messages: "not-an-array" -> raw decoder output
{"error":{"message":"json: cannot unmarshal string into Go struct field ChatCompletionRequest.messages of type []openai.Message","type":"invalid_request_error","param":null,"code":null}}
```

## Expected

Both cases should produce a caller-facing message that says what to fix, without naming internal packages/types, e.g.:

> `messages` must be an array of objects; got string.

## Why it matters

- It exposes internal package layout (`openai.Message`, `ChatCompletionRequest`) to any client — minor information disclosure, and a signal about where validation is missing.
- The message is unhelpful for the actual user of the API: "cannot unmarshal string into Go struct field" is meaningless for a JavaScript/Python SDK caller, whereas the validator's own wording is fine.
- Inconsistent error surfaces make SDK authors write per-case workarounds.

## Suggested fix

Run the validator before/around JSON decoding (or wrap `json.Unmarshal` errors into the same `invalid_request_error` shape the validator already produces), so every malformed request yields one consistent, caller-facing error format.
