#!/usr/bin/env python3
"""Test staging lock handoff after a committed graph node or vector chunk."""

import argparse
import json
import os
from pathlib import Path
import runpy
import secrets
import subprocess
from time import monotonic, sleep
from types import SimpleNamespace


probe = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("run-coordinator-faults.py"))))
CUTS = ("after-graph", "after-vector")
APP2 = "mcom-fault-api-2"
STARTED = "DATASET_PROCESSING_STARTED"


def clock():
    return json.loads(probe.sql("SELECT to_json(clock_timestamp())"))


def start_write(replica, role, text):
    return subprocess.Popen(probe.inner(*probe.client_command("write", replica, role, text)),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def pipeline_runs(dataset, since):
    return probe.db_json(
        f"SELECT pipeline_run_id, pipeline_name, status, created_at FROM public.pipeline_runs "
        f"WHERE dataset_id='{dataset}' AND created_at >= '{since}' AND pipeline_name IS NOT NULL "
        "ORDER BY created_at, id"
    )


def wait_for_terminal_runs(dataset, since):
    wait_seconds = float(os.environ.get("MCOM_PGGRAPH_RECOVERY_WAIT_SECONDS", "0"))
    if wait_seconds < 0:
        raise ValueError("MCOM_PGGRAPH_RECOVERY_WAIT_SECONDS must be nonnegative")
    deadline = monotonic() + wait_seconds
    while True:
        runs = pipeline_runs(dataset, since)
        latest = {run["pipeline_run_id"]: run for run in runs}
        unfinished = [run for run in latest.values() if run["status"] == STARTED]
        if not unfinished or monotonic() >= deadline:
            return runs, unfinished
        sleep(0.5)


def verify_cut(dataset, cut, markers, payloads, commits, since):
    stored = probe.snapshot(dataset, markers, payloads)
    old, queued = (stored["markers"][marker] for marker in markers)
    assert len(old["data"]) == len(old["graph"]) == 1 and old["graph"][0]["document"] == old["data"][0], old
    chunk = old["graph"][0]["id"]
    assert not any(chunk in edge[:2] for edge in stored["edge_ids"]), "Leader's first chunk already has an edge"
    expected_vector = [chunk] if cut == "after-vector" else []
    assert old["vector"] == expected_vector, old
    assert len(queued["data"]) == 1 and not queued["graph"] and not queued["vector"], queued
    assert commits["cognee"] and all(row["app"] == probe.LEADER_APP for row in commits["cognee"]), commits
    vectors = commits[str(dataset)]
    if cut == "after-vector":
        assert any(row["app"] == probe.LEADER_APP and row["relation"] == "DocumentChunk_text" for row in vectors), vectors
    else:
        assert not vectors, vectors
    runs = pipeline_runs(dataset, since)
    for name in ("indexing_pipeline", "cognify_pipeline"):
        statuses = [row["status"] for row in runs if row["pipeline_name"] == name]
        assert statuses and statuses[-1] == STARTED, (name, statuses)
    probe.emit("before_fault", {"marker": old, "committed": commits, "pipeline_runs": runs})


def inject(dataset, cut, case, markers, payloads, read_audit, since, finish_handoff=None):
    processes = []
    states = []
    restore_api1 = False
    gate_db = dataset if cut == "after-graph" else "cognee"
    try:
        with probe.hold_gate(gate_db, probe.PARTIAL_GATE_KEY) as gate:
            def sample():
                return probe.take_sample(dataset, gate, states)

            leader = start_write("0", "owner", payloads[0])
            processes.append(leader)

            def leader_blocked():
                assert leader.poll() is None, "API 1 returned before reaching the post-commit gate"
                state = sample()
                if list(state["coord"].values()) == [True] and len(state["graph"]) == 1:
                    return state
                return None

            held = probe.until(leader_blocked, f"API 1 at {cut} gate", 85)
            holder = next(iter(held["coord"]))
            blocked = held["graph"][0]
            assert probe.sql(f"SELECT application_name FROM pg_stat_activity WHERE pid={blocked}") == probe.LEADER_APP

            follower = start_write("1", "editor", payloads[1])
            processes.append(follower)

            def queued_follower():
                assert follower.poll() is None, "API 2 returned before waiting on coordination"
                state = sample()
                if state["coord"].get(holder) is True and list(state["coord"].values()).count(False) == 1:
                    return state
                return None

            queued = probe.until(queued_follower, "API 2 waiting for the same dataset", 15)
            waiter = next(pid for pid in queued["coord"] if not queued["coord"][pid])
            verify_cut(dataset, cut, markers, payloads, read_audit(since), since)
            current = sample()
            assert current["coord"] == queued["coord"] and current["graph"] == [blocked], current
            fault_at = clock()
            if case == "lock-session":
                result = probe.sql(f"SELECT pg_terminate_backend({int(holder)}) FROM pg_stat_activity "
                                   f"WHERE pid={int(holder)} AND application_name='mcom-poc-cognify-lock'")
                assert result == "t", result
            else:
                restore_api1 = True
                probe.run("kill", "--signal=KILL", probe.API1)
                assert probe.run("inspect", "--format", "{{.State.ExitCode}}", probe.API1) == "137"

            def follower_acquired():
                state = sample()
                if waiter in state["coord_acquired_at"] and holder not in state["coord"]:
                    return state
                return None

            takeover = probe.until(follower_acquired, "API 2 acquiring the original coordinator lock", 10)
            observation_end = monotonic() + 2
            while monotonic() < observation_end:
                sample()
                sleep(0.15)
            before_release = sample()
            released_at = clock()

        evidence = {"fault_at": fault_at, "handoff_at": takeover["coord_acquired_at"][waiter], "gate_db": str(gate_db),
                    "handoff_observed_at": takeover["at"], "release_at": released_at,
                    "leader_blocked_pid": blocked, "holder_pid": int(holder), "follower_pid": int(waiter),
                    "leader_waited_until_gate_release": blocked in before_release["graph"], "states": states}
        probe.emit("lock_evidence", evidence)
        outcomes = (finish_handoff(evidence, leader, follower) if finish_handoff
                    else [probe.finish(process) for process in processes])
        probe.emit("requests", outcomes)
        return evidence, outcomes
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.communicate()
        if restore_api1:
            probe.run("start", probe.API1)
            probe.wait_api1()


def settled(dataset, markers, payloads):
    storage = probe.snapshot(dataset, markers, payloads)
    api = [probe.client("inspect", replica, *markers) for replica in ("1", "0")]
    return storage, api


def leader_settled(case, leader, marker):
    if case == "api-kill":
        return leader.get("transport_error") == "RemoteDisconnected"
    if leader.get("http", 0) < 500:
        return False
    trace = probe.run("exec", probe.API1, "cat", "/tmp/pggraph-remember-profile.jsonl")
    return any(event["marker"] == marker and event["phase"] == "remember" and event["kind"] == "phase"
               for event in map(json.loads, trace.splitlines()))


def run_case(dataset, cut, case):
    tag = secrets.token_hex(4).upper()
    markers = [f"PGLOAD_{tag}_0_{number}" for number in (1, 2)]
    payloads = [f"{marker}: The staging project color is {color}." for marker, color in zip(markers, ("cyan", "red"))]
    before = probe.snapshot(dataset, markers, payloads)
    since = clock()
    probe.emit("case", {"cut": cut, "fault": case, "markers": markers, "baseline_items": len(before["data_ids"])})
    with probe.mutation_audit(dataset, tag, cut) as read_audit:
        evidence, (leader, follower) = inject(dataset, cut, case, markers, payloads, read_audit, since)
        probe.wait_api1()
        wait_started = monotonic()
        runs, unterminated_runs = wait_for_terminal_runs(dataset, since)
        recovery_waited_s = round(monotonic() - wait_started, 3)
        commits = read_audit(since, evidence["handoff_at"])
    storage, api = settled(dataset, markers, payloads)
    checks = probe.verify_data(before, storage, api)
    probe.emit("before_retry", {"storage": storage, "api": api, "checks": checks,
                               "pipeline_runs": runs, "unterminated_runs": unterminated_runs,
                               "recovery_waited_s": recovery_waited_s})
    audit_rows = [row for rows in commits.values() for row in rows]
    audit_attributed = all(row["app"] in (probe.LEADER_APP, APP2) and row["committed_at"] for row in audit_rows)
    old_commits = [row for row in audit_rows if row["app"] == probe.LEADER_APP and row["after_handoff"]]
    follower_committed = all(any(row["app"] == APP2 and row["after_handoff"] for row in rows)
                             for rows in commits.values())
    first_follower_commit = min((row["commit_epoch"] for row in audit_rows
                                 if row["app"] == APP2 and row["after_handoff"]), default=None)
    probe.emit("audit", {"all_committed": commits, "api1_committed_after_handoff": old_commits})

    old_work = probe.sql(
        f"SELECT count(*) FROM pg_stat_activity WHERE application_name='mcom-poc-cognify-lock' "
        f"OR (application_name='{probe.LEADER_APP}' AND state IN ('active', 'idle in transaction', "
        "'idle in transaction (aborted)'))"
    )
    interrupted = leader_settled(case, leader, markers[0])
    follower_completed = follower.get("http") == 200 and follower.get("status") == "completed"
    outcome = {"leader_confirmed_stopped": interrupted, "follower_completed": follower_completed,
               "no_remaining_old_work": old_work == "0", "audit_attributed": audit_attributed,
               "no_unterminated_runs": not unterminated_runs,
               "follower_committed_after_handoff": follower_committed,
               "no_old_upserts_after_handoff": all(row["operation"] == "DELETE" for row in old_commits),
               "no_old_commits_after_follower_commit": first_follower_commit is not None
               and all(row["commit_epoch"] < first_follower_commit for row in old_commits),
               "old_waiter_left_before_gate_release": not evidence["leader_waited_until_gate_release"],
               "recovered_before_replay": all(checks.values())}
    if interrupted and follower_completed and old_work == "0":
        replay = probe.client("write", "1", "owner", payloads[0])
        after, after_api = settled(dataset, markers, payloads)
        replay_outcome = {"http": replay.get("http"), "status": replay.get("status"),
                          "storage_ids_preserved": after == storage,
                          "after_replay_checks": probe.verify_data(before, after, after_api)}
        probe.emit("settled_replay" if all(checks.values()) else "recovery_replay", replay_outcome)
        outcome["replay_ok"] = (replay_outcome["http"] == 200 and replay_outcome["status"] == "completed"
                                and all(replay_outcome["after_replay_checks"].values())
                                and (not all(checks.values()) or replay_outcome["storage_ids_preserved"]))
    else:
        outcome["replay_ok"] = False
    probe.emit("outcome", outcome)
    return all(outcome.values())


def setup_staging():
    dataset = probe.setup_client()
    assert probe.sql("SHOW track_commit_timestamp") == "on", "Enable commit timestamps on disposable PostgreSQL"
    apps = probe.sql(f"SELECT count(DISTINCT application_name) FROM pg_stat_activity "
                     f"WHERE application_name IN ('{probe.LEADER_APP}', '{APP2}')")
    assert apps == "2", "Start both staging APIs with the coordinator fault overlay"
    probe.emit("postgres", {"client_connection_check_interval": probe.sql("SHOW client_connection_check_interval")})
    return dataset


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cut", choices=CUTS, help="run only the selected committed-write boundary")
    parser.add_argument("--case", choices=probe.CASES, help="run only the selected failure mode")
    args = parser.parse_args()
    dataset = setup_staging()
    results = [run_case(dataset, cut, case) for case in ((args.case,) if args.case else probe.CASES)
               for cut in ((args.cut,) if args.cut else CUTS)]
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
