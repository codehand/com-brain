#!/usr/bin/env python3
"""Copy the two text datasets from the legacy stack into the isolated service.

The example-v1 dataset is restored from a cold volume backup before this runs.
This script never changes either source service. It stops on an uncertain write
receipt so an operator can reconcile the destination before rerunning it.
"""

import argparse
from hashlib import md5
import json
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4


OLD = "http://127.0.0.1:18000"
NEW = ("http://127.0.0.1:18111", "http://127.0.0.1:18112")
EXAMPLE_ID = "169b69f8-901a-521d-bc14-f6483c8d072c"
SOURCES = {
    "codex-smoke-test": "67d593f5-865a-5cd9-80c0-f2d0a229aa88",
    "m-com-brain": "c1803358-4e4a-546e-9dc5-d5eac4322371",
}
ACCOUNTS = Path.home() / ".config/m-com-brain/production-example-backend-server-v1-accounts.json"
ENV = Path(__file__).with_name(".env")


def request(base, method, path, token=None, payload=None, content_type=None, timeout=30):
    headers = {}
    if token:
        headers["Authorization"] = "Bearer " + token
    if payload is not None:
        headers["Content-Type"] = content_type or "application/json"
        if content_type is None:
            payload = json.dumps(payload).encode()
    req = Request(base + path, data=payload, headers=headers, method=method)
    try:
        with urlopen(req, timeout=timeout) as response:
            raw = response.read()
            return response.status, (json.loads(raw) if raw and "json" in response.headers.get("Content-Type", "") else raw)
    except HTTPError as error:
        body = error.read(600).decode("utf-8", "replace")
        raise RuntimeError(f"{method} {base}{path}: HTTP {error.code}: {body}") from error


def get(base, path, token=None):
    status, body = request(base, "GET", path, token)
    assert status == 200, (path, status)
    return body


def login(base, email, password):
    form = urlencode({"username": email, "password": password}).encode()
    status, body = request(base, "POST", "/api/v1/auth/login", payload=form,
                           content_type="application/x-www-form-urlencoded")
    assert status == 200 and body.get("access_token"), (email, status)
    return body["access_token"]


def credentials():
    accounts = {row["role"]: row for row in json.loads(ACCOUNTS.read_text())["accounts"]}
    env = dict(line.split("=", 1) for line in ENV.read_text().splitlines()
               if line and not line.startswith("#") and "=" in line)
    return accounts, env


def items(base, dataset_id, token=None):
    rows = get(base, f"/api/v1/datasets/{dataset_id}/data?limit=1000", token)
    count = get(base, f"/api/v1/datasets/{dataset_id}/data/count", token)["count"]
    if len(rows) != count:
        raise RuntimeError(f"Unstable or paginated dataset {dataset_id}: {len(rows)} != {count}")
    return rows


def source_snapshot():
    result = {}
    for name, dataset_id in SOURCES.items():
        rows = items(OLD, dataset_id)
        exported = []
        for row in rows:
            if row["mimeType"] != "text/plain" or row["extension"] != "txt":
                raise RuntimeError(f"Unsupported source item type: {row['id']}")
            raw = get(OLD, f"/api/v1/datasets/{dataset_id}/data/{row['id']}/raw")
            if not isinstance(raw, bytes):
                raise RuntimeError(f"Unexpected raw response: {row['id']}")
            if md5(raw).hexdigest() != row["contentHash"]:
                raise RuntimeError(f"Source content hash mismatch: {row['id']}")
            exported.append((row, raw))
        result[name] = exported
    return result


def dataset_map(base, token):
    rows = get(base, "/api/v1/datasets", token)
    return {row["name"]: row["id"] for row in rows}


def example_snapshot(token, base):
    rows = items(base, EXAMPLE_ID, token)
    return sorted(row["id"] for row in rows)


