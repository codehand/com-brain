#!/usr/bin/env python3
"""Create an empty example dataset and three per-user accounts on an isolated stack."""

import json
import os
import secrets
import urllib.error
import urllib.parse
import urllib.request


BASES = (os.environ.get("COGNEE_API1", "http://127.0.0.1:28000"),
         os.environ.get("COGNEE_API2", "http://127.0.0.1:28002"))
TENANT_NAME = os.environ.get("TENANT_NAME", "mofy-team")
DATASET_NAME = os.environ.get("DATASET_NAME", "example-backend-server-v1-memory-5dcec5f9")
ACCOUNT_ENV = os.environ.get("ACCOUNT_ENV", "staging")
OUTPUT = os.environ.get(
    "ACCOUNTS_OUT", "/tmp/example-backend-server-v1-staging-accounts.json"
)
ROLE_PERMISSIONS = {
    "Owner": ("read", "write", "delete", "share"),
    "Editor": ("read", "write"),
    "Reader": ("read",),
}


def request(base, method, path, token=None, payload=None, form=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode()
    elif form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        data = urllib.parse.urlencode(form).encode()
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as error:
        error.read()
        return error.code, None


def expect(label, response, status):
    assert response[0] == status, f"{label}: HTTP {response[0]}, expected {status}"
    return response[1]


def login(email, password):
    return expect("login", request(BASES[0], "POST", "/api/v1/auth/login",
                                   form={"username": email, "password": password}), 200)["access_token"]


def save_credentials(data):
    with open(OUTPUT, "w", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")
    os.chmod(OUTPUT, 0o600)


def main():
    for base in BASES:
        expect(f"health {base}", request(base, "GET", "/health"), 200)
    admin = login(os.environ["DEFAULT_USER_EMAIL"], os.environ["DEFAULT_USER_PASSWORD"])
    previous_tenant = expect("admin identity", request(BASES[0], "GET",
                             "/api/v1/users/me", admin), 200)["tenant_id"]
    tenants = expect("admin tenants", request(BASES[0], "GET",
                     "/api/v1/permissions/tenants/me", admin), 200)
    assert not any(item["name"] == TENANT_NAME for item in tenants), (
        f"Tenant {TENANT_NAME!r} already exists; inspect it before provisioning"
    )
    datasets = expect("admin datasets", request(BASES[0], "GET",
                      "/api/v1/datasets", admin), 200)
    assert not any(item["name"] == DATASET_NAME for item in datasets), (
        f"Dataset {DATASET_NAME!r} already exists; inspect it before provisioning"
    )

    suffix = secrets.token_hex(4)
    accounts = [
        {"role": role, "email": f"example-v1-{role.lower()}-{suffix}@example.com",
         "password": secrets.token_urlsafe(24)}
        for role in ROLE_PERMISSIONS
    ]
    descriptor = {"environment": ACCOUNT_ENV, "tenant_name": TENANT_NAME,
                  "dataset_name": DATASET_NAME, "accounts": accounts,
                  "status": "provisioning"}
    fd = os.open(OUTPUT, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(descriptor, stream, indent=2)
        stream.write("\n")

    try:
        tenant = expect("create tenant", request(BASES[0], "POST",
                        "/api/v1/permissions/tenants?" + urllib.parse.urlencode(
                            {"tenant_name": TENANT_NAME}), admin), 200)["tenant_id"]
        descriptor["tenant_id"] = tenant
        expect("select tenant", request(BASES[0], "POST",
               "/api/v1/permissions/tenants/select", admin,
               {"tenantId": tenant}), 200)
        roles = {}
        for role in ROLE_PERMISSIONS:
            roles[role] = expect(f"create {role} role", request(BASES[0], "POST",
                                 "/api/v1/permissions/roles?" + urllib.parse.urlencode(
                                     {"role_name": role}), admin), 200)["role_id"]
        dataset = expect("create dataset", request(BASES[0], "POST",
                         "/api/v1/datasets", admin, {"name": DATASET_NAME}), 200)["id"]
        descriptor["dataset_id"] = dataset
        for role, permissions in ROLE_PERMISSIONS.items():
            for permission in permissions:
                expect(f"grant {role} {permission}", request(BASES[0], "POST",
                       f"/api/v1/permissions/datasets/{roles[role]}?permission_name={permission}",
                       admin, [dataset]), 200)

        for account in accounts:
            user = expect(f"register {account['role']}", request(BASES[0], "POST",
                          "/api/v1/auth/register", payload={
                              "email": account["email"], "password": account["password"]
                          }), 201)
            account["user_id"] = user["id"]
            expect(f"join {account['role']} to tenant", request(BASES[0], "POST",
                   f"/api/v1/permissions/users/{user['id']}/tenants?tenant_id={tenant}",
                   admin), 200)
            account_token = login(account["email"], account["password"])
            expect(f"select tenant for {account['role']}", request(BASES[0], "POST",
                   "/api/v1/permissions/tenants/select", account_token,
                   {"tenantId": tenant}), 200)
            expect(f"assign {account['role']}", request(BASES[0], "POST",
                   f"/api/v1/permissions/users/{user['id']}/roles?role_id={roles[account['role']]}",
                   admin), 200)
            for base in BASES:
                identity = expect(f"{account['role']} identity on {base}", request(
                    base, "GET", "/api/v1/users/me", account_token), 200)
                assert identity["id"] == user["id"] and identity["tenant_id"] == tenant
                count = expect(f"{account['role']} dataset on {base}", request(
                    base, "GET", f"/api/v1/datasets/{dataset}/data/count",
                    account_token), 200)
                assert count["count"] == 0, f"Dataset is not empty on {base}"

        descriptor["status"] = "ready"
        save_credentials(descriptor)
        print(json.dumps({"status": "ready", "tenant_id": tenant,
                          "dataset_id": dataset,
                          "accounts": [{"role": x["role"], "email": x["email"]}
                                       for x in accounts]}))
    finally:
        expect("restore admin tenant", request(BASES[0], "POST",
               "/api/v1/permissions/tenants/select", admin,
               {"tenantId": previous_tenant}), 200)


if __name__ == "__main__":
    main()
