#!/usr/bin/env python3
"""Probe the real staging adapter against a delayed local Responses stand-in."""

import asyncio
import os
from time import monotonic

from pydantic import BaseModel

from cognee._cpw_responses import CPWResponsesAdapter


class ProbeAnswer(BaseModel):
    value: str


async def main():
    deadline = float(os.environ["PGGRAPH_CPW_DEADLINE_SECONDS"])
    adapter = CPWResponsesAdapter(
        api_key="local-simulation-only",
        model="gpt-5.6-sol",
        max_completion_tokens=128,
        endpoint=os.environ["CPW_SIM_ENDPOINT"],
        instructor_mode="responses_tools",
    )
    for kind, call in (
        ("plain", adapter.acreate_str_output("hello", "Answer briefly.")),
        ("structured", adapter.acreate_structured_output("hello", "Answer briefly.", ProbeAnswer)),
    ):
        started = monotonic()
        try:
            await call
        except TimeoutError:
            elapsed = monotonic() - started
            assert elapsed < deadline + 1.5, (kind, elapsed, deadline)
            print(f"PASS {kind} deadline: {elapsed:.3f}s < {deadline + 1.5:.1f}s", flush=True)
        else:
            raise AssertionError(f"{kind} unexpectedly completed before the simulated delay")


if __name__ == "__main__":
    asyncio.run(main())