def preflight(accounts, source):
    owner = login(NEW[0], accounts["Owner"]["email"], accounts["Owner"]["password"])
    reader = login(NEW[0], accounts["Reader"]["email"], accounts["Reader"]["password"])
    owner_datasets = dataset_map(NEW[0], owner)
    reader_datasets = dataset_map(NEW[0], reader)
    expected = "example-backend-server-v1-memory-5dcec5f9"
    if owner_datasets.get(expected) != EXAMPLE_ID or reader_datasets.get(expected) != EXAMPLE_ID:
        raise RuntimeError("The restored example-v1 dataset is missing or has a different UUID")
    ids1 = example_snapshot(owner, NEW[0])
    ids2 = example_snapshot(owner, NEW[1])
    if ids1 != ids2 or len(ids1) != 28:
        raise RuntimeError("The two new APIs disagree about the restored 28 items")
    print(json.dumps({"restored_dataset_id": EXAMPLE_ID, "restored_items": len(ids1),
                      "source_items": {name: len(rows) for name, rows in source.items()},
                      "owner_visible": sorted(owner_datasets), "reader_visible": sorted(reader_datasets)}),
          flush=True)
    return owner, reader


def multipart(dataset_id, content):
    boundary = "mcom" + uuid4().hex
    body = b""
    for key, value in (("datasetId", dataset_id), ("raw_data", content)):
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n".encode()
                 + value.encode() + b"\r\n")
    body += f"--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def migrate(accounts, source, owner, reader):
    existing = dataset_map(NEW[0], owner)
    for name, exported in source.items():
        if name in existing:
            dest_id = existing[name]
        else:
            status, dataset = request(NEW[0], "POST", "/api/v1/datasets", owner,
                                      {"name": name})
            if status != 200:
                raise RuntimeError(f"Could not create dataset {name}: {status}")
            dest_id = dataset["id"]
            print(f"Created {name}: {dest_id}", flush=True)
        destination = items(NEW[0], dest_id, owner)
        imported = {row["contentHash"] for row in destination}
        source_hashes = {row["contentHash"] for row, _ in exported}
        if imported - source_hashes:
            raise RuntimeError(f"Destination {name} has unexpected data; stopping")
        for row, raw in exported:
            if row["contentHash"] in imported:
                continue
            try:
                content = raw.decode("utf-8")
            except UnicodeDecodeError as error:
                raise RuntimeError(f"Source item {row['id']} is not UTF-8 text") from error
            body, kind = multipart(dest_id, content)
            status, _ = request(NEW[0], "POST", "/api/v1/add", owner, body, kind, timeout=180)
            if status != 200:
                raise RuntimeError(f"Add {name}/{row['id']} returned {status}")
            imported.add(row["contentHash"])
            print(f"Added {name}: {len(imported)}/{len(exported)}", flush=True)
        destination = items(NEW[0], dest_id, owner)
        if {row["contentHash"] for row in destination} != source_hashes:
            raise RuntimeError(f"Destination content hashes do not match {name}")
        print(f"Cognifying {name} ({len(exported)} items)", flush=True)
        status, receipt = request(NEW[0], "POST", "/api/v1/cognify", owner,
                                  {"dataset_ids": [dest_id], "data_per_batch": 2}, timeout=3600)
        if status != 200:
            raise RuntimeError(f"Cognify {name} returned {status}: {receipt}")
        print(f"Cognify completed for {name}", flush=True)
        status, _ = request(NEW[0], "POST",
                            f"/api/v1/permissions/datasets/{accounts['Reader']['user_id']}?permission_name=read",
                            owner, [dest_id])
        if status != 200:
            raise RuntimeError(f"Could not grant Reader access to {name}: {status}")
        print(f"Reader granted read on {name}", flush=True)


def disable_editor(accounts, env):
    system = login(NEW[0], "example-v1-system@example.com", env["DEFAULT_USER_PASSWORD"])
    editor_id = accounts["Editor"]["user_id"]
    status, user = request(NEW[0], "PATCH", f"/api/v1/users/{editor_id}", system,
                           {"is_active": False})
    if status != 200 or user.get("is_active") is not False:
        raise RuntimeError("Could not disable the unused Editor account")
    print("Editor account disabled on the isolated service", flush=True)


