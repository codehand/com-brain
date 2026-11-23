"""Check stored chunk coverage before acknowledging a foreground text write."""

from cognee._cognify_coordination import connect
from cognee.exceptions import CogneeApiError


class IncompleteRemember(CogneeApiError):
    error_code = "memory_incomplete"

    def __init__(self):
        super().__init__(
            message="Stored graph and vector chunks could not be confirmed for the submitted data.",
            name="IncompleteRemember",
            status_code=409,
            log_level="WARNING",
        )


async def verify_text_completion(add_result, database):
    data_ids = add_result.data_ids
    if not data_ids:
        raise IncompleteRemember()
    dataset_id = add_result.dataset_id
    schema = "ds_" + dataset_id.hex
    connection = await connect(database, "mcom-poc-remember-verification")
    try:
        if not await connection.fetchval("SELECT to_regclass($1) IS NOT NULL", f"{schema}.graph_node"):
            raise IncompleteRemember()

        rows = await connection.fetch(f"""
            SELECT d.id, d.token_count, sum((chunk.properties->>'chunk_size')::int) AS covered_tokens,
                   array_agg(chunk.id::uuid) FILTER (WHERE chunk.id IS NOT NULL) AS chunk_ids
            FROM public.data d
            LEFT JOIN {schema}.graph_node doc ON doc.id=d.id::text AND doc.type='TextDocument'
            LEFT JOIN {schema}.graph_edge e ON e.target_id=doc.id AND e.relationship_name='is_part_of'
            LEFT JOIN {schema}.graph_node chunk ON chunk.id=e.source_id AND chunk.type='DocumentChunk'
                                             AND chunk.properties->>'document_id'=d.id::text
            WHERE d.dataset_id=$1 AND d.id=ANY($2::uuid[])
            GROUP BY d.id
            """, dataset_id, data_ids)
    finally:
        connection.terminate()

    if len(rows) != len(data_ids) or any(
        not row["chunk_ids"] or not row["token_count"] or row["covered_tokens"] != row["token_count"] for row in rows
    ):
        raise IncompleteRemember()
    expected = {chunk_id for row in rows for chunk_id in row["chunk_ids"]}
    vector = await connect(str(dataset_id), "mcom-poc-remember-verification")
    try:
        if not await vector.fetchval("SELECT to_regclass('public.\"DocumentChunk_text\"') IS NOT NULL"):
            raise IncompleteRemember()
        indexed = await vector.fetch(
            'SELECT id FROM public."DocumentChunk_text" WHERE id=ANY($1::uuid[]) AND vector IS NOT NULL',
            list(expected),
        )
        if {row["id"] for row in indexed} != expected:
            raise IncompleteRemember()
    finally:
        vector.terminate()
