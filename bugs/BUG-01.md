# BUG-01 非法 JSON / 结构错误的请求体会导致整个服务进程退出（未捕获异常）

| 字段 | 内容 |
|---|---|
| 编号 | BUG-01 |
| 严重度 | **Critical**（P0） |
| 类型 | 可用性 / 健壮性 / 输入校验（单请求 DoS） |
| 复现率 | 100%（3/3） |
| 组件 | `server/mock-llm-server.mjs` → `handleCompletions()`（`JSON.parse` 与 `messages` 校验未包裹错误处理，且在 `req.on('end')` 回调中同步抛出） |
| 发现方式 | `tests/test_llm_api.py` TC-12 / TC-13 |
| 复现脚本 | `tests/repro/bug01_malformed_json_crashes.py`；证据 `evidence/repro/bug01_malformed_json_crashes.log` |

## 环境

- macOS 27.0.1；Node v26.8.1；SUT 单进程监听 `127.0.0.1:8787`（`TICK_MS=25`）。客户端 Python 3.8.10 / 标准库 `http.client`。

## 复现步骤

1. 启动 SUT：`node server/mock-llm-server.mjs`
2. 发起一个正常的流式请求（模拟在途用户）：
   `POST /v1/chat/completions {"stream":true,"messages":[{"role":"user","content":"a perfectly good long generation"}]}`
3. 另起一个请求，发送截断的 JSON：
   `POST /v1/chat/completions`，body 为 `{"messages": [`
4. 观察：第 3 步的连接被直接重置（无任何响应）；随后 `GET /healthz` 也失败。

## 实际结果

```
HTTP result: status=None error='RemoteDisconnected: Remote end closed connection without response'
SUT alive: False  exit code: 1
stderr:
  SyntaxError: Unexpected end of JSON input
      at JSON.parse (<anonymous>)
      at handleCompletions (…/server/mock-llm-server.mjs:218:21)
      at IncomingMessage.<anonymous> (…/mock-llm-server.mjs:248:7)
  Node.js v26.8.1
```

TC-13（合法 JSON 但结构错误，`{"messages":"not-an-array"}`）走同一路径：进程 rc=1 退出。套件为继续执行被迫重启 SUT 两次（`results.json` 中 `sut_restarts=2`）。

## 预期结果

- 返回 4xx（400 或 422），body 为统一 JSON 错误包，例如 `{"error":{"type":"invalid_request_error","message":"body is not valid JSON"}}`；
- 不输出堆栈给客户端；
- 服务保持存活，其他在途请求不受影响。

## 影响

- **任一未鉴权客户端一个畸形请求即可打挂整个实例**，并把所有在途流式会话一起中断（本次已实证：正常流与崩溃请求同进程，流被切断）。
- 若前面有负载均衡/多副本，攻击者可在副本间轮转持续制造 5xx；日志里只有进程退出，无请求级错误记录，排障成本高。
- 属"最廉价的 DoS"：单条 ~16 字节的请求体。

## 证据

- 崩溃堆栈与退出码：`evidence/repro/bug01_malformed_json_crashes.log`
- 套件记录：`evidence/run-20261129/results.json` → `TC-12`、`TC-13`（`SUT exited rc=1`）
- SUT 三次启动日志：`evidence/run-20261129/sut-run1..3.log`

## 修复建议

1. 用 `try/catch` 包裹 body 解析与 schema 校验，统一映射为 4xx JSON 错误包；建议引入 schema 校验器（zod/ajv 等价物）而非手写 if。
2. 给 HTTP 层加兜底：`process.on('uncaughtException' | 'unhandledRejection')` 记结构化日志并优雅退避，至少不要静默灭进程。
3. 补回归：`TC-12/13` 加入 CI，断言 4xx + `alive=True` + 响应不含 `at Object.`/`node:internal`。
