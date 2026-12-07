# /// script
# requires-python = ">=3.12"
# dependencies = ["fastmcp==3.4.11", "httpx==0.28.1"]
# ///
"""One-principal stdio MCP bridge for the shared memory service.

The API key and allowed dataset UUIDs come from a private per-user env file.
Every tool supplies a dataset UUID, and the bridge rejects IDs outside the list.
Cognee remains the authority for read/write permissions.
"""

import asyncio
import os
from uuid import UUID, uuid4

import httpx
from fastmcp import FastMCP


API_URL = os.environ["COGNEE_API_URL"].rstrip("/")
API_KEY = os.environ["COGNEE_API_KEY"]
DATASET_IDS = {str(UUID(item.strip())) for item in
               os.environ["COGNEE_DATASET_IDS"].split(",") if item.strip()}
if not API_KEY:
    raise RuntimeError("COGNEE_API_KEY is empty")
if not DATASET_IDS:
    raise RuntimeError("COGNEE_DATASET_IDS is empty")

mcp = FastMCP("Shared Cognee memory", version="1.0.0")


def checked_dataset_id(dataset_id: str) -> str:
    try:
        normalized = str(UUID(dataset_id))
    except ValueError as error:
        raise ValueError("dataset_id must be a UUID") from error
    if normalized not in DATASET_IDS:
        raise PermissionError("This MCP process is not allowed to access that dataset")
    return normalized


def headers() -> dict[str, str]:
    return {"X-Api-Key": API_KEY}


@mcp.tool()
async def remember(data: str, dataset_id: str, node_set: list[str] | None = None) -> dict:
    """Store text under one or more named groups. Defaults to ["project-memory"].

    Pass meaningful groups such as ["architecture"] or ["development"].
    Never retry a write without reconciling its outcome.
    """
    selected = checked_dataset_id(dataset_id)
    if not data or len(data) > 100_000:
        raise ValueError("data must contain 1 to 100000 characters")
    groups = [group.strip() for group in node_set or []]
    if "" in groups:
        raise ValueError("node_set names must not be blank")
    groups = list(dict.fromkeys(groups)) or ["project-memory"]

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(150, connect=5)) as client:
            response = await client.post(
                f"{API_URL}/api/v1/remember",
                headers=headers(),
                data={"datasetId": selected, "self_improvement": "false",
                      "run_in_background": "false", "node_set": groups},
                files={"raw_data": (None, data)},
            )
    except httpx.RequestError as error:
        raise RuntimeError(
            "No remember receipt was received; the write outcome is unknown. "
            "Check dataset status and data before retrying."
        ) from error
    if response.status_code != 200:
        if response.status_code == 403:
            raise PermissionError("This principal cannot write to the dataset (HTTP 403)")
        raise RuntimeError(
            f"remember returned HTTP {response.status_code}; reconcile the write before retrying"
        )
    receipt = response.json()
    if receipt.get("status") != "completed" or receipt.get("dataset_id") != selected:
        raise RuntimeError("remember receipt was not completed for the requested dataset")
    return receipt


@mcp.tool()
async def recall(
    query: str,
    dataset_id: str,
    search_type: str = "CHUNKS",
    top_k: int = 10,
    only_context: bool = False,
) -> list[dict]:
    """Search one dataset. Use CHUNKS for project facts and complete lists.

    GRAPH_COMPLETION is exploratory: graph retrieval can omit relevant records.
    Its call uses a fresh session so prior answers do not enter the context.
    """
    selected = checked_dataset_id(dataset_id)
    if not query.strip():
        raise ValueError("query must not be empty")
    if search_type not in {"CHUNKS", "GRAPH_COMPLETION"}:
        raise ValueError("search_type must be CHUNKS or GRAPH_COMPLETION")
    if not 1 <= top_k <= 20:
        raise ValueError("top_k must be between 1 and 20")
    payload = {"query": query, "searchType": search_type,
               "datasetIds": [selected], "topK": top_k}
    if search_type == "GRAPH_COMPLETION":
        payload["onlyContext"] = only_context
        payload["scope"] = "graph"
        payload["sessionId"] = str(uuid4())
    async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=5)) as client:
        response = await client.post(f"{API_URL}/api/v1/recall",
                                     headers=headers(), json=payload)
    if response.status_code != 200:
        raise PermissionError(f"recall returned HTTP {response.status_code}")
    result = response.json()
    if not isinstance(result, list):
        raise RuntimeError("Unexpected recall response shape")
    # Cognee sends a system notice in place of hits while an empty dataset warms up.
    if len(result) == 1 and isinstance(result[0], dict):
        notice = result[0]
        if (notice.get("source") == "system"
                and notice.get("status") == "memory_warming_up"
                and notice.get("datapoint_count") == 0
                and "dataset_id" not in notice):
            return []
    hits = []
    for hit in result:
        if not isinstance(hit, dict) or hit.get("dataset_id") != selected:
            raise RuntimeError("Recall returned a hit outside the requested dataset")
        metadata = hit.get("metadata") or {}
        output = {
            "text": hit.get("text"),
            "dataset_id": selected,
            "data_id": metadata.get("data_id"),
            "score": hit.get("score"),
            "search_type": hit.get("search_type"),
        }
        if search_type == "GRAPH_COMPLETION":
            output["caution"] = (
                "Graph retrieval can omit relevant records; verify factual or complete "
                "answers against CHUNKS. This call did not reuse prior conversation."
            )
        hits.append(output)
    return hits


@mcp.tool()
async def dataset_count(dataset_id: str) -> int:
    """Count data items in the allowed dataset without retrieving their contents."""
    selected = checked_dataset_id(dataset_id)
    async with httpx.AsyncClient(timeout=httpx.Timeout(20, connect=5)) as client:
        response = await client.get(f"{API_URL}/api/v1/datasets/{selected}/data/count",
                                    headers=headers())
    if response.status_code != 200:
        raise PermissionError(f"dataset_count returned HTTP {response.status_code}")
    return int(response.json()["count"])


if __name__ == "__main__":
    asyncio.run(mcp.run_stdio_async(show_banner=False))
