#!/usr/bin/env python3
"""Verify a PoC cold restore from inside cognee-1 (owner credentials in env)."""

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


dataset_id, other_id, marker = sys.argv[1:4]
for port in (28000, 28002):
    base = f"http://127.0.0.1:{port}"
    form = urllib.parse.urlencode({"username": os.environ["DEFAULT_USER_EMAIL"], "password": os.environ["DEFAULT_USER_PASSWORD"]}).encode()
    with urllib.request.urlopen(urllib.request.Request(base + "/api/v1/auth/login", data=form), timeout=30) as response:
        token = json.load(response)["access_token"]

    def fetch(path):
        req = urllib.request.Request(base + path, headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(req, timeout=90) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            body = error.read().decode()
            try:
                return error.code, json.loads(body)
            except ValueError:
                return error.code, body

    status, datasets = fetch("/api/v1/datasets")
    assert status == 200 and dataset_id in {item["id"] for item in datasets}, (port, status, datasets)
    assert other_id not in {item["id"] for item in datasets}, (port, datasets)
    status, data = fetch(f"/api/v1/datasets/{dataset_id}/data")
    assert status == 200 and len(data) >= 1, (port, status, data)
    status, _ = fetch(f"/api/v1/datasets/{other_id}/graph")
    assert status == 403, (port, status)

    for attempt in range(12):
        status, graph = fetch(f"/api/v1/datasets/{dataset_id}/graph")
        if status == 200 and marker in json.dumps(graph):
            break
        time.sleep(3)
    assert status == 200 and marker in json.dumps(graph), (port, status, graph)
    print(f"PASS restore API {port}: dataset, data, ACL, graph marker", flush=True)
