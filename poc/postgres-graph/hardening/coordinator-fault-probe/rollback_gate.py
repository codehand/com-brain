"""Pause a marked rollback after it reads provenance and before it writes."""

import asyncio
from functools import wraps
import json
from pathlib import Path
from time import monotonic


CONTROL = Path("/tmp/mcom-rollback-gate")


def post_worker_init(worker):
    from cognee._remember_profile import OPERATION
    from cognee.infrastructure.databases.unified import unified_store_engine

    remove_refs = unified_store_engine.execute_source_ref_removal

    @wraps(remove_refs)
    async def pause_removal(*args, **kwargs):
        marker = OPERATION.get()
        if marker:
            case = CONTROL / marker
            paused = case / "paused.json"
            if (case / "armed").is_file() and not paused.exists() and kwargs["refs_by_node"]:
                plan = {
                    "marker": marker,
                    "targets": {node_id: {"remove": sorted(refs),
                                          "present": sorted(kwargs["node_data"][node_id].source_ref_keys)}
                                for node_id, refs in kwargs["refs_by_node"].items()
                                if node_id in kwargs["node_data"]},
                }
                temporary = paused.with_suffix(".tmp")
                temporary.write_text(json.dumps(plan), encoding="utf-8")
                temporary.replace(paused)
                deadline = monotonic() + 135
                while not (case / "release").is_file() and monotonic() < deadline:
                    await asyncio.sleep(0.05)
                if not (case / "release").is_file():
                    (case / "timed-out").touch()
        return await remove_refs(*args, **kwargs)

    unified_store_engine.execute_source_ref_removal = pause_removal
    CONTROL.mkdir(exist_ok=True)
    (CONTROL / "installed").write_text(str(worker.pid), encoding="ascii")
