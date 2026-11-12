#!/usr/bin/env python3
"""Run isolated RBAC checks against the two PoC API instances.

Copy this file into cognee-1 and run it there. It reads the default-user
password from that container's environment and creates throwaway users.
"""

import json
import os
import secrets
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


BASE = ["http://127.0.0.1:28000", "http://127.0.0.1:28002"]
MARK = secrets.token_hex(4)


def request(base, method, path, token=None, payload=None, form=None):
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
        with urllib.request.urlopen(req, timeout=90) as response:
            data = response.read().decode()
            return response.status, json.loads(data) if data else None
    except urllib.error.HTTPError as error:
        data = error.read().decode()
        try:
            data = json.loads(data)
        except ValueError:
            pass
        return error.code, data


def multipart(base, path, token, fields):
    boundary = "rbac-poc-" + uuid.uuid4().hex
    body = b"".join(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{value}\r\n".encode()
        for key, value in fields.items()
    ) + f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        base + path,
        data=body,
        headers={"Authorization": f"Bearer {token}", "Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as response:
            data = response.read().decode()
            return response.status, json.loads(data) if data else None
    except urllib.error.HTTPError as error:
        data = error.read().decode()
        try:
            data = json.loads(data)
        except ValueError:
            pass
        return error.code, data


def check(label, actual, expected):
    ok = actual in expected
    print(f"{'PASS' if ok else 'FAIL'} {label}: HTTP {actual}, expected {sorted(expected)}", flush=True)
    if not ok:
        raise AssertionError(label)


def login(base, email, password):
    status, result = request(base, "POST", "/api/v1/auth/login", form={"username": email, "password": password})
    check(f"login {email} on {base}", status, {200})
    return result["access_token"]


def register(base, label):
    email = f"rbac-{label}-{MARK}@example.com"
    password = secrets.token_urlsafe(24)
    status, result = request(base, "POST", "/api/v1/auth/register", payload={"email": email, "password": password})
    check(f"register {label}", status, {201})
    return email, password, result["id"]


def insert_graph_marker(dataset_id, marker):
    """Seed a Neo4j node solely to test graph routing, without an LLM."""
    container = "cognee-neo4j-" + dataset_id.replace("-", "")
    command = (
        '/var/lib/neo4j/bin/cypher-shell -u neo4j -p "${NEO4J_AUTH#neo4j/}" '
        f'"CREATE (:__Node__:RbacPocMarker {{id: randomUUID(), type: \'RbacPocMarker\', name: \'{marker}\'}})"'
    )
    for attempt in range(20):
        result = subprocess.run(["docker", "exec", container, "sh", "-lc", command], capture_output=True, text=True)
        if result.returncode == 0:
            return
        time.sleep(2)
    raise RuntimeError(f"graph insert failed in {container}: {result.stderr[:300]}")


def main():
    owner_email = os.environ.get("DEFAULT_USER_EMAIL", "owner@example.com")
    owner_password = os.environ["DEFAULT_USER_PASSWORD"]
    for base in BASE:
        status, _ = request(base, "GET", "/api/v1/users/me")
        check(f"anonymous auth {base}", status, {401})

    users = {label: register(BASE[0], label) for label in ("reader", "editor", "outsider")}
    tokens = {"owner": login(BASE[0], owner_email, owner_password)}
    tokens.update({label: login(BASE[1], email, password) for label, (email, password, _) in users.items()})

    status, dataset = request(BASE[0], "POST", "/api/v1/datasets", tokens["owner"], {"name": f"rbac-owner-{MARK}"})
    check("owner creates dataset", status, {200})
    dataset_id = dataset["id"]
    status, other = request(BASE[1], "POST", "/api/v1/datasets", tokens["outsider"], {"name": f"rbac-other-{MARK}"})
    check("outsider creates separate dataset", status, {200})
    other_id = other["id"]

    for label in ("reader", "editor"):
        principal_id = users[label][2]
        for permission in (("read",) if label == "reader" else ("read", "write")):
            status, result = request(BASE[0], "POST", f"/api/v1/permissions/datasets/{principal_id}?permission_name={permission}", tokens["owner"], [dataset_id])
            check(f"grant {permission} to {label}", status, {200})

    for base in BASE:
        for label in ("owner", "reader", "editor", "outsider"):
            status, datasets = request(base, "GET", "/api/v1/datasets", tokens[label])
            check(f"list datasets {label} {base}", status, {200})
            ids = {item["id"] for item in datasets}
            expected = label != "outsider"
            assert (dataset_id in ids) == expected, f"dataset visibility {label} {base}: {ids}"
            assert (other_id in ids) == (label == "outsider"), f"other visibility {label} {base}: {ids}"
            print(f"PASS dataset visibility {label} {base}", flush=True)
            status, result = request(base, "GET", f"/api/v1/datasets/{dataset_id}/data", tokens[label])
            check(f"read owner data {label} {base}", status, {403} if label == "outsider" else {200})

        for label in ("reader", "outsider"):
            status, _ = multipart(base, "/api/v1/add", tokens[label], {"datasetId": dataset_id, "raw_data": f"RBAC_DENIED_{MARK}"})
            check(f"deny add {label} {base}", status, {403})
        status, _ = request(base, "DELETE", f"/api/v1/datasets/{dataset_id}", tokens["reader"])
        check(f"deny delete reader {base}", status, {403})

    status, result = multipart(BASE[1], "/api/v1/add", tokens["editor"], {"datasetId": dataset_id, "raw_data": f"RBAC_EDITOR_{MARK}: editor can add this text."})
    print(f"EDITOR_ADD_STATUS={status} RESPONSE={str(result)[:400]}", flush=True)
    check("editor adds to shared dataset", status, {200})
    status, _ = multipart(BASE[0], "/api/v1/add", tokens["outsider"], {"datasetId": other_id, "raw_data": f"RBAC_OUTSIDER_{MARK}: isolated text."})
    check("outsider adds to own dataset", status, {200})
    insert_graph_marker(dataset_id, f"OWNER_MARKER_{MARK}")
    insert_graph_marker(other_id, f"OTHER_MARKER_{MARK}")
    for base in BASE:
        for label in ("owner", "reader", "editor"):
            status, items = request(base, "GET", f"/api/v1/datasets/{dataset_id}/data", tokens[label])
            check(f"read editor data {label} {base}", status, {200})
            assert len(items) >= 1, f"no data in {base} for {label}"
            print(f"PASS editor data visible to {label} {base}", flush=True)

        for label in ("owner", "reader", "outsider"):
            status, graph = request(base, "GET", f"/api/v1/datasets/{dataset_id}/graph", tokens[label])
            check(f"graph access {label} {base}", status, {403} if label == "outsider" else {200})
            if label != "outsider":
                assert f"OWNER_MARKER_{MARK}" in json.dumps(graph), f"owner graph marker missing for {label} {base}"
                assert f"OTHER_MARKER_{MARK}" not in json.dumps(graph), f"other graph marker leaked for {label} {base}"
                print(f"PASS graph isolation {label} {base}", flush=True)
            status, recall = request(base, "POST", "/api/v1/recall", tokens[label], {"query": f"RBAC_EDITOR_{MARK}", "searchType": "CHUNKS", "datasetIds": [dataset_id]})
            print(f"RECALL_EXPLICIT {label} {base}: HTTP {status} {str(recall)[:250]}", flush=True)
            status, recall = request(base, "POST", "/api/v1/recall", tokens[label], {"query": f"RBAC_EDITOR_{MARK}", "searchType": "CHUNKS"})
            print(f"RECALL_IMPLICIT {label} {base}: HTTP {status} {str(recall)[:250]}", flush=True)

    print(f"DATASET_ID={dataset_id} OTHER_ID={other_id}", flush=True)


if __name__ == "__main__":
    main()
