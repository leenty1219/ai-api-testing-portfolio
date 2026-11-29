#!/usr/bin/env python3
"""Helpers shared by the repro scripts: start a throwaway SUT on a free port,
talk to it with the same client code the suite uses."""

import os
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SERVER = os.path.join(ROOT, "server", "mock-llm-server.mjs")
sys.path.insert(0, os.path.join(ROOT, "tests"))

import test_llm_api as hl  # noqa: E402


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Sut:
    def __init__(self, env=None):
        self.port = _free_port()
        e = dict(os.environ)
        e["PORT"] = str(self.port)
        if env:
            e.update(env)
        self.log_path = "/tmp/sut-repro-%d.log" % self.port
        self.log = open(self.log_path, "wb")
        self.proc = subprocess.Popen(["node", SERVER], env=e, stdout=self.log,
                                     stderr=subprocess.STDOUT)
        self.t = hl.Target("http://127.0.0.1:%d" % self.port)
        if not hl.wait_healthy(self.t, 15):
            raise SystemExit("SUT did not start; log: %s" % self.log_path)

    @property
    def base(self):
        return "http://127.0.0.1:%d" % self.port

    def alive(self):
        return self.proc.poll() is None

    def rc(self):
        return self.proc.poll()

    def logtail(self, n=12):
        self.log.flush()
        try:
            with open(self.log_path, "rb") as f:
                return "".join(f.read().decode("utf-8", "replace").splitlines(True)[-n:])
        except OSError:
            return ""

    def metrics(self):
        s, _, d = self.t.request("GET", "/metrics", timeout=5)
        return self.t.json_or_text(s, None, d)

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.log.close()


def banner(text):
    print("\n" + "=" * 78)
    print(text)
    print("=" * 78)


def verdict(ok, msg):
    print(("[PASS] " if ok else "[FAIL] ") + msg)
    return ok


def wait(seconds, why=""):
    print("... waiting %.1fs %s" % (seconds, why))
    time.sleep(seconds)
