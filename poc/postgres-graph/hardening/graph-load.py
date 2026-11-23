#!/usr/bin/env python3
"""Synthetic graph-write contention probe inside one API container."""

import argparse
import asyncio
import json
import os
import time
from uuid import UUID, uuid4

from sqlalchemy import text

from cognee.infrastructure.databases.graph.postgres_demo.adapter import PostgresDemoAdapter


async def main(ids, hold_seconds):
    url = (f"postgresql+asyncpg://{os.environ['DB_USERNAME']}:{os.environ['DB_PASSWORD']}"
           f"@{os.environ['DB_HOST']}:{os.environ['DB_PORT']}/{os.environ['DB_NAME']}")
    adapters = {}
    for dataset_id in set(ids):
        schema = "ds_" + UUID(dataset_id).hex
        adapters[dataset_id] = PostgresDemoAdapter(url, schema=schema)
        await adapters[dataset_id].initialize()
    event = asyncio.Event()

    async def write(dataset_id):
        adapter = adapters[dataset_id]
        node_id = "HARDENING_GRAPH_LOAD_" + uuid4().hex
        await event.wait()
        started = time.monotonic()
        async with adapter._write_session() as session:
            acquired = time.monotonic()
            await session.execute(text("""
                INSERT INTO graph_node (id, name, type, properties)
                VALUES (:id, :name, 'HardeningProbe', '{}'::jsonb)
            """), {"id": node_id, "name": node_id})
            await session.execute(text("SELECT pg_sleep(:seconds)"), {"seconds": hold_seconds})
            await session.commit()
        return {"dataset_id": dataset_id, "wait_seconds": round(acquired - started, 3),
                "elapsed_seconds": round(time.monotonic() - started, 3)}

    tasks = [asyncio.create_task(write(dataset_id)) for dataset_id in ids]
    started = time.monotonic()
    event.set()
    try:
        results = await asyncio.gather(*tasks)
        print(json.dumps({"writes": len(results), "wall_seconds": round(time.monotonic() - started, 3),
                          "max_wait_seconds": max(row["wait_seconds"] for row in results),
                          "max_elapsed_seconds": max(row["elapsed_seconds"] for row in results)}, sort_keys=True))
    finally:
        for adapter in adapters.values():
            await adapter.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset_ids", help="Comma-separated existing filler dataset UUIDs")
    parser.add_argument("--hold-seconds", type=float, default=0.5)
    args = parser.parse_args()
    assert 0 < args.hold_seconds <= 2
    asyncio.run(main(args.dataset_ids.split(","), args.hold_seconds))
