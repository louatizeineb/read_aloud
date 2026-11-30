import threading
import time
from types import SimpleNamespace

from pointread.app import UiaWorker


class FakeBridge:
    """Runs callbacks straight away instead of on the Qt thread."""
    def __init__(self):
        self.call = SimpleNamespace(emit=lambda f: f())


def wait_for(cond, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_hung_job_is_abandoned_and_worker_restarts():
    w = UiaWorker(FakeBridge())
    got = {}
    release = threading.Event()
    w.submit(lambda: release.wait(5) or "late", on_done=lambda r: got.setdefault("hung", r), timeout=0.3)
    w.submit(lambda: "queued", on_done=lambda r: got.setdefault("queued", r))
    time.sleep(0.5)
    assert w.check() is True
    assert got == {"hung": None, "queued": None}   # nobody waits forever
    w.submit(lambda: "fresh", on_done=lambda r: got.setdefault("fresh", r))
    assert wait_for(lambda: "fresh" in got)
    assert got["fresh"] == "fresh" and w.restarts == 1
    release.set()                                   # the old thread finishes late...
    time.sleep(0.2)
    assert got["hung"] is None                      # ...and its result is dropped


def test_fast_jobs_never_trigger_a_restart():
    w = UiaWorker(FakeBridge())
    out = []
    for i in range(20):
        w.submit(lambda i=i: i, on_done=out.append)
    assert wait_for(lambda: len(out) == 20)
    assert w.check() is False and out == list(range(20))
