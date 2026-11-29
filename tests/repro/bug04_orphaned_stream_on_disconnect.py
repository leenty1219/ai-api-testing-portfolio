#!/usr/bin/env python3
"""BUG-04 repro: a disconnected client does not stop generation.

Expected: on socket close the server aborts the generation and returns the slot
          to the pool (active_streams back to 0).
Observed: the simulator keeps ticking for the full answer; active_streams stays
          elevated and ticks_after_client_close keeps climbing.
"""
import sys
import time

from _harness import Sut, banner, verdict
import test_llm_api as hl

banner("BUG-04  client disconnect leaves the generation running")

sut = Sut()
print("SUT up at %s" % sut.base)

m0 = sut.metrics()
print("before: active_streams=%s ticks_after_client_close=%s" % (
    m0.get("active_streams"), m0.get("ticks_after_client_close")))

# read a few frames, then drop the socket the way a browser tab close does
r = hl.stream_chat(sut.t, "disconnect probe", timeout=20, max_frames=3)
print("client read %d frames then closed the socket" % len(r["frames"]))

m1 = sut.metrics()
time.sleep(6.0)
m2 = sut.metrics()

delta = (m2.get("ticks_after_client_close") or 0) - (m1.get("ticks_after_client_close") or 0)
print("after 6s: active_streams=%s  ticks_after_client_close +%d  orphaned_generations=%s" % (
    m2.get("active_streams"), delta, m2.get("orphaned_generations")))

verdict(m2.get("active_streams") == 0 and delta == 0,
        "server returned the slot? no: active_streams=%s, %d more tokens generated after close"
        % (m2.get("active_streams"), delta))
sut.stop()
sys.exit(0)
