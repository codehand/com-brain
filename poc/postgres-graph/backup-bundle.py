#!/usr/bin/env python3
"""Cold backup and guarded restore of the disposable postgres-graph PoC."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DIND = "mcom-pggraph-poc-dind"
API = "mcom-pggraph-poc-cognee-1-1"
PG = "mcom-pggraph-poc-postgres-1"
VOLUMES = {
    "postgres.tgz": ("mcom-pggraph-poc-postgres", "pgvector/pgvector@sha256:7d0a41464797aeb9862dfdc0bbf1526b82cfd324cdd8036df19e3545f4a9ccb8"),
    "storage.tgz": ("mcom-pggraph-poc-storage", "pgvector/pgvector@sha256:7d0a41464797aeb9862dfdc0bbf1526b82cfd324cdd8036df19e3545f4a9ccb8"),
}
MEMBERS = {"manifest.json", "poc.env", "fixture.json", *VOLUMES}
PORTS = (5432, 11434, 28000, 28002)
RESERVE = 50 * 1024**3
BASE_ENV_KEYS = {"POSTGRES_PASSWORD", "DEFAULT_USER_PASSWORD", "FASTAPI_USERS_JWT_SECRET"}


def run(*args, input_data=None, stdout=None):
    return subprocess.run(args, input=input_data, stdout=stdout or subprocess.PIPE,
                          stderr=subprocess.PIPE, check=True).stdout


def inner(*args, **kwargs):
    return run("docker", "exec", DIND, *args, **kwargs)


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def env_valid(data):
    text = data.decode("utf-8")
    rows = [line.split("=", 1) for line in text.splitlines()]
    assert len(rows) == 3 and all(len(row) == 2 for row in rows), "Invalid PoC .env"
    values = dict(rows)
    assert set(values) == BASE_ENV_KEYS, "Invalid PoC .env keys"
    assert all(re.fullmatch(r"[0-9a-f]{64}", value) for value in values.values()), "Invalid PoC .env value"


def base_env(data):
    """Keep the backup self-contained without archiving the coding proxy key."""
    rows = data.decode("utf-8").splitlines()
    selected = [line for line in rows if line.split("=", 1)[0] in BASE_ENV_KEYS]
    result = ("\n".join(selected) + "\n").encode("utf-8")
    env_valid(result)
    return result


def validate_graph_metadata(rows, layout, *, expected_count=None):
    assert layout in ("shared", "legacy"), "Invalid graph layout"
    if expected_count is not None:
        assert expected_count in ((2, 10) if layout == "shared" else (2,)), "Invalid dataset count"
        assert len(rows) == expected_count, f"{layout} backup requires exactly {expected_count} datasets"
    assert len({row["dataset_id"] for row in rows}) == len(rows)
    for row in rows:
        dataset_id = row["dataset_id"]
        assert row["vector_database_name"] == dataset_id
        if layout == "shared":
            assert row["graph_database_name"] == "cognee"
            assert row["graph_schema"] == "ds_" + dataset_id.replace("-", "")
        else:
            assert row["graph_database_name"] == dataset_id and row["graph_schema"] is None


def metadata(layout):
    sql = """SELECT coalesce(json_agg(json_build_object('dataset_id',dataset_id,'vector_database_name',vector_database_name,'graph_database_name',graph_database_name,'graph_schema',graph_database_connection_info->>'graph_database_schema') ORDER BY dataset_id),'[]'::json) FROM dataset_database"""
    rows = json.loads(inner("docker", "exec", PG, "psql", "-U", "cognee", "-d", "cognee", "-Atc", sql))
    schemas = set(inner("docker", "exec", PG, "psql", "-U", "cognee", "-d", "cognee", "-Atc",
                        "SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE 'ds_%'").decode().splitlines())
    databases = set(inner("docker", "exec", PG, "psql", "-U", "cognee", "-d", "cognee", "-Atc",
                          "SELECT datname FROM pg_database").decode().splitlines())
    validate_graph_metadata(rows, layout)
    assert schemas == {row["graph_schema"] for row in rows if row["graph_schema"] is not None}
    for row in rows:
        assert {row["vector_database_name"], row["graph_database_name"]} <= databases
    return rows


def backup(destination, layout, dataset_count):
    assert not destination.exists(), "Archive already exists"
    free = shutil.disk_usage(ROOT).free
    assert free >= RESERVE + 2 * 1024**3, "Insufficient room for backup and 50 GiB reserve"
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        work = Path(temp)
        rows = metadata(layout)
        validate_graph_metadata(rows, layout, expected_count=dataset_count)
        fixture = inner("docker", "exec", API, "cat", "/tmp/rbac-restore-fixture.json")
        assert json.loads(fixture)["format_version"] == 1
        env = base_env((ROOT / ".env").read_bytes())
        (work / "poc.env").write_bytes(env)
        (work / "fixture.json").write_bytes(fixture)
        os.chmod(work / "poc.env", 0o600)
        os.chmod(work / "fixture.json", 0o600)
        # Stop writers only after all live metadata and the private fixture are captured.
        inner("docker", "compose", "-f", "/poc/compose.yaml", "--env-file", "/poc/.env", "down")
        for member, (volume, image) in VOLUMES.items():
            with open(work / member, "wb") as output:
                inner("docker", "run", "--rm", "-v", f"{volume}:/data:ro", "--entrypoint", "tar",
                      image, "-C", "/data", "-czf", "-", ".", stdout=output)
        files = {name: {"sha256": sha256(work / name), "bytes": (work / name).stat().st_size}
                 for name in ("poc.env", "fixture.json", *VOLUMES)}
        manifest = {"format_version": 1, "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "datasets": rows, "dataset_count": dataset_count, "graph_layout": layout, "files": files,
                    "volumes": {member: volume for member, (volume, _) in VOLUMES.items()}}
        (work / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        with tarfile.open(destination, "w:gz") as archive:
            for name in sorted(MEMBERS):
                archive.add(work / name, arcname=name, recursive=False)
    os.chmod(destination, 0o600)
    print(json.dumps({"archive": str(destination), "bytes": destination.stat().st_size,
                      "sha256": sha256(destination), "datasets": len(rows), "host_free_gib": round(shutil.disk_usage(ROOT).free / 1024**3, 2)}))


def inspect_archive(archive, env_path):
    assert archive.is_file(), "Archive missing"
    with tarfile.open(archive, "r:gz") as bundle:
        members = bundle.getmembers()
        assert {m.name for m in members} == MEMBERS and all(m.isfile() for m in members), "Missing or unexpected archive member"
        manifest = json.load(bundle.extractfile("manifest.json"))
        assert manifest["format_version"] == 1
        assert set(manifest["files"]) == MEMBERS - {"manifest.json"}
        assert manifest["volumes"] == {member: volume for member, (volume, _) in VOLUMES.items()}
        total = 0
        for name, expected in manifest["files"].items():
            digest = hashlib.sha256()
            count = 0
            with bundle.extractfile(name) as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    count += len(block)
                    digest.update(block)
            assert count == expected["bytes"] and digest.hexdigest() == expected["sha256"], f"Checksum mismatch: {name}"
            total += count
        expanded = 0
        for name in VOLUMES:
            with bundle.extractfile(name) as stream, tarfile.open(fileobj=stream, mode="r|gz") as volume_tar:
                for entry in volume_tar:
                    assert not entry.name.startswith("/") and ".." not in Path(entry.name).parts, "Unsafe volume member"
                    expanded += entry.size
        env = bundle.extractfile("poc.env").read()
        env_valid(env)
        assert env_path.is_file() and base_env(env_path.read_bytes()) == env, "PoC .env does not match archive"
        fixture = json.load(bundle.extractfile("fixture.json"))
        assert fixture["format_version"] == 1
        expected_count = manifest.get("dataset_count", 10)
        assert expected_count in (2, 10), "Invalid archive dataset count"
        validate_graph_metadata(manifest["datasets"], manifest.get("graph_layout", "shared"),
                                expected_count=expected_count)
        return manifest, max(total, expanded)


def preflight(archive, env_path):
    manifest, uncompressed = inspect_archive(archive, env_path)
    names = set(inner("docker", "ps", "-a", "--format", "{{.Names}}").decode().splitlines())
    volumes = set(inner("docker", "volume", "ls", "--format", "{{.Name}}").decode().splitlines())
    assert not any(name.startswith("mcom-pggraph-poc-") for name in names), "PoC containers exist in target daemon"
    assert not any(volume in volumes for volume, _ in VOLUMES.values()), "Target data volume exists"
    for port in PORTS:
        probe = subprocess.run(("docker", "exec", DIND, "nc", "-z", "-w", "1", "127.0.0.1", str(port)),
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        assert probe.returncode != 0, f"Target port {port} is occupied"
    free = shutil.disk_usage(ROOT).free
    required = RESERVE + uncompressed + archive.stat().st_size
    assert free >= required, f"Disk preflight failed: free={free}, required={required}"
    print(json.dumps({"preflight": "PASS", "datasets": len(manifest["datasets"]),
                      "free_gib": round(free / 1024**3, 2), "required_gib": round(required / 1024**3, 2)}))
    return manifest


def restore(archive, env_path):
    preflight(archive, env_path)
    with tarfile.open(archive, "r:gz") as bundle:
        for member, (volume, image) in VOLUMES.items():
            inner("docker", "volume", "create", volume)
            with bundle.extractfile(member) as source:
                process = subprocess.Popen(("docker", "exec", "-i", DIND, "docker", "run", "--rm", "-i",
                                            "-v", f"{volume}:/data", "--entrypoint", "tar", image,
                                            "-C", "/data", "-xzf", "-"), stdin=subprocess.PIPE,
                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                shutil.copyfileobj(source, process.stdin)
                process.stdin.close()
                stderr = process.stderr.read()
                assert process.wait() == 0, stderr.decode(errors="replace")
        assert shutil.disk_usage(ROOT).free >= RESERVE, "Restore consumed 50 GiB reserve"
        print("PASS volume restore; start Compose, pull model, then run fixture and graph checks")


def verify_metadata(archive, env_path):
    manifest, _ = inspect_archive(archive, env_path)
    restored = {row["dataset_id"]: row for row in metadata(manifest.get("graph_layout", "shared"))}
    for expected in manifest["datasets"]:
        assert restored.get(expected["dataset_id"]) == expected, "Restored graph/vector metadata differs from manifest"
    print("PASS archived dataset UUIDs and graph/vector storage mappings match manifest")


def install_fixture(archive, env_path):
    inspect_archive(archive, env_path)
    with tarfile.open(archive, "r:gz") as bundle:
        fixture = bundle.extractfile("fixture.json").read()
    run("docker", "exec", "-i", DIND, "docker", "exec", "-i", API, "sh", "-c",
        "umask 077; cat > /tmp/rbac-restore-fixture.json", input_data=fixture)
    copied_hash = inner("docker", "exec", API, "sha256sum", "/tmp/rbac-restore-fixture.json").decode().split()[0]
    assert copied_hash == hashlib.sha256(fixture).hexdigest(), "Fixture copy failed checksum verification"
    print("PASS installed private fixture in API 1")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("backup", "inspect", "preflight", "restore",
                                            "verify-metadata", "install-fixture"))
    parser.add_argument("archive", type=Path)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--legacy-graph", action="store_true",
                        help="back up two datasets with one PostgreSQL database per dataset")
    parser.add_argument("--dataset-count", type=int, choices=(2, 10),
                        help="expected number of initialized datasets for backup")
    args = parser.parse_args()
    if args.action != "backup" and (args.legacy_graph or args.dataset_count is not None):
        parser.error("graph layout and dataset count options are for backup; restore uses the manifest")
    if args.action == "backup":
        count = args.dataset_count or (2 if args.legacy_graph else 10)
        if args.legacy_graph and count != 2:
            parser.error("--legacy-graph requires two initialized datasets")
        args.archive.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        backup(args.archive, "legacy" if args.legacy_graph else "shared", count)
    elif args.action == "inspect":
        manifest, size = inspect_archive(args.archive, args.env_file)
        print(json.dumps({"inspect": "PASS", "datasets": len(manifest["datasets"]), "member_bytes": size}))
    elif args.action == "preflight":
        preflight(args.archive, args.env_file)
    elif args.action == "verify-metadata":
        verify_metadata(args.archive, args.env_file)
    elif args.action == "install-fixture":
        install_fixture(args.archive, args.env_file)
    else:
        restore(args.archive, args.env_file)


if __name__ == "__main__":
    main()
