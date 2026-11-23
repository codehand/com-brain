#!/usr/bin/env python3
"""Force a lock handoff on disposable staging while a graph write is blocked."""

import argparse
from contextlib import contextmanager
from hashlib import md5, sha256
import json
import os
import secrets
import subprocess
from time import monotonic, sleep
from uuid import UUID


DIND = "mcom-pggraph-poc-dind"
PG = "mcom-pggraph-poc-postgres-1"
API1 = "mcom-pggraph-poc-cognee-1-1"
API2 = "mcom-pggraph-poc-cognee-2-1"
COMPLETED = "DATASET_PROCESSING_COMPLETED"
CASES = ("lock-session", "api-kill")
PARTIAL_GATE_KEY = "179878312, 86131"
LEADER_APP = "mcom-fault-api-1"


def inner(*args):
    return ("docker", "exec", DIND, "docker", *args)


def run(*args, timeout=12):
    return subprocess.check_output(inner(*args), text=True, timeout=timeout).strip()


def psql(database):
    return ("exec", PG, "psql", "-XAt", "-v", "ON_ERROR_STOP=1", "-U", "cognee", "-d", str(database))


def sql(statement, database="cognee"):
    return run(*psql(database), "-c", statement)


def db_json(query, database="cognee"):
    return json.loads(sql(f"SELECT coalesce(json_agg(row_to_json(result)), '[]') FROM ({query}) AS result", database))


@contextmanager
def mutation_audit(dataset, tag, cut=None):
    namespace = "mcom_fault_" + tag.lower()
    graph = "ds_" + dataset.hex
    layouts = (
        ("cognee", (f"{graph}.graph_node", f"{graph}.graph_edge")),
        (dataset, ('public."DocumentChunk_text"', 'public."TextDocument_name"', 'public."EdgeType_relationship_name"')),
    )
    gated = {
        "after-graph": ('public."DocumentChunk_text"', 'public."TextDocument_name"'),
        "after-vector": (f"{graph}.graph_edge",),
    }.get(cut, ())
    installed = []
    try:
        for database, tables in layouts:
            triggers = "\n".join(
                f"CREATE TRIGGER {namespace} AFTER INSERT OR UPDATE OR DELETE ON {table} "
                f"FOR EACH ROW EXECUTE FUNCTION {namespace}.record_mutation();"
                for table in tables
            )
            gate_triggers = "\n".join(
                f"CREATE TRIGGER {namespace}_gate BEFORE INSERT ON {table} "
                f"FOR EACH STATEMENT EXECUTE FUNCTION {namespace}.pause_api1();"
                for table in tables if table in gated
            )
            gate_function = f"""
                CREATE FUNCTION {namespace}.pause_api1() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN
                    IF current_setting('application_name') = '{LEADER_APP}' THEN
                        PERFORM pg_advisory_xact_lock({PARTIAL_GATE_KEY});
                    END IF;
                    RETURN NULL;
                END
                $$;
                """ if gate_triggers else ""
            sql(f"""
                CREATE SCHEMA {namespace};
                CREATE TABLE {namespace}.mutations (
                    at timestamptz, pid integer, transaction_id xid8, relation text, operation text,
                    app text, identity jsonb
                );
                CREATE FUNCTION {namespace}.record_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
                DECLARE
                    changed jsonb;
                    row_identity jsonb;
                BEGIN
                    changed := CASE WHEN TG_OP = 'DELETE' THEN to_jsonb(OLD) ELSE to_jsonb(NEW) END;
                    row_identity := CASE WHEN TG_TABLE_NAME = 'graph_edge'
                        THEN jsonb_build_array(changed->>'source_id', changed->>'target_id',
                                               changed->>'relationship_name')
                        ELSE jsonb_build_array(changed->>'id') END;
                    INSERT INTO {namespace}.mutations
                    VALUES (clock_timestamp(), pg_backend_pid(), pg_current_xact_id(), TG_TABLE_NAME, TG_OP,
                            current_setting('application_name'), row_identity);
                    RETURN NULL;
                END
                $$;
                {triggers}
                {gate_function}
                {gate_triggers}
                """, database)
            installed.append(database)

        def read(since, handoff=None):
            commit_time = (", min(pg_xact_commit_timestamp(xmin)) AS committed_at, "
                           "extract(epoch FROM min(pg_xact_commit_timestamp(xmin))) AS commit_epoch" if cut else "")
            after_handoff = (f", min(pg_xact_commit_timestamp(xmin)) >= '{handoff}'::timestamptz AS after_handoff"
                             if handoff else "")
            return {str(database): db_json(
                f"SELECT pid, transaction_id, relation, operation, count(*) AS rows, min(at) AS first_at, "
                f"max(at) AS last_at, app, jsonb_agg(DISTINCT identity ORDER BY identity) AS identities"
                f"{commit_time}{after_handoff} FROM {namespace}.mutations WHERE at >= '{since}' "
                "GROUP BY pid, transaction_id, relation, operation, app ORDER BY first_at", database
            ) for database in installed}

        yield read
    finally:
        for database in reversed(installed):
            sql(f"DROP SCHEMA {namespace} CASCADE", database)


