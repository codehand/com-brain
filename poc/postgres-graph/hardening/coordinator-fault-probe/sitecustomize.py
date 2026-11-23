"""Label PostgreSQL sessions by replica without changing the lock connection."""

from functools import wraps
import os

import asyncpg


replica = {"28000": "mcom-fault-api-1", "28002": "mcom-fault-api-2"}[os.environ["HTTP_PORT"]]
original_connect = asyncpg.connect


@wraps(original_connect)
async def connect(*args, **kwargs):
    settings = dict(kwargs.get("server_settings") or {})
    settings.setdefault("application_name", replica)
    return await original_connect(*args, **(kwargs | {"server_settings": settings}))


asyncpg.connect = connect
