#!/usr/bin/env python3
"""Delete exact-named synthetic datasets from the isolated PoC only."""

import json
import os
import sys
import urllib.parse
import urllib.request


BASE = "http://127.0.0.1:28002"


def request(method, path, token):
    req = urllib.request.Request(BASE + path, method=method, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=180) as response:
        raw = response.read().decode()
        return response.status, json.loads(raw) if raw else None


def main():
    names = sys.argv[1:]
    assert names and len(names) == len(set(names)), "Pass unique exact dataset names"
    assert all(name.startswith(("rbac-llm-filler-", "rbac-revoke-", "rbac-llm-smoke-", "rbac-llm-private-")) for name in names)
    assert os.environ.get("NEO4J_COMMUNITY_STOP_ON_CLOSE") == "false"
    assert os.environ.get("HTTP_PORT") == "28002"
    form = urllib.parse.urlencode({
        "username": os.environ["DEFAULT_USER_EMAIL"],
        "password": os.environ["DEFAULT_USER_PASSWORD"],
    }).encode()
    req = urllib.request.Request(BASE + "/api/v1/auth/login", data=form)
    with urllib.request.urlopen(req, timeout=30) as response:
        token = json.load(response)["access_token"]
    status, datasets = request("GET", "/api/v1/datasets", token)
    assert status == 200
    by_name = {dataset["name"]: dataset["id"] for dataset in datasets}
    assert all(name in by_name for name in names), (names, sorted(by_name))
    for name in names:
        status, _ = request("DELETE", f"/api/v1/datasets/{by_name[name]}", token)
        assert status == 200, (name, status)
        print(f"Deleted {name} ({by_name[name]})", flush=True)
    status, remaining = request("GET", "/api/v1/datasets", token)
    assert status == 200 and not any(dataset["name"] in names for dataset in remaining)
    print(f"Owner-visible datasets remaining: {len(remaining)}")


if __name__ == "__main__":
    main()
