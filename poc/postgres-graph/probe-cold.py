#!/usr/bin/env python3
"""Measure first graph/vector recalls after both PoC APIs restart."""

import json
import os
import sys
import time
import urllib.parse
import urllib.request


dataset_id, marker = sys.argv[1:3]
report = {}
for port in (28000, 28002):
    base = f"http://127.0.0.1:{port}"
    form = urllib.parse.urlencode({"username": os.environ["DEFAULT_USER_EMAIL"],
                                   "password": os.environ["DEFAULT_USER_PASSWORD"]}).encode()
    with urllib.request.urlopen(urllib.request.Request(base + "/api/v1/auth/login", data=form), timeout=30) as response:
        token = json.load(response)["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    started = time.monotonic()
    with urllib.request.urlopen(urllib.request.Request(base + f"/api/v1/datasets/{dataset_id}/graph",
                                                       headers=headers), timeout=180) as response:
        graph = json.load(response)
        assert response.status == 200 and graph["nodes"]
    graph_seconds = round(time.monotonic() - started, 3)
    results = {}
    for search_type in ("CHUNKS", "GRAPH_COMPLETION"):
        payload = {"query": marker, "searchType": search_type, "datasetIds": [dataset_id], "topK": 15}
        if search_type == "GRAPH_COMPLETION":
            payload["onlyContext"] = True
        request = urllib.request.Request(base + "/api/v1/recall", data=json.dumps(payload).encode(),
                 method="POST", headers={**headers, "Content-Type": "application/json"})
        started = time.monotonic()
        with urllib.request.urlopen(request, timeout=180) as response:
            items = json.load(response)
            assert response.status == 200 and any(marker in item.get("text", "") for item in items)
        results[search_type] = round(time.monotonic() - started, 3)
    report[str(port)] = {"graph_first_seconds": graph_seconds, "recall_seconds": results}
print(json.dumps(report, sort_keys=True))
