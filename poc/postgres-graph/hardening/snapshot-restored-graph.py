#!/usr/bin/env python3
"""Print comparable graph and migration evidence from the isolated PoC database."""

import argparse
import json
import subprocess
from pathlib import Path
from uuid import UUID


COMMAND = ("docker", "exec", "mcom-pggraph-poc-dind", "docker", "exec",
           "mcom-pggraph-poc-postgres-1", "psql", "-XAt", "-v", "ON_ERROR_STOP=1", "-U", "cognee")


def query(database, statement):
    return json.loads(subprocess.check_output((*COMMAND, "-d", database, "-c", statement)))


def snapshot_graph(database, schema):
    snapshot = query(database, f"""
        SELECT json_build_object(
            'nodes', (SELECT count(*) FROM {schema}.graph_node),
            'edges', (SELECT count(*) FROM {schema}.graph_edge),
            'fingerprint', md5(
                coalesce((SELECT jsonb_agg(jsonb_build_array(id, name, type, properties)
                          ORDER BY id)::text FROM {schema}.graph_node), '[]') || '#' ||
                coalesce((SELECT jsonb_agg(jsonb_build_array(source_id, target_id, relationship_name, properties)
                          ORDER BY source_id, target_id, relationship_name)::text FROM {schema}.graph_edge), '[]')
            ),
            'provenance_columns', (SELECT count(*) FROM information_schema.columns
                WHERE table_schema = '{schema}' AND table_name IN ('graph_node', 'graph_edge')
                  AND column_name IN ('source_ref_keys', 'source_dataset_ids', 'source_run_ids', 'source_run_refs')),
            'provenance_indexes', (SELECT count(*) FROM pg_indexes
                WHERE schemaname = '{schema}' AND indexname IN (
                    'idx_node_source_ref_keys', 'idx_node_source_dataset_ids', 'idx_node_source_run_ids',
                    'idx_edge_source_ref_keys', 'idx_edge_source_dataset_ids', 'idx_edge_source_run_ids'))
        )
    """)
    if snapshot["provenance_columns"] == 8:
        snapshot.update(query(database, f"""
            SELECT json_build_object(
                'nodes_with_source_refs', (SELECT count(*) FROM {schema}.graph_node
                    WHERE cardinality(source_ref_keys) > 0),
                'edges_with_source_refs', (SELECT count(*) FROM {schema}.graph_edge
                    WHERE cardinality(source_ref_keys) > 0),
                'provenance_fingerprint', md5(
                    (SELECT jsonb_agg(jsonb_build_array(source_ref_keys, source_dataset_ids,
                            source_run_ids, source_run_refs) ORDER BY id)::text FROM {schema}.graph_node) || '#' ||
                    (SELECT jsonb_agg(jsonb_build_array(source_ref_keys, source_dataset_ids,
                            source_run_ids, source_run_refs) ORDER BY source_id, target_id,
                            relationship_name)::text FROM {schema}.graph_edge)
                )
            )
        """))
    return snapshot


def dataset_snapshots():
    rows = query("cognee", """
        SELECT json_agg(json_build_object(
            'id', d.id, 'name', d.name, 'revision', db.migration_revision,
            'migration_error', to_jsonb(db)->>'migration_last_error' IS NOT NULL,
            'graph_handler', db.graph_dataset_database_handler, 'database', db.graph_database_name,
            'schema', db.graph_database_connection_info->>'graph_database_schema'
        ) ORDER BY d.name)
        FROM dataset_database db JOIN datasets d ON d.id = db.dataset_id
        WHERE d.name LIKE 'rbac-llm-shared-%' OR d.name LIKE 'rbac-llm-private-%'
    """)
    assert rows and len(rows) == 2, "Expected two populated smoke datasets"
    for row in rows:
        dataset_id = UUID(row["id"])
        if row["graph_handler"] == "postgres_graph":
            assert row["database"] == str(dataset_id) and row["schema"] is None
            schema = "public"
        else:
            assert row["graph_handler"] == "postgres_graph_shared"
            schema = "ds_" + dataset_id.hex
            assert row["database"] == "cognee" and row["schema"] == schema
        row.update(snapshot_graph(row["database"], schema))
        assert row["nodes"] and row["edges"], f"Empty graph for {dataset_id}"
    return rows


def verify_upgrade(before, after):
    assert len(before) == len(after) == 2
    for old, new in zip(before, after):
        assert new["revision"] == "pgvector_hnsw_indexes" and not new["migration_error"], new
        assert (new["provenance_columns"], new["provenance_indexes"]) == (8, 6), new
        keys = ("id", "name", "graph_handler", "database", "schema", "nodes", "edges", "fingerprint")
        for key in keys:
            assert old[key] == new[key], (old["id"], key, old[key], new[key])
        if old["provenance_columns"]:
            assert old["provenance_fingerprint"] == new["provenance_fingerprint"], new["id"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--after-upgrade", type=Path, metavar="SOURCE_JSON")
    args = parser.parse_args()
    rows = dataset_snapshots()
    if args.after_upgrade:
        verify_upgrade(json.loads(args.after_upgrade.read_text()), rows)
    print(json.dumps(rows, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
