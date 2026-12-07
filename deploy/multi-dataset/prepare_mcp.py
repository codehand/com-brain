#!/usr/bin/env python3
"""Create separate Owner and Reader API keys for the shared MCP bridge.

Raw keys are written once to mode-0600 files outside Git and never printed.
"""

import json
import os
from pathlib import Path
from urllib.request import Request, urlopen

from migrate import NEW, credentials, dataset_map, login, request


PRIVATE = Path.home() / ".config/m-com-brain/mcp"
DATASETS = {
    "example-backend-server-v1-memory-5dcec5f9": "169b69f8-901a-521d-bc14-f6483c8d072c",
    "codex-smoke-test": "c636655f-de91-5077-a428-32aacf50022d",
    "m-com-brain": "3c37a4ee-ace8-5f28-bfa0-eecb2dfa3892",
}


def write_private(path, content):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        stream.write(content)


def test_key(key):
    for base in NEW:
        req = Request(base + "/api/v1/datasets", headers={"X-Api-Key": key})
        with urlopen(req, timeout=20) as response:
            datasets = {row["name"]: row["id"] for row in json.load(response)}
        if datasets != DATASETS:
            raise RuntimeError(f"API key sees incorrect datasets on {base}: {datasets}")


def main():
    accounts, _ = credentials()
    if not PRIVATE.is_dir() or PRIVATE.stat().st_mode & 0o077:
        raise RuntimeError("Private MCP directory is missing or too permissive")
    created = {}
    for role in ("Owner", "Reader"):
        file = PRIVATE / f"shared-memory-{role.lower()}.env"
        if file.exists():
            raise RuntimeError(f"Credential file already exists; inspect it before rerunning: {file}")
        account = accounts[role]
        token = login(NEW[0], account["email"], account["password"])
        if dataset_map(NEW[0], token) != DATASETS:
            raise RuntimeError(f"{role} does not see exactly the three expected datasets")
        status, result = request(NEW[0], "POST", "/api/v1/auth/api-keys", token,
                                 {"name": f"shared-memory-{role.lower()}-mcp"})
        key = result.get("key")
        key_id = result.get("id")
        if status != 200 or not key or not key_id:
            raise RuntimeError(f"API key creation did not return a complete receipt for {role}")
        lines = ["COGNEE_API_URL=http://127.0.0.1:18110",
                 "COGNEE_DATASET_IDS=" + ",".join(DATASETS.values()),
                 "COGNEE_API_KEY=" + key]
        write_private(file, "\n".join(lines) + "\n")
        test_key(key)
        created[role] = {"credential_file": str(file), "key_id": key_id}
        print(f"{role} MCP credential created and verified on both APIs", flush=True)
    write_private(PRIVATE / "shared-memory-key-ids.json", json.dumps(created, indent=2) + "\n")


if __name__ == "__main__":
    main()
