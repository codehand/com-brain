#!/usr/bin/env python3
"""Read-only resource snapshot of the isolated RBAC PoC Docker daemon."""

import json
import re
import shutil
import subprocess
from pathlib import Path


DIND = "mcom-rbac-poc-dind"
GRAPH_PREFIX = "cognee-neo4j-"


def run(*args):
    return subprocess.run(args, check=True, text=True, capture_output=True).stdout


def inner(*args):
    return run("docker", "exec", DIND, *args)


def size_bytes(value):
    match = re.fullmatch(r"([0-9.]+)(B|KiB|MiB|GiB|TiB)", value.strip())
    if not match:
        raise ValueError(f"Unexpected docker stats size: {value!r}")
    scale = {"B": 1, "KiB": 1024, "MiB": 1024**2, "GiB": 1024**3, "TiB": 1024**4}
    return round(float(match[1]) * scale[match[2]])


def main():
    names = inner("docker", "ps", "-a", "--format", "{{.Names}}").splitlines()
    graph_names = sorted(name for name in names if name.startswith(GRAPH_PREFIX))
    stats = [json.loads(line) for line in inner("docker", "stats", "--no-stream", "--format", "{{json .}}").splitlines()]
    memory = {item["Name"]: size_bytes(item["MemUsage"].split("/")[0]) for item in stats}
    inspected = json.loads(inner("docker", "inspect", *graph_names)) if graph_names else []
    graph_states = {
        item["Name"].lstrip("/"): {
            "running": item["State"]["Running"],
            "oom_killed": item["State"]["OOMKilled"],
            "restart_count": item["RestartCount"],
            "bolt_port": item["HostConfig"]["PortBindings"]["7687/tcp"][0]["HostPort"],
        }
        for item in inspected
    }
    disk_lines = inner("sh", "-lc", "du -sk /var/lib/docker/volumes/cognee-neo4j-data-* 2>/dev/null || true").splitlines()
    graph_disk_bytes = sum(int(line.split()[0]) * 1024 for line in disk_lines)
    host_total, _, host_free = shutil.disk_usage(Path(__file__).resolve().parent)
    dind_mem, dind_cpu = map(int, inner("docker", "info", "--format", "{{.MemTotal}} {{.NCPU}}").split())

    report = {
        "dataset_containers": len(graph_names),
        "running_dataset_containers": sum(state["running"] for state in graph_states.values()),
        "dataset_rss_mib": round(sum(memory.get(name, 0) for name in graph_names) / 1024**2, 1),
        "total_poc_rss_mib": round(
            sum(value for name, value in memory.items() if name.startswith("mcom-rbac-poc-") or name.startswith(GRAPH_PREFIX)) / 1024**2,
            1,
        ),
        "poc_services_rss_mib": {
            name: round(value / 1024**2, 1)
            for name, value in memory.items()
            if name.startswith("mcom-rbac-poc-")
        },
        "dataset_volume_disk_mib": round(graph_disk_bytes / 1024**2, 1),
        "docker_memory_limit_gib": round(dind_mem / 1024**3, 2),
        "docker_cpus": dind_cpu,
        "host_disk_free_gib": round(host_free / 1024**3, 1),
        "host_disk_free_pct": round(100 * host_free / host_total, 1),
        "unique_bolt_ports": len({state["bolt_port"] for state in graph_states.values()}) == len(graph_states),
        "oom_killed": [name for name, state in graph_states.items() if state["oom_killed"]],
        "restarted": [name for name, state in graph_states.items() if state["restart_count"]],
    }
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
