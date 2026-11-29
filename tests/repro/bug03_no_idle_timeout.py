#!/usr/bin/env python3
"""BUG-03 repro: an upstream that stops emitting wedges the request forever.

Expected: a server-side idle/total timeout closes the stream (and reports 504
          or terminates), so clients are not held open indefinitely.
Observed: the stream stops emitting after 2 frames and the connection is never
          closed; the client can only escape with its own timeout.
"""
import sys
import time

from _harness import Sut, banner, verdict
import test_llm_api as hl

banner("BUG-03  stalled generation is never timed out by the server")

sut = Sut()
print("SUT up at %s" % sut.base)

t0 = time.time()
err = None
frames = 0

try:
    r = hl.stream_chat(sut.t, "STALL please", timeout=45)
    frames = len(r["frames"])
except Exception as e:  # socket timeout from the client
    err = "%s: %s" % (type(e).__name__, e)

elapsed = time.time() - t0
m = sut.metrics()
print("   client aborted after %.1fs (%s)" % (elapsed, err or "stream ended by server"))
print("   frames received: %d" % frames)
print("   server-side metrics while client is gone: active_streams=%s requests_total=%s" % (
    m.get("active_streams"), m.get("requests_total")))

verdict(elapsed < 30 and err is None,
        "server closed the stream itself? no: client waited %.1fs and had to abort" % elapsed)
sut.stop()
sys.exit(0)
