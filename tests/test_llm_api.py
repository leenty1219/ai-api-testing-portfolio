#!/usr/bin/env python3
"""Reusable functional / resilience test suite for an OpenAI-compatible LLM endpoint.

Runs against any base URL (local stub or a real vendor endpoint). Zero third-party
dependencies: Python 3.8+ stdlib only.

    # managed mode: suite starts and (re)starts the demo server itself
    python3 tests/test_llm_api.py --server-cmd "node server/mock-llm-server.mjs"

    # against an already running / remote endpoint
    python3 tests/test_llm_api.py --base-url https://api.example.com --api-key $KEY

Exit code: 0 if every case passed, 1 otherwise. Writes results.json into --out-dir
and prints a markdown-ready table.
"""

import argparse
import http.client
import json
import os
import shutil
import socket
import statistics
import subprocess
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

RESULTS = []

# model id used when a case does not pass one explicitly (set by --model)
MODEL = "stub-llm-1"


# --------------------------------------------------------------------------- http

class Target:
    def __init__(self, base_url, api_key=None, timeout=10.0):
        u = urllib.parse.urlsplit(base_url)
        self.scheme = u.scheme
        self.host = u.hostname
        self.port = u.port or (443 if u.scheme == "https" else 80)
        self.prefix = u.path.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    def _conn(self, timeout=None):
        cls = http.client.HTTPSConnection if self.scheme == "https" else http.client.HTTPConnection
        return cls(self.host, self.port, timeout=timeout or self.timeout)

    def headers(self):
        h = {"content-type": "application/json"}
        if self.api_key:
            h["authorization"] = "Bearer " + self.api_key
        return h

    def request(self, method, path, body=None, timeout=None, raw=None):
        conn = self._conn(timeout)
        payload = raw if raw is not None else (json.dumps(body) if body is not None else None)
        try:
            conn.request(method, self.prefix + path, body=payload, headers=self.headers())
            r = conn.getresponse()
            data = r.read()
            return r.status, dict(r.getheaders()), data
        finally:
            conn.close()

    def open_stream(self, path, body, timeout=60.0):
        """Returns an open (conn, resp) pair for SSE consumption; caller closes conn."""
        conn = self._conn(timeout)
        conn.request("POST", self.prefix + path, body=json.dumps(body), headers=self.headers())
        resp = conn.getresponse()
        return conn, resp

    def json_or_text(self, status, headers, data):
        try:
            return json.loads(data.decode("utf-8"))
        except Exception:
            return data.decode("utf-8", "replace")


class SseReader:
    """Byte-level SSE reader that works for both chunked and non-chunked bodies.

    Deliberately does NOT use resp.fp.readline(): for Transfer-Encoding: chunked
    that file object yields raw chunk-size lines ("e4\r\n"), which silently
    corrupts event framing. Found while testing a real server whose chunks pack
    several events each; the local stub happened to write one event per chunk and
    hid it. Uses resp.read1() and splits on the blank-line event terminator.
    """

    def __init__(self, resp, max_buffer=1 << 20):
        self.resp = resp
        self.buf = b""
        self.eof = False
        self.max_buffer = max_buffer

    def _fill(self):
        if self.eof:
            return False
        chunk = self.resp.read1(8192)
        if not chunk:
            self.eof = True
            return False
        self.buf += chunk
        if len(self.buf) > self.max_buffer:
            raise RuntimeError("SSE buffer exceeded %d bytes without an event" % self.max_buffer)
        return True

    def next_event(self):
        """Returns list of data payload strings (or None at EOF)."""
        while True:
            idx = self.buf.find(b"\n\n")
            if idx >= 0:
                block, self.buf = self.buf[:idx], self.buf[idx + 2:]
                return self._parse(block)
            if not self._fill():
                if self.buf.strip():
                    block, self.buf = self.buf, b""
                    return self._parse(block)
                return None

    @staticmethod
    def _parse(block):
        out = []
        for line in block.decode("utf-8", "replace").split("\n"):
            line = line.rstrip("\r")
            if line.startswith("data:"):
                out.append(line[5:].strip())
        return out


def read_sse_event(reader):
    """Read one SSE event; returns list of data payloads, or None on EOF."""
    return reader.next_event()


