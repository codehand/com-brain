#!/usr/bin/env python3
"""Diagnose graph context freshness without printing project memory content."""

import argparse
from uuid import uuid4

from migrate import NEW, credentials, login, request


DATASET = "169b69f8-901a-521d-bc14-f6483c8d072c"


def probe(label, token, query, *, top_k=10, extra=None):
    payload = {"query": query, "searchType": "GRAPH_COMPLETION",
               "datasetIds": [DATASET], "onlyContext": True, "topK": top_k}
    payload.update(extra or {})
    status, results = request(NEW[0], "POST", "/api/v1/recall", token,
                              payload, timeout=90)
    text = "\n".join(str(row.get("text", "")) for row in results)
    print({"probe": label, "status": status, "hits": len(results),
           "sources": sorted({row.get("source", "") for row in results}),
           "previous_conversation": "Previous conversation" in text,
           "new_route_login": "POST /auth/login" in text,
           "new_route_users": "GET /users" in text,
           "old_route_health": "GET /health" in text,
           "old_route_version": "GET /version" in text,
           "context_chars": len(text)}, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", choices=("Owner", "Reader"), default="Reader")
    args = parser.parse_args()
    accounts, _ = credentials()
    account = accounts[args.role]
    token = login(NEW[0], account["email"], account["password"])
    migrations = "How are database migrations tracked and applied?"
    routes = "server có những route HTTP nào?"
    probe("migrations_default", token, migrations)
    probe("migrations_graph_scope", token, migrations, extra={"scope": "graph"})
    probe("migrations_fresh_session", token, migrations,
          extra={"scope": "graph", "sessionId": str(uuid4())})
    probe("routes_graph_10", token, routes,
          extra={"scope": "graph", "sessionId": str(uuid4())})
    probe("routes_graph_20", token, routes, top_k=20,
          extra={"scope": "graph", "sessionId": str(uuid4())})
    probe("routes_auth_targeted", token,
          "Which HTTP route handles login and returns a JWT bearer token? POST /auth/login",
          top_k=20, extra={"scope": "graph", "sessionId": str(uuid4())})
    probe("routes_users_targeted", token,
          "In commit 12cf751, which GET /users and POST /users/{id}/ban routes were added?",
          top_k=20, extra={"scope": "graph", "sessionId": str(uuid4())})


if __name__ == "__main__":
    main()
