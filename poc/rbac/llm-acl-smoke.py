#!/usr/bin/env python3
"""Exercise dataset ACL with Cognee memory produced by the real LLM pipeline."""

import json
import os
import secrets
import urllib.error
import urllib.parse
import urllib.request
import uuid


BASE = ["http://127.0.0.1:28000", "http://127.0.0.1:28002"]
UPLOAD_TEXT = os.environ.get("RBAC_ACL_UPLOAD_TEXT") == "1"
TAG = secrets.token_hex(5).upper()
OWNER_MARK = f"RBAC_OWNER_{TAG}"
EDITOR_MARK = f"RBAC_EDITOR_{TAG}"
OTHER_MARK = f"RBAC_OTHER_{TAG}"


def call(base, method, path, token=None, payload=None, form=None, timeout=90):
    headers = {}
    body = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode()
    if form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        body = urllib.parse.urlencode(form).encode()
    req = urllib.request.Request(base + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as error:
        raw = error.read().decode()
        try:
            raw = json.loads(raw)
        except ValueError:
            pass
        return error.code, raw


def remember(base, token, dataset_id, text, timeout=1200):
    boundary = "rbac-acl-" + uuid.uuid4().hex
    fields = {
        "datasetId": dataset_id,
        "self_improvement": "false",
        "run_in_background": "false",
    }
    if not UPLOAD_TEXT:
        fields["raw_data"] = text
    body = b"".join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
        for key, value in fields.items()
    )
    if UPLOAD_TEXT:
        body += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="data"; filename="{boundary}.txt"\r\n'
            f'Content-Type: text/plain\r\n\r\n{text}\r\n'
        ).encode()
    body += f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        base + "/api/v1/remember", data=body, method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        raw = error.read().decode()
        try:
            raw = json.loads(raw)
        except ValueError:
            pass
        return error.code, raw


def expect(label, actual, wanted):
    assert actual == wanted, f"{label}: HTTP {actual}, expected {wanted}"
    print(f"PASS {label}: HTTP {actual}", flush=True)


def register(label):
    email = f"rbac-llm-{label}-{TAG.lower()}@example.com"
    password = secrets.token_urlsafe(24)
    status, user = call(BASE[0], "POST", "/api/v1/auth/register", payload={"email": email, "password": password})
    expect(f"register {label}", status, 201)
    return email, password, user["id"]


def login(base, email, password):
    status, result = call(base, "POST", "/api/v1/auth/login", form={"username": email, "password": password})
    expect(f"login {email} via {base}", status, 200)
    return result["access_token"]


def create_dataset(base, token, name):
    status, dataset = call(base, "POST", "/api/v1/datasets", token, {"name": name})
    expect(f"create dataset {name}", status, 200)
    return dataset["id"]


def recall(base, token, query, dataset_ids=None):
    payload = {"query": query, "searchType": "CHUNKS", "topK": 15}
    if dataset_ids is not None:
        payload["datasetIds"] = dataset_ids
    return call(base, "POST", "/api/v1/recall", token, payload, timeout=180)


def has_chunk(items, dataset_id, marker):
    return any(
        item.get("kind") == "chunk"
        and item.get("dataset_id") == dataset_id
        and marker in item.get("text", "")
        for item in items
    )


