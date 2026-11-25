#!/usr/bin/env python3
"""Check that the SDK can receive a 22s response within the 25s call deadline.

The local mock intentionally returns an empty Responses output. Reaching its
validation error after 22s proves this path did not stop at the old 20s limit.
"""

import asyncio
import os
from time import monotonic

from pydantic import BaseModel

from cognee._cpw_responses import CPWResponsesAdapter


class ProbeAnswer(BaseModel):
    value: str


async def main():
    adapter = CPWResponsesAdapter(
        api_key="local-simulation-only",
        model="gpt-5.6-sol",
        max_completion_tokens=128,
        endpoint=os.environ["CPW_SIM_ENDPOINT"],
        instructor_mode="responses_tools",
    )
    started = monotonic()
    try:
        await adapter.acreate_structured_output("hello", "Answer briefly.", ProbeAnswer)
    except Exception as error:
        elapsed = monotonic() - started
        assert 21.5 <= elapsed < 25, (elapsed, type(error).__name__)
        assert "timed out" not in str(error).lower(), repr(error)
        print(f"PASS structured response reached after {elapsed:.3f}s; mock output rejected")
    else:
        raise AssertionError("The empty mock output unexpectedly parsed")


if __name__ == "__main__":
    asyncio.run(main())
