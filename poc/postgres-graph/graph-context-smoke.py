#!/usr/bin/env python3
"""Verify graph-backed recall and physical schema isolation on both PoC APIs.

Run inside cognee-1 after llm-acl-smoke.py saved its private fixture at
/tmp/rbac-restore-fixture.json. Never copy the fixture into the repository.
"""

import argparse
import asyncio
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from uuid import UUID

import asyncpg


BASES = ("http://127.0.0.1:28000", "http://127.0.0.1:28002")


def request(base, method, path, token=None, payload=None, form=None):
    headers = {}
    body = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode()
    if form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        body = urllib.parse.urlencode(form).encode()
    req = urllib.request.Request(base + path, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=180) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        error.read()
        return error.code, None


def login(base, user):
    status, result = request(base, "POST", "/api/v1/auth/login",
                             form={"username": user["email"], "password": user["password"]})
    assert status == 200, (base, user["email"], status)
    return result["access_token"]


def graph_context(base, token, dataset_id, marker, forbidden_marker):
    status, result = request(base, "POST", "/api/v1/recall", token, {
        "query": "What is the project color?", "searchType": "GRAPH_COMPLETION",
        "onlyContext": True, "datasetIds": [dataset_id],
    })
    assert status == 200 and result, (base, dataset_id, status)
    context = "\n".join(item.get("text", "") for item in result)
    assert marker in context and forbidden_marker not in context, (base, dataset_id)


def verify_api(fixture):
    shared, private = fixture["shared"], fixture["private"]
    owner = {"email": os.environ["DEFAULT_USER_EMAIL"],
             "password": os.environ["DEFAULT_USER_PASSWORD"]}
    for base in BASES:
        for label in ("owner", "reader", "editor"):
            user = owner if label == "owner" else fixture["users"][label]
            token = login(base, user)
            graph_context(base, token, shared["id"], shared["owner_marker"], private["marker"])
            status, _ = request(base, "POST", "/api/v1/recall", token, {
                "query": private["marker"], "searchType": "GRAPH_COMPLETION",
                "onlyContext": True, "datasetIds": [private["id"]],
            })
            assert status == 403, (base, label, status)
        token = login(base, fixture["users"]["outsider"])
        graph_context(base, token, private["id"], private["marker"], shared["owner_marker"])
        status, _ = request(base, "POST", "/api/v1/recall", token, {
            "query": shared["owner_marker"], "searchType": "GRAPH_COMPLETION",
            "onlyContext": True, "datasetIds": [shared["id"]],
        })
        assert status == 403, (base, "outsider", status)
        print(f"PASS graph-backed recall and ACL on {base}", flush=True)


async def connect(database):
    return await asyncpg.connect(
        host=os.environ["DB_HOST"], port=int(os.environ["DB_PORT"]),
        database=database, user=os.environ["DB_USERNAME"],
        password=os.environ["DB_PASSWORD"],
    )


async def verify_schemas(fixture, legacy_graph):
    database = os.environ["DB_NAME"]
    connection = await connect(database)
    try:
        expected = {
            fixture["shared"]["id"]: {fixture["shared"]["owner_marker"], fixture["shared"]["editor_marker"]},
            fixture["private"]["id"]: {fixture["private"]["marker"]},
        }
        all_markers = set().union(*expected.values())
        for dataset_id, markers in expected.items():
            dataset_uuid = UUID(dataset_id)
            row = await connection.fetchrow(
                "SELECT graph_database_name, graph_dataset_database_handler, graph_database_connection_info "
                "FROM dataset_database WHERE dataset_id = $1", dataset_uuid)
            assert row
            if legacy_graph:
                assert row["graph_database_name"] == str(dataset_uuid)
                assert row["graph_dataset_database_handler"] == "postgres_graph"
                schema = "public"
                graph_connection = await connect(str(dataset_uuid))
            else:
                assert row["graph_database_name"] == database
                assert row["graph_dataset_database_handler"] == "postgres_graph_shared"
                schema = "ds_" + dataset_uuid.hex
                info = row["graph_database_connection_info"]
                if isinstance(info, str):
                    info = json.loads(info)
                assert info["graph_database_schema"] == schema
                graph_connection = connection
            try:
                rows = await graph_connection.fetch(f'SELECT name, properties FROM "{schema}".graph_node')
                edges = await graph_connection.fetchval(f'SELECT count(*) FROM "{schema}".graph_edge')
            finally:
                if legacy_graph:
                    await graph_connection.close()
            assert rows and edges, (dataset_id, len(rows), edges)
            contents = "\n".join(str(row["name"]) + str(row["properties"]) for row in rows)
            assert all(marker in contents for marker in markers), dataset_id
            assert all(marker not in contents for marker in all_markers - markers), dataset_id
            print(f"PASS physical graph {row['graph_database_name']}.{schema}: "
                  f"{len(rows)} nodes, {edges} edges", flush=True)
    finally:
        await connection.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("fixture")
    parser.add_argument("--legacy-graph", action="store_true")
    args = parser.parse_args()
    with open(args.fixture, encoding="utf-8") as stream:
        fixture = json.load(stream)
    assert fixture["format_version"] == 1
    verify_api(fixture)
    asyncio.run(verify_schemas(fixture, args.legacy_graph))


if __name__ == "__main__":
    main()
