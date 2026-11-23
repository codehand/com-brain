#!/usr/bin/env python3
"""Delay API 1's planned rollback until API 2 rebuilds the same item."""

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import runpy
import secrets
import subprocess
from types import SimpleNamespace
from uuid import UUID


partial = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("run-coordinator-partial-faults.py"))))
probe = partial.probe
CONTROL = "/tmp/mcom-rollback-gate"
ITEM_COMPLETED = "DATA_ITEM_PROCESSING_COMPLETED"


def api1(*args):
    return probe.run("exec", probe.API1, *args)


@contextmanager
def rollback_gate(marker):
    case = f"{CONTROL}/{marker}"
    api1("mkdir", case)
    api1("touch", f"{case}/armed")
    try:
        yield case
    finally:
        api1("touch", f"{case}/release")


def paused_plan(case):
    result = subprocess.run(probe.inner("exec", probe.API1, "cat", f"{case}/paused.json"),
                            capture_output=True, text=True, timeout=8)
    return json.loads(result.stdout) if result.returncode == 0 else None


def active_api1_transactions():
    return int(probe.sql(f"SELECT count(*) FROM pg_stat_activity WHERE application_name='{probe.LEADER_APP}' "
                         "AND xact_start IS NOT NULL"))


def item_stamps(dataset, storage):
    ids = [str(UUID(item["data"][0])) for item in storage["markers"].values() if len(item["data"]) == 1]
    literals = ", ".join(f"'{item}'" for item in ids)
    if not literals:
        return {}
    return {row["id"]: row["pipeline_status"] for row in probe.db_json(
        f"SELECT id, pipeline_status FROM public.data WHERE dataset_id='{dataset}' AND id IN ({literals})"
    )}


def completed_stamps(dataset, stamps):
    for name in ("indexing_pipeline", "cognify_pipeline"):
        status = (stamps or {}).get(name, {}).get(str(dataset))
        if isinstance(status, dict):
            status = status.get("status")
        if status != ITEM_COMPLETED:
            return False
    return True


def mark_snapshot(dataset, markers, payloads):
    storage, api = partial.settled(dataset, markers, payloads)
    return {"storage": storage, "api": api, "item_stamps": item_stamps(dataset, storage)}


def matches(rows, app, table, identity, operations):
    return [row for row in rows if row["app"] == app and row["relation"] == table
            and row["operation"] in operations and identity in row["identities"]]


def replay(dataset, markers, payloads, baseline, before, after):
    reply = probe.client("write", "1", "owner", payloads[0])
    current = mark_snapshot(dataset, markers, payloads)
    checks = probe.verify_data(baseline, current["storage"], current["api"])
    probe.emit("settled_replay", {"request": reply, "snapshot": current, "checks": checks,
                                 "restored_original_ids": current["storage"] == before["storage"],
                                 "unchanged_from_after_rollback": current == after})


