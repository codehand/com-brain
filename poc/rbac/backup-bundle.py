#!/usr/bin/env python3
"""Cold backup and preflighted restore of the isolated Cognee RBAC PoC.

Run on the host from this repository. All Docker mutations target only the
throwaway mcom-rbac-poc-dind daemon; no production Docker socket is mounted.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DIND = "mcom-rbac-poc-dind"
API1 = "mcom-rbac-poc-cognee-1-1"
API2 = "mcom-rbac-poc-cognee-2-1"
FIXED_VOLUMES = {"mcom-rbac-poc-postgres", "mcom-rbac-poc-neo4j-base", "mcom-rbac-poc-storage"}
CONFIG_FILES = ("compose.yaml", "Dockerfile.cognee", "Dockerfile.neo4j", "patch-community-adapter.py")
FIXED_PORTS = {5432, 7687, 11434, 28000, 28002}
GRAPH_IMAGE = "mcom-rbac-poc-neo4j-apoc:local"


DB_METADATA_CODE = """
import asyncio, json, os
import asyncpg
async def main():
    db = await asyncpg.connect(host=os.environ['DB_HOST'], port=int(os.environ['DB_PORT']),
        database=os.environ['DB_NAME'], user=os.environ['DB_USERNAME'], password=os.environ['DB_PASSWORD'])
    try:
        rows = await db.fetch("SELECT dataset_id::text, graph_database_url, graph_database_connection_info "
            "FROM dataset_database WHERE graph_dataset_database_handler = 'neo4j_community'")
        result = []
        for row in rows:
            info = row['graph_database_connection_info']
            if isinstance(info, str): info = json.loads(info)
            result.append({'dataset_id': row['dataset_id'], 'url': row['graph_database_url'],
                'container': info['container_name'], 'volume': info['volume_name'], 'port': int(info['host_port'])})
        print(json.dumps(result))
    finally:
        await db.close()
