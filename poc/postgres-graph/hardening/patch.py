"""Apply narrow, hash-guarded staging changes to the pinned Cognee image."""

from hashlib import sha256
import os
from pathlib import Path
from shutil import copyfile


ROOT = Path("/app/cognee")
profiling = os.environ.get("PGGRAPH_REMEMBER_PROFILE") == "1"
coordinated = os.environ.get("PGGRAPH_COGNIFY_COORDINATION") == "1"
fenced = os.environ.get("PGGRAPH_ROLLBACK_FENCING") == "1"
sigkill_recovery = os.environ.get("PGGRAPH_SIGKILL_RECOVERY") == "1"
cpw_responses = os.environ.get("PGGRAPH_CPW_RESPONSES") == "1"
dataset_traffic = os.environ.get("PGGRAPH_DATASET_TRAFFIC") == "1"
if coordinated and not profiling:
    raise RuntimeError("Build with the timing probes when testing cognify coordination")
if fenced and not coordinated:
    raise RuntimeError("Build with coordination when testing rollback fencing")
if sigkill_recovery and not fenced:
    raise RuntimeError("Build with rollback fencing when testing SIGKILL recovery")
if cpw_responses and not sigkill_recovery:
    raise RuntimeError("Build with SIGKILL recovery when testing coding proxy Responses")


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
    ] + ([
        (
            "            await _lock_graph_writes(session)\n            yield session",
            "            from cognee._cognify_coordination import guard_rollback_write\n\n"
            "            await _lock_graph_writes(session)\n"
            "            await guard_rollback_write(session)\n"
            "            yield session",
        ),
    ] if fenced else []),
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

