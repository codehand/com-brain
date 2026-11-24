#!/usr/bin/env python3
"""Exercise a delayed proxy call through API 1 and a follower through API 2."""

import json
import os
from pathlib import Path
import runpy
import secrets
from time import monotonic


smoke = runpy.run_path("/tmp/llm-acl-smoke.py")
load = runpy.run_path("/tmp/api-load.py")
fixture = json.loads(Path("/tmp/rbac-restore-fixture.json").read_text())
base1, base2 = smoke["BASE"]
owner = smoke["login"](base2, os.environ["DEFAULT_USER_EMAIL"],
                       os.environ["DEFAULT_USER_PASSWORD"])
outsider = fixture["users"]["outsider"]
private_owner = smoke["login"](base2, outsider["email"], outsider["password"])
state = load["STATE"]
with os.fdopen(os.open(state, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as output:
    json.dump({"owners": {"shared": owner, "private": private_owner}}, output)
dataset = fixture["shared"]["id"]
tag = secrets.token_hex(4).upper()
lost = f"PGLOAD_{tag}_0_0"
follower = f"PGLOAD_{tag}_0_1"
payload = lambda marker: f"{marker}: Project color is copper."

started = monotonic()
status, body = smoke["remember"](base1, owner, dataset, payload(lost), timeout=30)
elapsed = monotonic() - started
assert status != 200 and elapsed < 12, (status, elapsed)
print(json.dumps({"slow_writer_status": status, "slow_writer_s": round(elapsed, 3)}), flush=True)

started = monotonic()
status, body = smoke["remember"](base2, owner, dataset, payload(follower), timeout=60)
elapsed = monotonic() - started
assert status == 200 and body.get("status") == "completed" and elapsed < 30, (status, elapsed)
print(json.dumps({"follower_status": status, "follower_s": round(elapsed, 3)}), flush=True)

load["verify_writes"]({
    "writes": [{"layout": "shared", "marker": follower, "payload": payload(follower)}],
    "unknown_writes": [{"layout": "shared", "marker": lost, "payload": payload(lost)}],
})