def main():
    users = {label: register(label) for label in ("reader", "editor", "outsider")}
    tokens = {"owner": login(BASE[0], os.environ["DEFAULT_USER_EMAIL"], os.environ["DEFAULT_USER_PASSWORD"])}
    tokens.update({label: login(BASE[1], email, password) for label, (email, password, _) in users.items()})

    filler_count = int(os.environ.get("RBAC_ACL_FILLER_DATASETS", "0"))
    assert 0 <= filler_count <= 8, "RBAC_ACL_FILLER_DATASETS must be between 0 and 8"
    for index in range(filler_count):
        create_dataset(BASE[index % len(BASE)], tokens["owner"], f"rbac-llm-filler-{TAG.lower()}-{index}")

    shared_name = "rbac-llm-shared-" + TAG.lower()
    other_name = "rbac-llm-private-" + TAG.lower()
    shared = create_dataset(BASE[0], tokens["owner"], shared_name)
    other = create_dataset(BASE[1], tokens["outsider"], other_name)
    for label, permission in (("reader", "read"), ("editor", "read"), ("editor", "write")):
        principal_id = users[label][2]
        status, _ = call(BASE[0], "POST", f"/api/v1/permissions/datasets/{principal_id}?permission_name={permission}", tokens["owner"], [shared])
        expect(f"grant {permission} to {label}", status, 200)

    receipts = {}
    for label, base, dataset_id, marker, text in (
        ("owner", BASE[0], shared, OWNER_MARK, f"{OWNER_MARK}: The shared project color is amber."),
        ("outsider", BASE[1], other, OTHER_MARK, f"{OTHER_MARK}: The private project color is violet."),
        ("editor", BASE[1], shared, EDITOR_MARK, f"{EDITOR_MARK}: The editor's shared project color is teal."),
    ):
        print(f"Starting remember for {label} on dataset {dataset_id}", flush=True)
        status, result = remember(base, tokens[label], dataset_id, text)
        assert status == 200 and result.get("status") == "completed" and result.get("dataset_id") == dataset_id, (label, status, str(result)[:900])
        receipts[label] = result["items"][0]["id"]
        print(f"PASS remember/cognify {label}: {result.get('elapsed_seconds')}s", flush=True)

    fixture_path = os.environ.get("RBAC_RESTORE_FIXTURE_OUT")

    def save_fixture():
        if not fixture_path:
            return
        assert fixture_path == "/tmp/rbac-restore-fixture.json", "Fixture must stay outside the repo"
        fixture = {
            "format_version": 1,
            "users": {
                label: {"email": email, "password": password, "id": user_id}
                for label, (email, password, user_id) in users.items()
            },
            "shared": {
                "id": shared, "name": shared_name,
                "owner_marker": OWNER_MARK, "editor_marker": EDITOR_MARK,
                "owner_data_id": receipts["owner"], "editor_data_id": receipts["editor"],
            },
            "private": {
                "id": other, "name": other_name,
                "marker": OTHER_MARK, "data_id": receipts["outsider"],
            },
        }
        fd = os.open(fixture_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as output:
            json.dump(fixture, output, sort_keys=True)
        print("Saved private restore fixture outside repo", flush=True)

    if os.environ.get("RBAC_RESTORE_FIXTURE_ONLY") == "1":
        assert fixture_path, "Fixture output is required for seed-only mode"
        save_fixture()
        return

    for base in BASE:
        status, _ = call(base, "GET", "/api/v1/users/me")
        expect(f"anonymous authentication {base}", status, 401)
        status, _ = recall(base, None, "project color", [shared])
        expect(f"anonymous recall {base}", status, 401)

        for label in ("owner", "reader", "editor", "outsider"):
            status, datasets = call(base, "GET", "/api/v1/datasets", tokens[label])
            expect(f"list datasets {label} {base}", status, 200)
            ids = [item["id"] for item in datasets]
            assert ids.count(shared) == (label != "outsider"), ("shared visibility or duplicate", label, base, ids)
            assert ids.count(other) == (label == "outsider"), ("private visibility", label, base, ids)
            names = [item["name"] for item in datasets]
            assert names.count(shared_name) == (label != "outsider"), ("duplicate shared name", label, base, names)
            assert names.count(other_name) == (label == "outsider"), ("duplicate private name", label, base, names)

        for label in ("owner", "reader", "editor"):
            status, chunks = recall(base, tokens[label], f"shared project color {OWNER_MARK}", [shared])
            expect(f"explicit shared recall {label} {base}", status, 200)
            assert has_chunk(chunks, shared, OWNER_MARK), ("missing owner chunk", label, base, str(chunks)[:700])
            assert not has_chunk(chunks, other, OTHER_MARK)
            status, graph = call(base, "GET", f"/api/v1/datasets/{shared}/graph", tokens[label])
            expect(f"shared graph {label} {base}", status, 200)
            assert graph["nodes"], ("empty shared graph", label, base)

        status, chunks = recall(base, tokens["editor"], f"editor project color {EDITOR_MARK}", [shared])
        expect(f"editor's UUID write recall {base}", status, 200)
        assert has_chunk(chunks, shared, EDITOR_MARK), ("missing editor chunk", base, str(chunks)[:700])

        status, chunks = recall(base, tokens["outsider"], f"private project color {OTHER_MARK}", [other])
        expect(f"outsider's own recall {base}", status, 200)
        assert has_chunk(chunks, other, OTHER_MARK), ("missing private chunk", base, str(chunks)[:700])
        status, graph = call(base, "GET", f"/api/v1/datasets/{other}/graph", tokens["outsider"])
        expect(f"outsider's own graph {base}", status, 200)
        assert graph["nodes"], ("empty private graph", base)

        for label, target in (("outsider", shared), ("owner", other), ("reader", other), ("editor", other)):
            status, _ = recall(base, tokens[label], "project color", [target])
            expect(f"deny explicit recall {label} {base}", status, 403)
            status, _ = call(base, "GET", f"/api/v1/datasets/{target}/graph", tokens[label])
            expect(f"deny graph {label} {base}", status, 403)

        for label in ("reader", "outsider"):
            status, _ = remember(base, tokens[label], shared, f"RBAC_DENIED_{TAG}: this must not be ingested.")
            expect(f"deny remember {label} {base}", status, 403)

        status, _ = call(base, "DELETE", f"/api/v1/datasets/{shared}", tokens["reader"])
        expect(f"deny reader delete {base}", status, 403)
        status, _ = call(base, "POST", f"/api/v1/permissions/datasets/{users['outsider'][2]}?permission_name=read", tokens["reader"], [shared])
        expect(f"deny reader share {base}", status, 403)
        status, _ = call(base, "DELETE", f"/api/v1/datasets/{shared}", tokens["editor"])
        expect(f"deny editor delete {base}", status, 403)
        status, _ = call(base, "POST", f"/api/v1/permissions/datasets/{users['outsider'][2]}?permission_name=read", tokens["editor"], [shared])
        expect(f"deny editor share {base}", status, 403)

        for label in ("owner", "reader", "editor", "outsider"):
            status, chunks = recall(base, tokens[label], f"private project color {OTHER_MARK}")
            expect(f"implicit recall {label} {base}", status, 200)
            allowed = {other} if label == "outsider" else {shared}
            if label == "owner":
                allowed = {item["id"] for item in call(base, "GET", "/api/v1/datasets", tokens[label])[1]}
            assert all(item.get("dataset_id") in allowed for item in chunks if item.get("kind") == "chunk"), ("implicit dataset leak", label, base, str(chunks)[:700])
            assert (label == "outsider") == has_chunk(chunks, other, OTHER_MARK), ("implicit marker leak", label, base, str(chunks)[:700])
            print(f"PASS implicit recall isolation {label} {base}", flush=True)

    save_fixture()
    print(f"PASS real-memory ACL on both APIs; SHARED={shared} PRIVATE={other}", flush=True)


if __name__ == "__main__":
    main()