def verify(accounts, source):
    expected = {"example-backend-server-v1-memory-5dcec5f9", *SOURCES}
    for base in NEW:
        for role in ("Owner", "Reader"):
            token = login(base, accounts[role]["email"], accounts[role]["password"])
            datasets = dataset_map(base, token)
            if set(datasets) != expected:
                raise RuntimeError(f"{role} sees {sorted(datasets)} on {base}, expected {sorted(expected)}")
            if len(example_snapshot(token, base)) != 28:
                raise RuntimeError(f"Restored example-v1 item count changed on {base}")
            for name, exported in source.items():
                dest = items(base, datasets[name], token)
                if len(dest) != len(exported) or {x["contentHash"] for x in dest} != {
                        x["contentHash"] for x, _ in exported}:
                    raise RuntimeError(f"{role} sees incorrect data in {name} on {base}")
                status = get(base, "/api/v1/datasets/status?dataset=" + datasets[name], token)
                if status.get(datasets[name]) != "DATASET_PROCESSING_COMPLETED":
                    raise RuntimeError(f"{name} processing is incomplete on {base}: {status}")
                if role == "Reader":
                    query = " ".join(exported[0][1].decode("utf-8").split())[:160]
                    _, hits = request(base, "POST", "/api/v1/search", token,
                                      {"searchType": "CHUNKS", "datasetIds": [datasets[name]],
                                       "query": query, "topK": 3}, timeout=90)
                    if not hits:
                        raise RuntimeError(f"Reader CHUNKS returned no results for {name} on {base}")
    try:
        login(NEW[0], accounts["Editor"]["email"], accounts["Editor"]["password"])
    except RuntimeError as error:
        if "HTTP 400:" not in str(error):
            raise
    else:
        raise RuntimeError("The unused Editor account can still log in")
    print(json.dumps({"result": "verified", "datasets": sorted(expected),
                      "counts": {"example-backend-server-v1-memory-5dcec5f9": 28,
                                 **{name: len(rows) for name, rows in source.items()}},
                      "api_instances": list(NEW), "roles": ["Owner", "Reader"]}), flush=True)


def acl_smoke(accounts, owner, reader):
    name = "acl-smoke-" + uuid4().hex[:12]
    status, dataset = request(NEW[0], "POST", "/api/v1/datasets", owner, {"name": name})
    if status != 200:
        raise RuntimeError(f"Could not create disposable ACL dataset: {status}")
    dataset_id = dataset["id"]
    deleted = False
    try:
        status, _ = request(NEW[0], "POST",
                            f"/api/v1/permissions/datasets/{accounts['Reader']['user_id']}?permission_name=read",
                            owner, [dataset_id])
        if status != 200 or dataset_map(NEW[0], reader).get(name) != dataset_id:
            raise RuntimeError("Reader cannot see the disposable read grant")
        body, kind = multipart(dataset_id, "ACL smoke marker " + uuid4().hex)
        for method, path, payload, content_type in (
                ("POST", "/api/v1/add", body, kind),
                ("DELETE", f"/api/v1/datasets/{dataset_id}", None, None)):
            try:
                request(NEW[0], method, path, reader, payload, content_type)
            except RuntimeError as error:
                if "HTTP 403:" not in str(error):
                    raise
            else:
                raise RuntimeError(f"Reader was unexpectedly allowed to {method} {path}")
    finally:
        if name in dataset_map(NEW[0], owner):
            status, _ = request(NEW[0], "DELETE", f"/api/v1/datasets/{dataset_id}", owner)
            deleted = status == 200
    if not deleted or name in dataset_map(NEW[0], owner):
        raise RuntimeError("Disposable ACL dataset was not removed")
    print(json.dumps({"result": "acl_verified", "reader_read": True,
                      "reader_write_http": 403, "reader_delete_http": 403,
                      "owner_deleted_disposable_dataset": True}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preflight", "migrate", "verify", "acl-smoke"))
    args = parser.parse_args()
    accounts, env = credentials()
    source = source_snapshot()
    owner, reader = preflight(accounts, source)
    if args.action == "migrate":
        migrate(accounts, source, owner, reader)
        disable_editor(accounts, env)
        verify(accounts, source)
    elif args.action == "verify":
        verify(accounts, source)
    elif args.action == "acl-smoke":
        acl_smoke(accounts, owner, reader)
        verify(accounts, source)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Migration stopped: {error}", file=sys.stderr)
        raise SystemExit(1)