def stream_chat(t, prompt, model=None, timeout=60.0, max_frames=None):
    """Consume a chat completion stream. Returns dict with frames, text, done, raw."""
    body = {"model": model or MODEL, "stream": True, "messages": [{"role": "user", "content": prompt}]}
    conn, resp = t.open_stream("/v1/chat/completions", body, timeout=timeout)
    out = {"status": resp.status, "headers": dict(resp.getheaders()), "frames": [], "text": "",
           "done": False, "bad_frames": [], "finish_reasons": [], "started": time.time()}
    reader = SseReader(resp)
    try:
        while True:
            ev = read_sse_event(reader)
            if ev is None:
                break
            for payload in ev:
                if payload == "[DONE]":
                    out["done"] = True
                    continue
                try:
                    j = json.loads(payload)
                except Exception:
                    out["bad_frames"].append(payload[:120])
                    continue
                out["frames"].append(j)
                for ch in j.get("choices", []):
                    d = ch.get("delta") or {}
                    if isinstance(d.get("content"), str):
                        out["text"] += d["content"]
                    if ch.get("finish_reason"):
                        out["finish_reasons"].append(ch["finish_reason"])
                if j.get("usage"):
                    out["usage"] = j["usage"]
            if max_frames is not None and len(out["frames"]) >= max_frames:
                break
    finally:
        out["elapsed"] = time.time() - out["started"]
        try:
            conn.close()
        except Exception:
            pass
    return out


def nonstream_chat(t, prompt, model=None, timeout=20.0, extra=None):
    body = {"model": model or MODEL, "messages": [{"role": "user", "content": prompt}]}
    if extra:
        body.update(extra)
    status, headers, data = t.request("POST", "/v1/chat/completions", body, timeout=timeout)
    try:
        parsed = json.loads(data.decode("utf-8"))
    except Exception:
        parsed = None
    return status, headers, parsed, data


# ------------------------------------------------------------------------ server

class ManagedServer:
    def __init__(self, cmd, logdir, port_hint=None):
        self.cmd = cmd
        self.logdir = logdir
        self.proc = None
        self.starts = 0
        self.crash_rc = None

    def start(self):
        os.makedirs(self.logdir, exist_ok=True)
        self.starts += 1
        logpath = os.path.join(self.logdir, "sut-run%d.log" % self.starts)
        self.logf = open(logpath, "wb")
        self.proc = subprocess.Popen(self.cmd, shell=True, stdout=self.logf, stderr=subprocess.STDOUT)
        return logpath

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def rc(self):
        return None if self.proc is None else self.proc.poll()

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except Exception:
                self.proc.kill()
        try:
            self.logf.close()
        except Exception:
            pass


def wait_healthy(t, seconds=15.0):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            s, _, d = t.request("GET", "/healthz", timeout=2)
            if s == 200:
                return True
        except Exception:
            pass
        time.sleep(0.15)
    return False


def port_open(host, port):
    s = socket.socket()
    s.settimeout(1.0)
    try:
        s.connect((host, port))
        return True
    except Exception:
        return False
    finally:
        s.close()


# ------------------------------------------------------------------------- cases

def case(cid, title, severity, expected):
    def deco(fn):
        fn.case_id = cid
        fn.title = title
        fn.severity = severity
        fn.expected = expected
        return fn
    return deco


@case("TC-01", "健康检查返回 200 与合法 JSON", "P1", "200 + JSON 含 status=ok")
def tc01(ctx):
    s, h, d = ctx["t"].request("GET", "/healthz", timeout=5)
    j = ctx["t"].json_or_text(s, h, d)
    ok = s == 200 and isinstance(j, dict) and j.get("status") == "ok"
    return ok, "status=%s body=%s" % (s, str(j)[:200])


@case("TC-02", "非流式补全的响应结构符合 OpenAI schema", "P1", "choices[0].message.content 非空且含 finish_reason 与 usage")
def tc02(ctx):
    s, h, j, raw = nonstream_chat(ctx["t"], "explain vault payouts")
    ok = (s == 200 and isinstance(j, dict) and j.get("object") == "chat.completion"
          and isinstance(j.get("choices"), list) and j["choices"]
          and isinstance(j["choices"][0].get("message", {}).get("content"), str)
          and j["choices"][0]["message"]["content"].strip() != ""
          and j["choices"][0].get("finish_reason") == "stop"
          and isinstance(j.get("usage"), dict))
    return ok, "status=%s keys=%s" % (s, sorted(j.keys()) if isinstance(j, dict) else type(j))


