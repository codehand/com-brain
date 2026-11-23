#!/usr/bin/env python3
"""Run ten synthetic graph writers across two PoC API processes and sample Postgres."""

import json
import subprocess
import time


DIND = "mcom-pggraph-poc-dind"
PG = "mcom-pggraph-poc-postgres-1"
APIS = ("mcom-pggraph-poc-cognee-1-1", "mcom-pggraph-poc-cognee-2-1")


def inner(*args):
    return subprocess.check_output(("docker", "exec", DIND, *args), text=True)


def sql(statement):
    return inner("docker", "exec", PG, "psql", "-U", "cognee", "-d", "cognee", "-Atc", statement).strip()


def main():
    ids = sql("""
        SELECT d.id FROM datasets d WHERE d.name LIKE 'rbac-llm-filler-%' ORDER BY d.name
    """).splitlines()
    assert len(ids) == 8, f"Expected eight empty filler datasets, found {len(ids)}"
    for api in APIS:
        inner("docker", "cp", "/poc/hardening/graph-load.py", f"{api}:/tmp/graph-load.py")
    groups = (ids[:4] + ids[:1], ids[4:] + ids[4:5])
    processes = [subprocess.Popen(("docker", "exec", DIND, "docker", "exec", api,
                                   "python", "/tmp/graph-load.py", ",".join(group),
                                   "--hold-seconds", "0.7"), stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True)
                 for api, group in zip(APIS, groups)]
    max_connections = 0
    max_advisory_waiters = 0
    started = time.monotonic()
    while any(process.poll() is None for process in processes):
        connections, waiters = map(int, sql("""
            SELECT count(*), count(*) FILTER (WHERE wait_event = 'advisory')
            FROM pg_stat_activity WHERE datname = 'cognee'
        """).split("|"))
        max_connections = max(max_connections, connections)
        max_advisory_waiters = max(max_advisory_waiters, waiters)
        time.sleep(0.15)
    results = []
    for process in processes:
        stdout, stderr = process.communicate()
        assert process.returncode == 0, stderr[-2500:]
        results.append(json.loads(stdout.strip().splitlines()[-1]))
    assert sum(row["writes"] for row in results) == 10
    assert max_connections < 100
    print(json.dumps({"synthetic_writes": 10, "wall_seconds": round(time.monotonic() - started, 3),
                      "max_connections": max_connections,
                      "max_advisory_waiters": max_advisory_waiters,
                      "api_results": results}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
