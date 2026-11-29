# BUG-05 流式响应缺少终止契约（无 `[DONE]`、`finish_reason` 恒为 null、从不返回 `usage`）

| 字段 | 内容 |
|---|---|
| 编号 | BUG-05 |
| 严重度 | **Medium**（P1，互操作性） |
| 类型 | 接口契约 / SDK 兼容性 / 计费与截断判定 |
| 复现率 | 100%（每个流式响应） |
| 组件 | `server/mock-llm-server.mjs` → `streamCompletion()` 末帧为 `delta:{content:""}` + `finish_reason:null`，随后直接 `res.end()`；整个流不发送 `usage` |
| 发现方式 | `tests/test_llm_api.py` TC-04 |
| 复现脚本 | `tests/repro/bug05_stream_termination_contract.py`；证据 `evidence/repro/bug05_stream_termination_contract.log` |

## 环境

- macOS 27.0.1；Node v26.8.1；客户端按 OpenAI SSE 约定解析（读 `data:` 行、识别 `[DONE]`）。

## 复现步骤

1. 启动 SUT。
2. 发起一次正常流式请求：`POST /v1/chat/completions {"stream":true,"messages":[{"role":"user","content":"explain streaming"}]}`
3. 逐帧解析，检查：是否出现 `data: [DONE]`、任一帧 `choices[0].finish_reason` 是否为非 null、是否收到 `usage`。

## 实际结果

```
frames: 14
finish_reasons seen: []
saw 'data: [DONE]' : False
usage received     : None
last frame         : [{'index': 0, 'delta': {'content': ''}, 'finish_reason': None}]
reconstructed text : 'l is deterministic, so answers are reproducible across runs.'
```

正文完整，但**没有任何终止信号**：无 `[DONE]`、`finish_reason` 全为 null、无 `usage`。非流式响应反而是完整的（`finish_reason="stop"` + `usage`）——即同一接口两条路径契约不一致。

## 预期结果

- 末帧 `choices[0].finish_reason` ∈ {`stop`,`length`,`content_filter`}；
- 流以单独的 `data: [DONE]` 结束；
- 提供 `usage`（`stream_options.include_usage` 或末帧附加），以便计费/统计；
- `max_tokens` 触发截断时 `finish_reason="length"`（当前 `max_tokens` 本身也被忽略，见 `backlog.md` B-01）。

## 影响

- **无法区分"说完"与"断了"**：BUG-01/03/04 造成的断流在客户端看与正常结束**完全一样**，客户端只能显示残缺答案而不提示重试；这也是为什么本缺陷把其他三个缺陷的可见性全部掩盖了。
- **SDK 互操作失败**：按 OpenAI 约定实现的客户端/网关（LangChain、Vercel AI SDK、自研代理）依赖 `[DONE]` 关闭生成、依赖 `finish_reason` 判断截断；缺 `usage` 时下游 token 计费与配额统计失真（只能估算或记 0）。
- 数据管道会把"未完成"的回答当成品落库/入向量库，污染下游检索。

## 证据

- 14 帧完整解析与末帧结构：`evidence/repro/bug05_stream_termination_contract.log`
- 套件记录：`evidence/run-20261129/results.json` → `TC-04`（`done=False finish_reasons=[] usage=None`）

## 修复建议

1. 收尾统一：末帧带 `finish_reason:"stop"`（截断用 `length`），随后单独发 `data: [DONE]\n\n`；
2. 支持 `stream_options.include_usage`，在最后补一帧 `usage`；
3. 与非流式共用同一个"完成对象"构造函数，保证两条路径字段一致（这是本次不一致的根因）；
4. 回归：TC-04 断言 `done=True` + `finish_reason` + `usage`；再加一条"客户端在 `[DONE]` 前断网，应报截断而非成功"的用例。
