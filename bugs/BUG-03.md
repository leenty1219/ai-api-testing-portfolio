# BUG-03 上游卡住时服务端没有 idle/总超时，连接被永久挂起（客户端只能自杀）

| 字段 | 内容 |
|---|---|
| 编号 | BUG-03 |
| 严重度 | **High**（P0） |
| 类型 | 可靠性 / 超时控制 / 资源泄露 |
| 复现率 | 100%（每次 `STALL` 输入都挂住） |
| 组件 | `server/mock-llm-server.mjs` → `streamCompletion()`：停发帧后既不写错误帧、也不 `res.end()`、也不 `res.destroy()` |
| 发现方式 | `tests/test_llm_api.py` TC-10 |
| 复现脚本 | `tests/repro/bug03_no_idle_timeout.py`；证据 `evidence/repro/bug03_no_idle_timeout.log` |

## 环境

- macOS 27.0.1；Node v26.8.1；客户端超时设为 45s 以区分"服务端关"与"客户端关"。

## 复现步骤

1. 启动 SUT。
2. 发送流式请求，prompt 含 `STALL`（模拟上游模型卡住/不返回 token 的真实故障态）：
   `POST /v1/chat/completions {"stream":true,"messages":[{"role":"user","content":"STALL please"}]}`
3. 客户端不设短超时，等待 45s，观察是否由服务端结束连接。
4. 同时在另一连接读 `GET /metrics`。

## 实际结果

```
client aborted after 45.0s (timeout: timed out)
frames received: 0
server-side metrics while client is gone: active_streams=1 requests_total=3
```

服务端在 2 帧之后停止输出，此后**既不发数据也不关闭连接**；连接一直挂到客户端自己超时。`/metrics` 显示该流仍记为 active。

## 预期结果

- 服务端设 idle 超时（建议 15–30s 内无 token 即判定上游卡住），随后关闭 SSE 连接（发送 `finish_reason:"error"` 或 `event: error` 帧，再 `res.end()`），并释放该流；
- 对非流式请求返回 504；
- `active_streams` 在超时后归零。

## 影响

- 单条挂起连接会一直占用一个连接/一个生成上下文；在 `keep-alive` + 移动网络场景下**大量"僵尸请求"不释放**，逐步吃掉连接数与内存，最终新用户连不上（雪崩式而不是报错式故障）。
- 客户端 SB/前端无法区分"还在生成"与"已经死掉"，只能靠自家超时兜底 → 用户看到转圈到超时，且后端计费/统计把这类请求计为成功（见 BUG-05 的关联影响）。
- 无错误日志可查：进程不报错，监控看不到异常。

## 证据

- 45s 挂死 + 服务端 metrics 快照：`evidence/repro/bug03_no_idle_timeout.log`
- 套件记录：`evidence/run-20261129/results.json` → `TC-10`（`client had to abort after 35.0s: timeout: timed out`）

## 修复建议

1. 每个流一个 watchdog：`recordActivity()` 时重置计时器，超时则 `res.end()`/`destroy()` 并记结构化日志（`event=upstream_idle_timeout`）；
2. 同时设"总时长上限"，防慢速滴流（token 每 20s 一个）绕过 idle 超时；
3. 客户端契约上补 `event: error` 帧，让前端能显示"生成中断，可重试"；
4. 回归：TC-10 断言"服务端先关连接、耗时 < 30s"，以及 `active_streams` 归零。
