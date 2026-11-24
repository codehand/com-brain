#!/usr/bin/env python3
"""A simulated proxy 503 must fail quickly on both adapter call paths."""

import asyncio
import os
from time import monotonic

from pydantic import BaseModel

from cognee._cpw_responses import CPWResponsesAdapter


class ProbeAnswer(BaseModel):
    value: str


async def main():
    adapter = CPWResponsesAdapter(
        api_key="local-simulation-only", model="gpt-5.6-sol", max_completion_tokens=128,
        endpoint=os.environ["CPW_SIM_ENDPOINT"], instructor_mode="responses_tools",
    )
    for kind, call in (
        ("plain", adapter.acreate_str_output("hello", "Answer briefly.")),
        ("structured", adapter.acreate_structured_output("hello", "Answer briefly.", ProbeAnswer)),
    ):
        started = monotonic()
        try:
            await call
        except Exception as error:
            elapsed = monotonic() - started
            assert elapsed < 5, (kind, elapsed, type(error).__name__)
            assert "503" in str(error), (kind, type(error).__name__, str(error)[:300])
            print(f"PASS {kind} HTTP 503: {elapsed:.3f}s", flush=True)
        else:
            raise AssertionError(f"{kind} unexpectedly accepted HTTP 503")


if __name__ == "__main__":
    asyncio.run(main())