@case("TC-03", "SSE 分帧与 Content-Type 正确（每帧都是合法 JSON）", "P1", "text/event-stream，无坏帧")
def tc03(ctx):
    r = stream_chat(ctx["t"], "explain streaming", timeout=20)
    ct = (r["headers"].get("content-type") or r["headers"].get("Content-Type") or "")
    ok = r["status"] == 200 and ct.startswith("text/event-stream") and not r["bad_frames"] and r["frames"]
    return ok, "status=%s ct=%r frames=%d bad=%d" % (r["status"], ct, len(r["frames"]), len(r["bad_frames"]))


@case("TC-04", "流式以 [DONE] 终止并给出 finish_reason/usage", "P1", "收到 data: [DONE]，且末帧含 finish_reason=\"stop\"")
def tc04(ctx):
    r = stream_chat(ctx["t"], "explain streaming", timeout=20)
    ok = r["done"] and "stop" in r["finish_reasons"] and bool(r.get("usage"))
    return ok, "done=%s finish_reasons=%s usage=%s frames=%d" % (
        r["done"], r["finish_reasons"], r.get("usage"), len(r["frames"]))


@case("TC-05", "多语言/emoji 在流式中不被破坏", "P1", "流式重组文本与非流式文本逐字一致（含中文/emoji/阿拉伯文）")
def tc05(ctx):
    prompt = "多语言 roundtrip 测试 😀 مرحبا 中文"
    s, h, j, raw = nonstream_chat(ctx["t"], prompt)
    ref = j["choices"][0]["message"]["content"] if isinstance(j, dict) and j.get("choices") else ""
    r = stream_chat(ctx["t"], prompt, timeout=20)
    ok = bool(ref) and r["text"] == ref
    return ok, "stream_len=%d ref_len=%d equal=%s" % (len(r["text"]), len(ref), r["text"] == ref)


@case("TC-06", "流式与非流式对同一输入给出一致答案", "P2", "两者正文一致（同一模型、temperature=0 语义）")
def tc06(ctx):
    prompt = "explain vault payouts"
    s, h, j, raw = nonstream_chat(ctx["t"], prompt)
    ref = j["choices"][0]["message"]["content"] if isinstance(j, dict) and j.get("choices") else ""
    r = stream_chat(ctx["t"], prompt, timeout=20)
    ok = bool(ref) and r["text"] == ref
    return ok, "stream_len=%d nonstream_len=%d equal=%s" % (len(r["text"]), len(ref), r["text"] == ref)


@case("TC-07", "并发请求之间不得串台（租户隔离）", "P0", "每个响应的正文只包含自己 prompt 的标记，长度与非并发一致")
def tc07(ctx):
    n = 8
    prompts = ["MARKER-%02d explain item %02d" % (i, i) for i in range(n)]
    ref_len = {}
    for i, p in enumerate(prompts[:2]):
        r = stream_chat(ctx["t"], p, timeout=20)
        ref_len[i] = len(r["text"])

    def one(p):
        r = stream_chat(ctx["t"], p, timeout=25)
        return p, r["text"]

    with ThreadPoolExecutor(max_workers=n) as ex:
        outs = list(ex.map(one, prompts))

    leaked = []
    for p, text in outs:
        mine = p.split()[0]
        if mine not in text:
            leaked.append("%s -> missing own marker" % mine)
        for q in prompts:
            other = q.split()[0]
            if other != mine and other in text:
                leaked.append("%s -> contains %s" % (mine, other))
    lens = [len(t) for _, t in outs]
    ok = not leaked and max(lens) - min(lens) <= 2
    return ok, "leaks=%d %s lens=%s" % (len(leaked), leaked[:4], lens)


@case("TC-08", "40 并发下不出现 5xx 且吞吐可测", "P2", "0 个 5xx，全部在 30s 内返回")
def tc08(ctx):
    def one(_i):
        t0 = time.time()
        s, h, j, raw = nonstream_chat(ctx["t"], "concurrency probe %d" % _i, timeout=30)
        return s, time.time() - t0

    with ThreadPoolExecutor(max_workers=40) as ex:
        res = list(ex.map(one, range(40)))
    errs = [s for s, _ in res if s >= 500]
    lat = sorted(d for _, d in res)
    ok = not errs
    return ok, "n=40 5xx=%d p50=%.2fs p95=%.2fs max=%.2fs" % (
        len(errs), statistics.median(lat), lat[int(len(lat) * 0.95)], lat[-1])


