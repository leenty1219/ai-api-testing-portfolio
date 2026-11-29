#!/usr/bin/env python3
"""BUG-05 repro: the stream never says it is over.

Expected: the final chunk carries finish_reason ("stop"/"length"), the stream is
          terminated by "data: [DONE]", and usage is available for cost accounting.
Observed: the last frame has finish_reason=null, the stream just stops, and no
          usage is ever sent. A client cannot distinguish "finished" from
          "connection dropped" -- which is exactly what BUG-01/03/04 provoke.
"""
import sys

from _harness import Sut, banner, verdict
import test_llm_api as hl

banner("BUG-05  stream lacks finish_reason / [DONE] / usage")

sut = Sut()
r = hl.stream_chat(sut.t, "explain streaming", timeout=20)

print("frames: %d" % len(r["frames"]))
print("finish_reasons seen: %r" % (r["finish_reasons"],))
print("saw 'data: [DONE]' : %s" % r["done"])
print("usage received     : %r" % (r.get("usage"),))
last = r["frames"][-1] if r["frames"] else {}
print("last frame         : %r" % (last.get("choices"),))
print("reconstructed text : %r" % r["text"][-60:])

ok = r["done"] and "stop" in r["finish_reasons"] and bool(r.get("usage"))
verdict(ok, "done=%s finish_reasons=%s usage=%s" % (r["done"], r["finish_reasons"], r.get("usage")))
sut.stop()
sys.exit(0)