asyncio.run(main())
"""


def run(*args, check=True, stdout=None, stdin=None):
    result = subprocess.run(args, check=False, text=stdout is None and stdin is None,
        stdout=subprocess.PIPE if stdout is None else stdout,
        stderr=subprocess.PIPE, stdin=stdin)
    if check and result.returncode:
        error = result.stderr.decode(errors="replace") if isinstance(result.stderr, bytes) else result.stderr
        raise RuntimeError(f"Command failed ({result.returncode}): {args[:4]}: {error[-500:]}")
    return result


def inner(*args, check=True):
    return run("docker", "exec", DIND, *args, check=check)


def compose(*args):
    return run("docker", "exec", "-w", "/poc", DIND, "docker", "compose", *args)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_private(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)


def json_output(result):
    return json.loads(result.stdout)


def volume_mountpoint(name):
    return inner("docker", "volume", "inspect", "--format", "{{.Mountpoint}}", name).stdout.strip()


def graph_metadata():
    names = inner("docker", "ps", "-a", "--filter", "label=ai.cognee.neo4j_community=true",
        "--format", "{{.Names}}").stdout.splitlines()
    assert names, "No managed dataset graph containers found"
    inspected = json_output(inner("docker", "inspect", *names))
    rows = json_output(inner("docker", "exec", API1, "python", "-c", DB_METADATA_CODE))
    by_id = {str(uuid.UUID(row["dataset_id"])): row for row in rows}
    assert len(by_id) == len(rows) == len(names), "Postgres/container dataset count mismatch"
    graphs = []
    for item in inspected:
        dataset_id = str(uuid.UUID(item["Config"]["Labels"]["ai.cognee.dataset_id"]))
        name = item["Name"].lstrip("/")
        volume = next(mount["Name"] for mount in item["Mounts"] if mount["Destination"] == "/data")
        port = int(item["HostConfig"]["PortBindings"]["7687/tcp"][0]["HostPort"])
        expected_name = "cognee-neo4j-" + uuid.UUID(dataset_id).hex
        expected_volume = "cognee-neo4j-data-" + uuid.UUID(dataset_id).hex
        assert name == expected_name and volume == expected_volume
        assert item["Config"]["Image"] == GRAPH_IMAGE
        row = by_id[dataset_id]
        assert (row["container"], row["volume"], row["port"], row["url"]) == (
            name, volume, port, f"bolt://localhost:{port}")
        graphs.append({"dataset_id": dataset_id, "container": name, "volume": volume,
            "port": port, "image": GRAPH_IMAGE})
    assert len({graph["port"] for graph in graphs}) == len(graphs), "Duplicate Bolt port"
    return sorted(graphs, key=lambda graph: graph["dataset_id"])


def backup(destination):
    destination = destination.resolve()
    destination.relative_to((ROOT / "backups").resolve())
    graphs = graph_metadata()
    volumes = sorted(FIXED_VOLUMES | {graph["volume"] for graph in graphs})
    for volume in volumes:
        inner("docker", "volume", "inspect", volume)
    fixture = inner("docker", "exec", API1, "cat", "/tmp/rbac-restore-fixture.json").stdout.encode()
    fixture_data = json.loads(fixture)
    assert fixture_data["format_version"] == 1
    graph_ids = {graph["dataset_id"] for graph in graphs}
    assert {fixture_data["shared"]["id"], fixture_data["private"]["id"]} <= graph_ids
    manifest = {
        "format_version": 1, "project": "mcom-rbac-poc", "graphs": graphs, "volumes": volumes,
        "config_sha256": {name: sha256(ROOT / name) for name in CONFIG_FILES},
    }
    compose_env = (ROOT / ".env").read_bytes()
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    os.chmod(destination, 0o700)
    write_private(destination / "manifest.json", (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode())
    write_private(destination / "restore-fixture.json", fixture)
    write_private(destination / "compose.env", compose_env)

    # The rest is a cold backup. No API or graph process may write these volumes.
    running_graphs = [graph["container"] for graph in graphs
        if json_output(inner("docker", "inspect", graph["container"]))[0]["State"]["Running"]]
    if running_graphs:
        inner("docker", "stop", *running_graphs)
    compose("down")
    volume_dir = destination / "volumes"
    volume_dir.mkdir(mode=0o700)
    for volume in volumes:
        archive = volume_dir / f"{volume}.tar.gz"
        with archive.open("wb") as output:
            inner_result = run("docker", "exec", DIND, "tar", "-C", volume_mountpoint(volume), "-czf", "-", ".", stdout=output)
            assert inner_result.returncode == 0
        os.chmod(archive, 0o600)
    files = [destination / name for name in ("manifest.json", "restore-fixture.json", "compose.env")]
    files += [volume_dir / f"{volume}.tar.gz" for volume in volumes]
    sums = "".join(f"{sha256(path)}  {path.relative_to(destination)}\n" for path in files)
    write_private(destination / "SHA256SUMS", sums.encode())
    print(f"Backed up {len(volumes)} data volumes and {len(graphs)} graph container definitions to {destination}")


def checked_manifest(archive, env_file):
    archive = archive.resolve()
    sums_path = archive / "SHA256SUMS"
    assert sums_path.is_file(), "Missing SHA256SUMS"
    recorded = {}
    for line in sums_path.read_text().splitlines():
        digest, separator, name = line.partition("  ")
        assert separator and re.fullmatch(r"[a-f0-9]{64}", digest), "Invalid checksum line"
        assert name not in recorded and name and ".." not in Path(name).parts and not Path(name).is_absolute()
        path = archive / name
        assert path.is_file(), f"Missing archive member: {name}"
        assert sha256(path) == digest, f"Checksum mismatch: {name}"
        recorded[name] = digest
    assert {"manifest.json", "restore-fixture.json", "compose.env"} <= set(recorded)
    manifest = json.loads((archive / "manifest.json").read_text())
    assert manifest["format_version"] == 1 and manifest["project"] == "mcom-rbac-poc"
    assert manifest["config_sha256"] == {name: sha256(ROOT / name) for name in CONFIG_FILES}, "PoC config differs from backup"
    assert (archive / "compose.env").read_bytes() == env_file.read_bytes(), "PoC .env differs from backup"
    graphs = manifest["graphs"]
    volumes = manifest["volumes"]
    assert graphs and len({graph["dataset_id"] for graph in graphs}) == len(graphs)
    assert set(volumes) == FIXED_VOLUMES | {graph["volume"] for graph in graphs}
    assert len(volumes) == len(set(volumes))
    ports = set(FIXED_PORTS)
    for graph in graphs:
        dataset_id = str(uuid.UUID(graph["dataset_id"]))
        assert graph == {"dataset_id": dataset_id,
            "container": "cognee-neo4j-" + uuid.UUID(dataset_id).hex,
            "volume": "cognee-neo4j-data-" + uuid.UUID(dataset_id).hex,
            "port": graph["port"], "image": GRAPH_IMAGE}
        port = graph["port"]
        assert isinstance(port, int) and 1024 <= port <= 65535 and port not in ports
        ports.add(port)
    expected = {"manifest.json", "restore-fixture.json", "compose.env"} | {
        f"volumes/{volume}.tar.gz" for volume in volumes}
    assert set(recorded) == expected, "Archive members differ from manifest"
    fixture = json.loads((archive / "restore-fixture.json").read_text())
    assert fixture["format_version"] == 1
    assert {fixture["shared"]["id"], fixture["private"]["id"]} <= {g["dataset_id"] for g in graphs}
    return manifest


def preflight(archive, env_file):
    manifest = checked_manifest(archive, env_file)
    names = set(inner("docker", "ps", "-a", "--format", "{{.Names}}").stdout.splitlines())
    assert not any(name.startswith("mcom-rbac-poc-") or name.startswith("cognee-neo4j-") for name in names), "PoC containers already exist"
    existing = set(inner("docker", "volume", "ls", "--format", "{{.Name}}").stdout.splitlines())
    assert not (existing & set(manifest["volumes"])), "Refusing to overwrite existing PoC volumes"
    for port in sorted(FIXED_PORTS | {graph["port"] for graph in manifest["graphs"]}):
        listener = inner("nc", "-z", "-w", "1", "127.0.0.1", str(port), check=False)
        assert listener.returncode != 0, f"Port {port} is already occupied"
    print(f"Preflight passed: {len(manifest['volumes'])} absent volumes, ports free, hashes and .env match")
    return manifest


def restore(archive, env_file):
    manifest = preflight(archive, env_file)
    compose("build")  # Fail before creating any data volume if pinned images cannot build.
    created = []
    try:
        for volume in manifest["volumes"]:
            inner("docker", "volume", "create", volume)
            created.append(volume)
            with (archive / "volumes" / f"{volume}.tar.gz").open("rb") as source:
                run("docker", "exec", "-i", DIND, "tar", "-C", volume_mountpoint(volume), "-xzf", "-", stdin=source)
    except Exception:
        for volume in reversed(created):
            inner("docker", "volume", "rm", volume, check=False)
        raise
    compose("up", "-d", "ollama")
    model = inner("sh", "/poc/pull-model.sh")
    assert "Verified llama3.2:3b model manifest SHA256" in model.stdout
    compose("up", "-d")
    run("docker", "cp", str(archive / "manifest.json"), f"{DIND}:/root/rbac-restore-manifest.json")
    inner("docker", "cp", "/root/rbac-restore-manifest.json", f"{API1}:/tmp/rbac-restore-manifest.json")
    inner("docker", "cp", "/poc/recreate-containers.py", f"{API1}:/tmp/recreate-containers.py")
    result = inner("docker", "exec", API1, "python", "/tmp/recreate-containers.py", "/tmp/rbac-restore-manifest.json")
    print(result.stdout.strip())
    run("docker", "cp", str(archive / "restore-fixture.json"), f"{DIND}:/root/rbac-restore-fixture.json")
    inner("docker", "cp", "/root/rbac-restore-fixture.json", f"{API1}:/tmp/rbac-restore-fixture.json")
    inner("docker", "cp", "/poc/verify-restore.py", f"{API1}:/tmp/verify-restore.py")
    result = inner("docker", "exec", API1, "python", "/tmp/verify-restore.py", "/tmp/rbac-restore-fixture.json", "--post-restore-write")
    print(result.stdout.strip())
    print(f"Restore verified from {archive}")


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    backup_cmd = sub.add_parser("backup")
    backup_cmd.add_argument("--out", type=Path, default=ROOT / "backups" / "phase1-restore")
    for name in ("check", "restore"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--archive", type=Path, required=True)
        cmd.add_argument("--env-file", type=Path, default=ROOT / ".env")
    args = parser.parse_args()
    if args.command == "backup":
        backup(args.out)
    elif args.command == "check":
        preflight(args.archive, args.env_file)
    else:
        restore(args.archive.resolve(), args.env_file)


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, RuntimeError, ValueError, FileNotFoundError) as error:
        print(f"Backup/restore error: {error}", file=sys.stderr)
        sys.exit(1)
