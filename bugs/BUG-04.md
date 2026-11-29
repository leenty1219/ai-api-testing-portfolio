# BUG-04 客户端断流后服务端继续生成且不回收流（容量泄漏，指标可证）

| 字段 | 内容 |
|---|---|
| 编号 | BUG-04 |
| 严重度 | **High**（P1） |
| 类型 | 资源管理 / 资源泄露（孤儿生成） |
| 复现率 | 100%（每次断流都继续生成） |
| 组件 | `server/mock-llm-server.mjs` → 无 `req.on('close')` / `res.on('close')` 处理；`setInterval` 在连接关闭后继续跑，仅在 `res.destroyed` 时计数，不 `clearInterval`、不递减 `active_streams` |
| 发现方式 | `tests/test_llm_api.py` TC-11 |
| 复现脚本 | `tests/repro/bug04_orphaned_stream_on_disconnect.py`；证据 `evidence/repro/bug04_orphaned_stream_on_disconnect.log` |

## 环境

- macOS 27.0.1；Node v26.8.1；客户端读 3 帧后主动关闭 socket（等价于浏览器关标签页/移动端切后台断流）。

## 复现步骤

1. 启动 SUT，记录 `GET /metrics`：`active_streams=0`。
2. 发起流式请求，读到第 3 帧后**直接关闭连接**。
3. 立即读 `GET /metrics`，等待 6s 再读一次，比较 `active_streams` 与 `ticks_after_client_close`。

## 实际结果

```
before: active_streams=0 ticks_after_client_close=0
client read 3 frames then closed the socket
after 6s: active_streams=1  ticks_after_client_close +231  orphaned_generations=0
```

断开后 6 秒内仍生成了 **231** 个帧；`active_streams` 停在 1 未归零；`orphaned_generations` 仍为 0（说明连"孤儿"都没被识别/计数）。

## 预期结果

连接关闭事件到达后：立即 `clearInterval`、中止上游生成、`active_streams -= 1`，并计入 `client_disconnects`；6s 内 `active_streams == 0` 且 `ticks_after_client_close` 不再增长。

## 影响

- **容量按用户行为流失**：用户越多、越爱中途放弃（真实场景中占比很高），僵尸生成越多；每次生成都占 CPU/上游额度。
- 与 BUG-03 叠加：断开+卡住两类流都不释放，`active_streams` 长期只增不减，容量估算和自动扩缩容全部失真。
- 接真实模型后直接**烧钱**：用户已走，token 仍按量计费。
- 指标本身给了错误的安全感（`orphaned_generations=0`）。

## 证据

- 断流前后 metrics 差值：`evidence/repro/bug04_orphaned_stream_on_disconnect.log`
- 套件记录：`evidence/run-20261129/results.json` → `TC-11`（`active_after=2`，`ticks_after_client_close_delta=231`）

## 修复建议

1. 在请求上注册 `res.on('close')`（Node ≥16 用 `res.on('close')` 而非 `req.on('aborted')`）：关闭时 `clearInterval`、标记 `aborted`、递减 `active_streams`、累计 `client_disconnects`；
2. `orphaned_generations` 的语义修正：连接已断且仍在生成时即时 +1，而不是等到生成结束才判；
3. 回归：TC-11 断言 6s 内归零；再加一个 30 分钟 soak，断言 `active_streams` 与 RSS 不掉链。
