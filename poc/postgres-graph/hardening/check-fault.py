#!/usr/bin/env python3
"""Check graph/vector recall after a faulted and retried remember."""

import json
import os
import sys
import urllib.parse
import urllib.request


BASES = ("http://127.0.0.1:28000", "http://127.0.0.1:28002")


def call(base, method, path, token=None, payload=None, form=None):
    headers = {}
    body = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        body = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    if form is not None:
        body = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    request = urllib.request.Request(base + path, data=body, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=180) as response:
        return json.load(response)


def main(dataset_id, marker):
    for base in BASES:
        token = call(base, "POST", "/api/v1/auth/login", form={
            "username": os.environ["DEFAULT_USER_EMAIL"],
            "password": os.environ["DEFAULT_USER_PASSWORD"],
        })["access_token"]
        data = call(base, "GET", f"/api/v1/datasets/{dataset_id}/data", token)
        graph = call(base, "GET", f"/api/v1/datasets/{dataset_id}/graph", token)
        assert graph["nodes"]
        counts = {}
        for search_type in ("CHUNKS", "GRAPH_COMPLETION"):
            payload = {"query": marker, "searchType": search_type,
                       "datasetIds": [dataset_id], "topK": 15}
            if search_type == "GRAPH_COMPLETION":
                payload["onlyContext"] = True
            result = call(base, "POST", "/api/v1/recall", token, payload)
            counts[search_type] = sum(marker in item.get("text", "") for item in result)
            assert counts[search_type] > 0, (base, search_type)
        print(json.dumps({"base": base, "data_items": len(data), "matches": counts}))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
