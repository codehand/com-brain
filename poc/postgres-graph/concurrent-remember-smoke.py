#!/usr/bin/env python3
"""Write to two isolated datasets through both APIs at the same time."""

import concurrent.futures
import json
import os
import secrets
import sys
import time
import urllib.parse
import urllib.request
import uuid


BASES = ("http://127.0.0.1:28000", "http://127.0.0.1:28002")


def login(base, email, password):
    form = urllib.parse.urlencode({"username": email, "password": password}).encode()
    with urllib.request.urlopen(urllib.request.Request(base + "/api/v1/auth/login", data=form), timeout=30) as response:
        return json.load(response)["access_token"]


def remember(base, token, dataset_id, marker):
    boundary = "pggraph-concurrent-" + uuid.uuid4().hex
    fields = {"datasetId": dataset_id, "raw_data": f"{marker}: concurrent project memory is orange.",
              "self_improvement": "false", "run_in_background": "false"}
    body = b"".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
                    for key, value in fields.items()) + f"--{boundary}--\r\n".encode()
    request = urllib.request.Request(base + "/api/v1/remember", data=body, method="POST", headers={
        "Authorization": f"Bearer {token}", "Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(request, timeout=1200) as response:
        result = json.load(response)
        assert response.status == 200 and result.get("status") == "completed" and result.get("dataset_id") == dataset_id
        return result.get("elapsed_seconds")


def recall(base, token, dataset_id, marker, search_type):
    payload = {"query": marker, "searchType": search_type, "datasetIds": [dataset_id], "topK": 15}
    if search_type == "GRAPH_COMPLETION":
        payload["onlyContext"] = True
    request = urllib.request.Request(base + "/api/v1/recall", data=json.dumps(payload).encode(), method="POST", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=180) as response:
        result = json.load(response)
        assert response.status == 200 and result
        context = "\n".join(item.get("text", "") for item in result)
        assert marker in context, (base, dataset_id, search_type)


def main():
    with open(sys.argv[1], encoding="utf-8") as stream:
        fixture = json.load(stream)
    assert fixture["format_version"] == 1
    owner = {"email": os.environ["DEFAULT_USER_EMAIL"], "password": os.environ["DEFAULT_USER_PASSWORD"]}
    outsider = fixture["users"]["outsider"]
    shared, private = fixture["shared"]["id"], fixture["private"]["id"]
    owner_token = login(BASES[0], owner["email"], owner["password"])
    outsider_token = login(BASES[1], outsider["email"], outsider["password"])
    tag = secrets.token_hex(6).upper()
    jobs = (
        (BASES[0], owner_token, shared, f"PGGRAPH_CONCURRENT_OWNER_{tag}"),
        (BASES[1], outsider_token, private, f"PGGRAPH_CONCURRENT_PRIVATE_{tag}"),
    )
    start = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(remember, *job) for job in jobs]
        durations = [future.result() for future in futures]
    elapsed = time.monotonic() - start
    print(f"PASS simultaneous remember/cognify: wall={elapsed:.1f}s, request_elapsed={durations}", flush=True)
    for base in BASES:
        for user, dataset_id, marker in ((owner, shared, jobs[0][3]), (outsider, private, jobs[1][3])):
            token = login(base, user["email"], user["password"])
            for search_type in ("CHUNKS", "GRAPH_COMPLETION"):
                recall(base, token, dataset_id, marker, search_type)
        print(f"PASS two-dataset vector and graph recall on {base}", flush=True)


if __name__ == "__main__":
    main()
