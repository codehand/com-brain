#!/usr/bin/env python3
"""Time owner graph/recall requests across both isolated PoC APIs."""

import argparse
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request


BASE = ["http://127.0.0.1:28000", "http://127.0.0.1:28002"]


def request(base, method, path, token=None, payload=None, timeout=180):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode()
    started = time.monotonic()
    req = urllib.request.Request(base + path, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode()
            return response.status, json.loads(raw) if raw else None, round(time.monotonic() - started, 3)
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()[:300], round(time.monotonic() - started, 3)


def login(base):
    form = urllib.parse.urlencode({
        "username": os.environ["DEFAULT_USER_EMAIL"],
        "password": os.environ["DEFAULT_USER_PASSWORD"],
    }).encode()
    req = urllib.request.Request(base + "/api/v1/auth/login", data=form)
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)["access_token"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset_id")
    parser.add_argument("marker")
    parser.add_argument("--scan", action="store_true", help="GET each Owner-readable graph before the marker probe")
    args = parser.parse_args()
    results = []
    for base in BASE:
        token = login(base)
        if args.scan:
            status, datasets, elapsed = request(base, "GET", "/api/v1/datasets", token)
            assert status == 200, (base, status, datasets)
            results.append({"api": base, "operation": "list", "status": status, "seconds": elapsed, "count": len(datasets)})
            for dataset in datasets:
                status, _, elapsed = request(base, "GET", f"/api/v1/datasets/{dataset['id']}/graph", token)
                assert status == 200, (base, dataset["id"], status)
                results.append({"api": base, "operation": "scan_graph", "dataset_id": dataset["id"], "status": status, "seconds": elapsed})

        status, graph, elapsed = request(base, "GET", f"/api/v1/datasets/{args.dataset_id}/graph", token)
        assert status == 200 and graph.get("nodes"), (base, status, str(graph)[:300])
        results.append({"api": base, "operation": "marker_graph", "status": status, "seconds": elapsed})
        status, chunks, elapsed = request(base, "POST", "/api/v1/recall", token, {
            "query": args.marker,
            "searchType": "CHUNKS",
            "datasetIds": [args.dataset_id],
            "topK": 5,
        })
        assert status == 200 and any(
            item.get("kind") == "chunk"
            and item.get("dataset_id") == args.dataset_id
            and args.marker in item.get("text", "")
            for item in chunks
        ), (base, status, str(chunks)[:300])
        results.append({"api": base, "operation": "marker_recall", "status": status, "seconds": elapsed})
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
