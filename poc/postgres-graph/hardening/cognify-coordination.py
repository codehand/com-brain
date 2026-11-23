"""Coordinate the staging indexing and cognify chain across API replicas."""

import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from functools import wraps
from hashlib import sha256
import os
from uuid import UUID

import asyncpg
from sqlalchemy import text

from cognee._remember_profile import measure, measure_lock


COLLECTION_WINDOW_S = 0.75
LOCK_TIMEOUT_S = 120
_lease = ContextVar("staging_cognify_lease", default=None)
_rollback = ContextVar("staging_cognify_rollback", default=None)


@dataclass(frozen=True)
class Lease:
    database: str
    pid: int
    started_at: datetime
    lock_key: int
    barrier_key: int


class RollbackOwnershipLost(Exception):
    """A superseded rollback cannot mutate a store."""


def _key(namespace, dataset_id):
    digest = sha256(namespace + b"\0" + dataset_id.bytes).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


async def connect(database, application_name):
    return await asyncpg.connect(
        host=os.environ["DB_HOST"], port=int(os.environ["DB_PORT"]),
        database=database, user=os.environ["DB_USERNAME"],
        password=os.environ["DB_PASSWORD"], timeout=5,
        server_settings={"application_name": application_name,
                         "statement_timeout": str(LOCK_TIMEOUT_S * 1000)},
    )


async def _drain_rollback_transactions(connection, dataset_id, barrier_key):
    # The exclusive transaction lock drains rollback mutations that passed
    # their check immediately before the previous owner disconnected. Only
    # then can the new owner start indexing or writing in either database.
    statement = "SELECT pg_advisory_xact_lock($1::bigint)"
    await connection.execute(statement, barrier_key)
    vector_database = str(dataset_id)
    if await connection.fetchval("SELECT EXISTS(SELECT FROM pg_database WHERE datname=$1)", vector_database):
        vector = await connect(vector_database, "mcom-poc-cognify-barrier")
        try:
            await vector.execute(statement, barrier_key)
        finally:
            vector.terminate()


def fence_rollback(handler):
    @wraps(handler)
    async def guarded(*args, **kwargs):
        token = _rollback.set(_lease.get())
        try:
            return await handler(*args, **kwargs)
        except RollbackOwnershipLost:
            # Keep the interrupted run's error reporting. Leave its data for
            # the current owner to reconcile rather than applying its plan.
            return None
        finally:
            _rollback.reset(token)
    return guarded


async def guard_rollback_write(session):
    lease = _rollback.get()
    if lease is None:
        return
    await session.execute(text("SELECT pg_advisory_xact_lock_shared(CAST(:key AS bigint))"),
                          {"key": lease.barrier_key})
    # pg_locks sees the coordinator in the relational database even when this
    # transaction is connected to the dataset's separate vector database.
    still_owner = await session.scalar(text("""
        SELECT EXISTS (
            SELECT FROM pg_catalog.pg_locks l
            JOIN pg_catalog.pg_stat_activity a USING (pid)
            JOIN pg_catalog.pg_database d ON d.oid = l.database
            WHERE d.datname = :database AND l.pid = :pid AND a.backend_start = :started_at
              AND l.locktype = 'advisory' AND l.mode = 'ExclusiveLock' AND l.granted
              AND l.objsubid = 1 AND l.classid = :high AND l.objid = :low
        )
        """), {"database": lease.database, "pid": lease.pid, "started_at": lease.started_at,
               "high": (lease.lock_key >> 32) & 0xffffffff, "low": lease.lock_key & 0xffffffff})
    if not still_owner:
        raise RollbackOwnershipLost("Cognee rollback lost the dataset coordinator lock")


@asynccontextmanager
async def postgres_lock(dataset_id: UUID, *, fence=False):
    key = _key(b"mcom-pggraph-cognify-v1", dataset_id)
    # A dedicated session keeps this lock out of application pools and requires
    # no open transaction during the model call. Closing it releases the lock.
    database = os.environ["DB_NAME"]
    connection = await connect(database, "mcom-poc-cognify-lock")
    owner = asyncio.current_task()
    token = None

    def on_disconnect(_connection):
        if owner is not None:
            owner.cancel()

    connection.add_termination_listener(on_disconnect)
    try:
        await connection.execute("SELECT pg_advisory_lock($1::bigint)", key, timeout=LOCK_TIMEOUT_S)
        if fence:
            barrier_key = _key(b"mcom-pggraph-rollback-v1", dataset_id)
            await _drain_rollback_transactions(connection, dataset_id, barrier_key)
            started_at = await connection.fetchval(
                "SELECT backend_start FROM pg_stat_activity WHERE pid=pg_backend_pid()"
            )
            token = _lease.set(Lease(database, connection.get_server_pid(), started_at, key, barrier_key))
        yield
    finally:
        if token is not None:
            _lease.reset(token)
        connection.remove_termination_listener(on_disconnect)
        connection.terminate()


@asynccontextmanager
async def coordinate_cognify(dataset_id: UUID, *, fence=False):
    # Allow concurrent adds to finish before the first cognify snapshots the
    # dataset. Later followers acquire the same key and see incremental stamps.
    await measure("coalesce", asyncio.sleep, COLLECTION_WINDOW_S)
    async with measure_lock(postgres_lock(dataset_id, fence=fence), kind="coordinator"):
        yield
