#!/usr/bin/env python3
"""Exercise PostgreSQL coordination and cancellation on disposable staging."""

import asyncio
from contextlib import suppress
from uuid import uuid4

from cognee._cognify_coordination import postgres_lock


async def main():
    dataset = uuid4()
    entered = asyncio.Event()

    async def hold():
        async with postgres_lock(dataset):
            entered.set()
            await asyncio.Event().wait()

    async def take(key):
        async with postgres_lock(key):
            return

    owner = asyncio.create_task(hold())
    contender = None
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        contender = asyncio.create_task(take(dataset))
        await asyncio.wait_for(take(uuid4()), timeout=5)
        done, _ = await asyncio.wait({contender}, timeout=0.25)
        assert not done, "Same dataset acquired the lock while its owner was active"
        owner.cancel()
        with suppress(asyncio.CancelledError):
            await owner
        await asyncio.wait_for(contender, timeout=5)
    finally:
        tasks = [task for task in (owner, contender) if task is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    print("PASS same-dataset waits, different datasets proceed, cancellation releases the lock", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
