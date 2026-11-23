#!/usr/bin/env python3
"""Invoke Cognee's real migration runner from the configured PoC API image."""

import asyncio
import json
import sys

from cognee.modules.migrations.startup import apply_all_migrations


async def main(target):
    summaries = await apply_all_migrations(data_target=target)
    print("MIGRATION_SUMMARY=" + json.dumps(summaries, sort_keys=True))


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
