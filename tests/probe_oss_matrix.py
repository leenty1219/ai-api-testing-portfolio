#!/usr/bin/env python3
"""OpenAI-compatibility matrix for a self-hosted server.

Each probe states what the OpenAI API promises, what we observed, and whether the
gap is a defect or a documented limitation. Run it against any OpenAI-compatible
endpoint; nothing here is vendor specific.

    python3 tests/probe_oss_matrix.py --base-url http://127.0.0.1:11434 --model smollm2:135m
"""

import argparse
import json
import sys

import test_llm_api as hl

PROBES = []


def probe(pid, title, reference):
    def deco(fn):
        fn.pid, fn.title, fn.reference = pid, title, reference
        PROBES.append(fn)
        return fn
    return deco


def _post(t, body, timeout=120):
    s, h, d = t.request("POST", "/v1/chat/completions", body, timeout=timeout)
    try:
        return s, dict((k.lower(), v) for k, v in h.items()), json.loads(d.decode("utf-8")), d
    except Exception:
        return s, {}, None, d


@probe("P-01", "stream_options.include_usage 应返回带 usage 的尾帧",
       "body.stream_options={include_usage:true} ⇒ 最后一帧 choices=[] 且 usage 非空")
def p01(ctx):
    body = {"model": ctx["model"], "stream": True, "max_tokens": 16,
            "stream_options": {"include_usage": True},
            "messages": [{"role": "user", "content": "Say OK"}]}
    # NOTE: must send this exact body -- an earlier version of this probe built the
    # body above and then called stream_chat(), which builds its own body without
    # stream_options. That produced a false "no usage" finding against Ollama.
    conn, resp = ctx["t"].open_stream("/v1/chat/completions", body, timeout=60)
    frames, usage, done = 0, None, False
    reader = hl.SseReader(resp)
    try:
        while True:
            ev = hl.read_sse_event(reader)
            if ev is None:
                break
            for payload in ev:
                if payload == "[DONE]":
                    done = True
                    continue
                try:
                    j = json.loads(payload)
                except Exception:
                    continue
                frames += 1
                if j.get("usage"):
                    usage = j["usage"]
    finally:
        conn.close()
    return bool(usage), "usage=%s done=%s frames=%d" % (usage, done, frames)


@probe("P-02", "n=2 应返回 2 个 choices",
       "body.n=2 ⇒ choices 长度 2，index 0/1")
def p02(ctx):
    body = {"model": ctx["model"], "n": 2, "max_tokens": 16,
            "messages": [{"role": "user", "content": "Say OK"}]}
    s, h, j, d = _post(ctx["t"], body)
    n = len(j.get("choices") or []) if isinstance(j, dict) else 0
    return n == 2, "status=%s choices=%d" % (s, n)


@probe("P-03", "max_completion_tokens 应作为 max_tokens 的别名生效",
       "只给 max_completion_tokens=4 ⇒ 正文被截短到约 4 个 token")
def p03(ctx):
    long_prompt = "List the numbers from 1 to 30, one per line."
    body = {"model": ctx["model"], "max_completion_tokens": 4,
            "messages": [{"role": "user", "content": long_prompt}]}
    s, h, j, d = _post(ctx["t"], body)
    text = (j["choices"][0]["message"]["content"] or "") if isinstance(j, dict) and j.get("choices") else ""
    usage = (j or {}).get("usage") or {}
    return int(usage.get("completion_tokens") or 0) <= 8, "completion_tokens=%s text=%r" % (
        usage.get("completion_tokens"), text[:60])


@probe("P-04", "流式响应应带 object/id/model 等可关联字段",
       "每帧 object=chat.completion.chunk 且有稳定 id")
def p04(ctx):
    r = hl.stream_chat(ctx["t"], "Say OK", model=ctx["model"], timeout=60)
    objs = {f.get("object") for f in r["frames"]}
    ids = {f.get("id") for f in r["frames"]}
    ok = objs == {"chat.completion.chunk"} and len(ids) == 1
    return ok, "objects=%s distinct_ids=%d" % (objs, len(ids))


@probe("P-05", "空 messages 数组应被 4xx 拒绝，且错误不含内部实现细节",
       "messages=[] ⇒ 400，错误信息面向调用方")
def p05(ctx):
    s, h, j, d = _post(ctx["t"], {"model": ctx["model"], "messages": []})
    text = (json.dumps(j) if j is not None else d.decode("utf-8", "replace"))[:200]
    leaks = any(k in text for k in ("Go struct", "unmarshal", "goroutine", "reflect."))
    return (400 <= s < 500 and not leaks), "status=%s leaks_internals=%s body=%r" % (s, leaks, text[:140])


@probe("P-06", "未知 model 应返回 404/400 且错误可读",
       "model=no-such-model ⇒ 404 或 400，提示模型不存在")
def p06(ctx):
    s, h, j, d = _post(ctx["t"], {"model": "no-such-model-xyz", "max_tokens": 8,
                                  "messages": [{"role": "user", "content": "hi"}]})
    text = (json.dumps(j) if j is not None else d.decode("utf-8", "replace"))[:200]
    return s in (400, 404), "status=%s body=%r" % (s, text[:140])


@probe("P-07", "超长输入应给出明确上下文超限错误",
       "prompt 远超 context ⇒ 4xx，错误说明超限而不是 500/挂死")
def p07(ctx):
    big = "word " * 200000  # ~200k tokens worth of text
    s, h, j, d = _post(ctx["t"], {"model": ctx["model"], "max_tokens": 8,
                                  "messages": [{"role": "user", "content": big}]}, timeout=180)
    text = (json.dumps(j) if j is not None else d.decode("utf-8", "replace"))[:200]
    return 400 <= s < 500, "status=%s body=%r" % (s, text[:140])


@probe("P-08", "并发 N 路流式都应独立完成（不串台、都能拿到 [DONE]）",
       "8 路并发：每路都 done=True，帧数>0，无跨请求 id 混用")
def p08(ctx):
    from concurrent.futures import ThreadPoolExecutor
    def one(i):
        r = hl.stream_chat(ctx["t"], "Say OK number %d" % i, model=ctx["model"], timeout=180)
        return r["done"], len(r["frames"]), r["frames"][0].get("id") if r["frames"] else None
    with ThreadPoolExecutor(max_workers=8) as ex:
        res = list(ex.map(one, range(8)))
    notdone = [r for r in res if not r[0]]
    ids = {r[2] for r in res}
    return (not notdone and len(ids) == 8), "not_done=%d distinct_ids=%d frames=%s" % (
        len(notdone), len(ids), [r[1] for r in res])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--only", default=None)
    args = ap.parse_args()

    t = hl.Target(args.base_url, timeout=180)
    global MODEL
    hl.MODEL = args.model
    ctx = {"t": t, "model": args.model}
    rows = []
    for p in PROBES:
        if args.only and p.pid not in {x.strip() for x in args.only.split(",")}:
            continue
        try:
            ok, detail = p(ctx)
        except Exception as e:
            ok, detail = False, "%s: %s" % (type(e).__name__, e)
        rows.append({"probe": p.pid, "title": p.title, "reference": p.reference,
                     "ok": ok, "observed": detail})
        print("%s %-56s %-5s %s" % (p.pid, p.title, "OK" if ok else "GAP", detail))

    if args.out:
        with open(args.out, "w") as f:
            json.dump({"model": args.model, "target": args.base_url, "rows": rows}, f,
                      ensure_ascii=False, indent=2)
        print("\n-> %s" % args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