def client_command(*args):
    return ("exec", API2, "python", "/tmp/coordinator-fault-client.py", *args)


def client(*args):
    return json.loads(run(*client_command(*args), timeout=150).splitlines()[-1])


def until(probe, description, timeout):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        result = probe()
        if result:
            return result
        sleep(0.15)
    raise AssertionError(f"Timed out waiting for {description}")


def graph_gate(schema):
    return hold_gate("cognee", f"hashtext('{schema}'), 5522063")


@contextmanager
def hold_gate(database, key_sql):
    command = ("exec", "-e", "PGAPPNAME=mcom-fault-graph-gate", *psql(database)[1:])
    holder = subprocess.Popen(inner(*command, "-c", "SET statement_timeout=0", "-c",
                                   f"BEGIN; SELECT pg_advisory_xact_lock({key_sql}); "
                                   "SELECT pg_sleep(140); COMMIT;"),
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    pid = None
    try:
        pid = until(lambda: sql("SELECT pid FROM pg_stat_activity "
                                "WHERE application_name='mcom-fault-graph-gate' AND wait_event='PgSleep'"),
                    "the graph gate", 8)
        yield int(pid)
    finally:
        if pid:
            sql(f"SELECT pg_terminate_backend({int(pid)}) FROM pg_stat_activity "
                f"WHERE pid={int(pid)} AND application_name='mcom-fault-graph-gate'")
        if holder.poll() is None:
            holder.wait(timeout=10)


def snapshot(dataset, markers, payloads):
    schema = "ds_" + dataset.hex
    hashes = [md5(payload.encode(), usedforsecurity=False).hexdigest() for payload in payloads]
    data = db_json(f"SELECT id, content_hash FROM public.data WHERE dataset_id='{dataset}' ORDER BY id")
    graph = db_json(f"SELECT id, type, properties->>'text' AS content, properties->>'document_id' AS document "
                    f"FROM {schema}.graph_node ORDER BY id")
    edges = db_json(f"SELECT source_id, target_id, relationship_name FROM {schema}.graph_edge "
                    "ORDER BY source_id, target_id, relationship_name")
    vectors = db_json('SELECT id, payload->>\'text\' AS content FROM public."DocumentChunk_text" ORDER BY id', dataset)
    return {
        "data_ids": [row["id"] for row in data], "graph_ids": [row["id"] for row in graph],
        "edge_ids": [list(row.values()) for row in edges], "chunk_ids": [row["id"] for row in vectors],
        "markers": {marker: {"data": [row["id"] for row in data if row["content_hash"] == digest],
                             "graph": [{"id": row["id"], "document": row["document"]} for row in graph
                                       if row["type"] == "DocumentChunk" and marker in (row["content"] or "")],
                             "vector": [row["id"] for row in vectors if marker in (row["content"] or "")]}
                    for marker, digest in zip(markers, hashes)},
    }


def capture(dataset, graph_gate_pid):
    key = int.from_bytes(sha256(b"mcom-pggraph-cognify-v1\0" + dataset.bytes).digest()[:8], "big")
    return json.loads(sql(f"""
        WITH coordinator AS (
            SELECT l.pid, l.granted, a.state, a.state_change
            FROM pg_locks l JOIN pg_stat_activity a USING (pid)
            WHERE l.locktype='advisory' AND l.objsubid=1
            AND l.classid={key >> 32} AND l.objid={key & 0xffffffff}
            AND a.application_name='mcom-poc-cognify-lock'
        )
        SELECT json_build_object(
            'at', clock_timestamp(),
            'coord', coalesce((SELECT json_object_agg(pid, granted) FROM coordinator), '{{}}'::json),
            'coord_acquired_at', coalesce((SELECT json_object_agg(pid, state_change) FROM coordinator
                WHERE granted AND state='idle'), '{{}}'::json),
            'graph', coalesce((SELECT json_agg(pid ORDER BY pid) FROM pg_stat_activity
                WHERE wait_event='advisory' AND {graph_gate_pid}=ANY(pg_blocking_pids(pid))), '[]'::json))
        """))


def take_sample(dataset, gate, samples):
    state = capture(dataset, gate)
    if not samples or any(state[name] != samples[-1][name] for name in ("coord", "coord_acquired_at", "graph")):
        samples.append(state)
    return state


def wait_api1():
    def ready():
        result = subprocess.run(inner("exec", API1, "curl", "--fail", "--silent", "--max-time", "2",
                                      "http://127.0.0.1:28000/health"), capture_output=True, timeout=6)
        return result.returncode == 0
    until(ready, "API 1 recovery", 120)


def finish(process):
    output, errors = process.communicate(timeout=170)
    assert process.returncode == 0, errors[-1500:]
    return json.loads(output.strip().splitlines()[-1])


def emit(name, value):
    print(json.dumps({name: value}, sort_keys=True), flush=True)


def verify_data(before, settled, api):
    return {
        "both_data_ids_exact": len(set(settled["data_ids"]) - set(before["data_ids"])) == 2
        and set(before["data_ids"]) <= set(settled["data_ids"])
        and all(len(item["data"]) == 1 for item in settled["markers"].values()),
        "both_graph_chunks_match_data_and_vector": all(
            len(item["graph"]) == 1 and [item["graph"][0]["document"]] == item["data"]
            and [item["graph"][0]["id"]] == item["vector"]
            and any(item["graph"][0]["id"] in edge[:2] for edge in settled["edge_ids"])
            for item in settled["markers"].values()
        ),
        "api_reads_and_denials": all(result["data_http"] == result["status_http"] == 200
                                     and result["items"] == settled["data_ids"]
                                     and result["pipeline"] == COMPLETED
                                     and all(entry["http"] == 200 and entry["found"]
                                             for recall in result["recall"].values() for entry in recall.values())
                                     and set(result["outsider"].values()) == {403}
                                     for result in api),
    }


def inject(case, dataset, schema, payloads):
    samples = []
    processes = []
    killed = False
    try:
        with graph_gate(schema) as gate:
            def sample():
                return take_sample(dataset, gate, samples)

            def start(api, role, payload):
                process = subprocess.Popen(inner(*client_command("write", api, role, payload)),
                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                processes.append(process)
                return process

            leader = start("0", "owner", payloads[0])

            def leader_blocked():
                assert leader.poll() is None, "API 1 returned before reaching the graph gate"
                state = sample()
                return state if len(state["graph"]) == 1 and list(state["coord"].values()) == [True] else None

            held = until(leader_blocked, "API 1 at the graph gate", 85)
            holder = next(iter(held["coord"]))
            follower = start("1", "editor", payloads[1])

            def follower_waiting():
                assert follower.poll() is None, "API 2 returned before waiting on coordination"
                state = sample()
                return state if (state["coord"].get(holder) is True
                                 and list(state["coord"].values()).count(False) == 1
                                 and state["graph"] == held["graph"]) else None

            queued = until(follower_waiting, "API 2 waiting for the same dataset", 15)
            waiter = next(pid for pid in queued["coord"] if pid != holder)
            fault_at = sql("SELECT clock_timestamp()")
            if case == "lock-session":
                assert sql(f"SELECT pg_terminate_backend({int(holder)}) FROM pg_stat_activity "
                           f"WHERE pid={int(holder)} AND application_name='mcom-poc-cognify-lock'") == "t"
            else:
                run("kill", "--signal=KILL", API1)
                killed = True

            def follower_acquired():
                state = sample()
                return state if state["coord"].get(waiter) is True and holder not in state["coord"] else None

            handed_off = until(follower_acquired, "API 2 acquiring the original coordinator lock", 10)
            observe_until = monotonic() + 3
            while monotonic() < observe_until:
                sample()
                sleep(0.15)
            released_at = sql("SELECT clock_timestamp()")
            leader_replied_before_release = leader.poll() is not None
        evidence = {"fault_at": fault_at, "graph_release_at": released_at, "holder_pid": int(holder),
                    "follower_pid": int(waiter), "leader_graph_pid": held["graph"][0], "states": samples,
                    "handoff_at": handed_off["at"], "leader_replied_before_release": leader_replied_before_release}
        emit("lock_evidence", evidence)
        outcomes = [finish(process) for process in processes]
        emit("requests", outcomes)
        return evidence, outcomes
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.communicate()
        if killed:
            run("start", API1)
            wait_api1()


def run_case(case, dataset):
    tag = secrets.token_hex(4).upper()
    markers = [f"PGLOAD_{tag}_0_{n}" for n in (1, 2)]
    payloads = [f"{marker}: The staging project color is {color}." for marker, color in zip(markers, ("cyan", "red"))]
    before = snapshot(dataset, markers, payloads)
    emit("case", {"name": case, "dataset": str(dataset), "markers": markers,
                  "baseline": {kind: len(ids) for kind, ids in before.items() if kind != "markers"}})
    with mutation_audit(dataset, tag) as mutations:
        evidence, (leader, follower) = inject(case, dataset, "ds_" + dataset.hex, payloads)
        committed = mutations(evidence["fault_at"])
    emit("committed_mutations_after_fault", committed)
    wait_api1()
    settled = snapshot(dataset, markers, payloads)
    api = [client("inspect", replica, *markers) for replica in ("1", "0")]
    emit("before_retry", {"storage": settled, "api_order": ["api2", "api1"], "api": api})

    sessions = int(sql("SELECT count(*) FROM pg_stat_activity WHERE application_name='mcom-poc-cognify-lock'"))
    old_graph_pid = evidence["leader_graph_pid"]
    old_graph_waits = int(sql(f"SELECT count(*) FROM pg_stat_activity WHERE pid={old_graph_pid} "
                              "AND wait_event_type='Lock'"))
    checks = {
        "interrupted": "transport_error" in leader or leader.get("http", 0) >= 500,
        "follower_completed": follower.get("http") == 200 and follower.get("status") == "completed",
        "graph_waiters_did_not_overlap": all(len(state["graph"]) <= 1 for state in evidence["states"]),
        "leader_graph_waiter_stopped_before_release": old_graph_pid not in evidence["states"][-1]["graph"],
        "no_committed_graph_mutation_from_old_waiter_after_fault": bool(committed["cognee"])
        and all(row["pid"] != old_graph_pid for row in committed["cognee"]),
        "no_remaining_coordinator_sessions": sessions == 0,
        "no_remaining_old_graph_wait": old_graph_waits == 0,
        **verify_data(before, settled, api),
    }
    emit("checks", checks)
    # A settled replay is only meaningful once the interrupted write has been reconciled.
    reconciled = all(checks[name] for name in ("follower_completed", "both_data_ids_exact",
                                             "both_graph_chunks_match_data_and_vector", "api_reads_and_denials",
                                             "no_remaining_coordinator_sessions", "no_remaining_old_graph_wait"))
    replay_ok = False
    if reconciled:
        replay = client("write", "1", "owner", payloads[0])
        replay_ok = replay.get("http") == 200 and replay.get("status") == "completed"
        replay_ok = replay_ok and snapshot(dataset, markers, payloads) == settled
        emit("settled_replay", replay | {"storage_ids_preserved": replay_ok})
    return all(checks.values()) and replay_ok


def setup_client():
    expected_image = os.environ.get("MCOM_PGGRAPH_EXPECTED_IMAGE", "mcom-pggraph-cognify-coordination:1.6.7-local")
    assert run("inspect", "--format", "{{.Config.Image}}", API1) == expected_image
    assert run("inspect", "--format", "{{.Config.Image}}", API2) == expected_image
    run("cp", "/smoke/llm-acl-smoke.py", f"{API2}:/tmp/llm-acl-smoke.py")
    run("cp", "/poc/hardening/coordinator-fault-client.py", f"{API2}:/tmp/coordinator-fault-client.py")
    return UUID(client("dataset"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES, help="run just one of the two faults")
    args = parser.parse_args()
    dataset = setup_client()
    emit("postgres", {"client_connection_check_interval": sql("SHOW client_connection_check_interval")})
    results = [run_case(case, dataset) for case in ((args.case,) if args.case else CASES)]
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
