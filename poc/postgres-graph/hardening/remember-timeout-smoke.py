#!/usr/bin/env python3
"""Reconcile a lost remember response before testing a settled replay."""

import asyncio
import json
import os
from pathlib import Path
import runpy
import secrets
import time
from urllib.parse import urlencode
from uuid import UUID

import asyncpg


smoke = runpy.run_path("/tmp/llm-acl-smoke.py")
BASES = smoke["BASE"]
call = smoke["call"]
login = smoke["login"]
remember = smoke["remember"]
COMPLETED = "DATASET_PROCESSING_COMPLETED"


def items(base, token, dataset):
    status, rows = call(base, "GET", f"/api/v1/datasets/{dataset}/data", token, timeout=15)
    assert status == 200, (base, status)
    return {row["id"] for row in rows}


def has_marker(base, token, dataset, marker, kind):
    status, rows = call(base, "POST", "/api/v1/recall", token, {
        "query": marker, "datasetIds": [dataset], "searchType": kind, "topK": 10,
        "onlyContext": kind == "GRAPH_COMPLETION",
    }, timeout=15)
    return status == 200 and any(
        marker in row.get("text", "") and row.get("dataset_id") in (None, dataset) for row in rows
    )


def reconcile(token, dataset, marker):
    """Resolve an unknown write only when processing completed and recall agrees."""
    path = "/api/v1/datasets/status?" + urlencode({"dataset": dataset})
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        status, result = call(BASES[1], "GET", path, token, timeout=15)
        assert status == 200, (status, result)
        pipeline = result.get(dataset)
        if pipeline == COMPLETED and has_marker(BASES[1], token, dataset, marker, "CHUNKS"):
            return True
        if pipeline == "DATASET_PROCESSING_ERRORED":
            break
        time.sleep(1)
    return False


async def stored_ids(dataset):
    dataset_uuid = UUID(dataset)
    schema = "ds_" + dataset_uuid.hex
    options = {"host": os.environ["DB_HOST"], "port": int(os.environ["DB_PORT"]),
               "user": os.environ["DB_USERNAME"], "password": os.environ["DB_PASSWORD"]}
    graph = await asyncpg.connect(database=os.environ["DB_NAME"], **options)
    try:
        nodes = await graph.fetch(f"SELECT id FROM {schema}.graph_node ORDER BY id")
        edges = await graph.fetch(f"SELECT source_id, target_id, relationship_name FROM {schema}.graph_edge "
                                  "ORDER BY source_id, target_id, relationship_name")
    finally:
        await graph.close()
    vector = await asyncpg.connect(database=dataset, **options)
    try:
        chunks = await vector.fetch('SELECT id FROM public."DocumentChunk_text" ORDER BY id')
    finally:
        await vector.close()
    assert nodes and edges and len(chunks) == 1, (len(nodes), len(edges), len(chunks))
    return tuple(tuple(tuple(row) for row in rows) for rows in (nodes, edges, chunks))


def verify_visible(token, dataset, marker):
    snapshots = []
    for base in BASES:
        snapshots.append(items(base, token, dataset))
        for kind in ("CHUNKS", "GRAPH_COMPLETION"):
            assert has_marker(base, token, dataset, marker, kind), (base, kind)
    assert snapshots[0] == snapshots[1] and len(snapshots[0]) == 1, snapshots
    return snapshots[0]


def main():
    fixture = json.loads(Path("/tmp/rbac-restore-fixture.json").read_text())
    editor = fixture["users"]["editor"]
    owner = login(BASES[0], os.environ["DEFAULT_USER_EMAIL"], os.environ["DEFAULT_USER_PASSWORD"])
    token = login(BASES[1], editor["email"], editor["password"])
    tag = secrets.token_hex(6)
    status, result = call(BASES[0], "POST", "/api/v1/datasets", owner, {"name": f"pggraph-retry-{tag}"})
    assert status == 200, status
    dataset = result["id"]
    for permission in ("read", "write"):
        path = f"/api/v1/permissions/datasets/{editor['id']}?permission_name={permission}"
        status, _ = call(BASES[0], "POST", path, owner, [dataset])
        assert status == 200, (permission, status)
    assert not items(BASES[0], token, dataset)

    marker = "PGRETRY_" + tag.upper()
    text = f"{marker}: The project color is cyan. The staging retry receipt is unique."
    try:
        status, _ = remember(BASES[0], token, dataset, text, timeout=0.5)
    except TimeoutError:
        print("PASS foreground remember lost its response at the client timeout", flush=True)
    else:
        raise AssertionError(f"Expected a client timeout, got HTTP {status}")

    if not reconcile(token, dataset, marker):
        raise SystemExit("Write remains unknown. No retry was sent.")
    data_ids = verify_visible(token, dataset, marker)
    storage = asyncio.run(stored_ids(dataset))
    print("PASS reconciled completed memory on both APIs before any replay", flush=True)

    # This replay is a staging probe. A caller with proof of completion uses
    # the existing item and does not need to send another POST.
    status, result = remember(BASES[1], token, dataset, text, timeout=120)
    assert status == 200 and result.get("status") == "completed", (status, result)
    assert verify_visible(token, dataset, marker) == data_ids
    assert asyncio.run(stored_ids(dataset)) == storage
    print(json.dumps({"replay_http": status, "data_items": len(data_ids), "graph_nodes": len(storage[0]),
                      "graph_edges": len(storage[1]), "vector_chunks": len(storage[2])}), flush=True)
    print("PASS settled replay through the other API preserved the same item, graph and chunk IDs", flush=True)


if __name__ == "__main__":
    main()
