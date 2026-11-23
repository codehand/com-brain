"""Timing only, enabled in the disposable image for marked staging writes."""

from contextlib import asynccontextmanager
from contextvars import ContextVar
from functools import wraps
import json
import re
from time import monotonic_ns

import httpx


MARKER = re.compile(r"^(PGLOAD_[0-9A-F]{8}_[0-9]+_[0-9]+): ")
OUTPUT = "/tmp/pggraph-remember-profile.jsonl"
OPERATION = ContextVar("pggraph_remember_operation", default=None)
PHASE = ContextVar("pggraph_remember_phase", default=None)
MODEL_METRICS = ("total_duration", "load_duration", "prompt_eval_duration", "eval_duration",
                 "prompt_eval_count", "eval_count")
MODEL_PATHS = {"/api/generate", "/api/chat", "/v1/chat/completions"}
PROXY_PATH = "/openai/responses"


def emit(marker, phase, kind, start, end, **details):
    event = {"marker": marker, "phase": phase, "kind": kind, "start_ns": start, "end_ns": end, **details}
    with open(OUTPUT, "a", encoding="utf-8") as output:
        output.write(json.dumps(event, separators=(",", ":")) + "\n")


async def measure(name, func, /, *args, **kwargs):
    marker = OPERATION.get()
    if marker is None:
        return await func(*args, **kwargs)
    token = PHASE.set(name)
    start = monotonic_ns()
    try:
        return await func(*args, **kwargs)
    finally:
        PHASE.reset(token)
        emit(marker, name, "phase", start, monotonic_ns())


async def measure_remember(raw_items, func, /, *args, **kwargs):
    match = MARKER.match(raw_items[0]) if len(raw_items) == 1 else None
    if match is None:
        return await func(*args, **kwargs)
    token = OPERATION.set(match[1])
    try:
        return await measure("remember", func, *args, **kwargs)
    finally:
        OPERATION.reset(token)


@asynccontextmanager
async def measure_lock(lock, *, kind="dataset_lock"):
    marker, phase = OPERATION.get(), PHASE.get()
    start = monotonic_ns()
    async with lock as value:
        acquired = monotonic_ns()
        if marker:
            emit(marker, phase, f"{kind}_wait", start, acquired)
        try:
            yield value
        finally:
            if marker:
                emit(marker, phase, f"{kind}_hold", acquired, monotonic_ns())


def model_metrics(data):
    if b'"total_duration"' not in data:
        return {}
    try:
        payload = json.loads(data)
    except (ValueError, UnicodeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    return {key: payload[key] for key in MODEL_METRICS if type(payload.get(key)) is int and payload[key] >= 0}


class TimedStream(httpx.AsyncByteStream):
    def __init__(self, upstream, finish):
        self.upstream = upstream
        self.finish = finish
        self.pending = b""
        self.metrics = {}
        self.closed = False

    async def __aiter__(self):
        async for chunk in self.upstream:
            lines = (self.pending + chunk).split(b"\n")
            self.pending = lines.pop()[-65536:]
            for line in lines:
                self.metrics.update(model_metrics(line))
            yield chunk

    async def aclose(self):
        try:
            await self.upstream.aclose()
        finally:
            if not self.closed:
                self.closed = True
                self.metrics.update(model_metrics(self.pending))
                self.finish(self.metrics)


original_send = httpx.AsyncClient.send


@wraps(original_send)
async def timed_send(client, request, *args, **kwargs):
    marker, phase = OPERATION.get(), PHASE.get()
    url = request.url
    ollama = url.host in ("127.0.0.1", "localhost") and url.port == 11434 and url.path in MODEL_PATHS
    proxy = url.host == "host.docker.internal" and url.port == 18080 and url.path == PROXY_PATH
    if marker is None or not (ollama or proxy):
        return await original_send(client, request, *args, **kwargs)
    kind = "ollama" if ollama else "proxy"
    start = monotonic_ns()
    try:
        response = await original_send(client, request, *args, **kwargs)
    except BaseException:
        emit(marker, phase, kind, start, monotonic_ns(), path=url.path, status=None, model={})
        raise

    def finish(metrics):
        emit(marker, phase, kind, start, monotonic_ns(), path=url.path,
             status=response.status_code, model=metrics)

    if response.is_stream_consumed:
        finish(model_metrics(response.content))
    else:
        response.stream = TimedStream(response.stream, finish)
    return response


httpx.AsyncClient.send = timed_send
