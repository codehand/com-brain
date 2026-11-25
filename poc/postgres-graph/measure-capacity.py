#!/usr/bin/env python3
"""Read-only resource snapshot for the isolated PostgreSQL graph PoC."""

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path


DIND = "mcom-pggraph-poc-dind"
PG = "mcom-pggraph-poc-postgres-1"
VOLUMES = ("mcom-pggraph-poc-postgres", "mcom-pggraph-poc-storage")
OPTIONAL_VOLUMES = ("mcom-pggraph-poc-ollama-models",)


def run(*args):
    return subprocess.check_output(args, text=True)


def inner(*args):
    return run("docker", "exec", DIND, *args)


def sql(statement):
    return inner("docker", "exec", PG, "psql", "-U", "cognee", "-d", "cognee", "-Atc", statement).strip()


def size_bytes(value):
    match = re.fullmatch(r"([0-9.]+)(B|KiB|MiB|GiB|TiB)", value.strip())
    assert match, value
    return float(match[1]) * {"B": 1, "KiB": 1024, "MiB": 1024**2, "GiB": 1024**3, "TiB": 1024**4}[match[2]]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("label")
    args = parser.parse_args()
    stats = [json.loads(line) for line in inner("docker", "stats", "--no-stream", "--format", "{{json .}}").splitlines()]
    rss = {item["Name"]: round(size_bytes(item["MemUsage"].split("/")[0]) / 1024**2, 1) for item in stats}
    names = inner("docker", "ps", "-a", "--format", "{{.Names}}").splitlines()
    inspected = json.loads(inner("docker", "inspect", *names))
    volume_mib = {}
    available_volumes = set(inner("docker", "volume", "ls", "--format", "{{.Name}}").splitlines())
    missing = set(VOLUMES) - available_volumes
    assert not missing, f"Missing required volumes: {sorted(missing)}"
    for volume in (*VOLUMES, *OPTIONAL_VOLUMES):
        if volume not in available_volumes:
            continue
        mount = inner("docker", "volume", "inspect", "--format", "{{.Mountpoint}}", volume).strip()
        kib = int(inner("du", "-sk", mount).split()[0])
        volume_mib[volume] = round(kib / 1024, 1)
    host_total, _, host_free = shutil.disk_usage(Path(__file__).resolve().parent)
    dind_mem, dind_cpu = map(int, inner("docker", "info", "--format", "{{.MemTotal}} {{.NCPU}}").split())
    report = {
        "label": args.label,
        "dataset_rows": int(sql("SELECT count(*) FROM dataset_database WHERE graph_dataset_database_handler = 'postgres_graph_shared'")),
        "graph_schemas": int(sql("SELECT count(*) FROM information_schema.schemata WHERE schema_name LIKE 'ds_%'")),
        "pg_connections": int(sql("SELECT count(*) FROM pg_stat_activity WHERE datname = 'cognee'")),
        "pg_max_connections": int(sql("SHOW max_connections")),
        "rss_mib": rss,
        "total_poc_rss_mib": round(sum(rss.values()), 1),
        "volume_mib": volume_mib,
        "docker_memory_limit_gib": round(dind_mem / 1024**3, 2),
        "docker_cpus": dind_cpu,
        "host_disk_free_gib": round(host_free / 1024**3, 1),
        "host_disk_free_pct": round(100 * host_free / host_total, 1),
        "oom_killed": [item["Name"].lstrip("/") for item in inspected if item["State"]["OOMKilled"]],
        "restarted": [item["Name"].lstrip("/") for item in inspected if item["RestartCount"]],
    }
    assert report["dataset_rows"] == report["graph_schemas"]
    assert report["host_disk_free_gib"] >= 50, "Host disk reserve below 50 GiB"
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