def run_case(dataset, allow_replay):
    tag = secrets.token_hex(4).upper()
    markers = [f"PGLOAD_{tag}_0_{n}" for n in (1, 2)]
    payloads = [f"{marker}: The staging project color is {color}." for marker, color in zip(markers, ("cyan", "red"))]
    baseline = probe.snapshot(dataset, markers, payloads)
    since = partial.clock()
    probe.emit("case", {"dataset": str(dataset), "markers": markers, "baseline_items": len(baseline["data_ids"])})

    with rollback_gate(markers[0]) as gate, probe.mutation_audit(dataset, tag, "after-vector") as read_audit:
        def finish_handoff(evidence, leader, follower):
            nonlocal before, rebuilt_item, rebuilt_chunk, release_at, rebuilt_at
            plan = probe.until(lambda: paused_plan(gate), "API 1 pausing before rollback mutations", 15)
            assert plan["marker"] == markers[0] and plan["targets"], plan
            assert leader.poll() is None, "API 1 returned before the gate"
            assert active_api1_transactions() == 0, "API 1 is holding a transaction at the gate"
            probe.emit("rollback_paused", plan)

            outcome = probe.finish(follower)
            assert outcome.get("http") == 200 and outcome.get("status") == "completed", outcome
            rebuilt_at = partial.clock()
            before = mark_snapshot(dataset, markers, payloads)
            rebuild_checks = probe.verify_data(baseline, before["storage"], before["api"])
            probe.emit("before_rollback_release", before | {"checks": rebuild_checks, "pipeline_runs": partial.pipeline_runs(dataset, since)})
            assert all(rebuild_checks.values()), rebuild_checks
            old = before["storage"]["markers"][markers[0]]
            rebuilt_item = old["data"][0]
            rebuilt_chunk = old["graph"][0]["id"]
            assert rebuilt_chunk in plan["targets"], "API 2 did not rebuild the chunk in the old rollback plan"
            assert completed_stamps(dataset, before["item_stamps"][rebuilt_item]), before["item_stamps"]

            commits = read_audit(since, evidence["handoff_at"])
            graph = [row for row in commits["cognee"] if row["after_handoff"]]
            rewritten = matches(graph, partial.APP2, "graph_node", [rebuilt_chunk], ("INSERT", "UPDATE"))
            assert rewritten, "API 2 did not commit a write to the old chunk ID"
            assert not any(row["app"] == probe.LEADER_APP and row["after_handoff"]
                           for rows in commits.values() for row in rows), "API 1 wrote before the gate released"
            assert leader.poll() is None and active_api1_transactions() == 0, "API 1 slipped past the gate"
            release_at = partial.clock()
            api1("touch", f"{gate}/release")
            leader_outcome = probe.finish(leader)
            api1("test", "!", "-e", f"{gate}/timed-out")
            return leader_outcome, outcome

        before = None
        rebuilt_item = rebuilt_chunk = release_at = rebuilt_at = None
        evidence, (leader, _) = partial.inject(
            dataset, "after-vector", "lock-session", markers, payloads, read_audit, since,
            finish_handoff=finish_handoff,
        )
        commits = read_audit(since, evidence["handoff_at"])

    after = mark_snapshot(dataset, markers, payloads)
    checks = probe.verify_data(baseline, after["storage"], after["api"])
    statuses = partial.pipeline_runs(dataset, since)
    probe.emit("after_rollback", after | {"checks": checks, "pipeline_runs": statuses})
    old_graph = [row for row in commits["cognee"] if row["after_handoff"]]
    old_vector = [row for row in commits[str(dataset)] if row["after_handoff"]]
    graph_deletes = matches(old_graph, probe.LEADER_APP, "graph_node", [rebuilt_chunk], ("DELETE",))
    vector_deletes = matches(old_vector, probe.LEADER_APP, "DocumentChunk_text", [rebuilt_chunk], ("DELETE",))
    new_vector_writes = matches(old_vector, partial.APP2, "DocumentChunk_text", [rebuilt_chunk], ("INSERT", "UPDATE"))
    probe.emit("audit", {"committed": commits, "api1_deleted_rebuilt_graph_chunk": graph_deletes,
                         "api1_deleted_rebuilt_vector": vector_deletes, "api2_vector_writes": new_vector_writes,
                         "api2_reported_completion_at": rebuilt_at, "release_command_at": release_at,
                         "rebuilt_item": rebuilt_item, "rebuilt_chunk": rebuilt_chunk})
    remaining = int(probe.sql("SELECT count(*) FROM pg_stat_activity WHERE application_name='mcom-poc-cognify-lock'"))
    old_settled = partial.leader_settled("lock-session", leader, markers[0])
    result = {"leader_confirmed_stopped": old_settled, "all_data_checks": all(checks.values()),
              "rebuilt_storage_ids_preserved": after["storage"] == before["storage"],
              "rebuilt_item_stamps_preserved": before["item_stamps"][rebuilt_item] == after["item_stamps"].get(rebuilt_item),
              "no_deleted_rebuilt_chunks": not graph_deletes and not vector_deletes,
              "no_remaining_work": remaining == 0 and active_api1_transactions() == 0}
    probe.emit("outcome", result)
    if allow_replay and old_settled and result["no_remaining_work"] and not all(result.values()):
        replay(dataset, markers, payloads, baseline, before, after)
    return all(result.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true", help="probe exact-payload retry after recording a failed gate")
    args = parser.parse_args()
    dataset = partial.setup_staging()
    api1("test", "-s", f"{CONTROL}/installed")
    return 0 if run_case(dataset, args.replay) else 1


if __name__ == "__main__":
    raise SystemExit(main())