if profiling:
    copyfile("/tmp/pggraph-remember-profile.py", ROOT / "_remember_profile.py")
    if coordinated:
        copyfile("/tmp/pggraph-cognify-coordination.py", ROOT / "_cognify_coordination.py")
    patch(
        "api/v1/remember/routers/get_remember_router.py",
        "2613a214b7ffc770cda163b4447f4a75add6184743550be7cc3f3fb70dac5275",
        [(
            "            result = await cognee_remember(\n                # For code,",
            "            from cognee._remember_profile import measure_remember\n\n"
            "            result = await measure_remember(\n                raw_items, cognee_remember,\n                # For code,",
        )] + ([
            (
                "        if content_type != \"code\":\n            data = [*(data or []), *raw_items] or None",
                "        verify_pggraph_text = bool(raw_items and not data and not content_type\n"
                "                                   and not session_id and not run_in_background)\n"
                "        if content_type != \"code\":\n            data = [*(data or []), *raw_items] or None",
            ),
            (
                "                raise_on_error=False,\n            )",
                "                raise_on_error=False,\n"
                "                _verify_pggraph_text=verify_pggraph_text,\n"
                "            )",
            ),
        ] if fenced else []),
    )
    patch(
        "api/v1/remember/remember.py",
        "8a104834a5c8291046b9b0513efd5f07b70a00da45a47464884a3dc5d83deb6d",
        [
            (
                "        async def _run():\n            await add(\n",
                "        async def _run():\n            from cognee._remember_profile import measure\n\n"
                + ("            add_result = await measure(\n" if fenced else "            await measure(\n")
                + "                \"add\", add,\n",
            ),
            (
                "                cognify_result = await cognify(\n                    datasets=datasets_arg,",
                "                cognify_result = await measure(\n                    \"cognify\", cognify,\n"
                "                    datasets=datasets_arg,",
            ),
        ] + ([
            (
                "    raise_on_error: bool = True,\n    **kwargs: Unpack[RememberKwargs],",
                "    raise_on_error: bool = True,\n"
                "    _verify_pggraph_text: bool = False,\n"
                "    **kwargs: Unpack[RememberKwargs],",
            ),
            (
                "            span=span,\n            raise_on_error=raise_on_error,\n            **kwargs,",
                "            span=span,\n            raise_on_error=raise_on_error,\n"
                "            _verify_pggraph_text=_verify_pggraph_text,\n            **kwargs,",
            ),
            (
                "    span,\n    raise_on_error: bool = True,\n    **kwargs,",
                "    span,\n    raise_on_error: bool = True,\n"
                "    _verify_pggraph_text: bool = False,\n    **kwargs,",
            ),
            (
                "            result._resolve(cognify_result)\n",
                "            result._resolve(cognify_result)\n"
                "            if _verify_pggraph_text and result.status == \"completed\":\n"
                "                from cognee._cognify_coordination import postgres_lock\n"
                "                from cognee._remember_verification import verify_text_completion\n\n"
                "                async with postgres_lock(add_result.dataset_id, fence=True):\n"
                "                    await verify_text_completion(add_result, os.environ[\"DB_NAME\"])\n",
            ),
        ] if fenced else []),
    )
    patch(
        "modules/pipelines/operations/pipeline.py",
        "45cb1136771260c8bb771904f5c5c3eb61a465f69c487fcd2eaff3e50c5d5807",
        [
            ("from cognee.infrastructure.locks import get_dataset_lock, held_datasets\n",
             "from cognee._remember_profile import measure_lock\n"
             "from cognee.infrastructure.locks import get_dataset_lock, held_datasets\n"),
            ("            await get_dataset_lock(dataset.id),",
             "            measure_lock(await get_dataset_lock(dataset.id)),"),
        ],
    )
    patch(
        "modules/cognify/memory_pipelines.py",
        "953ba646d9b81e75a5184859fbd45918efb7c858baf78d7bbbbc20ccf490209c",
        [
            ("from cognee.infrastructure.locks import get_dataset_lock, held_datasets\n",
             "from cognee._remember_profile import measure, measure_lock\n"
             + ("from cognee._cognify_coordination import coordinate_cognify\n" if coordinated else "")
             + "from cognee.infrastructure.locks import get_dataset_lock, held_datasets\n"),
            ("                await get_dataset_lock(dataset.id),",
                ("                coordinate_cognify(dataset.id, fence=True),\n" if fenced else
                 "                coordinate_cognify(dataset.id),\n" if coordinated else "")
             + "                measure_lock(await get_dataset_lock(dataset.id)),"),
            ("                indexed = await _run_indexing(indexing_tasks, {**run_params, \"data\": selected})",
             "                indexed = await measure(\n                    \"indexing\", _run_indexing, "
             "indexing_tasks, {**run_params, \"data\": selected}\n                )"),
        ],
    )

