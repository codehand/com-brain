#!/usr/bin/env python3
"""HTTP/ACL phases for failover controlled outside the Cognee API containers."""

import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


API1 = "http://127.0.0.1:28000"
API2 = "http://127.0.0.1:28002"
STATE = "/tmp/pggraph-failover-state.json"


def call(base, method, path, token=None, payload=None, form=None, timeout=90):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode()
    if form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        data = urllib.parse.urlencode(form).encode()
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as error:
        error.read()
        return error.code, None


def expect(label, result, wanted):
    assert result[0] == wanted, f"{label}: HTTP {result[0]}, expected {wanted}"
    print(f"PASS {label}: HTTP {wanted}", flush=True)
    return result[1]


def login(email, password):
    return expect("login", call(API2, "POST", "/api/v1/auth/login",
                                form={"username": email, "password": password}), 200)["access_token"]


def register(label, tag):
    email = f"pggraph-{label}-{tag.lower()}@example.com"
    password = secrets.token_urlsafe(24)
    user = expect(f"register {label}", call(API2, "POST", "/api/v1/auth/register",
             payload={"email": email, "password": password}), 201)
    return login(email, password), user["id"]


def grant(owner, principal, dataset, name, enabled):
    verb = "POST" if enabled else "DELETE"
    expect(f"{verb} {name}", call(API2, verb,
           f"/api/v1/permissions/datasets/{principal}?permission_name={name}", owner, [dataset]), 200)


def remember(base, token, dataset, marker):
    boundary = "pggraph-failover-" + uuid.uuid4().hex
    fields = {"datasetId": dataset, "raw_data": f"{marker}: failover project color is amber.",
              "self_improvement": "false", "run_in_background": "false"}
    body = b"".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
                    for key, value in fields.items()) + f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(base + "/api/v1/remember", data=body, method="POST", headers={
        "Authorization": f"Bearer {token}", "Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=1200) as response:
            result = json.load(response)
            return response.status, result
    except urllib.error.HTTPError as error:
        error.read()
        return error.code, None


def recall(base, token, dataset, marker, wanted=200, search_type="CHUNKS"):
    payload = {"query": marker, "searchType": search_type, "datasetIds": [dataset], "topK": 15}
    if search_type == "GRAPH_COMPLETION":
        payload["onlyContext"] = True
    result = expect(f"{search_type} recall on {base}", call(base, "POST", "/api/v1/recall", token,
                    payload, timeout=180), wanted)
    if wanted == 200:
        assert any(marker in item.get("text", "") for item in result), (base, marker)


def save(state, new=False):
    flags = os.O_WRONLY | os.O_CREAT | (os.O_EXCL if new else os.O_TRUNC)
    fd = os.open(STATE, flags, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump(state, stream)


def prepare():
    tag = secrets.token_hex(5).upper()
    owner = login(os.environ["DEFAULT_USER_EMAIL"], os.environ["DEFAULT_USER_PASSWORD"])
    reader, reader_id = register("reader", tag)
    editor, editor_id = register("editor", tag)
    outsider, _ = register("outsider", tag)
    dataset = expect("create dataset", call(API2, "POST", "/api/v1/datasets", owner,
                     {"name": "pggraph-failover-" + tag.lower()}), 200)["id"]
    marker = "PGGRAPH_FAILOVER_OWNER_" + tag
    receipt = expect("owner remember", remember(API1, owner, dataset, marker), 200)
    assert receipt["status"] == "completed" and receipt["dataset_id"] == dataset
    grant(owner, reader_id, dataset, "read", True)
    grant(owner, editor_id, dataset, "read", True)
    grant(owner, editor_id, dataset, "write", True)
    for base in (API1, API2):
        recall(base, reader, dataset, marker)
        recall(base, editor, dataset, marker)
        recall(base, outsider, dataset, marker, 403)
    grant(owner, editor_id, dataset, "write", False)
    for base in (API1, API2):
        expect(f"editor token valid on {base}", call(base, "GET", "/api/v1/users/me", editor), 200)
        expect(f"revoked editor write on {base}", remember(base, editor, dataset, "DENIED_" + tag), 403)
    grant(owner, reader_id, dataset, "read", False)
    for base in (API1, API2):
        expect(f"revoked reader read on {base}", call(base, "POST", "/api/v1/recall", reader,
               {"query": marker, "searchType": "CHUNKS", "datasetIds": [dataset]}), 403)
    grant(owner, editor_id, dataset, "write", True)
    save({"owner": owner, "reader": reader, "editor": editor, "outsider": outsider,
          "editor_id": editor_id, "dataset": dataset, "owner_marker": marker}, new=True)
    print("PASS prepare; API 1 may now be stopped", flush=True)


def down():
    state = json.load(open(STATE, encoding="utf-8"))
    try:
        urllib.request.urlopen(API1 + "/health", timeout=3)
    except (urllib.error.URLError, TimeoutError):
        pass
    else:
        raise AssertionError("API 1 is still reachable")
    dataset, marker = state["dataset"], state["owner_marker"]
    for label in ("owner", "editor"):
        recall(API2, state[label], dataset, marker)
        recall(API2, state[label], dataset, marker, search_type="GRAPH_COMPLETION")
    for label in ("reader", "outsider"):
        recall(API2, state[label], dataset, marker, 403)
    editor_marker = "PGGRAPH_FAILOVER_EDITOR_" + secrets.token_hex(5).upper()
    receipt = expect("editor remember during failover", remember(API2, state["editor"],
                     dataset, editor_marker), 200)
    assert receipt["status"] == "completed" and receipt["dataset_id"] == dataset
    recall(API2, state["editor"], dataset, editor_marker)
    grant(state["owner"], state["editor_id"], dataset, "write", False)
    expect("revoked write while API 1 down", remember(API2, state["editor"], dataset,
           "DENIED_AFTER_FAILOVER"), 403)
    state["editor_marker"] = editor_marker
    save(state)
    print("PASS API 2 remains correct while API 1 is stopped", flush=True)


def after():
    state = json.load(open(STATE, encoding="utf-8"))
    dataset = state["dataset"]
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        try:
            if call(API1, "GET", "/health", timeout=5)[0] == 200:
                break
        except (urllib.error.URLError, TimeoutError):
            pass
        time.sleep(2)
    else:
        raise AssertionError("API 1 did not become healthy")
    for base in (API1, API2):
        for marker in (state["owner_marker"], state["editor_marker"]):
            recall(base, state["owner"], dataset, marker)
            recall(base, state["editor"], dataset, marker)
        recall(base, state["owner"], dataset, state["owner_marker"],
               search_type="GRAPH_COMPLETION")
        for label in ("reader", "outsider"):
            recall(base, state[label], dataset, state["owner_marker"], 403)
        expect(f"editor write still revoked on {base}", remember(base, state["editor"],
               dataset, "DENIED_AFTER_RESTART"), 403)
    print("PASS failover, revoke and graph recall on both APIs", flush=True)


if __name__ == "__main__":
    {"prepare": prepare, "down": down, "after": after}[sys.argv[1]]()
