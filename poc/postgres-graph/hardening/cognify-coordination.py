"""Coordinate the staging indexing and cognify chain across API replicas."""

import asyncio
from contextlib import asynccontextmanager
from hashlib import sha256
import os
from uuid import UUID

import asyncpg

from cognee._remember_profile import measure, measure_lock


COLLECTION_WINDOW_S = 0.75
LOCK_TIMEOUT_S = 120


@asynccontextmanager
async def postgres_lock(dataset_id: UUID):
    digest = sha256(b"mcom-pggraph-cognify-v1\0" + dataset_id.bytes).digest()
    key = int.from_bytes(digest[:8], "big", signed=True)
    # A dedicated session keeps this lock out of application pools and requires
    # no open transaction during the model call. Closing it releases the lock.
    connection = await asyncpg.connect(
        host=os.environ["DB_HOST"], port=int(os.environ["DB_PORT"]),
        database=os.environ["DB_NAME"], user=os.environ["DB_USERNAME"],
        password=os.environ["DB_PASSWORD"], timeout=5,
        server_settings={"application_name": "mcom-poc-cognify-lock",
                         "statement_timeout": str(LOCK_TIMEOUT_S * 1000)},
    )
    owner = asyncio.current_task()

    def on_disconnect(_connection):
        if owner is not None:
            owner.cancel()

    connection.add_termination_listener(on_disconnect)
    try:
        await connection.execute("SELECT pg_advisory_lock($1::bigint)", key, timeout=LOCK_TIMEOUT_S)
        yield
    finally:
        connection.remove_termination_listener(on_disconnect)
        connection.terminate()


@asynccontextmanager
async def coordinate_cognify(dataset_id: UUID):
    # Allow concurrent adds to finish before the first cognify snapshots the
    # dataset. Later followers acquire the same key and see incremental stamps.
    await measure("coalesce", asyncio.sleep, COLLECTION_WINDOW_S)
    async with measure_lock(postgres_lock(dataset_id), kind="coordinator"):
        yield