if fenced:
    copyfile("/tmp/pggraph-remember-verification.py", ROOT / "_remember_verification.py")
    patch(
        "modules/cognify/rollback.py",
        "def4ec146f3801f9f4215170ae0cae5b7e7b27746c7abceb056cf008a4fce328",
        [
            ("from cognee.context_global_variables import multi_user_support_possible\n",
             "from cognee._cognify_coordination import fence_rollback, guard_rollback_write\n"
             "from cognee.context_global_variables import multi_user_support_possible\n"),
            ("async def cognify_rollback_handler(", "@fence_rollback\nasync def cognify_rollback_handler("),
            ("            async with db_engine.get_async_session() as session:\n                await _reset_pipeline_status(",
             "            async with db_engine.get_async_session() as session:\n"
             "                await guard_rollback_write(session)\n"
             "                await _reset_pipeline_status("),
            ("    async with db_engine.get_async_session() as session:\n        if target_nodes:",
             "    async with db_engine.get_async_session() as session:\n"
             "        await guard_rollback_write(session)\n"
             "        if target_nodes:"),
        ],
    )
    patch(
        "infrastructure/databases/vector/pgvector/PGVectorAdapter.py",
        "3198f76cd0b905dfe3613754433482ba1c641471109b7cfb66a8116430bb9ef8",
        [
            ("            async with self.get_async_session() as session:\n                results = None",
             "            from cognee._cognify_coordination import guard_rollback_write\n\n"
             "            async with self.get_async_session() as session:\n"
             "                await guard_rollback_write(session)\n"
             "                results = None"),
            ("            target_rows = await session.execute(select_targets_sql, bind_params)",
             "            from cognee._cognify_coordination import guard_rollback_write\n\n"
             "            await guard_rollback_write(session)\n"
             "            target_rows = await session.execute(select_targets_sql, bind_params)"),
        ],
    )
    patch(
        "modules/pipelines/methods/get_pipeline_run_by_dataset.py",
        "d40cbfedadf7b4b03dda0ea5eb13018f8709a28c6d9f2ac38d78f1949b8fc77f",
        [(
            '''    query = select(
        PipelineRun,
        func.row_number()
        .over(
            partition_by=PipelineRun.dataset_id,
            order_by=PipelineRun.created_at.desc(),
        )
        .label("rn"),
    ).filter(PipelineRun.pipeline_name == pipeline_name)
    if dataset_ids is not None:
        query = query.filter(PipelineRun.dataset_id.in_(dataset_ids))
    ranked_runs = query.subquery()
''',
            '''    events = select(
        PipelineRun,
        func.min(PipelineRun.created_at).over(
            partition_by=(PipelineRun.dataset_id, func.coalesce(PipelineRun.pipeline_run_id, PipelineRun.id)),
        ).label("run_started"),
    ).filter(PipelineRun.pipeline_name == pipeline_name)
    if dataset_ids is not None:
        events = events.filter(PipelineRun.dataset_id.in_(dataset_ids))
    lifecycle = events.subquery()
    run = aliased(PipelineRun, lifecycle)
    # A late terminal event for a superseded run must not replace the
    # dataset's newer run. Within the chosen run, retain its latest event.
    ranked_runs = select(
        run,
        func.row_number().over(
            partition_by=run.dataset_id,
            order_by=(lifecycle.c.run_started.desc(), run.created_at.desc(), run.id.desc()),
        ).label("rn"),
    ).subquery()
''',
        )],
    )

if sigkill_recovery:
    patch(
        "modules/cognify/recovery.py",
        "afeb1ef0a79e2aae35b75ff5fb4b92ce34b682134885e77da92779e672a7a16f",
        [
            (
                "from cognee.context_global_variables import set_database_global_context_variables\n",
                "from cognee._cognify_coordination import postgres_lock\n"
                "from cognee.context_global_variables import set_database_global_context_variables\n",
            ),
            (
                "RECOVERY_POLL_SECONDS = 60\n",
                "RECOVERY_POLL_SECONDS = int(os.getenv(\"COGNEE_STALE_RUN_RECOVERY_POLL_SECONDS\", \"60\"))\n"
                "if RECOVERY_POLL_SECONDS < 1:\n"
                "    raise ValueError(\"COGNEE_STALE_RUN_RECOVERY_POLL_SECONDS must be positive\")\n",
            ),
            (
                "            async with lock:\n                with claim_run_ownership(pipeline_run) as ownership:",
                "            async with postgres_lock(pipeline_run.dataset_id, fence=True), lock:\n"
                "                with claim_run_ownership(pipeline_run) as ownership:",
            ),
        ],
    )

if cpw_responses:
    copyfile("/tmp/pggraph-cpw-responses.py", ROOT / "_cpw_responses.py")
    patch(
        "infrastructure/llm/structured_output_framework/litellm_instructor/llm/get_llm_client.py",
        "0d2b334c43e1d57fb7a49c53ae92ea77ddb64320671830f8b42ee0a1c03b0ceb",
        [(
            "    elif provider == LLMProvider.OPENAI:\n"
            "        from cognee.infrastructure.llm.structured_output_framework.litellm_instructor.llm.openai.adapter import (\n"
            "            OpenAIAdapter,\n"
            "        )\n",
            "    elif provider == LLMProvider.OPENAI:\n"
            "        if os.getenv(\"PGGRAPH_CPW_RESPONSES\") == \"1\":\n"
            "            from cognee._cpw_responses import CPWResponsesAdapter as OpenAIAdapter\n"
            "        else:\n"
            "            from cognee.infrastructure.llm.structured_output_framework.litellm_instructor.llm.openai.adapter import (\n"
            "                OpenAIAdapter,\n"
            "            )\n",
        ), (
            "import importlib.util\n",
            "import importlib.util\nimport os\n",
        )],
    )

