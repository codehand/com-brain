#!/usr/bin/env python3
"""Run the two-API staging matrix and sample PostgreSQL and SQLAlchemy waits."""

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import shutil
import subprocess
import time


DIND = "mcom-pggraph-poc-dind"
APIS = ("mcom-pggraph-poc-cognee-1-1", "mcom-pggraph-poc-cognee-2-1")
PG = "mcom-pggraph-poc-postgres-1"
EVENT_FILE = "/tmp/pggraph-pool-events.jsonl"
RESERVE = 50 * 1024**3
PG_CONNECTION_LIMIT = 80
LATENCY_LIMITS = {"chunks": 2, "graph_context": 5, "remember": 60}
ACTIVITY = """
    SELECT json_build_object(
        'connections', count(*),
        'active', count(*) FILTER (WHERE state = 'active'),
        'idle_in_transaction', count(*) FILTER (WHERE state = 'idle in transaction'),
        'max_idle_transaction_s', coalesce(round(max(extract(epoch FROM (clock_timestamp() - xact_start)))
            FILTER (WHERE state = 'idle in transaction'), 3), 0),
        'lock_waiters', count(*) FILTER (WHERE wait_event_type = 'Lock'),
        'advisory_waiters', count(*) FILTER (WHERE wait_event = 'advisory'))
    FROM pg_stat_activity WHERE backend_type = 'client backend' AND pid <> pg_backend_pid()
"""


def inner(*args):
    return subprocess.check_output(("docker", "exec", DIND, *args), text=True, timeout=12)


def percentile(values, p):
    return round(sorted(values)[math.ceil(len(values) * p) - 1], 3) if values else None


def pool_events(api):
    return [json.loads(line) for line in inner("docker", "exec", api, "cat", EVENT_FILE).splitlines()]


def metrics(result, samples):
    requests = result["requests"]
    events = sorted((request[edge], delta) for request in requests for edge, delta in (("start", 1), ("end", -1)))
    active = peak = 0
    for _, delta in events:
        active += delta
        peak = max(peak, active)
    duration = result["end"] - result["start"]
    totals = {}
    for kind in sorted({request["operation"] for request in requests}):
        group = [request for request in requests if request["operation"] == kind]
        good = [request["end"] - request["start"] for request in group if not request["error"]]
        totals[kind] = {"count": len(group), "errors": len(group) - len(good),
                        "p50_s": percentile(good, 0.5), "p95_s": percentile(good, 0.95),
                        "p99_s": percentile(good, 0.99),
                        "max_s": percentile(good, 1), "statuses": dict(Counter(str(request["status"]) for request in group))}
    waits_by_api = {}
    for api in APIS:
        waits = [event for event in pool_events(api)
                 if event["event"] == "wait" and result["start"] <= event["at"] <= result["end"]]
        durations = [event["seconds"] for event in waits]
        waits_by_api[api] = {"count": len(waits), "timeouts": sum(event["timed_out"] for event in waits),
                             "p95_s": percentile(durations, 0.95), "max_s": percentile(durations, 1)}
    return {
        "seconds": round(duration, 2), "requests": len(requests), "rps": round(len(requests) / duration, 2),
        "peak_in_flight": peak, "operations": totals,
        "errors": sum(row["errors"] for row in totals.values()), "pool_waits": waits_by_api,
        "pg_samples": len(samples), "pg_peaks": {key: max(sample[key] for sample in samples) for key in samples[0]},
    }


def run_phase(work, name, *args):
    stdout = work / f"{name}.json"
    with stdout.open("w") as output:
        process = subprocess.Popen(("docker", "exec", DIND, "docker", "exec", APIS[0],
                                    "python", "/tmp/api-load.py", "run", *args), stdout=output)
        samples = []
        while process.poll() is None:
            if shutil.disk_usage(work).free < RESERVE:
                subprocess.run(("docker", "stop", DIND), check=True)
                raise RuntimeError("Host free space dropped below the 50 GiB reserve")
            samples.append(json.loads(inner("docker", "exec", PG, "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
                                            "-U", "cognee", "-d", "cognee", "-c", ACTIVITY)))
            time.sleep(0.8)
    if process.returncode != 0:
        raise RuntimeError(f"Load client exited with code {process.returncode} during {name}")
    result = json.loads(stdout.read_text())
    report = metrics(result, samples)
    report["latency_gate"] = all(
        report["operations"].get(kind, {}).get("p95_s") is not None
        and report["operations"][kind]["p95_s"] <= limit for kind, limit in LATENCY_LIMITS.items()
    )
    report["error_pct"] = round(100 * report["errors"] / report["requests"], 2)
    report["passed"] = (report["latency_gate"] and not report["errors"]
                        and report["pg_peaks"]["connections"] <= PG_CONNECTION_LIMIT
                        and not any(api["timeouts"] for api in report["pool_waits"].values()))
    (work / f"{name}-samples.json").write_text(json.dumps(samples))
    print(json.dumps({"phase": name, **report}), flush=True)
    return result["writes"], report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="private scratch directory for measurements")
    parser.add_argument("--users", type=int, nargs="+", choices=(2, 5, 10), default=(2, 5, 10))
    parser.add_argument("--sustained-seconds", type=int, default=180)
    parser.add_argument("--same-dataset-repeats", type=int, choices=range(1, 6), metavar="N",
                        help="run only N consecutive 10-user same-dataset phases, up to five")
    parser.add_argument("--verify-write-readiness", action="store_true")
    args = parser.parse_args()
    args.work.mkdir(mode=0o700, parents=True, exist_ok=True)
    for api in APIS:
        assert any(event["event"] == "ready" for event in pool_events(api)), f"Pool probe missing in {api}"
    if args.same_dataset_repeats:
        plans = [(f"10-shared-{wave}", ("--users", "10", "--layout", "shared"))
                 for wave in range(1, args.same_dataset_repeats + 1)]
    else:
        plans = [(f"{users}-{layout}", ("--users", str(users), "--layout", layout))
                 for users in sorted(set(args.users)) for layout in ("shared", "split")]
        if 10 in args.users:
            plans.append(("10-sustained", ("--users", "10", "--layout", "split", "--sustained",
                                           "--seconds", str(args.sustained_seconds))))
    writes, unknown_writes, reports = [], [], {}
    for name, options in plans:
        if args.verify_write_readiness:
            options += ("--verify-write-readiness",)
        phase_writes, reports[name] = run_phase(args.work, name, *options)
        writes.extend(phase_writes)
        unknown_writes.extend(json.loads((args.work / f"{name}.json").read_text()).get("unknown_writes", []))
    (args.work / "summary.json").write_text(json.dumps(reports, indent=2))
    result = subprocess.run(("docker", "exec", "-i", DIND, "docker", "exec", "-i", APIS[0],
                             "python", "/tmp/api-load.py", "verify"),
                            input=json.dumps({"writes": writes, "unknown_writes": unknown_writes}),
                            text=True, timeout=420)
    return result.returncode or int(not all(report["passed"] for report in reports.values()))


if __name__ == "__main__":
    raise SystemExit(main())
