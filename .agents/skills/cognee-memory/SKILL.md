---
name: cognee-memory
description: Use for this project's persistent memory when recalling prior decisions, preferences, or history, or saving a confirmed fact for later Codex and Claude sessions.
---

# Cognee project memory

Use the `cognee` MCP server configured in this repository. It uses the shared
service on port 42864. Both Codex and Claude use dataset `m-com-brain`, UUID
`3c37a4ee-ace8-5f28-bfa0-eecb2dfa3892`. Always pass the UUID.

## Recall

Call `recall(query="...", dataset_id="3c37a4ee-ace8-5f28-bfa0-eecb2dfa3892",
search_type="CHUNKS")` before relying on a past project decision, preference,
or conversation fact. Ask a focused question. Treat an empty result as absence
of evidence, not proof that a decision never existed.

For a complete list, such as routes or dependencies, make several targeted
CHUNKS queries and reconcile results across records and commit dates. One
semantic query can miss relevant items. GRAPH_COMPLETION is exploratory: its
retrieval can favor older records and omit newer facts. Verify any factual
answer against CHUNKS. The bridge gives each GRAPH_COMPLETION call a fresh
session so an earlier answer does not enter its context.

## Remember

For a confirmed, durable fact, call
`remember(data="...", dataset_id="3c37a4ee-ace8-5f28-bfa0-eecb2dfa3892")`.
Write one short self-contained statement with enough context to be useful in a
new session. Exclude secrets, access tokens, passwords, and raw transcripts.
The bridge writes synchronously. Inspect the receipt for `status=completed`
and the expected dataset UUID. If the receipt is missing or unclear, check
count and content before retrying; a timed-out write may have completed.
`items_processed` can include items already completed and skipped by incremental
`cognify`; it does not show how many items were extracted again. Check the
pipeline's processed/skipped counts before inferring work or future latency.
Verify with a focused `recall` using `search_type="CHUNKS"` and the same UUID.

## Scope

This skill tells the agents when and how to use the existing project MCP
connection. It does not capture every turn automatically. Structural code
discovery belongs to codebase-memory-mcp.
