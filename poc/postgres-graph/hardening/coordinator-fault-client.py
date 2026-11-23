#!/usr/bin/env python3
"""Send or reconcile a staged remember request from inside API 2."""

import json
import os
from pathlib import Path
import runpy
import sys
from time import monotonic
from urllib.error import URLError
from urllib.parse import urlencode


smoke = runpy.run_path("/tmp/llm-acl-smoke.py")
fixture = json.loads(Path("/tmp/rbac-restore-fixture.json").read_text())
BASES = smoke["BASE"]
DATASET = fixture["shared"]["id"]
call = smoke["call"]


def token(base, role):
    if role == "owner":
        return smoke["login"](base, os.environ["DEFAULT_USER_EMAIL"], os.environ["DEFAULT_USER_PASSWORD"])
    user = fixture["users"][role]
    return smoke["login"](base, user["email"], user["password"])


def write(base, role, payload):
    auth = token(base, role)
    start = monotonic()
    try:
        status, response = smoke["remember"](base, auth, DATASET, payload, timeout=150)
    except (OSError, URLError) as error:
        result = {"transport_error": type(error).__name__}
    else:
        result = {"http": status, "status": response.get("status") if isinstance(response, dict) else None}
    return result | {"seconds": round(monotonic() - start, 3)}


def inspect(base, markers):
    auth = token(base, "reader")
    data_http, rows = call(base, "GET", f"/api/v1/datasets/{DATASET}/data", auth, timeout=15)
    path = "/api/v1/datasets/status?" + urlencode({"dataset": DATASET})
    status_http, pipeline = call(base, "GET", path, auth, timeout=15)
    result = {"data_http": data_http, "items": sorted(row["id"] for row in rows) if data_http == 200 else [],
              "status_http": status_http, "pipeline": pipeline.get(DATASET) if status_http == 200 else None,
              "recall": {}}
    for marker in markers:
        recall = {}
        for kind in ("CHUNKS", "GRAPH_COMPLETION"):
            status, rows = call(base, "POST", "/api/v1/recall", auth, {
                "query": f"{marker} project color", "datasetIds": [DATASET],
                "searchType": kind, "onlyContext": kind == "GRAPH_COMPLETION", "topK": 10,
            }, timeout=30)
            recall[kind] = {"http": status, "found": status == 200 and any(
                marker in row.get("text", "") and row.get("dataset_id") in (None, DATASET) for row in rows
            )}
        result["recall"][marker] = recall

    outsider = token(base, "outsider")
    result["outsider"] = {
        kind: call(base, "POST", "/api/v1/recall", outsider, {
            "query": markers[0], "datasetIds": [DATASET], "searchType": kind,
            "onlyContext": kind == "GRAPH_COMPLETION",
        }, timeout=15)[0] for kind in ("CHUNKS", "GRAPH_COMPLETION")
    }
    return result


if __name__ == "__main__":
    action, *args = sys.argv[1:]
    if action == "dataset":
        result = DATASET
    elif action == "write":
        result = write(BASES[int(args[0])], *args[1:])
    elif action == "inspect":
        result = inspect(BASES[int(args[0])], args[1:])
    else:
        raise SystemExit(f"Unknown action: {action}")
    print(json.dumps(result), flush=True)
