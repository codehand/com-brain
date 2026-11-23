#!/usr/bin/env python3
"""Measure coordinated API restart and first graph/vector queries in staging."""

import argparse
import json
import subprocess
import time


DIND = "mcom-pggraph-poc-dind"
API1 = "mcom-pggraph-poc-cognee-1-1"
API2 = "mcom-pggraph-poc-cognee-2-1"


def inner(*args, check=True):
    return subprocess.run(("docker", "exec", DIND, *args), capture_output=True,
                          text=True, check=check)


def healthy():
    return all(inner("docker", "exec", API2, "curl", "--fail", "--silent",
                     f"http://127.0.0.1:{port}/health", check=False).returncode == 0
               for port in (28000, 28002))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("label")
    args = parser.parse_args()
    fixture = json.loads(inner("docker", "exec", API1, "cat", "/tmp/rbac-restore-fixture.json").stdout)
    shared = fixture["shared"]
    inner("docker", "cp", "/poc/probe-cold.py", f"{API2}:/tmp/probe-cold.py")
    started = time.monotonic()
    inner("docker", "restart", API1, API2)
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        if healthy():
            break
        time.sleep(2)
    else:
        raise AssertionError("Both APIs did not become healthy after restart")
    ready = round(time.monotonic() - started, 3)
    output = inner("docker", "exec", API2, "python", "/tmp/probe-cold.py", shared["id"], shared["owner_marker"])
    print(json.dumps({"label": args.label, "api_ready_seconds": ready,
                      "probes": json.loads(output.stdout)}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
