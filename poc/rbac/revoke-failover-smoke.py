#!/usr/bin/env python3
"""Verify live-token revocation and API-1 failover in isolated DIND staging.

Run inside the cognee-2 container. Its Docker socket must point at the
throwaway Docker-in-Docker daemon, never the host production daemon.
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


API1 = "http://127.0.0.1:28000"
API2 = "http://127.0.0.1:28002"
API1_CONTAINER = "mcom-rbac-poc-cognee-1-1"
TAG = secrets.token_hex(5).upper()
OWNER_MARK = f"RBAC_REVOKE_OWNER_{TAG}"
EDITOR_MARK = f"RBAC_FAILOVER_EDITOR_{TAG}"


def request(base, method, path, token=None, payload=None, form=None, timeout=90):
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


def remember(base, token, dataset_id, text):
    boundary = "rbac-revoke-" + uuid.uuid4().hex
    fields = {
        "datasetId": dataset_id,
        "raw_data": text,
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
        method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=1200) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        raw = error.read().decode()
        try:
            raw = json.loads(raw)
        except ValueError:
            pass
        return error.code, raw


def expect(label, status, wanted):
    assert status == wanted, f"{label}: HTTP {status}, expected {wanted}"
    print(f"PASS {label}: HTTP {status}", flush=True)


def login(base, email, password):
    status, result = request(base, "POST", "/api/v1/auth/login", form={"username": email, "password": password})
    expect(f"login {email} on {base}", status, 200)
    return result["access_token"]


def register(label):
    email = f"rbac-revoke-{label}-{TAG.lower()}@example.com"
    password = secrets.token_urlsafe(24)
    status, user = request(API2, "POST", "/api/v1/auth/register", payload={"email": email, "password": password})
    expect(f"register {label}", status, 201)
    return login(API2, email, password), user["id"]


def permission(base, owner_token, principal_id, dataset_id, name, grant):
    method = "POST" if grant else "DELETE"
    status, _ = request(
        base,
        method,
        f"/api/v1/permissions/datasets/{principal_id}?permission_name={name}",
        owner_token,
        [dataset_id],
    )
    expect(f"{method} {name} for {principal_id} on {base}", status, 200)


def recall(base, token, dataset_id, marker, wanted=200):
    status, items = request(
        base,
        "POST",
        "/api/v1/recall",
        token,
        {"query": marker, "searchType": "CHUNKS", "datasetIds": [dataset_id], "topK": 10},
        timeout=180,
    )
    expect(f"recall {marker} on {base}", status, wanted)
    if wanted == 200:
        assert any(
            item.get("kind") == "chunk"
            and item.get("dataset_id") == dataset_id
            and marker in item.get("text", "")
            for item in items
        ), (base, dataset_id, marker, str(items)[:700])


def deny_write(base, token, dataset_id):
    status, _ = remember(base, token, dataset_id, f"RBAC_REVOKED_WRITE_{TAG}")
    expect(f"revoked write on {base}", status, 403)


def docker(*args):
    return subprocess.run(["docker", *args], check=True, text=True, capture_output=True).stdout.strip()


def wait_health(base, timeout=150):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            status, _ = request(base, "GET", "/health", timeout=5)
            if status == 200:
                return
        except (urllib.error.URLError, TimeoutError):
            pass
        time.sleep(2)
    raise AssertionError(f"{base} did not become healthy within {timeout}s")


def main():
    project = docker("inspect", "--format", '{{index .Config.Labels "com.docker.compose.project"}}', API1_CONTAINER)
    assert project == "mcom-rbac-poc", f"Refusing to stop API 1 outside isolated PoC: {project}"

    owner = login(API1, os.environ["DEFAULT_USER_EMAIL"], os.environ["DEFAULT_USER_PASSWORD"])
    reader, reader_id = register("reader")
    editor, editor_id = register("editor")
    outsider, _ = register("outsider")

    status, dataset = request(API1, "POST", "/api/v1/datasets", owner, {"name": f"rbac-revoke-{TAG.lower()}"})
    expect("create shared dataset", status, 200)
    shared = dataset["id"]
    status, result = remember(API1, owner, shared, f"{OWNER_MARK}: shared color is amber.")
    assert status == 200 and result.get("status") == "completed" and result.get("dataset_id") == shared, (status, str(result)[:700])
    print("PASS owner remember/cognify", flush=True)

    permission(API1, owner, reader_id, shared, "read", True)
    permission(API1, owner, editor_id, shared, "read", True)
    permission(API1, owner, editor_id, shared, "write", True)
    for base in (API1, API2):
        recall(base, reader, shared, OWNER_MARK)
        recall(base, editor, shared, OWNER_MARK)
        recall(base, outsider, shared, OWNER_MARK, 403)

    permission(API1, owner, editor_id, shared, "write", False)
    for base in (API1, API2):
        expect(f"editor token still valid on {base}", request(base, "GET", "/api/v1/users/me", editor)[0], 200)
        recall(base, editor, shared, OWNER_MARK)
        deny_write(base, editor, shared)

    permission(API1, owner, reader_id, shared, "read", False)
    for base in (API1, API2):
        expect(f"reader token still valid on {base}", request(base, "GET", "/api/v1/users/me", reader)[0], 200)
        recall(base, reader, shared, OWNER_MARK, 403)
        expect(f"reader graph denied on {base}", request(base, "GET", f"/api/v1/datasets/{shared}/graph", reader)[0], 403)
        recall(base, editor, shared, OWNER_MARK)

    permission(API2, owner, editor_id, shared, "read", False)
    for base in (API1, API2):
        recall(base, editor, shared, OWNER_MARK, 403)
        deny_write(base, editor, shared)
        recall(base, owner, shared, OWNER_MARK)

    permission(API2, owner, editor_id, shared, "read", True)
    permission(API2, owner, editor_id, shared, "write", True)
    for base in (API1, API2):
        recall(base, editor, shared, OWNER_MARK)

    docker("stop", API1_CONTAINER)
    try:
        assert docker("inspect", "--format", "{{.State.Running}}", API1_CONTAINER) == "false"
        print("PASS API 1 stopped; exercising API 2", flush=True)
        recall(API2, owner, shared, OWNER_MARK)
        recall(API2, editor, shared, OWNER_MARK)
        recall(API2, reader, shared, OWNER_MARK, 403)
        recall(API2, outsider, shared, OWNER_MARK, 403)
        status, result = remember(API2, editor, shared, f"{EDITOR_MARK}: failover color is teal.")
        assert status == 200 and result.get("status") == "completed" and result.get("dataset_id") == shared, (status, str(result)[:700])
        print("PASS editor remember/cognify while API 1 is stopped", flush=True)
        recall(API2, editor, shared, EDITOR_MARK)
        permission(API2, owner, editor_id, shared, "write", False)
        deny_write(API2, editor, shared)
    finally:
        docker("start", API1_CONTAINER)
        wait_health(API1)
        print("PASS API 1 restarted and healthy", flush=True)

    for base in (API1, API2):
        recall(base, owner, shared, OWNER_MARK)
        recall(base, editor, shared, EDITOR_MARK)
        deny_write(base, editor, shared)
        recall(base, reader, shared, OWNER_MARK, 403)
        recall(base, outsider, shared, OWNER_MARK, 403)
    print(f"PASS live-token revoke and failover on both APIs; DATASET={shared}", flush=True)


if __name__ == "__main__":
    main()
