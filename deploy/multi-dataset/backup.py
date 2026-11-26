#!/usr/bin/env python3
"""Cold backup of the three-dataset shared service and its MCP credentials."""

import argparse
from datetime import datetime, timezone
import fcntl
import gzip
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PRIVATE = Path.home() / ".config/m-com-brain"
DATASETS = {
    "example-backend-server-v1-memory-5dcec5f9": "169b69f8-901a-521d-bc14-f6483c8d072c",
    "codex-smoke-test": "c636655f-de91-5077-a428-32aacf50022d",
    "m-com-brain": "3c37a4ee-ace8-5f28-bfa0-eecb2dfa3892",
}
VOLUMES = {
    "postgres-volume.tar.gz": "mcom-shared-memory-postgres",
    "storage.tar.gz": "mcom-shared-memory-storage",
}
KEY_FILES = ("shared-memory-owner.env", "shared-memory-reader.env",
             "shared-memory-key-ids.json")


def run(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout.strip()


def compose(*args):
    return run("docker", "compose", "--env-file", str(HERE / ".env"),
               "-f", str(HERE / "compose.yaml"), *args)


def reader_key():
    lines = (PRIVATE / "mcp/shared-memory-reader.env").read_text().splitlines()
    matches = [line.split("=", 1)[1].strip().strip('"') for line in lines
               if line.startswith("COGNEE_API_KEY=")]
    if len(matches) != 1 or not matches[0]:
        raise RuntimeError("Reader key file has no unique COGNEE_API_KEY")
    return matches[0]


def snapshot(port, key):
    base = f"http://127.0.0.1:{port}"

    def get(path):
        request = Request(base + path, headers={"X-Api-Key": key})
        with urlopen(request, timeout=20) as response:
            return json.load(response)

    visible = {row["name"]: row["id"] for row in get("/api/v1/datasets")}
    if visible != DATASETS:
        raise RuntimeError(f"API {port} returned unexpected dataset list: {visible}")
    result = {}
    for name, dataset in DATASETS.items():
        status = get("/api/v1/datasets/status?" + urlencode({"dataset": dataset})).get(dataset)
        count = get(f"/api/v1/datasets/{dataset}/data/count")["count"]
        ids = sorted(row["id"] for row in get(f"/api/v1/datasets/{dataset}/data?limit=1000"))
        if count != len(ids) or not status:
            raise RuntimeError(f"API {port} returned inconsistent metadata for {name}")
        result[name] = {"dataset_id": dataset, "status": status,
                        "count": count, "data_ids": ids}
    return result


def snapshots(key):
    result = {str(port): snapshot(port, key) for port in (18111, 18112)}
    if result["18111"] != result["18112"]:
        raise RuntimeError("The two APIs disagree about dataset status or data IDs")
    return result


def digest(path):
    hash_ = sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            hash_.update(block)
    return {"bytes": path.stat().st_size, "sha256": hash_.hexdigest()}


def copy_private(source, target):
    shutil.copyfile(source, target)
    target.chmod(0o600)


def _backup(destination):
    if destination.exists():
        raise RuntimeError(f"Backup destination already exists: {destination}")
    if shutil.disk_usage(destination.parent).free < 52 * 1024**3:
        raise RuntimeError("Need at least 52 GiB free before backup")
    required = [HERE / ".env", PRIVATE / "production-example-backend-server-v1-accounts.json",
                *(PRIVATE / "mcp" / name for name in KEY_FILES)]
    for source in required:
        if not source.is_file():
            raise RuntimeError(f"Missing required private file: {source}")
    for volume in VOLUMES.values():
        run("docker", "volume", "inspect", volume)
    compose("config", "-q")
    key = reader_key()
    before = snapshots(key)
    if any(row["status"] != "DATASET_PROCESSING_COMPLETED"
           for row in before["18111"].values()):
        raise RuntimeError("A dataset is processing; wait before cold backup")
    time.sleep(15)
    if snapshots(key) != before:
        raise RuntimeError("Dataset changed during the 15-second backup quiet period")
    images = {name: run("docker", "inspect", "--format", "{{.Image}}", name)
              for name in ("mcom-shared-memory-cognee-1-1", "mcom-shared-memory-cognee-2-1")}
    if len(set(images.values())) != 1:
        raise RuntimeError("The two production APIs use different images")

    destination.mkdir(mode=0o700, parents=True)
    destination.chmod(0o700)
    stopped = False
    try:
        stopped = True
        compose("stop", "--timeout", "180", "cognee-1", "cognee-2")
        compose("stop", "postgres")
        for archive, volume in VOLUMES.items():
            run("docker", "run", "--rm",
                "--mount", f"type=volume,source={volume},target=/source,readonly",
                "--mount", f"type=bind,source={destination},target=/backup",
                "--entrypoint", "tar", "alpine:3.20", "-C", "/source", "-czf",
                f"/backup/{archive}", ".")
            (destination / archive).chmod(0o600)
            with gzip.open(destination / archive, "rb") as stream:
                while stream.read(1024 * 1024):
                    pass
        copy_private(HERE / ".env", destination / "service.env")
        copy_private(PRIVATE / "production-example-backend-server-v1-accounts.json",
                     destination / "accounts.json")
        mcp = destination / "mcp"
        mcp.mkdir(mode=0o700)
        for name in KEY_FILES:
            copy_private(PRIVATE / "mcp" / name, mcp / name)
        shutil.copyfile(HERE / "compose.yaml", destination / "compose.yaml")
        (destination / "compose.yaml").chmod(0o600)
    finally:
        if stopped:
            compose("up", "-d", "--no-build", "--wait", "cognee-1", "cognee-2")

    after = snapshots(key)
    files = [path for path in destination.rglob("*") if path.is_file()]
    manifest = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "source_commit": run("git", "-C", str(ROOT), "rev-parse", "HEAD"),
        "datasets": DATASETS,
        "images": images,
        "volumes": VOLUMES,
        "before": before,
        "after": after,
        "files": {str(path.relative_to(destination)): digest(path) for path in files},
    }
    manifest_path = destination / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    manifest_path.chmod(0o600)
    if after != before:
        raise RuntimeError("Dataset changed between pre-backup and post-restart snapshots")
    print(json.dumps({"backup": str(destination),
                      "dataset_counts": {name: row["count"] for name, row in before["18111"].items()},
                      "image": next(iter(images.values())), "archives":
                      {name: manifest["files"][name] for name in VOLUMES}}))


def backup(destination):
    lock_path = PRIVATE / "shared-memory-write.lock"
    with lock_path.open("a+") as lock:
        lock_path.chmod(0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError("A shared-memory ingest or backup is running") from error
        _backup(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", nargs="?", type=Path,
        default=PRIVATE / "backups" / ("shared-memory-" +
                                datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")))
    args = parser.parse_args()
    backup(args.destination.expanduser().resolve())
