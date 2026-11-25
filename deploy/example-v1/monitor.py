#!/usr/bin/env python3
"""Read-only health and backup check for the dedicated example-v1 service."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import shutil
from urllib.parse import urlencode
from urllib.request import Request, urlopen


PRIVATE = Path.home() / ".config/m-com-brain"
DATASET = "169b69f8-901a-521d-bc14-f6483c8d072c"


def reader_key():
    lines = (PRIVATE / "mcp/example-v1-reader.env").read_text().splitlines()
    keys = [line.split("=", 1)[1].strip().strip('"') for line in lines
            if line.startswith("COGNEE_API_KEY=")]
    if len(keys) != 1 or not keys[0]:
        raise RuntimeError("Reader key file has no unique COGNEE_API_KEY")
    return keys[0]


def get(base, path, key=None):
    request = Request(base + path, headers={"X-Api-Key": key} if key else {})
    with urlopen(request, timeout=10) as response:
        return response.status, json.load(response)


def api_state(base, key):
    health, _ = get(base, "/health")
    _, status = get(base, "/api/v1/datasets/status?" + urlencode({"dataset": DATASET}), key)
    _, count = get(base, f"/api/v1/datasets/{DATASET}/data/count", key)
    _, data = get(base, f"/api/v1/datasets/{DATASET}/data", key)
    ids = sorted(row["id"] for row in data)
    return {"health_http": health, "status": status.get(DATASET),
            "count": count["count"], "data_ids": ids}


def digest(path):
    hash_ = sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            hash_.update(block)
    return hash_.hexdigest()


def latest_verified_backup(root):
    for directory in sorted(root.glob("example-v1-*"), key=lambda p: p.stat().st_mtime,
                            reverse=True):
        manifest_path = directory / "manifest.json"
        if not manifest_path.is_file():
            continue
        try:
            manifest = json.loads(manifest_path.read_text())
            before, after = manifest["before"], manifest["after"]
            api1 = "18101" if "18101" in before else "18100"
            if before != after or before[api1]["status"] != "DATASET_PROCESSING_COMPLETED":
                continue
            archives = ("postgres-volume.tar.gz", "storage.tar.gz")
            if not all((directory / name).is_file()
                       and (directory / name).stat().st_size == manifest["files"][name]["bytes"]
                       and digest(directory / name) == manifest["files"][name]["sha256"]
                       for name in archives):
                continue
            return {"path": str(directory), "created_utc": manifest["created_utc"],
                    "count": before[api1]["count"]}
        except (KeyError, ValueError, OSError, TypeError):
            continue
    return None


def check(args):
    report = {"at": datetime.now(timezone.utc).isoformat(), "errors": [],
              "warnings": [], "apis": {}}
    try:
        key = reader_key()
        for label, base in (("api1", args.api1), ("api2", args.api2)):
            try:
                report["apis"][label] = api_state(base, key)
            except Exception as error:
                report["errors"].append(f"{label}: {type(error).__name__}: {error}")
        if len(report["apis"]) == 2:
            first, second = report["apis"]["api1"], report["apis"]["api2"]
            if first != second:
                report["errors"].append("The direct APIs disagree on health, status, count or data IDs")
            if first["count"] != len(first["data_ids"]):
                report["errors"].append("Dataset count does not match the data ID list")
            if first["status"] == "DATASET_PROCESSING_STARTED":
                report["warnings"].append("Dataset is processing")
            elif first["status"] != "DATASET_PROCESSING_COMPLETED":
                report["errors"].append(f"Dataset status is {first['status']}")
    except Exception as error:
        report["errors"].append(f"Reader key: {type(error).__name__}: {error}")

    for label, base in (("ingress", args.ingress), ("ui", args.ui)):
        try:
            path = "/health" if label == "ingress" else "/"
            request = Request(base + path)
            with urlopen(request, timeout=10) as response:
                report[label + "_http"] = response.status
        except Exception as error:
            report["errors"].append(f"{label}: {type(error).__name__}: {error}")

    free_gib = round(shutil.disk_usage(args.backup_root).free / 1024**3, 2)
    report["free_gib"] = free_gib
    if free_gib < args.min_free_gib:
        report["errors"].append(f"Free disk is below {args.min_free_gib} GiB")
    if not args.skip_backup:
        backup = latest_verified_backup(args.backup_root)
        report["backup"] = backup
        if backup is None:
            report["errors"].append("No verified complete-state cold backup found")
        else:
            age = (datetime.now(timezone.utc) -
                   datetime.fromisoformat(backup["created_utc"])).total_seconds() / 3600
            report["backup_age_hours"] = round(age, 2)
            if age > args.max_backup_hours:
                report["errors"].append(f"Latest verified backup is older than {args.max_backup_hours} hours")
    report["ok"] = not report["errors"]
    report["apis"] = {name: {key: value for key, value in state.items() if key != "data_ids"}
                      for name, state in report["apis"].items()}
    print(json.dumps(report, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api1", default="http://127.0.0.1:18101")
    parser.add_argument("--api2", default="http://127.0.0.1:18102")
    parser.add_argument("--ingress", default="http://127.0.0.1:18100")
    parser.add_argument("--ui", default="http://127.0.0.1:42854")
    parser.add_argument("--backup-root", type=Path, default=PRIVATE / "backups")
    parser.add_argument("--max-backup-hours", type=float, default=24)
    parser.add_argument("--min-free-gib", type=float, default=50)
    parser.add_argument("--skip-backup", action="store_true")
    args = parser.parse_args()
    raise SystemExit(check(args))
