#!/usr/bin/env python3
"""Measure coordinated graph/API cold recovery in isolated DIND staging."""

import argparse
import json
import subprocess
import time
import uuid


DIND = "mcom-rbac-poc-dind"
API1 = "mcom-rbac-poc-cognee-1-1"
API2 = "mcom-rbac-poc-cognee-2-1"


def run(*args, check=True):
    return subprocess.run(args, check=check, text=True, capture_output=True)


def inner(*args, check=True):
    return run("docker", "exec", DIND, *args, check=check)


def healthy():
    for port in (28000, 28002):
        result = inner(
            "docker", "exec", API2, "curl", "--fail", "--silent", f"http://127.0.0.1:{port}/health",
            check=False,
        )
        if result.returncode != 0:
            return False
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset_id")
    parser.add_argument("marker")
    args = parser.parse_args()
    dataset_id = str(uuid.UUID(args.dataset_id))
    graph = "cognee-neo4j-" + uuid.UUID(dataset_id).hex
    label = inner("docker", "inspect", "--format", '{{index .Config.Labels "ai.cognee.neo4j_community"}}', graph).stdout.strip()
    assert label == "true", "Refusing to stop a container outside the isolated PoC"

    inner("docker", "stop", graph)
    started = time.monotonic()
    inner("docker", "restart", API1, API2)
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        if healthy():
            break
        time.sleep(2)
    else:
        raise AssertionError("Both APIs did not become healthy after restart")
    api_ready_seconds = round(time.monotonic() - started, 3)
    inner("docker", "cp", "/poc/probe-graph.py", f"{API2}:/tmp/probe-graph.py")
    output = inner("docker", "exec", API2, "python", "/tmp/probe-graph.py", dataset_id, args.marker)
    probes = json.loads(output.stdout)
    print(json.dumps({"api_ready_seconds": api_ready_seconds, "probes": probes}, indent=2))


if __name__ == "__main__":
    main()