if dataset_traffic:
    copyfile("/tmp/pggraph-dataset-traffic.py", ROOT / "_dataset_traffic.py")
    patch(
        "api/client.py",
        "a65e9a93727cf18d0b20da753f510c161909bc16e7f5f143c7a648123f6795e3",
        [(
            "from fastapi import FastAPI, Request, status\n",
            "from fastapi import FastAPI, Request, status\n\n"
            "from cognee._dataset_traffic import DatasetTrafficHeaders\n",
        ), (
            'app = FastAPI(debug=app_environment != "prod", lifespan=lifespan)\n',
            'app = FastAPI(debug=app_environment != "prod", lifespan=lifespan)\n'
            "app.add_middleware(DatasetTrafficHeaders)\n",
        )],
    )
    patch(
        "modules/users/permissions/methods/get_specific_user_permission_datasets.py",
        "5b0505ecff9619c13fc4d19c2c55d9cba534058c6479a885275ba543264c435b",
        [(
            "from uuid import UUID\n",
            "from uuid import UUID\n\nfrom cognee._dataset_traffic import record_datasets\n",
        ), (
            "    return search_datasets\n",
            "    if dataset_ids:\n        record_datasets(search_datasets)\n    return search_datasets\n",
        )],
    )
    patch(
        "modules/data/methods/get_authorized_dataset_by_name.py",
        "c045433e6114f16d0b2315ff744973bf9bb8051794d036061282d7fb805b71c6",
        [(
            "from cognee.modules.data.methods.get_authorized_existing_datasets import (",
            "from cognee._dataset_traffic import record_datasets\n"
            "from cognee.modules.data.methods.get_authorized_existing_datasets import (",
        ), (
            "    return next((dataset for dataset in authorized_datasets if dataset.name == dataset_name), None)\n",
            "    dataset = next((item for item in authorized_datasets if item.name == dataset_name), None)\n"
            "    if dataset is not None:\n        record_datasets([dataset])\n    return dataset\n",
        )],
    )
    patch(
        "modules/data/methods/create_authorized_dataset.py",
        "4712ff32da8179b530d26a2fe8139a9618da297c31f146e5a95c86e6da4e728d",
        [(
            "import logging\n",
            "import logging\n\nfrom cognee._dataset_traffic import record_datasets\n",
        ), (
            "    return new_dataset\n",
            "    record_datasets([new_dataset])\n    return new_dataset\n",
        )],
    )
    patch(
        "modules/search/methods/search.py",
        "0558e654424962d345319a2d6c2bc03d3c9e0d84bf6d72e03b31581632e71304",
        [(
            "    async def _search(datasets: list[Dataset], widening: bool = False) -> list[SearchResultPayload]:\n",
            "    async def _search(datasets: list[Dataset], widening: bool = False) -> list[SearchResultPayload]:\n"
            "        from cognee._dataset_traffic import record_datasets\n\n"
            "        record_datasets(datasets)\n",
        )],
    )
    patch(
        "api/v1/datasets/routers/get_datasets_router.py",
        "070c633d87bc0388fd1a684c2ec2edd41668d13753a7d864aa2c64e56084d025",
        [(
            '            datasets = await get_all_user_permission_datasets(user, "read")\n\n'
            "            return datasets\n",
            "            from cognee._dataset_traffic import record_datasets\n\n"
            '            datasets = await get_all_user_permission_datasets(user, "read")\n'
            "            record_datasets(datasets)\n            return datasets\n",
        )],
    )
