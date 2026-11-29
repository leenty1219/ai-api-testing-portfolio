#!/usr/bin/env python3
"""BUG-01 repro: a malformed JSON body kills the whole process.

Expected: 400 with a JSON error envelope, service keeps serving.
Observed: the unhandled throw inside the request 'end' callback takes the
process down; every in-flight stream dies with it.
"""
import sys

from _harness import Sut, banner, verdict, wait
import test_llm_api as hl

banner("BUG-01  malformed JSON body -> process exit")

sut = Sut()
print("SUT up at %s (pid=%s)" % (sut.base, sut.proc.pid))

# a second, healthy request in flight, to show the blast radius
sut.t.open_stream("/v1/chat/completions", {"stream": True, "messages": [
    {"role": "user", "content": "a perfectly good long generation"}]})
wait(0.3, "so a concurrent stream is mid-flight")

payload = '{"messages": ['
print("\n-> POST /v1/chat/completions  body=%r" % payload)
status, err = None, None
try:
    status, _, _ = sut.t.request("POST", "/v1/chat/completions", raw=payload, timeout=10)
except Exception as e:
    err = "%s: %s" % (type(e).__name__, e)
print("   HTTP result: status=%r error=%r" % (status, err))

wait(1.0, "for the process to die")
alive = sut.alive()
print("   SUT alive: %s  exit code: %r" % (alive, sut.rc()))
print("   stderr tail:")
print("   " + sut.logtail(10).replace("\n", "\n   "))

verdict(status is not None and 400 <= status < 500 and alive,
        "got status=%r alive=%s (expected 4xx and alive=True)" % (status, alive))
sut.stop()
sys.exit(0)
