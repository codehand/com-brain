#!/usr/bin/env python3
"""Join the staging timing events to the load client's operation markers."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import statistics
import subprocess


LOG = "/tmp/pggraph-remember-profile.jsonl"
NS = 1_000_000_000


def intervals(events, kind, phase=None):
    return [(event["start_ns"], event["end_ns"]) for event in events
            if event["kind"] == kind and (phase is None or event["phase"] == phase)]


def overlap(left, right):
    return [(max(start, other_start), min(end, other_end))
            for start, end in left for other_start, other_end in right
            if max(start, other_start) < min(end, other_end)]


def seconds(ranges):
    """Union elapsed time so overlapping I/O is counted just once."""
    elapsed, last_end = 0, 0
    for start, end in sorted(ranges):
        elapsed += max(0, end - max(start, last_end))
        last_end = max(last_end, end)
    return round(elapsed / NS, 4)


def read_events():
    grouped = defaultdict(list)
    for replica in (1, 2):
        api = f"mcom-pggraph-poc-cognee-{replica}-1"
        output = subprocess.check_output(("docker", "exec", "mcom-pggraph-poc-dind", "docker", "exec",
                                          api, "cat", LOG), text=True, timeout=12)
        for line in output.splitlines():
            event = json.loads(line)
            grouped[event["marker"]].append({"api": replica, **event})
    return grouped


def row_for(request, events, *, require_coordination=False):
    api = request["user"] % 2 + 1
    if request["error"] is None:
        assert {event["api"] for event in events} == {api}, request["marker"]
        for phase in ("remember", "add", "cognify"):
            assert len(intervals(events, "phase", phase)) == 1, (request["marker"], phase)
        for phase in ("add", "cognify"):
            for kind in ("dataset_lock_wait", "dataset_lock_hold"):
                assert len(intervals(events, kind, phase)) == 1, (request["marker"], phase, kind)
        if require_coordination:
            for kind in ("coordinator_wait", "coordinator_hold"):
                assert len(intervals(events, kind, "cognify")) == 1, (request["marker"], kind)
            assert len(intervals(events, "phase", "coalesce")) == 1, request["marker"]
    held = intervals(events, "dataset_lock_hold", "cognify")
    ollama = intervals(events, "ollama")
    proxy = intervals(events, "proxy")
    return {
        "marker": request["marker"], "api": api, "status": request["status"],
        "error": request["error"], "instrumented": bool(events),
        "client_s": round(request["end"] - request["start"], 4),
        "server_s": seconds(intervals(events, "phase", "remember")),
        "add_s": seconds(intervals(events, "phase", "add")),
        "add_wait_s": seconds(intervals(events, "dataset_lock_wait", "add")),
        "cognify_s": seconds(intervals(events, "phase", "cognify")),
        "cognify_wait_s": seconds(intervals(events, "dataset_lock_wait", "cognify")),
        "cognify_hold_s": seconds(held),
        "indexing_s": seconds(intervals(events, "phase", "indexing")),
        "coalesce_s": seconds(intervals(events, "phase", "coalesce")),
        "coordinator_wait_s": seconds(intervals(events, "coordinator_wait", "cognify")),
        "coordinator_hold_s": seconds(intervals(events, "coordinator_hold", "cognify")),
        "ollama_s": seconds(ollama), "ollama_in_cognify_hold_s": seconds(overlap(ollama, held)),
        "ollama_calls": len(ollama),
        "proxy_s": seconds(proxy), "proxy_in_cognify_hold_s": seconds(overlap(proxy, held)),
        "proxy_calls": len(proxy),
    }


def provider_stats(events, kind):
    calls = [event for event in events if event["kind"] == kind]
    native = [event["model"] for event in calls if event["model"]]
    timings = [row for row in native if {"total_duration", "prompt_eval_duration", "eval_duration"} <= row.keys()]

    def describe(values):
        return {"min": round(min(values), 3), "median": round(statistics.median(values), 3),
                "max": round(max(values), 3)} if values else None

    return {
        "calls": len(calls), "with_native_metrics": len(native),
        "http_s": describe([(row["end_ns"] - row["start_ns"]) / NS for row in calls]),
        "native_load_s": describe([row["load_duration"] / NS for row in native if "load_duration" in row]),
        "native_eval_s": describe([(row["prompt_eval_duration"] + row["eval_duration"]) / NS for row in timings]),
        "native_outside_eval_s": describe([(row["total_duration"] - row["prompt_eval_duration"] - row["eval_duration"]) / NS
                                           for row in timings]),
    }


def write_layouts(load, requests):
    """Resolve each write's dataset layout from new request records or old receipts."""
    receipts = {}
    for write in load["writes"]:
        marker = write["marker"]
        assert marker not in receipts, f"Duplicate write receipt: {marker}"
        receipts[marker] = write["layout"]
    layouts = {}
    for request in requests:
        marker = request["marker"]
        assert marker and marker not in layouts, f"Missing or duplicate write marker: {marker}"
        layout = request.get("layout") or receipts.get(marker)
        assert layout, f"Missing dataset layout for write {marker}"
        assert marker not in receipts or receipts[marker] == layout, f"Write layout differs from receipt: {marker}"
        layouts[marker] = layout
    assert set(receipts) <= set(layouts), "Write receipt has no remember request"
    return layouts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--require-coordination", action="store_true")
    args = parser.parse_args()
    grouped = read_events()
    waves = {}
    used = []
    for name in json.loads((args.work / "summary.json").read_text()):
        load = json.loads((args.work / f"{name}.json").read_text())
        requests = [row for row in load["requests"] if row["operation"] == "remember"]
        assert requests, f"No remember requests in {name}"
        layouts = write_layouts(load, requests)
        rows = [row_for(row, grouped[row["marker"]], require_coordination=args.require_coordination)
                for row in requests]
        events = [event for row in requests for event in grouped[row["marker"]]]
        used.extend(events)
        concurrent_by_layout = {}
        for layout in sorted(set(layouts.values())):
            layout_events = [event for row in requests if layouts[row["marker"]] == layout
                             for event in grouped[row["marker"]]]
            held = {api: intervals([event for event in layout_events if event["api"] == api],
                                   "dataset_lock_hold", "cognify") for api in (1, 2)}
            concurrent = overlap(held[1], held[2])
            if args.require_coordination:
                assert not concurrent, f"Two APIs held cognify locks in {name}, {layout}"
            concurrent_by_layout[layout] = seconds(concurrent)
        for row in rows:
            row["layout"] = layouts[row["marker"]]
        waves[name] = {"writes": rows,
                       "across_api_cognify_lock_overlap_s_by_layout": concurrent_by_layout,
                       "across_api_cognify_lock_overlap_s": round(sum(concurrent_by_layout.values()), 4)}
    ollama = provider_stats(used, "ollama")
    proxy = provider_stats(used, "proxy")
    assert ollama["calls"] + proxy["calls"] > 0, "No correlated LLM timings were recorded"
    print(json.dumps({"waves": waves, "ollama": ollama, "proxy": proxy}, indent=2))


if __name__ == "__main__":
    main()
