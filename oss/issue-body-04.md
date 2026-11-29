### What is the issue?

Low severity, error-message text only. No functional impact.

On `POST /v1/chat/completions`, two malformed bodies produce errors of very different quality. An empty `messages` array is rejected by the request validator with a clean, caller-facing message. A `messages` value of the wrong JSON type bypasses the validator and surfaces the raw Go decoder error, including internal package and type names (`openai.Message`, `ChatCompletionRequest`).

### Relevant log output

```shell
curl -s http://127.0.0.1:11434/v1/chat/completions \
  -H 'content-type: application/json' \
  -d '{"model":"smollm2:135m","messages":[]}'
# {"error":{"message":"[] is too short - 'messages'","type":"invalid_request_error","param":null,"code":null}}

curl -s http://127.0.0.1:11434/v1/chat/completions \
  -H 'content-type: application/json' \
  -d '{"model":"smollm2:135m","messages":"not-an-array"}'
# {"error":{"message":"json: cannot unmarshal string into Go struct field ChatCompletionRequest.messages of type []openai.Message","type":"invalid_request_error","param":null,"code":null}}
```

Expected for the second case, consistent with the first: something like `messages must be an array of objects; got string`.

### Why I think it is worth a line (and why it is low severity)

- Internal package/struct names are exposed to any API client. It is only information disclosure about source layout, nothing exploitable.
- The message is not actionable for the audience of this endpoint (Python/JavaScript SDK callers), while the validator's own wording is.
- It suggests validation runs *around* decoding only partially, so future malformed shapes may take the same path.

No functional impact found: both requests fail with 400 and the server stays healthy. I am filing only this one issue; other observations from the same test run were either already tracked upstream or turned out to be documented behaviour (`n` unsupported, context-length truncation).

### Version

```
ollama version is 0.40.19
macOS 27.0.1 (arm64), model smollm2:135m
```
Reproduced 2/2, and also seen with the native `/api/chat` endpoint when `messages` is a string.
