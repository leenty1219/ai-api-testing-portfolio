# ai-qa-sample — LLM 流式接口测试样本（全部真实执行）

这是一份可直接给雇主看的「AI 产品测试」作品样本。内容物全部来自本机真实执行：被测系统（SUT）是我自己写的最小 LLM 流式接口 demo，**跑出来的 bug 皆为真实缺陷**，有 repro 脚本和日志；无编造、无伪造截图。

## 目录

```
server/mock-llm-server.mjs     SUT：零依赖 OpenAI 兼容流式接口（Node 18+），确定性 stub 模型，可离线跑
tests/test_llm_api.py          自动化测试套件（16 用例，纯 stdlib，可指向任意 OpenAI 兼容端点）
tests/quality_eval.py          LLM 输出质量探针（7 条：JSON 模式/引用接地/算术/未知拒答/指令遵循/注入抵抗/确定性）
tests/repro/bug0X_*.py         5 个 bug 的独立复现脚本（各自起进程、自证、退出码 0）
test-plan.md                   一页测试方案：范围、方法、通过标准、不测什么
test-execution-log.md          23 条真实执行记录（16 功能/韧性 + 7 质量），含过/不过与证据位置
bugs/BUG-01..05.md             5 份 bug 报告（行业格式：标题/环境/步骤/实际/预期/影响/证据/建议）
backlog.md                     已观测但本次未成报告的 4 项（含严重度与理由）
evidence/                      原始证据：results.json、每次 run 的 SUT 日志、repro 输出、quality 结果
run-all.sh                     一条命令重跑全部
```

## 一条命令复跑

```bash
cd work/ai-qa-sample && ./run-all.sh          # 约 2 分钟，会在 evidence/ 下新增一次 run
```

单独跑某一项：

```bash
node server/mock-llm-server.mjs &                                   # 或让套件托管
python3 tests/test_llm_api.py --server-cmd "node server/mock-llm-server.mjs"
python3 tests/quality_eval.py --base-url http://127.0.0.1:8787
python3 tests/repro/bug02_cross_request_leak.py
```

对真实端点复用同一套件：

```bash
python3 tests/test_llm_api.py --base-url https://api.openai.com --api-key "$OPENAI_API_KEY"
```

## 本次结果（2026-11-29，本机）

| 维度 | 用例 | 通过 | 失败 |
|---|---|---|---|
| 接口正确性 / schema | 6 | 5 | 1（无 `[DONE]`/`finish_reason`/`usage`） |
| 并发 / 隔离 / 容量 | 3 | 1 | 2（跨请求串台；无限流） |
| 超时 / 断流 / 资源回收 | 2 | 0 | 2（挂死、孤儿流） |
| 异常输入 / 限额 | 4 | 1 | 3（崩溃、无 413、忽略 `max_tokens`） |
| LLM 输出质量 | 7 | 1 | 6（格式漂移、幻觉引用、算术错、编造端点、不听长度、注入回显） |

5 份 bug 报告取的是影响面最大的 5 条；其余 4 条在 `backlog.md` 里列明严重度与理由——**报告数不是"凑满 5 条"，而是按影响排序去掉低价值的**。

## 其他产出（本轮补齐）

- `README.en.md` — 英文门面页（英文摘要 + 5 个 bug 表 + 运行方式 + **Found in the wild**）
- `bugs/en/BUG-01..05.md` — 5 份报告的英文版（SUT / repro steps / severity / impact 术语按行业习惯）
- `real-model-report.en.md` — 真实模型数据英文摘要（含花费：30 次请求 ≈ $0.0032）
- `oss/` — 真实开源产品实战：Ollama 0.40.19 本地跑出的 4 个真问题 + 4 份 upstream issue 草稿 + 未确证观察
- `tests/probe_oss_matrix.py` — OpenAI 兼容性矩阵（可打任意端点：`n` / `stream_options` / `max_completion_tokens` / 错误面 / 上下文超限 / 并发）

## 诚实边界（雇主会问，先写在明面上）

1. **SUT 是我方自建 demo**，不是某家厂商的产品。目的是展示方法论、可复用的自动化、以及 bug 报告写法；缺陷是真的，但目标是我自己选的，风险等级由我按 SLO 判定。
2. **模型是确定性 stub**，所以输出质量那 6 条失败是"评测器能抓住这些失败模式"的证明（格式漂移、无出处的章节引用、算术不自洽、编造内部端点、忽略长度约束、注入回显）。把 `--base-url` 指向真实厂商端点即可得到真模型数据——这一步需要 API key，我这边没有。
3. 未做：真实第三方产品的授权范围内测试、多模态、工具调用（function calling）、RAG 检索质量、成本/Token 计费准确性、负载到容量拐点（只做到 40 并发）。
