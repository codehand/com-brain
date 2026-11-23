#!/usr/bin/env python3
"""Exercise the staging migration patch and bounded graph UI path."""

import argparse
import asyncio
import importlib
import os
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text

from cognee.infrastructure.databases.graph.postgres_demo.adapter import (
    PostgresDemoAdapter, _resolve_engine_args,
)
from cognee.infrastructure.databases.relational import get_relational_config
from cognee.infrastructure.databases.vector.config import get_vectordb_config
from cognee.modules.migrations.versions import postgres_graph_provenance_columns as migration


COLUMNS = ("source_ref_keys", "source_dataset_ids", "source_run_ids", "source_run_refs")


async def migration_check(dataset_id):
    schema = "ds_" + UUID(dataset_id).hex
    url = (f"postgresql+asyncpg://{os.environ['DB_USERNAME']}:{os.environ['DB_PASSWORD']}"
           f"@{os.environ['DB_HOST']}:{os.environ['DB_PORT']}/{os.environ['DB_NAME']}")
    adapter = PostgresDemoAdapter(url, schema=schema)
    try:
        await adapter.initialize()
        async with adapter.engine.begin() as conn:
            public = (await conn.execute(text("SELECT to_regclass('public.graph_node')"))).scalar()
            print(f"Global public.graph_node exists: {public is not None}")
            for table in ("graph_node", "graph_edge"):
                for column in COLUMNS:
                    await conn.execute(text(f"ALTER TABLE {table} DROP COLUMN IF EXISTS {column}"))

        async def count_columns():
            async with adapter.engine.connect() as conn:
                result = await conn.execute(text("""
                    SELECT table_name, column_name FROM information_schema.columns
                    WHERE table_schema = :schema AND table_name IN ('graph_node', 'graph_edge')
                      AND column_name = ANY(:columns)
                """), {"schema": schema, "columns": list(COLUMNS)})
                return set(result.all())

        assert not await count_columns()
        context = SimpleNamespace(graph_engine=adapter)
        await migration.migrate(context)
        assert len(await count_columns()) == 8, "Upgrade did not restore all provenance columns"
        await migration.migrate(context)
        assert len(await count_columns()) == 8, "Upgrade is not idempotent"
        await migration.downgrade(context)
        assert not await count_columns(), "Downgrade did not remove provenance columns"
        await migration.migrate(context)
        assert len(await count_columns()) == 8, "Upgrade after downgrade failed"
        print(f"PASS shared-schema migration upgrade, repeat and downgrade for {schema}")
    finally:
        await adapter.close()


async def graph_ui_check():
    module = importlib.import_module("cognee.modules.graph.methods.get_formatted_graph_data")
    old = (module.get_authorized_dataset, module.set_database_global_context_variables,
           module.get_graph_engine, os.environ.get("GRAPH_UI_MAX_NODES"), os.environ.get("GRAPH_UI_MAX_EDGES"))

    class FakeEngine:
        reads = 0

        async def get_graph_counts(self):
            return (2, 1)

        async def get_graph_data(self):
            self.reads += 1
            return ([('a', {'name': 'A', 'type': 'Entity'}),
                     ('b', {'name': 'B', 'type': 'Entity'})],
                    [('a', 'b', 'related', {})])

    engine = FakeEngine()

    async def authorized(*_):
        return SimpleNamespace(owner_id=UUID(int=1))

    @asynccontextmanager
    async def context(*_):
        yield

    async def get_engine():
        return engine

    try:
        module.get_authorized_dataset = authorized
        module.set_database_global_context_variables = context
        module.get_graph_engine = get_engine
        os.environ["GRAPH_UI_MAX_NODES"] = "1"
        os.environ["GRAPH_UI_MAX_EDGES"] = "1"
        try:
            await module.get_formatted_graph_data(UUID(int=1), SimpleNamespace())
        except HTTPException as error:
            assert error.status_code == 413
        else:
            raise AssertionError("Large graph did not receive HTTP 413")
        assert engine.reads == 0, "Full graph was read before rejecting"
        os.environ["GRAPH_UI_MAX_NODES"] = "2"
        result = await module.get_formatted_graph_data(UUID(int=1), SimpleNamespace())
        assert len(result["nodes"]) == 2 and len(result["edges"]) == 1 and engine.reads == 1
        print("PASS graph UI 413 guard and small graph response")
    finally:
        module.get_authorized_dataset, module.set_database_global_context_variables, module.get_graph_engine = old[:3]
        for key, value in (("GRAPH_UI_MAX_NODES", old[3]), ("GRAPH_UI_MAX_EDGES", old[4])):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset_id")
    args = parser.parse_args()
    relational = dict(get_relational_config().pool_args)
    graph = _resolve_engine_args(get_relational_config().pool_args)
    vector = dict(get_vectordb_config().vector_pool_args)
    assert (relational["pool_size"], relational["max_overflow"]) == (2, 2)
    assert (graph["pool_size"], graph["max_overflow"]) == (1, 1)
    assert (vector["pool_size"], vector["max_overflow"]) == (1, 0)
    print("PASS configured pool ceilings: relational=4, graph=2, vector=1 per engine")
    asyncio.run(migration_check(args.dataset_id))
    asyncio.run(graph_ui_check())


if __name__ == "__main__":
    main()
