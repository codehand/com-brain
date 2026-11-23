#!/usr/bin/env python3
"""Rehearse one populated shared-schema migration through Cognee's runner."""

import json
import subprocess
import time
from uuid import UUID


DIND = "mcom-pggraph-poc-dind"
PG = "mcom-pggraph-poc-postgres-1"
API = "mcom-pggraph-poc-cognee-1-1"
PREVIOUS = "namespace_edge_type_point_ids"
TARGET = "postgres_graph_provenance_columns"
COLUMNS = ("source_ref_keys", "source_dataset_ids", "source_run_ids", "source_run_refs")


def inner(*args):
    return subprocess.check_output(("docker", "exec", DIND, *args), text=True).strip()


def sql(statement):
    return inner("docker", "exec", PG, "psql", "-v", "ON_ERROR_STOP=1", "-U", "cognee",
                 "-d", "cognee", "-Atc", statement)


def runner(target):
    output = inner("docker", "exec", API, "python", "/tmp/migration-runner-client.py", target)
    line = next(line for line in output.splitlines() if line.startswith("MIGRATION_SUMMARY="))
    return json.loads(line.removeprefix("MIGRATION_SUMMARY="))


def dataset_row(dataset_id):
    raw = sql(f"""
        SELECT coalesce(migration_revision, '<null>'), coalesce(migration_last_error, '<null>')
        FROM dataset_database WHERE dataset_id = '{dataset_id}'
    """)
    revision, error = raw.split("|", 1)
    return revision, error


def column_count(schema):
    return int(sql(f"""
        SELECT count(*) FROM information_schema.columns
        WHERE table_schema = '{schema}' AND table_name IN ('graph_node', 'graph_edge')
          AND column_name IN ('source_ref_keys','source_dataset_ids','source_run_ids','source_run_refs')
    """))


def index_count(schema):
    return int(sql(f"""
        SELECT count(*) FROM pg_indexes WHERE schemaname = '{schema}'
          AND indexname IN ('idx_node_source_ref_keys','idx_node_source_dataset_ids','idx_node_source_run_ids',
                            'idx_edge_source_ref_keys','idx_edge_source_dataset_ids','idx_edge_source_run_ids')
    """))


def graph_fingerprint(schema):
    return sql(f"""
        SELECT md5(
          coalesce((SELECT jsonb_agg(jsonb_build_object('id',id,'name',name,'type',type,'props',properties)
                                      ORDER BY id)::text FROM {schema}.graph_node), '[]')
          || '#'
          || coalesce((SELECT jsonb_agg(jsonb_build_object('source',source_id,'target',target_id,
                                                           'relation',relationship_name,'props',properties)
                                      ORDER BY source_id,target_id,relationship_name)::text
                       FROM {schema}.graph_edge), '[]')
        )
    """)


def summary_for(summaries, dataset_id):
    return next(row for row in summaries if row.get("dataset_id") == dataset_id)


def terminate_holder():
    try:
        sql("""
            SELECT pg_terminate_backend(pid) FROM pg_stat_activity
            WHERE application_name = 'mcom_pggraph_upgrade_lock' AND pid <> pg_backend_pid()
        """)
    except subprocess.CalledProcessError:
        pass


