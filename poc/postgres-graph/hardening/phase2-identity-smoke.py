#!/usr/bin/env python3
"""Exercise per-user tenant, role, dataset ACL and API key on disposable staging."""

import atexit
import json
import os
import secrets
import urllib.error
import urllib.parse
import urllib.request
import uuid


BASES = (os.environ.get("COGNEE_API1", "http://127.0.0.1:28000"),
         os.environ.get("COGNEE_API2", "http://127.0.0.1:28002"))


def call(base, method, path, credential=None, payload=None, form=None, timeout=90):
    headers = {}
    if credential:
        kind, value = credential
        headers["Authorization" if kind == "bearer" else "X-Api-Key"] = (
            f"Bearer {value}" if kind == "bearer" else value
        )
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode()
    elif form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        body = urllib.parse.urlencode(form).encode()
    request = urllib.request.Request(base + path, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as error:
        error.read()
        return error.code, None


def expect(label, result, status):
    assert result[0] == status, f"{label}: HTTP {result[0]}, expected {status}"
    print(f"PASS {label}: HTTP {status}", flush=True)
    return result[1]


def login(email, password):
    data = expect("login", call(BASES[0], "POST", "/api/v1/auth/login",
                                form={"username": email, "password": password}), 200)
    return ("bearer", data["access_token"])


def register(label, tag):
    email = f"phase2-{label}-{tag}@example.com"
    password = secrets.token_urlsafe(24)
    data = expect(f"register {label}", call(BASES[0], "POST", "/api/v1/auth/register",
                                           payload={"email": email, "password": password}), 201)
    return data["id"], login(email, password)


def remember(base, credential, dataset_id, marker):
    boundary = "phase2-" + uuid.uuid4().hex
    fields = {"datasetId": dataset_id, "raw_data": f"{marker}: the project color is teal.",
              "self_improvement": "false", "run_in_background": "false"}
    body = b"".join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        for name, value in fields.items()
    ) + f"--{boundary}--\r\n".encode()
    kind, value = credential
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    headers["Authorization" if kind == "bearer" else "X-Api-Key"] = (
        f"Bearer {value}" if kind == "bearer" else value
    )
    request = urllib.request.Request(base + "/api/v1/remember", data=body,
                                     method="POST", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=150) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        error.read()
        return error.code, None


def recall(base, credential, dataset_id, marker, wanted, search_type="CHUNKS"):
    payload = {"query": marker, "searchType": search_type,
               "datasetIds": [dataset_id], "topK": 10}
    if search_type == "GRAPH_COMPLETION":
        payload["onlyContext"] = True
    result = expect(f"recall {wanted} on {base}", call(base, "POST", "/api/v1/recall",
                    credential, payload), wanted)
    if wanted == 200:
        assert any(marker in item.get("text", "") for item in result), "marker missing"


def capabilities(base, credential, tenant):
    data = expect(f"tenant capabilities on {base}", call(base, "GET",
                  f"/api/v1/permissions/tenants/{tenant}/capabilities/me", credential), 200)
    return set(data["capabilities"])


