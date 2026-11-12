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
import subprocess
from uuid import UUID

import asyncpg
from cryptography.fernet import Fernet


def docker(*args, check=True):
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check)


async def main():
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
        assert docker("volume", "inspect", volume, check=False).returncode == 0, volume
        assert docker("container", "inspect", container, check=False).returncode != 0, container
        password = cipher.decrypt(info["graph_database_password"].encode()).decode()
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
