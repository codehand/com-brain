"""Record SQLAlchemy async pool queue waits in staging API processes."""

import functools
import json
import os
import time

from sqlalchemy.util.queue import AsyncAdaptedQueue, Empty


EVENT_FILE = "/tmp/pggraph-pool-events.jsonl"
original_get = AsyncAdaptedQueue.get


def emit(**event):
    payload = {"at": time.time(), "pid": os.getpid(), **event}
    with open(EVENT_FILE, "a", encoding="utf-8") as output:
        output.write(json.dumps(payload) + "\n")


@functools.wraps(original_get)
def get(queue, block=True, timeout=None):
    if not block:
        return original_get(queue, block, timeout)

    started = time.perf_counter()
    timed_out = False
    try:
        return original_get(queue, block, timeout)
    except Empty:
        timed_out = True
        raise
    finally:
        elapsed = time.perf_counter() - started
        if timed_out or elapsed >= 0.001:
            emit(event="wait", seconds=elapsed, timed_out=timed_out)


AsyncAdaptedQueue.get = get
emit(event="ready")
