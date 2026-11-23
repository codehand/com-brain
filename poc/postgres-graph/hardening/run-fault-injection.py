#!/usr/bin/env python3
"""Crash PoC Postgres while a real remember request waits for its graph write."""

import json
import secrets
import subprocess
import time
from uuid import UUID


DIND = "mcom-pggraph-poc-dind"
PG = "mcom-pggraph-poc-postgres-1"
API1 = "mcom-pggraph-poc-cognee-1-1"
API2 = "mcom-pggraph-poc-cognee-2-1"


def inner(*args):
    return subprocess.check_output(("docker", "exec", DIND, *args), text=True).strip()


def sql(statement):
    return inner("docker", "exec", PG, "psql", "-U", "cognee", "-d", "cognee", "-Atc", statement)


def healthy(api, port):
    result = subprocess.run(("docker", "exec", DIND, "docker", "exec", api, "curl", "--fail",
                             "--silent", f"http://127.0.0.1:{port}/health"),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return result.returncode == 0


def wait_health():
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if healthy(API1, 28000) and healthy(API2, 28002):
            return True
        time.sleep(2)
    return False


def main():
    dataset_id = sql("SELECT id FROM datasets WHERE name LIKE 'rbac-llm-shared-%' ORDER BY name LIMIT 1")
    assert UUID(dataset_id)
    schema = "ds_" + UUID(dataset_id).hex
    marker = "PGGRAPH_FAULT_" + secrets.token_hex(6).upper()
    inner("docker", "cp", "/poc/hardening/fault-remember-client.py", f"{API2}:/tmp/fault-remember-client.py")
    holder = subprocess.Popen(("docker", "exec", DIND, "docker", "exec", PG,
                               "psql", "-U", "cognee", "-d", "cognee", "-Atc",
                               f"BEGIN; SELECT pg_advisory_xact_lock(hashtext('{schema}'), 5522063); SELECT pg_sleep(90); COMMIT;"),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    time.sleep(1)
    assert holder.poll() is None, "Could not hold graph advisory lock"
    request = subprocess.Popen(("docker", "exec", DIND, "docker", "exec", API2,
                                "python", "/tmp/fault-remember-client.py", dataset_id, marker),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    crashed = False
    try:
        deadline = time.monotonic() + 100
        while time.monotonic() < deadline:
            if request.poll() is not None:
                raise AssertionError("Remember finished before reaching the graph lock")
            waiters = int(sql("""
                SELECT count(*) FROM pg_stat_activity
                WHERE wait_event = 'advisory' AND query LIKE '%pg_advisory_xact_lock%'
            """))
            if waiters > 0:
                break
            time.sleep(0.5)
        else:
            raise AssertionError("Remember did not reach graph lock before timeout")
        inner("docker", "kill", PG)
        crashed = True
        output, errors = request.communicate(timeout=60)
        assert request.returncode == 0, errors[-2000:]
        interrupted = json.loads(output.strip().splitlines()[-1])
        inner("docker", "start", PG)
        crashed = False
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if subprocess.run(("docker", "exec", DIND, "docker", "exec", PG, "pg_isready", "-U", "cognee"),
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                break
            time.sleep(1)
        else:
            raise AssertionError("Postgres did not recover")
        recovered_without_api_restart = wait_health()
        if not recovered_without_api_restart:
            inner("docker", "restart", API1, API2)
            assert wait_health(), "APIs did not recover after restart"
        retry = json.loads(inner("docker", "exec", API2, "python", "/tmp/fault-remember-client.py",
                                 dataset_id, marker).splitlines()[-1])
        print(json.dumps({"dataset_id": dataset_id, "marker": marker,
                          "interrupted": interrupted, "retry": retry,
                          "recovered_without_api_restart": recovered_without_api_restart}, sort_keys=True))
    finally:
        if crashed:
            subprocess.run(("docker", "exec", DIND, "docker", "start", PG),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if holder.poll() is None:
            holder.terminate()
        if request.poll() is None:
            request.terminate()


if __name__ == "__main__":
    main()
