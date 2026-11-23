#!/usr/bin/env python3
"""Check the graph UI cap through both actual HTTP API instances."""

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


for base in ("http://127.0.0.1:28000", "http://127.0.0.1:28002"):
    form = urllib.parse.urlencode({"username": os.environ["DEFAULT_USER_EMAIL"],
                                   "password": os.environ["DEFAULT_USER_PASSWORD"]}).encode()
    login = urllib.request.Request(base + "/api/v1/auth/login", data=form,
                                   headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(login, timeout=30) as response:
        token = json.load(response)["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    large = urllib.request.Request(base + f"/api/v1/datasets/{sys.argv[1]}/graph", headers=headers)
    try:
        urllib.request.urlopen(large, timeout=30)
    except urllib.error.HTTPError as error:
        assert error.code == 413, (base, error.code)
        error.read()
    else:
        raise AssertionError(f"Large graph was not rejected on {base}")
    small = urllib.request.Request(base + f"/api/v1/datasets/{sys.argv[2]}/graph", headers=headers)
    with urllib.request.urlopen(small, timeout=30) as response:
        graph = json.load(response)
        assert response.status == 200 and graph["nodes"]
    print(f"PASS {base}: large graph 413, small graph 200")
