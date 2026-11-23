"""Apply narrow, hash-guarded staging changes to the pinned Cognee image."""

from hashlib import sha256
from pathlib import Path


ROOT = Path("/app/cognee")


def patch(relative, expected_sha256, changes):
    path = ROOT / relative
    original = path.read_bytes()
    actual = sha256(original).hexdigest()
    if actual != expected_sha256:
        raise RuntimeError(f"Upstream file changed: {relative} ({actual})")
    source = original.decode("utf-8")
    for before, after in changes:
        if source.count(before) != 1:
            raise RuntimeError(f"Patch anchor missing or ambiguous in {relative}: {before[:80]!r}")
        source = source.replace(before, after)
    path.write_text(source)
    print(f"Patched {relative}: {sha256(source.encode()).hexdigest()}")


patch(
    "infrastructure/databases/graph/postgres_demo/adapter.py",
    "2b97020b4fa8ba56a2a547dcc9e8a93dfa6fb4a22406b9957c2a113988975fb2",
    [
        ("import json\n", "import json\nimport os\n"),
        (
            "    pool_args = dict(configured_pool_args or {})",
            "    override = os.getenv(\"GRAPH_POOL_ARGS\")\n"
            "    pool_args = json.loads(override) if override else dict(configured_pool_args or {})",
        ),
        (
            "# Every write in this adapter takes this one advisory lock first, so two write\n"
            "# transactions never overlap.",
            "# Every write takes one advisory lock per dataset schema, so writes into\n"
            "# the same schema never overlap while independent schemas can proceed.",
        ),
        (
            'text("SELECT pg_advisory_xact_lock(:key)")',
            'text("SELECT pg_advisory_xact_lock(hashtext(current_schema()), :key)")',
        ),
    ],
)

patch(
    "modules/migrations/versions/postgres_graph_provenance_columns.py",
    "b541925b1980d52e54b0af2af54b91731c07938d7c7c87dc9878af941aac0ee3",
    [(
        "present = (await conn.execute(text(f\"SELECT to_regclass('public.{table}')\"))).scalar()",
        "present = (await conn.execute(text(\"SELECT to_regclass(:table_name)\"), {\"table_name\": table})).scalar()",
    )],
)

patch(
    "modules/users/authentication/password_bound_jwt_strategy.py",
    "7809102efafe16d279bc12bf903816049d7992120ed355b4a60f6fa7d1843444",
    [
        (
            "from fastapi_users.authentication import JWTStrategy\n",
            "from fastapi_users.authentication import JWTStrategy\n"
            "from fastapi_users.db import SQLAlchemyUserDatabase\n",
        ),
        (
            "from cognee.shared.logging_utils import get_logger\n",
            "from cognee.infrastructure.databases.relational import get_relational_engine\n"
            "from cognee.modules.users.models.User import User\n"
            "from cognee.shared.logging_utils import get_logger\n",
        ),
        (
            """        try:
            user = await user_manager.get(user_manager.parse_id(user_id))
        except (exceptions.UserNotExists, exceptions.InvalidID):
            return None
""",
            """        try:
            parsed_id = user_manager.parse_id(user_id)
        except exceptions.InvalidID:
            return None

        # The request-scoped user_db would hold this read transaction across
        # the route, including later ACL queries and model calls. Close the
        # lookup session before handing the authenticated user to the route.
        async with get_relational_engine().get_async_session() as session:
            user = await SQLAlchemyUserDatabase(session, User).get(parsed_id)
            if user is None:
                return None
""",
        ),
    ],
)

patch(
    "modules/graph/methods/get_formatted_graph_data.py",
    "c652b8922d6ad3a10442303680d6168d4fb5e87cf21ab2898537c3057743a262",
    [
        (
            "from uuid import UUID\n",
            "import os\nfrom uuid import UUID\n\nfrom fastapi import HTTPException\n",
        ),
        (
            "        (nodes, edges) = await graph_client.get_graph_data()",
            """        max_nodes = int(os.getenv("GRAPH_UI_MAX_NODES", "2000"))
        max_edges = int(os.getenv("GRAPH_UI_MAX_EDGES", "4000"))
        if max_nodes < 1 or max_edges < 1:
            raise ValueError("Graph UI limits must be positive")
        node_count, edge_count = await graph_client.get_graph_counts()
        if node_count > max_nodes or edge_count > max_edges:
            raise HTTPException(
                status_code=413,
                detail=f"Graph exceeds UI limit ({max_nodes} nodes, {max_edges} edges)",
            )
        (nodes, edges) = await graph_client.get_graph_data()""",
        ),
    ],
)