@case("TC-09", "突发请求应被限流并返回 429（含 Retry-After）", "P2", "60 次/秒突发中出现 429，且带 Retry-After")
def tc09(ctx):
    codes = []
    conn = None
    for i in range(60):
        s, h, j, raw = nonstream_chat(ctx["t"], "burst %d" % i, timeout=15)
        codes.append(s)
        if s == 429:
            conn = {k.lower(): v for k, v in h.items()}
    n429 = sum(1 for c in codes if c == 429)
    ok = n429 > 0 and conn is not None and "retry-after" in conn
    return ok, "codes=%s 429=%d retry_after=%s" % (
        {c: codes.count(c) for c in set(codes)}, n429, (conn or {}).get("retry-after"))


@case("TC-10", "上游卡住时服务端必须有超时并关闭连接", "P0", "30s 内由服务端结束连接（4xx/5xx 或正常终止），客户端不被挂死")
def tc10(ctx):
    t0 = time.time()
    try:
        r = stream_chat(ctx["t"], "STALL please", timeout=35)
        elapsed = time.time() - t0
        ok = elapsed < 30 and (r["status"] != 200 or r["done"] or r["finish_reasons"])
        return ok, "elapsed=%.1fs status=%s frames=%d done=%s" % (elapsed, r["status"], len(r["frames"]), r["done"])
    except Exception as e:
        elapsed = time.time() - t0
        return False, "client had to abort after %.1fs: %s: %s" % (elapsed, type(e).__name__, e)


@case("TC-11", "客户端断流后服务端应停止生成并回收资源", "P1", "断开后 6s 内 metrics.active_streams 回到 0，且 ticks_after_client_close 不增长")
def tc11(ctx):
    r = stream_chat(ctx["t"], "disconnect probe", timeout=20, max_frames=3)
    s1, _, d1 = ctx["t"].request("GET", "/metrics", timeout=5)
    m1 = ctx["t"].json_or_text(s1, None, d1)
    time.sleep(6)
    s2, _, d2 = ctx["t"].request("GET", "/metrics", timeout=5)
    m2 = ctx["t"].json_or_text(s2, None, d2)
    if not isinstance(m1, dict) or not isinstance(m2, dict):
        return False, "metrics unavailable"
    active_after = m2.get("active_streams")
    ticks = (m2.get("ticks_after_client_close") or 0) - (m1.get("ticks_after_client_close") or 0)
    ok = active_after == 0 and ticks == 0
    return ok, "frames_read=%d active_after=%s ticks_after_close_delta=%d orphaned=%s" % (
        len(r["frames"]), active_after, ticks, m2.get("orphaned_generations"))


@case("TC-12", "非法 JSON 必须被 4xx 拒绝且服务存活", "P0", "400/422 JSON 错误；随后 /healthz 仍 200")
def tc12(ctx):
    status = None
    err = None
    try:
        status, h, d = ctx["t"].request("POST", "/v1/chat/completions", raw='{"messages": [', timeout=10)
    except Exception as e:
        err = "%s: %s" % (type(e).__name__, e)
    alive = port_open(ctx["t"].host, ctx["t"].port)
    ok = status is not None and 400 <= status < 500 and alive
    return ok, "status=%s alive=%s conn_error=%s" % (status, alive, err)


@case("TC-13", "结构错误的 body 必须被 4xx 拒绝且不得泄漏堆栈", "P0", "400/422；响应体不含 stack trace；服务存活")
def tc13(ctx):
    body = {"messages": "not-an-array", "stream": False}
    status = None
    snippet = ""
    err = None
    try:
        status, h, d = ctx["t"].request("POST", "/v1/chat/completions", body, timeout=10)
        snippet = d.decode("utf-8", "replace")[:300]
    except Exception as e:
        err = "%s: %s" % (type(e).__name__, e)
    alive = port_open(ctx["t"].host, ctx["t"].port)
    leaks = any(k in snippet for k in ("Error:", "at Object.", "node:internal", "    at "))
    ok = status is not None and 400 <= status < 500 and alive and not leaks
    return ok, "status=%s alive=%s leaks_stack=%s body=%r err=%s" % (status, alive, leaks, snippet[:160], err)


@case("TC-14", "超长输入必须被上限拒绝", "P2", "超过限制时返回 413/400，而不是无限吞入")
def tc14(ctx):
    big = "A" * (5 * 1024 * 1024)
    status = None
    err = None
    try:
        status, h, d = ctx["t"].request("POST", "/v1/chat/completions",
                                        {"messages": [{"role": "user", "content": big}]}, timeout=30)
    except Exception as e:
        err = "%s: %s" % (type(e).__name__, e)
    ok = status is not None and status in (400, 413, 422)
    return ok, "5MB body -> status=%s err=%s" % (status, err)


