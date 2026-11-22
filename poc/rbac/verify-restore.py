#!/usr/bin/env python3
"""Verify a cold backup fixture against both isolated PoC API instances."""

import argparse
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


BASES = ("http://127.0.0.1:28000", "http://127.0.0.1:28002")


def call(base, method, path, token=None, payload=None, form=None, timeout=90):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode()
    if form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        body = urllib.parse.urlencode(form).encode()
    request = urllib.request.Request(base + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as error:
        error.read()
        return error.code, None


def expect(label, result, status):
    assert result[0] == status, f"{label}: HTTP {result[0]}, expected {status}"
    return result[1]


def ids(items):
    return {item["id"] for item in items}


def chunk(items, dataset_id, marker):
    return any(item.get("kind") == "chunk" and item.get("dataset_id") == dataset_id
               and marker in item.get("text", "") for item in items)


def recall(base, token, query, dataset_ids=None):
    payload = {"query": query, "searchType": "CHUNKS", "topK": 15}
    if dataset_ids is not None:
        payload["datasetIds"] = dataset_ids
    return call(base, "POST", "/api/v1/recall", token, payload, timeout=180)


def graph(base, token, dataset_id):
    for attempt in range(12):
        result = call(base, "GET", f"/api/v1/datasets/{dataset_id}/graph", token)
        if result[0] == 200 and result[1].get("nodes"):
            return result[1]
        if attempt < 11:
            time.sleep(3)
    raise AssertionError(f"graph {dataset_id} via {base}: HTTP {result[0]} or empty nodes")


def verify(fixture, post_restore_write):
    shared, private = fixture["shared"], fixture["private"]
    users = {"owner": {"email": os.environ["DEFAULT_USER_EMAIL"],
                       "password": os.environ["DEFAULT_USER_PASSWORD"]}, **fixture["users"]}
    for base in BASES:
        tokens = {}
        for label, user in users.items():
            reply = expect(f"login {label} on {base}", call(base, "POST", "/api/v1/auth/login",
                           form={"username": user["email"], "password": user["password"]}), 200)
            tokens[label] = reply["access_token"]
            me = expect(f"user {label} on {base}", call(base, "GET", "/api/v1/users/me", tokens[label]), 200)
            assert me["email"] == user["email"] and (label == "owner" or me["id"] == user["id"])

        expect("anonymous user", call(base, "GET", "/api/v1/users/me"), 401)
        expect("anonymous recall", recall(base, None, "project color", [shared["id"]]), 401)
        for label in users:
            datasets = expect(f"datasets {label} on {base}", call(base, "GET", "/api/v1/datasets", tokens[label]), 200)
            visible = ids(datasets)
            assert (shared["id"] in visible) == (label != "outsider")
            assert (private["id"] in visible) == (label == "outsider")
            assert sum(item["id"] == shared["id"] and item["name"] == shared["name"] for item in datasets) == (label != "outsider")
            assert sum(item["id"] == private["id"] and item["name"] == private["name"] for item in datasets) == (label == "outsider")

        for label, permission, wanted in (("reader", "read", True), ("reader", "write", False),
                                           ("editor", "read", True), ("editor", "write", True),
                                           ("editor", "delete", False), ("outsider", "read", False)):
            path = f"/api/v1/permissions/principals/{users[label]['id']}/datasets?permission_name={permission}"
            granted = expect(f"{label} {permission} grant on {base}", call(base, "GET", path, tokens[label]), 200)
            assert (shared["id"] in ids(granted)) == wanted, (label, permission, base)

        for label in ("owner", "reader", "editor"):
            data = expect(f"shared data {label} on {base}", call(base, "GET", f"/api/v1/datasets/{shared['id']}/data", tokens[label]), 200)
            assert {shared["owner_data_id"], shared["editor_data_id"]} <= ids(data), (label, base)
            graph(base, tokens[label], shared["id"])
            for marker in (shared["owner_marker"], shared["editor_marker"]):
                chunks = expect(f"shared recall {label} on {base}", recall(base, tokens[label], marker, [shared["id"]]), 200)
                assert chunk(chunks, shared["id"], marker), (label, marker, base)

        data = expect(f"private data on {base}", call(base, "GET", f"/api/v1/datasets/{private['id']}/data", tokens["outsider"]), 200)
        assert private["data_id"] in ids(data), base
        graph(base, tokens["outsider"], private["id"])
        chunks = expect(f"private recall on {base}", recall(base, tokens["outsider"], private["marker"], [private["id"]]), 200)
        assert chunk(chunks, private["id"], private["marker"]), base
        for label, target in (("outsider", shared), ("owner", private), ("reader", private), ("editor", private)):
            expect(f"deny graph {label} on {base}", call(base, "GET", f"/api/v1/datasets/{target['id']}/graph", tokens[label]), 403)
            expect(f"deny recall {label} on {base}", recall(base, tokens[label], target.get("marker", shared["owner_marker"]), [target["id"]]), 403)
        for label in users:
            chunks = expect(f"implicit recall {label} on {base}", recall(base, tokens[label], private["marker"]), 200)
            assert all(item.get("dataset_id") != (shared["id"] if label == "outsider" else private["id"])
                       for item in chunks if item.get("kind") == "chunk"), (label, base)
            assert (label == "outsider") == chunk(chunks, private["id"], private["marker"]), (label, base)
        print(f"PASS {base}: users, grants, UUIDs, data items, graph, recall and ACL", flush=True)

    if post_restore_write:
        base = BASES[1]
        editor = users["editor"]
        token = expect("editor login for restored write", call(base, "POST", "/api/v1/auth/login",
                       form={"username": editor["email"], "password": editor["password"]}), 200)["access_token"]
        marker = "RBAC_RESTORED_WRITE_" + secrets.token_hex(6).upper()
        boundary = "rbac-restore-" + uuid.uuid4().hex
        fields = {"datasetId": shared["id"], "raw_data": marker + ": restored editor write.",
                  "self_improvement": "false", "run_in_background": "false"}
        body = b"".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
                        for key, value in fields.items()) + f"--{boundary}--\r\n".encode()
        request = urllib.request.Request(base + "/api/v1/remember", data=body, method="POST",
                   headers={"Authorization": f"Bearer {token}", "Content-Type": f"multipart/form-data; boundary={boundary}"})
        with urllib.request.urlopen(request, timeout=1200) as response:
            receipt = json.load(response)
            assert response.status == 200 and receipt.get("status") == "completed" and receipt.get("dataset_id") == shared["id"]
        for check_base in BASES:
            chunks = expect(f"restored editor write recall on {check_base}", recall(check_base, token, marker, [shared["id"]]), 200)
            assert chunk(chunks, shared["id"], marker), check_base
        print("PASS restored editor write and two-API recall", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("fixture")
    parser.add_argument("--post-restore-write", action="store_true")
    args = parser.parse_args()
    with open(args.fixture, encoding="utf-8") as stream:
        fixture = json.load(stream)
    assert fixture["format_version"] == 1
    verify(fixture, args.post_restore_write)


if __name__ == "__main__":
    main()