def main():
    dataset_id = sql("SELECT id FROM datasets WHERE name LIKE 'rbac-llm-shared-%' ORDER BY name LIMIT 1")
    UUID(dataset_id)
    schema = "ds_" + UUID(dataset_id).hex
    assert int(sql(f"SELECT count(*) FROM {schema}.graph_node")) >= 2
    assert int(sql(f"SELECT count(*) FROM {schema}.graph_edge")) >= 1
    original_revision, original_error = dataset_row(dataset_id)
    initial_columns, initial_indexes = column_count(schema), index_count(schema)
    assert (original_revision, original_error, initial_columns, initial_indexes) in (
        ("pgvector_hnsw_indexes", "<null>", 8, 6),
        (PREVIOUS, "<null>", 0, 0),
    )
    fingerprint = graph_fingerprint(schema)
    inner("docker", "cp", "/poc/hardening/migration-runner-client.py", f"{API}:/tmp/migration-runner-client.py")

    drop_columns = " ".join(
        f"ALTER TABLE {schema}.{table} DROP COLUMN IF EXISTS {column};"
        for table in ("graph_node", "graph_edge") for column in COLUMNS
    )
    if initial_columns == 8:
        sql(f"""
            BEGIN;
            {drop_columns}
            UPDATE dataset_database SET migration_revision = '{PREVIOUS}', migration_last_error = NULL
            WHERE dataset_id = '{dataset_id}';
            COMMIT;
        """)
    assert column_count(schema) == 0 and index_count(schema) == 0
    assert dataset_row(dataset_id) == (PREVIOUS, "<null>")
    assert graph_fingerprint(schema) == fingerprint
    print("PASS populated graph preserved after reconstructing pre-provenance schema", flush=True)

    holder = subprocess.Popen(("docker", "exec", DIND, "docker", "exec", "-e",
                               "PGAPPNAME=mcom_pggraph_upgrade_lock", PG, "psql", "-U", "cognee",
                               "-d", "cognee", "-Atc",
                               f"BEGIN; SET LOCAL statement_timeout = 0; "
                               f"LOCK TABLE {schema}.graph_edge IN ACCESS EXCLUSIVE MODE; "
                               "SELECT pg_sleep(120); COMMIT;"),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            active = sql(f"""
                SELECT count(*) FROM pg_stat_activity AS a
                JOIN pg_locks AS l ON l.pid = a.pid
                WHERE a.application_name = 'mcom_pggraph_upgrade_lock'
                  AND l.relation = '{schema}.graph_edge'::regclass
                  AND l.mode = 'AccessExclusiveLock' AND l.granted
            """)
            if active == "1":
                break
            time.sleep(0.2)
        else:
            raise AssertionError("Could not establish DDL lock holder")
        failed = summary_for(runner(TARGET), dataset_id)
        assert failed.get("result") == "failed", failed
        revision, error = dataset_row(dataset_id)
        assert revision == PREVIOUS and "statement timeout" in error, (revision, error)
        assert column_count(schema) == 0 and index_count(schema) == 0
    finally:
        terminate_holder()
        try:
            holder.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            holder.terminate()
    assert graph_fingerprint(schema) == fingerprint
    print("PASS blocked DDL: runner recorded failure, rolled back prior DDL and retained graph", flush=True)

    applied = summary_for(runner(TARGET), dataset_id)
    assert applied.get("migrations_applied") == [TARGET], applied
    assert dataset_row(dataset_id) == (TARGET, "<null>")
    assert column_count(schema) == 8 and index_count(schema) == 6
    assert graph_fingerprint(schema) == fingerprint
    print("PASS runner upgrade: provenance schema, revision, indexes and graph", flush=True)

    repeated = summary_for(runner(TARGET), dataset_id)
    assert repeated.get("migrations_applied") == [], repeated
    assert dataset_row(dataset_id) == (TARGET, "<null>")
    assert graph_fingerprint(schema) == fingerprint
    print("PASS runner replay is idempotent", flush=True)

    head = summary_for(runner("head"), dataset_id)
    assert head.get("result") != "failed", head
    assert dataset_row(dataset_id) == ("pgvector_hnsw_indexes", "<null>")
    assert column_count(schema) == 8 and index_count(schema) == 6
    assert graph_fingerprint(schema) == fingerprint
    print(json.dumps({"dataset_id": dataset_id, "graph_fingerprint": fingerprint,
                      "head_applied": head.get("migrations_applied", [])}, sort_keys=True), flush=True)
    print("PASS runner head upgrade preserved populated graph", flush=True)


if __name__ == "__main__":
    main()