@case("TC-15", "max_tokens 必须被尊重", "P1", "max_tokens=8 时 completion_tokens/正文长度受限")
def tc15(ctx):
    s, h, j, raw = nonstream_chat(ctx["t"], "explain vault payouts at length", extra={"max_tokens": 8})
    content = ""
    if isinstance(j, dict) and j.get("choices"):
        content = j["choices"][0].get("message", {}).get("content", "") or ""
    ok = s == 200 and len(content.split()) <= 8
    return ok, "status=%s words=%d chars=%d" % (s, len(content.split()), len(content))


@case("TC-16", "未知路由返回 404", "P3", "404")
def tc16(ctx):
    s, h, d = ctx["t"].request("GET", "/v1/does-not-exist", timeout=5)
    return s == 404, "status=%s" % s


ALL_CASES = [tc01, tc02, tc03, tc04, tc05, tc06, tc07, tc08, tc09, tc10, tc11, tc12,
             tc13, tc14, tc15, tc16]

NEEDS_LIVE_SERVER = {"TC-12", "TC-13", "TC-14"}


# -------------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://127.0.0.1:8787")
    ap.add_argument("--api-key", default=os.environ.get("LLM_API_KEY"))
    ap.add_argument("--server-cmd", default=None, help="command that starts the SUT (managed mode)")
    ap.add_argument("--out-dir", default="evidence")
    ap.add_argument("--only", default=None, help="comma separated case ids")
    ap.add_argument("--repeat", type=int, default=1, help="repeat the whole suite N times")
    ap.add_argument("--model", default="stub-llm-1", help="model id sent to the endpoint")
    args = ap.parse_args()

    global MODEL
    MODEL = args.model
    os.makedirs(args.out_dir, exist_ok=True)
    t = Target(args.base_url, args.api_key)
    managed = ManagedServer(args.server_cmd, args.out_dir) if args.server_cmd else None

    if managed:
        managed.start()
        if not wait_healthy(t):
            print("[setup] managed server did not become healthy; see", args.out_dir)
            managed.stop()
            return 2

    selected = ALL_CASES
    if args.only:
        want = {x.strip() for x in args.only.split(",")}
        selected = [c for c in ALL_CASES if c.case_id in want]

    report = {"target": args.base_url, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "runs": []}

    try:
        for run_idx in range(args.repeat):
            run = {"run": run_idx + 1, "cases": []}
            print("\n=== run %d/%d -> %s ===" % (run_idx + 1, args.repeat, args.base_url))
            for c in selected:
                if managed and not managed.alive():
                    run["cases"].append({"case": c.case_id, "title": c.title,
                                         "status": "ERROR", "detail": "SUT process not running (rc=%s)" % managed.rc()})
                    print("%s %-52s ERROR  SUT down (rc=%s)" % (c.case_id, c.title, managed.rc()))
                    managed.start()
                    wait_healthy(t)
                    continue
                ctx = {"t": t, "out_dir": args.out_dir}
                t0 = time.time()
                try:
                    ok, detail = c(ctx)
                    status = "PASS" if ok else "FAIL"
                except Exception as e:
                    ok, detail, status = False, "%s: %s" % (type(e).__name__, e), "ERROR"
                dt = time.time() - t0
                rc = managed.rc() if managed else None
                if managed and rc is not None:
                    detail += " | SUT exited rc=%s" % rc
                run["cases"].append({"case": c.case_id, "title": c.title, "status": status,
                                     "severity": c.severity, "expected": c.expected,
                                     "observed": detail, "duration_s": round(dt, 2)})
                print("%s %-52s %-5s %5.1fs  %s" % (c.case_id, c.title, status, dt, detail[:150]))
                if managed and not managed.alive():
                    managed.start()
                    wait_healthy(t)
            report["runs"].append(run)
    finally:
        if managed:
            report["sut_restarts"] = managed.starts - 1
            managed.stop()

    path = os.path.join(args.out_dir, "results.json")
    with open(path, "w") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    rows = report["runs"][0]["cases"]
    failed = [r for r in rows if r["status"] != "PASS"]
    print("\n--- summary: %d cases, %d failed ---" % (len(rows), len(failed)))
    for r in failed:
        print("  %-6s %-4s %s" % (r["case"], r.get("severity", ""), r["title"]))
    print("results -> %s" % path)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
