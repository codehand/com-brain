#!/usr/bin/env python3
"""Recreate missing PoC Neo4j container definitions after restoring volumes.

Run inside a PoC Cognee API container with Docker socket access. The restored
Postgres row retains the fixed Bolt port and encrypted per-dataset password.
"""

import asyncio
import base64
import hashlib
import json
import os
import socket
import subprocess
import sys
from uuid import UUID

import asyncpg
from cryptography.fernet import Fernet


def docker(*args, check=True):
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check)


async def main():
    manifest = json.load(open(sys.argv[1], encoding="utf-8"))
    assert manifest["format_version"] == 1 and manifest["project"] == "mcom-rbac-poc"
    expected = {graph["dataset_id"]: graph for graph in manifest["graphs"]}
    assert len(expected) == len(manifest["graphs"])
    cipher = Fernet(base64.urlsafe_b64encode(hashlib.sha256(os.environ["NEO4J_ENCRYPTION_KEY"].encode()).digest()))
    connection = await asyncpg.connect(
        host=os.environ["DB_HOST"],
        port=int(os.environ["DB_PORT"]),
        database=os.environ["DB_NAME"],
        user=os.environ["DB_USERNAME"],
        password=os.environ["DB_PASSWORD"],
    )
    try:
        rows = await connection.fetch(
            "SELECT dataset_id::text, graph_database_url, graph_database_connection_info "
            "FROM dataset_database WHERE graph_dataset_database_handler = 'neo4j_community'"
        )
    finally:
        await connection.close()

    assert {str(UUID(row["dataset_id"])) for row in rows} == set(expected), "Restored Postgres/manifest dataset mismatch"
    plans = []
    for row in rows:
        dataset_id = str(UUID(row["dataset_id"]))
        info = row["graph_database_connection_info"]
        if isinstance(info, str):
            info = json.loads(info)
        container = "cognee-neo4j-" + UUID(dataset_id).hex
        volume = "cognee-neo4j-data-" + UUID(dataset_id).hex
        port = int(info["host_port"])
        assert info["container_name"] == container
        assert info["volume_name"] == volume
        assert row["graph_database_url"] == f"bolt://localhost:{port}"
        assert expected[dataset_id] == {
            "dataset_id": dataset_id, "container": container, "volume": volume,
            "port": port, "image": os.environ["NEO4J_COMMUNITY_IMAGE"],
        }
        assert docker("volume", "inspect", volume, check=False).returncode == 0, volume
        assert docker("container", "inspect", container, check=False).returncode != 0, container
        with socket.socket() as probe:
            probe.settimeout(1)
            assert probe.connect_ex(("127.0.0.1", port)) != 0, f"Bolt port already occupied: {port}"
        password = cipher.decrypt(info["graph_database_password"].encode()).decode()
        plans.append((dataset_id, container, volume, port, password))

    for dataset_id, container, volume, port, password in plans:
        docker(
            "create", "--name", container,
            "--label", "ai.cognee.neo4j_community=true",
            "--label", f"ai.cognee.dataset_id={dataset_id}",
            "--publish", f"127.0.0.1:{port}:7687",
            "--volume", f"{volume}:/data",
            "--env", f"NEO4J_AUTH=neo4j/{password}",
            os.environ["NEO4J_COMMUNITY_IMAGE"],
        )
        print(f"Recreated stopped container definition for {dataset_id} on port {port}")


asyncio.run(main())