def main():
    tag = secrets.token_hex(5)
    owner = login(os.environ["DEFAULT_USER_EMAIL"], os.environ["DEFAULT_USER_PASSWORD"])
    previous_tenant = expect("owner original tenant", call(BASES[0], "GET",
                             "/api/v1/users/me", owner), 200)["tenant_id"]
    atexit.register(lambda: call(BASES[0], "POST", "/api/v1/permissions/tenants/select",
                                 owner, {"tenantId": previous_tenant}))
    for base in BASES:
        expect(f"unauthenticated datasets on {base}", call(base, "GET", "/api/v1/datasets"), 401)

    tenant = expect("create team tenant", call(BASES[0], "POST",
                    "/api/v1/permissions/tenants?" + urllib.parse.urlencode(
                        {"tenant_name": "phase2-" + tag}), owner), 200)["tenant_id"]
    expect("select team tenant for owner", call(BASES[0], "POST",
           "/api/v1/permissions/tenants/select", owner, {"tenantId": tenant}), 200)
    for base in BASES:
        assert expect(f"owner active tenant on {base}", call(base, "GET",
                      "/api/v1/users/me", owner), 200)["tenant_id"] == tenant
        assert {"manage_users", "grant_capabilities", "revoke_capabilities"} <= capabilities(
            base, owner, tenant
        )
    roles = {}
    for label in ("Owner", "Editor", "Reader"):
        roles[label] = expect(f"create {label} role", call(BASES[0], "POST",
                              "/api/v1/permissions/roles?" + urllib.parse.urlencode(
                                  {"role_name": "phase2-" + label + "-" + tag}), owner), 200)["role_id"]

    dataset = expect("create team dataset", call(BASES[0], "POST", "/api/v1/datasets",
                     owner, {"name": "phase2-shared-" + tag}), 200)["id"]
    for label, permissions in (("Owner", ("read", "write", "delete", "share")),
                               ("Editor", ("read", "write")), ("Reader", ("read",))):
        for permission in permissions:
            expect(f"grant {label} {permission}", call(BASES[0], "POST",
                   f"/api/v1/permissions/datasets/{roles[label]}?permission_name={permission}",
                   owner, [dataset]), 200)

    users = {label: register(label.lower(), tag) for label in ("Owner", "Editor", "Reader")}
    outsider_id, outsider = register("outsider", tag)
    observer_id, observer = register("observer", tag)
    for label, (user_id, credential) in users.items():
        expect(f"join {label} to team", call(BASES[0], "POST",
               f"/api/v1/permissions/users/{user_id}/tenants?tenant_id={tenant}", owner), 200)
        expect(f"select team for {label}", call(BASES[0], "POST",
               "/api/v1/permissions/tenants/select", credential, {"tenantId": tenant}), 200)
        expect(f"assign {label} role", call(BASES[0], "POST",
               f"/api/v1/permissions/users/{user_id}/roles?role_id={roles[label]}", owner), 200)
        for base in BASES:
            assert expect(f"{label} active tenant on {base}", call(base, "GET",
                          "/api/v1/users/me", credential), 200)["tenant_id"] == tenant
            assert not capabilities(base, credential, tenant), (
                f"{label} unexpectedly has tenant management capabilities"
            )

    expect("dataset Owner cannot manage tenant roles", call(BASES[0], "POST",
           "/api/v1/permissions/roles?" + urllib.parse.urlencode(
               {"role_name": "unexpected-" + tag}), users["Owner"][1]), 403)
    expect("join observer without role", call(BASES[0], "POST",
           f"/api/v1/permissions/users/{observer_id}/tenants?tenant_id={tenant}", owner), 200)
    expect("select team for observer", call(BASES[0], "POST",
           "/api/v1/permissions/tenants/select", observer, {"tenantId": tenant}), 200)

    marker = "PHASE2_IDENTITY_" + tag.upper()
    receipt = expect("Editor remember", remember(BASES[0], users["Editor"][1], dataset, marker), 200)
    assert receipt["status"] == "completed" and receipt["dataset_id"] == dataset
    for base in BASES:
        for label in ("Owner", "Editor", "Reader"):
            recall(base, users[label][1], dataset, marker, 200)
        recall(base, users["Reader"][1], dataset, marker, 200, "GRAPH_COMPLETION")
        recall(base, outsider, dataset, marker, 403)
        recall(base, outsider, dataset, marker, 403, "GRAPH_COMPLETION")
        expect(f"Reader write denied on {base}", remember(base, users["Reader"][1],
               dataset, "DENIED_" + tag), 403)
        expect(f"Editor share denied on {base}", call(base, "POST",
               f"/api/v1/permissions/datasets/{outsider_id}?permission_name=read",
               users["Editor"][1], [dataset]), 403)
        recall(base, observer, dataset, marker, 403)
        for label, credential in (("outsider", outsider), ("observer", observer)):
            unscoped = expect(f"{label} unscoped search on {base}", call(base, "POST",
                              "/api/v1/recall", credential,
                              {"query": marker, "searchType": "CHUNKS", "topK": 10}), 200)
            assert all(marker not in item.get("text", "") for item in unscoped), (
                f"{label} saw a marker without a dataset grant"
            )

    expect("dataset Owner shares read", call(BASES[0], "POST",
           f"/api/v1/permissions/datasets/{observer_id}?permission_name=read",
           users["Owner"][1], [dataset]), 200)
    for base in BASES:
        recall(base, observer, dataset, marker, 200)
    expect("dataset Owner revokes shared read", call(BASES[0], "DELETE",
           f"/api/v1/permissions/datasets/{observer_id}?permission_name=read",
           users["Owner"][1], [dataset]), 200)
    for base in BASES:
        recall(base, observer, dataset, marker, 403)

    disposable = expect("create disposable dataset", call(BASES[0], "POST",
                        "/api/v1/datasets", owner, {"name": "phase2-delete-" + tag}), 200)["id"]
    expect("grant Owner delete on disposable dataset", call(BASES[0], "POST",
           f"/api/v1/permissions/datasets/{roles['Owner']}?permission_name=delete",
           owner, [disposable]), 200)
    expect("grant Reader read on disposable dataset", call(BASES[0], "POST",
           f"/api/v1/permissions/datasets/{roles['Reader']}?permission_name=read",
           owner, [disposable]), 200)
    for base in BASES:
        expect(f"Reader delete denied on {base}", call(base, "DELETE",
               f"/api/v1/datasets/{disposable}", users["Reader"][1]), 403)
    expect("dataset Owner deletes disposable dataset", call(BASES[1], "DELETE",
           f"/api/v1/datasets/{disposable}", users["Owner"][1]), 200)

    editor_id, editor = users["Editor"]
    key_data = expect("create Editor API key", call(BASES[0], "POST", "/api/v1/auth/api-keys",
                      editor, {"name": "phase2-" + tag}), 200)
    key = ("api-key", key_data["key"])
    for base in BASES:
        user = expect(f"Editor key identity on {base}", call(base, "GET", "/api/v1/users/me", key), 200)
        assert user["id"] == editor_id
        recall(base, key, dataset, marker, 200)

    expect("revoke Editor key", call(BASES[0], "DELETE",
           f"/api/v1/auth/api-keys/{key_data['id']}", editor), 200)
    for base in BASES:
        expect(f"revoked key on {base}", call(base, "GET", "/api/v1/users/me", key), 401)
    expect("revoke Editor role write", call(BASES[0], "DELETE",
           f"/api/v1/permissions/datasets/{roles['Editor']}?permission_name=write",
           owner, [dataset]), 200)
    for base in BASES:
        expect(f"revoked role write on {base}", remember(base, editor,
               dataset, "DENIED_REVOKED_" + tag), 403)
        recall(base, editor, dataset, marker, 200)

    expect("restore owner original tenant", call(BASES[0], "POST",
           "/api/v1/permissions/tenants/select", owner, {"tenantId": previous_tenant}), 200)
    print("PASS phase 2 identity, role ACL and API key smoke on both staging APIs", flush=True)


if __name__ == "__main__":
    main()
