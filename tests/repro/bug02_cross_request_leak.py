#!/usr/bin/env python3
"""BUG-02 repro: concurrent streams share one cursor, so answers cross over.

Expected: each response contains only its own prompt marker.
Observed: whichever request starts last overwrites the shared buffer; other
streams emit its text. This leaks one user's prompt content into another
user's response.
"""
import sys
from concurrent.futures import ThreadPoolExecutor

from _harness import Sut, banner, verdict
import test_llm_api as hl

banner("BUG-02  concurrent requests -> cross-request content leak")

sut = Sut()
N = 8
prompts = ["MARKER-%02d write about topic %02d" % (i, i) for i in range(N)]


def one(p):
    return p, hl.stream_chat(sut.t, p, timeout=25)["text"]


with ThreadPoolExecutor(max_workers=N) as ex:
    outs = list(ex.map(one, prompts))

print("%-10s %-9s %s" % ("expected", "own?", "first 64 chars of received text"))
bad = 0
for p, text in outs:
    mine = p.split()[0]
    others = [q.split()[0] for q in prompts if q.split()[0] != mine and q.split()[0] in text]
    ok = mine in text and not others
    bad += 0 if ok else 1
    print("%-10s %-9s %r%s" % (mine, "yes" if ok else "NO",
                               text[:64], "  <- also contains %s" % others if others else ""))

print("\nlengths:", [len(t) for _, t in outs])
verdict(bad == 0, "%d/%d concurrent responses are wrong (expected 0)" % (bad, N))
sut.stop()
sys.exit(0)
