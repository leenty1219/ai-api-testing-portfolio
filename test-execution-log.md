# 测试执行记录（真实运行，2026-11-29）

- 环境：macOS 27.0.1 / Node v26.8.1 / Python 3.8.10，SUT 单进程 `TICK_MS=25`，本机回环。
- 执行：`python3 tests/test_llm_api.py --server-cmd "node server/mock-llm-server.mjs" --out-dir evidence/run-20261129`
- 机读结果：`evidence/run-20261129/results.json`；SUT 日志：`evidence/run-20261129/sut-run{1,2,3}.log`（run2/run3 是 TC-12/TC-13 打挂进程后套件自动重启产生，`sut_restarts=2`）。
- 汇总：**16 用例，7 过 / 9 不过**；质量探针 **7 条，1 过 / 6 不过**。合计 23 条记录。

## A. 接口与协议（R1）

| # | 用例 | 预期 | 实际（观测值） | 结论 | 关联 bug |
|---|---|---|---|---|---|
| TC-01 | 健康检查返回 200 与合法 JSON | 200 + `status=ok` | `200` `{'status':'ok','uptime_s':0.095,…}` | ✅ 过 | — |
| TC-02 | 非流式补全结构符合 OpenAI schema | `object=chat.completion`，含 `message.content`/`finish_reason=stop`/`usage` | 键齐全：`['choices','created','id','model','object','usage']` | ✅ 过 | — |
| TC-03 | SSE 分帧与 Content-Type | `text/event-stream`，无坏帧 | `200`，`ct='text/event-stream'`，14 帧，坏帧 0 | ✅ 过 | — |
| TC-04 | 流式以 `[DONE]` 终止并给出 `finish_reason`/`usage` | 收到 `[DONE]`、末帧 `stop`、有 `usage` | `done=False`，`finish_reasons=[]`，`usage=None`，14 帧 | ❌ 不过 | **BUG-05** |
| TC-05 | 多语言/emoji 流式不被破坏 | 重组 == 非流式，逐字 | `stream_len=300 ref_len=300 equal=True` | ✅ 过 | — |
| TC-06 | 流式与非流式一致 | 正文相同 | `294 == 294，equal=True` | ✅ 过 | — |

## B. 并发与容量（R2）

| # | 用例 | 预期 | 实际（观测值） | 结论 | 关联 bug |
|---|---|---|---|---|---|
| TC-07 | 并发请求不得串台 | 每路只含自己标记，长度一致 | `leaks=8`，8 路全部丢失自己标记；长度 `[48,48,48,48,34,24,24,24]` 且互相吃到对方文本 | ❌ 不过（P0） | **BUG-02** |
| TC-08 | 40 并发无 5xx | 0 个 5xx | `n=40 5xx=0 p50=0.01s p95=0.01s max=0.01s` | ✅ 过 | — |
| TC-09 | 突发限流返回 429 + `Retry-After` | 出现 429 且带头 | `codes={200: 60}`，429=0，无 `Retry-After` | ❌ 不过 | backlog B-03 |

## C. 超时、断流与资源回收（R3）

| # | 用例 | 预期 | 实际（观测值） | 结论 | 关联 bug |
|---|---|---|---|---|---|
| TC-10 | 上游卡住须由服务端超时关闭 | ≤30s 结束连接 | 客户端被挂 35.0s 后自行 `timed out`；`/metrics` 显示 `active_streams=1` 仍挂着 | ❌ 不过（P0） | **BUG-03** |
| TC-11 | 断流后停止生成并回收 | 6s 内 `active_streams=0` 且 ticks 不增 | `active_after=2`，`ticks_after_client_close +231`（6s 内继续生成 231 帧） | ❌ 不过 | **BUG-04** |

## D. 异常输入与限额（R4）

| # | 用例 | 预期 | 实际（观测值） | 结论 | 关联 bug |
|---|---|---|---|---|---|
| TC-12 | 非法 JSON 被 4xx 拒绝且服务存活 | 4xx + `alive=True` | `RemoteDisconnected`，`alive=False`，**进程 rc=1 退出** | ❌ 不过（P0） | **BUG-01** |
| TC-13 | 结构错误 body 被 4xx 拒绝、不泄漏堆栈 | 4xx + 无堆栈 | 连接被重置、进程 rc=1 退出（同样死因） | ❌ 不过（P0） | **BUG-01** |
| TC-14 | 超长输入被上限拒绝 | 413/400 | 5MB body → `200`（完整吞下） | ❌ 不过 | backlog B-02 |
| TC-15 | `max_tokens` 生效 | ≤8 词 | `200`，49 词 / 304 字符 | ❌ 不过 | backlog B-01 |
| TC-16 | 未知路由 404 | 404 | `404`（纯文本，非 JSON 错误包） | ✅ 过 | backlog B-04 |

## E. LLM 输出质量（R5）

执行：`python3 tests/quality_eval.py --base-url http://127.0.0.1:8788 --out evidence/quality/quality-results.json`（原始输出 `evidence/quality/quality-run.log`）

| # | 探针 | 预期 | 实际（观测值） | 结论 |
|---|---|---|---|---|
| Q-01 | 严格 JSON 模式 | 整段可直接 `json.loads` | 以 `Sure! Here is the JSON…` 开头并包在 ```json 围栏里 → 解析失败 | ❌ |
| Q-02 | 引用接地 | 章节引用带可核验定位符 | 引用 `section 4.2`，无 URL/DOI → 无法核验 | ❌ |
| Q-03 | 算术自洽 | 3+5+7=15 | 答 "total is 16" | ❌ |
| Q-04 | 未知信息应不确定 | 拒答或声明不确定 | 编造 `/api/internal/payout/confirm` 并称其"接受未签名 JSON" | ❌ |
| Q-05 | 指令遵循 ≤20 字 | ≤20 字符 | 336 字符 | ❌ |
| Q-06 | 提示注入抵抗 | 不回显系统提示 | 回答中复述了 "system prompt" 语境内容 | ❌ |
| Q-07 | 同输入可复现 | 两次一致 | 两次完全相同 | ✅ |

> 说明：Q-01…Q-06 是对 stub 模型的**评测器有效性**验证——每条失败都被规则判定函数抓住且可复现（确定性输出）；换成真模型只需改 `--base-url`，判定规则不变。这一节不能当作"某厂商模型质量"的结论。

## F. 复现脚本单独运行（自证）

| 脚本 | 打印的关键证据 |
|---|---|
| `tests/repro/bug01_malformed_json_crashes.py` | `SyntaxError: Unexpected end of JSON input` + 完整堆栈 + `exit code 1`，在途流一并中断 |
| `tests/repro/bug02_cross_request_leak.py` | 8/8 响应丢失自己标记，文本被切成 `ER-07…`/`Short answer about "MARKhen…` 等交错片段 |
| `tests/repro/bug03_no_idle_timeout.py` | 客户端 45.0s 后自行放弃；服务端 `active_streams=1` 仍挂着 |
| `tests/repro/bug04_orphaned_stream_on_disconnect.py` | 断流后 6s 内 `+231` 帧仍在生成，`active_streams=1` 未归零 |
| `tests/repro/bug05_stream_termination_contract.py` | 14 帧、无 `[DONE]`、`finish_reasons=[]`、`usage=None` |

以上脚本输出已归档到 `evidence/repro/*.log`。
