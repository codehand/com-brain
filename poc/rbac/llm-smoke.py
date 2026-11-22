#!/usr/bin/env python3
"""Verify one foreground remember/cognify and recall through both PoC APIs."""

import json
import os
import secrets
import urllib.error
import urllib.parse
import urllib.request
import uuid


BASE = ["http://127.0.0.1:28000", "http://127.0.0.1:28002"]
MARKER = "RBAC_LLM_" + secrets.token_hex(5).upper()


def request(base, method, path, token=None, payload=None, timeout=60):
    headers = {}
    body = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode()
    req = urllib.request.Request(base + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            body = response.read().decode()
            return response.status, json.loads(body) if body else None
    except urllib.error.HTTPError as error:
        body = error.read().decode()
        try:
            body = json.loads(body)
        except ValueError:
            pass
        return error.code, body


def login(base):
    form = urllib.parse.urlencode({
        "username": os.environ["DEFAULT_USER_EMAIL"],
        "password": os.environ["DEFAULT_USER_PASSWORD"],
    }).encode()
    req = urllib.request.Request(base + "/api/v1/auth/login", data=form)
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)["access_token"]


def remember(base, token, dataset_id):
    boundary = "rbac-llm-" + uuid.uuid4().hex
    fields = {
        "datasetId": dataset_id,
        "raw_data": f"{MARKER}: The project color is amber, and this fact belongs only to this staging dataset.",
        "self_improvement": "false",
        "run_in_background": "false",
    }
    body = b"".join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
        for key, value in fields.items()
    ) + f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        base + "/api/v1/remember",
        data=body,
        headers={"Authorization": f"Bearer {token}", "Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=1200) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        body = error.read().decode()
        try:
            body = json.loads(body)
        except ValueError:
            pass
        return error.code, body


def main():
    tokens = [login(base) for base in BASE]
    status, dataset = request(BASE[0], "POST", "/api/v1/datasets", tokens[0], {"name": "rbac-llm-smoke-" + MARKER.lower()})
    assert status == 200, ("create dataset", status, dataset)
    dataset_id = dataset["id"]
    print(f"Created staging dataset {dataset_id}; marker {MARKER}", flush=True)

    status, result = remember(BASE[0], tokens[0], dataset_id)
    assert status == 200, ("remember", status, str(result)[:1000])
    print(f"Remember completed: {str(result)[:350]}", flush=True)

    for base, token in zip(BASE, tokens):
        status, graph = request(base, "GET", f"/api/v1/datasets/{dataset_id}/graph", token, timeout=180)
        assert status == 200 and graph.get("nodes"), ("graph", base, status, str(graph)[:500])
        print(f"Graph on {base}: {len(graph['nodes'])} nodes, {len(graph['edges'])} edges", flush=True)
        status, recalled = request(base, "POST", "/api/v1/recall", token, {
            "query": f"What is the project color for {MARKER}?",
            "searchType": "CHUNKS",
            "datasetIds": [dataset_id],
            "topK": 5,
        }, timeout=180)
        assert status == 200 and any(
            item.get("kind") == "chunk"
            and item.get("dataset_id") == dataset_id
            and MARKER in item.get("text", "")
            for item in recalled
        ), ("recall", base, status, str(recalled)[:700])
        print(f"PASS recall(CHUNKS) on {base}: marker found", flush=True)


if __name__ == "__main__":
    main()
