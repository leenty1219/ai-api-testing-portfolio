# BUG-02 并发流式请求共享同一个生成游标，导致跨请求内容串台（彼此读到对方 prompt 与答案）

| 字段 | 内容 |
|---|---|
| 编号 | BUG-02 |
| 严重度 | **Critical**（P0） |
| 类型 | 数据完整性 / 多租户隔离（跨会话信息泄漏） |
| 复现率 | 100%（8/8 路并发全部错误） |
| 组件 | `server/mock-llm-server.mjs` → 模块级 `let cursor = {id,text,pos}`，`streamCompletion()` 每帧从共享游标切片 |
| 发现方式 | `tests/test_llm_api.py` TC-07 |
| 复现脚本 | `tests/repro/bug02_cross_request_leak.py`；证据 `evidence/repro/bug02_cross_request_leak.log` |

## 环境

- macOS 27.0.1；Node v26.8.1；SUT 单进程；8 路并发（`ThreadPoolExecutor`，全部流式）。

## 复现步骤

1. 启动 SUT。
2. 同时发起 8 个**不同**prompt 的流式请求，prompt 形如 `MARKER-00 write about topic 00` … `MARKER-07 …`。
3. 重组每路响应的 `delta.content`，与自己的 prompt 标记比对。

## 实际结果

```
expected   own?      first 64 chars of received text
MARKER-00  NO        'ER-07 write about topic hes. For this demo the m'
MARKER-01  NO        'Short answer about "MARKhen the generation finis'
MARKER-02  NO        '07": the streaming path odel is deterministic, s'
MARKER-03  NO        'emits one SSE frame per o answers are reproducib'
MARKER-04  NO        'token, the client is exple across runs.'
...
lengths: [48, 48, 48, 48, 34, 24, 24, 24]     # 正常单路应为 ~300 字符
```

8 路响应全部既丢失自己的标记，又包含其他请求的 prompt 片段（如 `MARKER-07`）；答案被切成 24 字符的碎片分给不同请求，多数请求只拿到 1 帧就结束。

## 预期结果

每路响应只包含自己的 prompt 内容，正文长度与非并发时一致（`~300` 字符），8 路互不干扰。

## 影响

- **会话隔离被破坏**：A 用户的 prompt 片段出现在 B 用户的回答里——若 prompt 含客户名、工单号、私有数据，即构成跨租户数据泄露（这在本样本里是被测系统自身的缺陷，但同类缺陷在真实 LLM 网关里属最高等级）。
- 输出不可用：8 路里 8 路答案残缺（长度 24–48 vs 预期 300），对用户表现为"回答说到一半断了/内容错乱"，且**不报错**，监控看不出来。
- 复现不需要攻击技巧：任何两个同时在用的用户就会触发。

## 证据

- 交错片段与长度：`evidence/repro/bug02_cross_request_leak.log`
- 套件记录：`evidence/run-20261129/results.json` → `TC-07`（`leaks=8`，`lens=[48,48,48,48,34,24,24,24]`）

## 修复建议

1. 生成状态一律放请求作用域（`const cursor = {...}` 建在 `streamCompletion()` 内），禁止模块级可变状态；
2. 单测护栏：并发 N 路、断言每路只含自身标记（即本仓库 TC-07）；
3. 复跑压测时同时断言"每路长度 == 单路长度"，可捕获该类回归。
