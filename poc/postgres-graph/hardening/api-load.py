#!/usr/bin/env python3
"""Generate authenticated traffic through both isolated Cognee APIs."""

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from hashlib import md5
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import sys
import threading
import time
from urllib.parse import urlencode
from uuid import UUID

import asyncpg


smoke = runpy.run_path("/tmp/llm-acl-smoke.py")
BASES = smoke["BASE"]
call = smoke["call"]
login = smoke["login"]
remember = smoke["remember"]
WRITERS = {0, 3, 6}
PRIVATE_USERS = {1, 3, 4, 6, 9}
STATE = Path("/tmp/pggraph-load-users.json")
FIXTURE = Path("/tmp/rbac-restore-fixture.json")
MARKER = re.compile(r"\bPGLOAD_(?:DENIED_)?[0-9A-F]{8}_[0-9]+_[0-9]+\b")


def prepare():
    fixture = json.loads(FIXTURE.read_text())
    outsider = fixture["users"]["outsider"]
    owners = {
        "shared": login(BASES[0], os.environ["DEFAULT_USER_EMAIL"], os.environ["DEFAULT_USER_PASSWORD"]),
        "private": login(BASES[0], outsider["email"], outsider["password"]),
    }
    users = []
    for i in range(10):
        email = f"pggraph-load-{i}-{secrets.token_hex(5)}@example.com"
        password = secrets.token_urlsafe(24)
        base = BASES[i % 2]
        status, user = call(base, "POST", "/api/v1/auth/register", payload={"email": email, "password": password})
        assert status == 201, (status, i)
        users.append(login(base, email, password))
        for layout in ("shared", "private") if i in PRIVATE_USERS else ("shared",):
            for permission in ("read", "write") if i in WRITERS else ("read",):
                path = f"/api/v1/permissions/datasets/{user['id']}?permission_name={permission}"
                status, _ = call(BASES[0], "POST", path, owners[layout], [fixture[layout]["id"]])
                assert status == 200, (status, i, layout, permission)
    with os.fdopen(os.open(STATE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as output:
        json.dump({"users": users, "owners": owners}, output)
    print("PASS prepared ten distinct staging principals", flush=True)


def recall(base, token, dataset, marker, search_type):
    return call(base, "POST", "/api/v1/recall", token, {
        "query": marker, "searchType": search_type, "datasetIds": [dataset],
        "topK": 50 if search_type == "CHUNKS" else 15,
        "onlyContext": search_type == "GRAPH_COMPLETION",
    }, timeout=45)


def checked_read(base, token, dataset, marker, search_type):
    status, items = recall(base, token, dataset, marker, search_type)
    if status == 200:
        assert items and marker in "\n".join(item.get("text", "") for item in items), "marker missing"
        assert all(item.get("dataset_id") in (None, dataset) for item in items), "wrong dataset"
    return status, items


def timed(records, i, kind, expected, request, marker=None, *, layout=None):
    started = time.time()
    status = None
    value = None
    error = None
    try:
        status, value = request()
        if status != expected:
            error = str(value)[:200]
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    records.append({"user": i, "operation": kind, "start": started, "end": time.time(),
                    "status": status, "expected_status": expected, "error": error, "marker": marker,
                    **({"layout": layout} if layout is not None else {})})
    return value if error is None else None


def phase(args):
    principals = json.loads(STATE.read_text())
    fixture = json.loads(FIXTURE.read_text())
    tag = secrets.token_hex(4).upper()
    barrier = threading.Barrier(args.users + 1, timeout=20)
    writers_done = threading.Event()
    writer_count = len(WRITERS.intersection(range(args.users)))
    writer_lock = threading.Lock()
    window = {}

    def run_user(i):
        nonlocal writer_count
        base, token = BASES[i % 2], principals["users"][i]
        layout = "private" if args.layout == "split" and i in PRIVATE_USERS else "shared"
        dataset = fixture[layout]["id"]
        anchor = fixture[layout]["owner_marker" if layout == "shared" else "marker"]
        records, writes, unknown_writes = [], [], []
        barrier.wait()
        deadline = window["start"] + args.seconds
        if i in WRITERS:
            try:
                iteration = 0
                while iteration == 0 or time.time() < deadline:
                    marker = f"PGLOAD_{tag}_{i}_{iteration}"

                    def write():
                        status, body = remember(base, token, dataset, f"{marker}: Project color is copper.", timeout=150)
                        if status == 200:
                            assert body.get("status") == "completed" and body.get("dataset_id") == dataset
                            assert body.get("items")
                        return status, body

                    receipt = timed(records, i, "remember", 200, write, marker, layout=layout)
                    if receipt:
                        write_info = {"layout": layout, "marker": marker}
                        if args.verify_write_readiness:
                            sent_at = records[-1]["start"]
                            other_api = BASES[1 - i % 2]
                            confirmed = timed(records, i, "ready_graph", 200, lambda: checked_read(
                                other_api, token, dataset, marker, "GRAPH_COMPLETION"), marker)
                            if confirmed:
                                write_info["graph_confirmed_s"] = round(records[-1]["end"] - sent_at, 4)
                        writes.append(write_info)
                    else:
                        unknown_writes.append({"layout": layout, "marker": marker,
                                               "payload": f"{marker}: Project color is copper."})
                    iteration += 1
                    if not args.sustained or time.time() + 3 >= deadline:
                        break
                    if receipt:
                        timed(records, i, "chunks", 200,
                              lambda: checked_read(base, token, dataset, marker, "CHUNKS"))
                    time.sleep(3)
            finally:
                with writer_lock:
                    writer_count -= 1
                    if not writer_count:
                        writers_done.set()
        else:
            iteration = 0
            while iteration == 0 or time.time() < deadline or not writers_done.is_set():
                if iteration % 12 == 1:
                    denied = f"PGLOAD_DENIED_{tag}_{i}_{iteration}"
                    timed(records, i, "deny_write", 403,
                          lambda: remember(base, token, dataset, denied, timeout=30), denied)
                elif i not in PRIVATE_USERS and iteration % 12 == 3:
                    private = fixture["private"]
                    timed(records, i, "deny_recall", 403,
                          lambda: recall(base, token, private["id"], private["marker"], "CHUNKS"))
                else:
                    search_type = "GRAPH_COMPLETION" if iteration % 6 == 2 else "CHUNKS"
                    kind = "graph_context" if search_type == "GRAPH_COMPLETION" else "chunks"
                    timed(records, i, kind, 200, lambda: checked_read(base, token, dataset, anchor, search_type))
                iteration += 1
                if not args.sustained and time.time() >= deadline and writers_done.is_set():
                    break
                time.sleep(1.5)
        return records, writes, unknown_writes

    with ThreadPoolExecutor(max_workers=args.users) as executor:
        futures = [executor.submit(run_user, i) for i in range(args.users)]
        window["start"] = time.time()
        barrier.wait()
        results = [future.result() for future in futures]
    return {
        "start": window["start"], "end": time.time(),
        "requests": [request for records, _, _ in results for request in records],
        "writes": [write for _, writes, _ in results for write in writes],
        "unknown_writes": [write for _, _, unknown in results for write in unknown],
    }


async def storage_markers(fixture, candidate_writes):
    options = {"host": os.environ["DB_HOST"], "port": int(os.environ["DB_PORT"]),
               "user": os.environ["DB_USERNAME"], "password": os.environ["DB_PASSWORD"]}
    found = {}
    connection = await asyncpg.connect(database=os.environ["DB_NAME"], **options)
    try:
        for layout in ("shared", "private"):
            dataset = UUID(fixture[layout]["id"])
            hashes = {md5(write["payload"].encode(), usedforsecurity=False).hexdigest(): write["marker"]
                      for write in candidate_writes if write["layout"] == layout}
            data = await connection.fetch("SELECT content_hash FROM public.data WHERE dataset_id=$1", dataset)
            schema = "ds_" + dataset.hex
            graph = await connection.fetch(f"SELECT properties::text AS content FROM {schema}.graph_node "
                                           f"UNION ALL SELECT properties::text FROM {schema}.graph_edge")
            vectors = await asyncpg.connect(database=str(dataset), **options)
            try:
                chunks = await vectors.fetch('SELECT payload::text AS content FROM public."DocumentChunk_text"')
            finally:
                await vectors.close()
            found[layout] = {kind: {marker for row in rows for marker in MARKER.findall(row["content"] or "")}
                             for kind, rows in (("graph", graph), ("vector", chunks))}
            found[layout]["data"] = {hashes[row["content_hash"]] for row in data
                                     if row["content_hash"] in hashes}
    finally:
        await connection.close()
    return found


def verify_writes(result):
    fixture = json.loads(FIXTURE.read_text())
    owners = json.loads(STATE.read_text())["owners"]
    accepted = result["writes"]
    unknown = result.get("unknown_writes", [])
    for write in accepted:
        write.setdefault("payload", f"{write['marker']}: Project color is copper.")
    candidates = accepted + unknown
    assert len({write["marker"] for write in candidates}) == len(candidates), "Duplicate write marker"
    markers = {layout: [write["marker"] for write in accepted if write["layout"] == layout]
               for layout in ("shared", "private")}
    unknown_markers = {layout: [write["marker"] for write in unknown if write["layout"] == layout]
                       for layout in ("shared", "private")}
    counts = []
    for base in BASES:
        for layout, group in markers.items():
            dataset, token = fixture[layout]["id"], owners[layout]
            original_ids = {value for key, value in fixture[layout].items() if key.endswith("data_id")}
            status, items = call(base, "GET", f"/api/v1/datasets/{dataset}/data", token)
            assert status == 200, (base, layout, status)
            actual_ids = {item["id"] for item in items}
            assert original_ids <= actual_ids, (base, layout, "missing seed item")
            original_count = 2 if layout == "shared" else 1
            counts.append({"api": base, "layout": layout, "actual": len(actual_ids),
                           "expected": original_count + len(group)})
            for marker in group:
                status, _ = checked_read(base, token, dataset, marker, "CHUNKS")
                assert status == 200, (base, layout, marker, status)
            if group:
                status, _ = checked_read(base, token, dataset, group[-1], "GRAPH_COMPLETION")
                assert status == 200, (base, layout, status)
    storage = asyncio.run(storage_markers(fixture, candidates))
    unexpected = []
    reconciled = []
    for layout, stores in storage.items():
        expected = set(markers[layout])
        possible = expected | set(unknown_markers[layout])
        for store, actual in stores.items():
            if not expected <= actual or not actual <= possible:
                unexpected.append({"layout": layout, "store": store, "extra": sorted(actual - possible),
                                   "missing": sorted(expected - actual)})
        for marker in unknown_markers[layout]:
            present = sorted(store for store, actual in stores.items() if marker in actual)
            confirmed = present == ["data", "graph", "vector"]
            if confirmed:
                for base in BASES:
                    dataset = fixture[layout]["id"]
                    path = "/api/v1/datasets/status?" + urlencode({"dataset": dataset})
                    status, pipeline = call(base, "GET", path, owners[layout], timeout=15)
                    confirmed &= status == 200 and pipeline.get(dataset) == "DATASET_PROCESSING_COMPLETED"
                    for kind in ("CHUNKS", "GRAPH_COMPLETION"):
                        try:
                            status, _ = checked_read(base, owners[layout], dataset, marker, kind)
                            confirmed &= status == 200
                        except (AssertionError, TimeoutError):
                            confirmed = False
            reconciled.append({"layout": layout, "marker": marker,
                               "state": "completed" if confirmed else "unknown",
                               "stores_at_snapshot": present})
    expected_counts = {layout: (2 if layout == "shared" else 1)
                       + len(markers[layout]) + sum(marker in storage[layout]["data"]
                                                    for marker in unknown_markers[layout])
                       for layout in markers}
    for row in counts:
        row["expected"] = expected_counts[row["layout"]]
    print(json.dumps({"writes_checked_on_both_apis": sum(map(len, markers.values())),
                      "dataset_item_counts": counts, "storage_differences": unexpected,
                      "unknown_writes": reconciled}), flush=True)
    if (unexpected or any(row["actual"] != row["expected"] for row in counts)
            or any(row["state"] == "unknown" for row in reconciled)):
        raise SystemExit("Dataset contents differ from successful write acknowledgements")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "run", "verify"))
    parser.add_argument("--users", type=int, choices=(2, 5, 10), default=2)
    parser.add_argument("--layout", choices=("shared", "split"), default="shared")
    parser.add_argument("--seconds", type=int, default=20)
    parser.add_argument("--sustained", action="store_true")
    parser.add_argument("--verify-write-readiness", action="store_true",
                        help="confirm each acknowledged write immediately via graph recall on the other API")
    args = parser.parse_args()
    if args.action == "prepare":
        prepare()
    elif args.action == "run":
        print(json.dumps(phase(args)), flush=True)
    else:
        verify_writes(json.load(sys.stdin))


if __name__ == "__main__":
    main()
